"""Case intake, multi-thread conversations, reclassification, resolution validation, and ownership sweeps."""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Request
from sqlalchemy.orm import Session

from app.agents.orchestrator import handle_new_case, process_message_turn
from app.agents.ownership import handle_resolution_validation, run_ownership_sweep
from app.database import get_db
from app.knowledge.store import record_feedback_lesson
from app.models import (
    ApprovalGate,
    AuditEvent,
    Case,
    ClassificationRevision,
    ConversationThread,
    Message,
    TelemetrySpan,
)
from app.rbac import check_permission, redact_for_role
from app.schemas import CreateCaseRequest, PostMessageRequest, ReclassifyRequest, ResolutionValidationRequest

router = APIRouter(prefix="/api", tags=["cases"])


@router.post("/cases")
def create_case(req: CreateCaseRequest, request: Request, db: Session = Depends(get_db)):
    check_permission(req.reporter_role, "case:create")
    registry = request.app.state.tool_registry
    return handle_new_case(
        db,
        registry,
        message_text=req.message,
        title=req.title,
        reporter_id=req.reporter_id,
        reporter_role=req.reporter_role,
        priority=req.priority,
    )


@router.get("/cases")
def list_cases(db: Session = Depends(get_db)):
    cases = db.query(Case).order_by(Case.id.desc()).all()
    return [
        {
            "id": c.id,
            "case_key": c.case_key,
            "title": c.title,
            "reporter_id": c.reporter_id,
            "reporter_role": c.reporter_role,
            "status": c.status,
            "priority": c.priority,
            "current_category": c.current_category,
            "classification_confidence": c.classification_confidence,
            "tokens_used": c.tokens_used,
            "cost_usd": c.cost_usd,
            "created_at": c.created_at,
            "updated_at": c.updated_at,
        }
        for c in cases
    ]


@router.get("/cases/{case_id}")
def get_case_detail(case_id: int, viewer_role: str = "engineer", db: Session = Depends(get_db)):
    check_permission(viewer_role, "case:read")
    case = db.get(Case, case_id)
    if not case:
        raise HTTPException(status_code=404, detail="Case not found")

    threads = db.query(ConversationThread).filter(ConversationThread.case_id == case.id).order_by(ConversationThread.id.asc()).all()
    messages = db.query(Message).filter(Message.case_id == case.id).order_by(Message.id.asc()).all()
    revisions = db.query(ClassificationRevision).filter(ClassificationRevision.case_id == case.id).order_by(ClassificationRevision.id.asc()).all()
    audits = db.query(AuditEvent).filter(AuditEvent.case_id == case.id).order_by(AuditEvent.id.desc()).limit(50).all()
    gates = db.query(ApprovalGate).filter(ApprovalGate.case_id == case.id).order_by(ApprovalGate.id.desc()).all()
    spans = db.query(TelemetrySpan).filter(TelemetrySpan.case_id == case.id).order_by(TelemetrySpan.id.asc()).all()

    return {
        "case": {
            "id": case.id,
            "case_key": case.case_key,
            "title": case.title,
            "reporter_id": case.reporter_id,
            "reporter_role": case.reporter_role,
            "status": case.status,
            "priority": case.priority,
            "current_category": case.current_category,
            "classification_confidence": case.classification_confidence,
            "belief_state": case.belief_state_json,
            "tokens_used": case.tokens_used,
            "cost_usd": case.cost_usd,
            "investigation_steps": case.investigation_steps,
            "duplicate_of_case_id": case.duplicate_of_case_id,
            "created_at": case.created_at,
            "updated_at": case.updated_at,
        },
        "threads": [
            {
                "id": t.id,
                "topic": t.topic,
                "stakeholder_id": t.stakeholder_id,
                "stakeholder_role": t.stakeholder_role,
                "status": t.status,
            }
            for t in threads
        ],
        "messages": [
            {
                "id": m.id,
                "thread_id": m.thread_id,
                "sender_type": m.sender_type,
                "sender_id": m.sender_id,
                "sender_role": m.sender_role,
                "content": redact_for_role(m.content, viewer_role),
                "metadata": m.metadata_json,
                "created_at": m.created_at,
            }
            for m in messages
        ],
        "classification_revisions": [
            {
                "id": r.id,
                "category": r.category,
                "confidence": r.confidence,
                "reasoning": r.reasoning,
                "evidence_refs": r.evidence_refs_json,
                "triggered_by": r.triggered_by,
                "created_at": r.created_at,
            }
            for r in revisions
        ],
        "approval_gates": [
            {
                "id": g.id,
                "gate_type": g.gate_type,
                "target_ref_id": g.target_ref_id,
                "required_role": g.required_role,
                "status": g.status,
                "decided_by": g.decided_by,
                "decision_notes": g.decision_notes,
            }
            for g in gates
        ],
        "audit_events": [
            {
                "id": a.id,
                "actor_id": a.actor_id,
                "actor_role": a.actor_role,
                "event_type": a.event_type,
                "summary": redact_for_role(a.summary, viewer_role),
                "details": a.details_json,
                "created_at": a.created_at,
            }
            for a in audits
        ],
        "telemetry_spans": [
            {
                "id": s.id,
                "operation": s.operation,
                "provider": s.provider,
                "model": s.model,
                "tier": s.tier,
                "input_tokens": s.input_tokens,
                "output_tokens": s.output_tokens,
                "cost_usd": s.cost_usd,
                "latency_ms": s.latency_ms,
                "success": s.success,
                "error_message": s.error_message,
            }
            for s in spans
        ],
    }


@router.post("/cases/{case_id}/messages")
def post_message(case_id: int, req: PostMessageRequest, request: Request, db: Session = Depends(get_db)):
    check_permission(req.sender_role, "case:comment")
    case = db.get(Case, case_id)
    if not case:
        raise HTTPException(status_code=404, detail="Case not found")

    if req.thread_id:
        thread = db.get(ConversationThread, req.thread_id)
        if not thread or thread.case_id != case.id:
            raise HTTPException(status_code=404, detail="Thread not found for this case")
    else:
        thread = (
            db.query(ConversationThread)
            .filter(ConversationThread.case_id == case.id, ConversationThread.stakeholder_id == req.sender_id)
            .first()
        )
        if not thread:
            thread = ConversationThread(
                case_id=case.id,
                topic=req.topic,
                stakeholder_id=req.sender_id,
                stakeholder_role=req.sender_role,
            )
            db.add(thread)
            db.commit()
            db.refresh(thread)

    registry = request.app.state.tool_registry
    return process_message_turn(
        db,
        registry,
        case=case,
        thread=thread,
        sender_id=req.sender_id,
        sender_role=req.sender_role,
        message_text=req.message,
    )


@router.post("/cases/{case_id}/reclassify")
def override_classification(case_id: int, req: ReclassifyRequest, db: Session = Depends(get_db)):
    check_permission(req.actor_role, "case:reclassify")
    case = db.get(Case, case_id)
    if not case:
        raise HTTPException(status_code=404, detail="Case not found")

    prev = case.current_category
    case.current_category = req.category
    case.classification_confidence = 1.0
    db.add(
        ClassificationRevision(
            case_id=case.id,
            category=req.category,
            confidence=1.0,
            reasoning=f"Human override by {req.actor_id}: {req.reason}",
            evidence_refs_json=["human_override"],
            triggered_by="human_feedback",
        )
    )
    record_feedback_lesson(
        db,
        case_id=case.id,
        feedback_type="classification_override",
        corrected_by=req.actor_id,
        ai_output=f"Case '{case.title}' classified as {prev}",
        human_correction=f"Reclassified to {req.category}: {req.reason}",
    )
    db.commit()
    return {"case_id": case.id, "previous": prev, "current": case.current_category}


@router.post("/cases/{case_id}/validate-resolution")
def validate_resolution(case_id: int, req: ResolutionValidationRequest, db: Session = Depends(get_db)):
    check_permission(req.actor_role, "case:confirm_resolution")
    case = db.get(Case, case_id)
    if not case:
        raise HTTPException(status_code=404, detail="Case not found")
    return handle_resolution_validation(
        db,
        case=case,
        confirmed_resolved=req.confirmed_resolved,
        feedback=req.feedback,
        actor_id=req.actor_id,
    )


@router.post("/ownership/sweep")
def trigger_ownership_sweep(request: Request, force_nudge: bool = True, db: Session = Depends(get_db)):
    registry = request.app.state.tool_registry
    return run_ownership_sweep(db, registry, force_nudge=force_nudge)
