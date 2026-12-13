"""Knowledge Base, Continuous Learning Feedback, Audit Log, and Telemetry routes."""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import func
from sqlalchemy.orm import Session

from app.database import get_db
from app.knowledge.store import search_knowledge, seed_initial_knowledge
from app.models import AuditEvent, FeedbackCorrection, KnowledgeItem, TelemetrySpan
from app.rbac import check_permission
from app.schemas import KnowledgeConflictResolveRequest, KnowledgeCreateRequest

router = APIRouter(prefix="/api", tags=["knowledge_observability"])


@router.get("/knowledge")
def list_knowledge(q: str = "", db: Session = Depends(get_db)):
    seed_initial_knowledge(db)
    if q.strip():
        return {"mode": "hybrid_search", "items": search_knowledge(db, q, top_k=10, include_deprecated=True)}

    items = db.query(KnowledgeItem).order_by(KnowledgeItem.authority_tier.asc(), KnowledgeItem.id.asc()).all()
    return {
        "mode": "catalog",
        "items": [
            {
                "id": it.id,
                "doc_key": it.doc_key,
                "title": it.title,
                "category": it.category,
                "authority_tier": it.authority_tier,
                "status": it.status,
                "superseded_by_key": it.superseded_by_key,
                "content": it.content,
                "tags": it.tags_json,
                "source_ref": it.source_ref,
                "effective_from": it.effective_from,
            }
            for it in items
        ],
    }


@router.post("/knowledge")
def create_knowledge(req: KnowledgeCreateRequest, db: Session = Depends(get_db)):
    check_permission(req.actor_role, "knowledge:write")
    if db.query(KnowledgeItem).filter_by(doc_key=req.doc_key).first():
        raise HTTPException(status_code=400, detail="doc_key already exists")

    item = KnowledgeItem(
        doc_key=req.doc_key,
        title=req.title,
        category=req.category,
        authority_tier=req.authority_tier,
        status="active",
        content=req.content,
        tags_json=req.tags,
        source_ref=req.source_ref or f"manual:{req.actor_id}",
        effective_from="2026-12-13",
    )
    db.add(item)
    db.add(
        AuditEvent(
            case_id=None,
            actor_id=req.actor_id,
            actor_role=req.actor_role,
            event_type="knowledge_created",
            summary=f"Added KnowledgeItem {req.doc_key} (tier={req.authority_tier}).",
            details_json={"doc_key": req.doc_key},
        )
    )
    db.commit()
    return {"id": item.id, "doc_key": item.doc_key, "status": item.status}


@router.post("/knowledge/{doc_key}/resolve")
def resolve_knowledge_conflict(doc_key: str, req: KnowledgeConflictResolveRequest, db: Session = Depends(get_db)):
    check_permission(req.actor_role, "knowledge:resolve_conflict")
    item = db.query(KnowledgeItem).filter_by(doc_key=doc_key).first()
    if not item:
        raise HTTPException(status_code=404, detail="KnowledgeItem not found")
    if req.action == "deprecate":
        item.status = "deprecated"
        item.superseded_by_key = req.superseded_by_key
    else:
        item.status = "active"
        item.superseded_by_key = None
    db.commit()
    return {"doc_key": item.doc_key, "status": item.status, "superseded_by_key": item.superseded_by_key}


@router.get("/feedback")
def list_feedback(db: Session = Depends(get_db)):
    rows = db.query(FeedbackCorrection).order_by(FeedbackCorrection.id.desc()).all()
    return [
        {
            "id": r.id,
            "case_id": r.case_id,
            "feedback_type": r.feedback_type,
            "corrected_by": r.corrected_by,
            "ai_output": r.ai_output,
            "human_correction": r.human_correction,
            "lesson_extracted": r.lesson_extracted,
            "created_at": r.created_at,
        }
        for r in rows
    ]


@router.get("/audit")
def list_audit(limit: int = 100, db: Session = Depends(get_db)):
    rows = db.query(AuditEvent).order_by(AuditEvent.id.desc()).limit(limit).all()
    return [
        {
            "id": r.id,
            "case_id": r.case_id,
            "actor_id": r.actor_id,
            "actor_role": r.actor_role,
            "event_type": r.event_type,
            "summary": r.summary,
            "details": r.details_json,
            "created_at": r.created_at,
        }
        for r in rows
    ]


@router.get("/telemetry/summary")
def telemetry_summary(db: Session = Depends(get_db)):
    totals = db.query(
        func.count(TelemetrySpan.id),
        func.coalesce(func.sum(TelemetrySpan.input_tokens), 0),
        func.coalesce(func.sum(TelemetrySpan.output_tokens), 0),
        func.coalesce(func.sum(TelemetrySpan.cost_usd), 0.0),
        func.coalesce(func.avg(TelemetrySpan.latency_ms), 0.0),
    ).one()

    by_tier = db.query(
        TelemetrySpan.tier,
        TelemetrySpan.provider,
        func.count(TelemetrySpan.id),
        func.coalesce(func.sum(TelemetrySpan.cost_usd), 0.0),
    ).group_by(TelemetrySpan.tier, TelemetrySpan.provider).all()

    return {
        "total_calls": int(totals[0]),
        "total_input_tokens": int(totals[1]),
        "total_output_tokens": int(totals[2]),
        "total_cost_usd": round(float(totals[3]), 6),
        "avg_latency_ms": round(float(totals[4]), 1),
        "breakdown": [
            {"tier": t, "provider": p, "calls": int(c), "cost_usd": round(float(cost), 6)}
            for t, p, c, cost in by_tier
        ],
    }
