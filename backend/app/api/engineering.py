"""Engineering Investigation Dossiers, Sandbox Pull Requests, and Ticket Tracking routes."""
from __future__ import annotations

from datetime import datetime, timezone
from fastapi import APIRouter, Depends, HTTPException, Request
from sqlalchemy.orm import Session

from app.agents.ownership import verify_delivered_solution
from app.database import get_db
from app.knowledge.store import record_feedback_lesson
from app.models import ApprovalGate, AuditEvent, Case, InvestigationRun, PullRequest, Ticket
from app.rbac import check_permission
from app.schemas import PRReviewRequest, TicketStatusRequest
from app.tools.sandbox_tools import sandbox_manager

router = APIRouter(prefix="/api", tags=["engineering"])


@router.get("/investigations")
def list_investigations(case_id: int | None = None, db: Session = Depends(get_db)):
    q = db.query(InvestigationRun)
    if case_id is not None:
        q = q.filter(InvestigationRun.case_id == case_id)
    runs = q.order_by(InvestigationRun.id.desc()).all()
    return [
        {
            "id": r.id,
            "case_id": r.case_id,
            "status": r.status,
            "root_cause": r.root_cause,
            "branch_name": r.branch_name,
            "patch_diff": r.patch_diff,
            "test_output": r.test_output,
            "attempts": r.attempts,
            "hypotheses": r.hypotheses_json,
            "repro_evidence": r.repro_evidence_json,
            "escalation_dossier": r.escalation_dossier_json,
            "created_at": r.created_at,
        }
        for r in runs
    ]


@router.get("/prs")
def list_prs(case_id: int | None = None, db: Session = Depends(get_db)):
    q = db.query(PullRequest)
    if case_id is not None:
        q = q.filter(PullRequest.case_id == case_id)
    prs = q.order_by(PullRequest.id.desc()).all()
    return [
        {
            "id": p.id,
            "case_id": p.case_id,
            "investigation_run_id": p.investigation_run_id,
            "title": p.title,
            "branch_name": p.branch_name,
            "base_branch": p.base_branch,
            "diff_text": p.diff_text,
            "test_summary": p.test_summary,
            "status": p.status,
            "reviewer_id": p.reviewer_id,
            "review_feedback": p.review_feedback,
            "created_at": p.created_at,
        }
        for p in prs
    ]


@router.post("/prs/{pr_id}/review")
def review_pr(pr_id: int, req: PRReviewRequest, request: Request, db: Session = Depends(get_db)):
    check_permission(req.actor_role, "pr:review")
    pr = db.get(PullRequest, pr_id)
    if not pr:
        raise HTTPException(status_code=404, detail="PullRequest not found")
    if pr.status != "open_review":
        raise HTTPException(status_code=400, detail=f"PR is already '{pr.status}'")

    case = db.get(Case, pr.case_id)
    gate = (
        db.query(ApprovalGate)
        .filter_by(case_id=pr.case_id, gate_type="pr_merge", target_ref_id=pr.id, status="pending")
        .first()
    )

    if req.decision == "approve_merge":
        sandbox_manager.merge_branch_to_main(pr.branch_name)
        pr.status = "approved_merged"
        pr.reviewer_id = req.actor_id
        pr.review_feedback = req.feedback
        if gate:
            gate.status = "approved"
            gate.decided_by = req.actor_id
            gate.decision_notes = req.feedback
            gate.decided_at = datetime.now(timezone.utc)

        run = db.get(InvestigationRun, pr.investigation_run_id)
        if run:
            run.status = "resolved"

        if case:
            case.status = "verifying_resolution"
            db.add(
                AuditEvent(
                    case_id=case.id,
                    actor_id=req.actor_id,
                    actor_role=req.actor_role,
                    event_type="pr_merged",
                    summary=f"Engineer {req.actor_id} approved & merged PR #{pr.id} ({pr.branch_name} -> main).",
                    details_json={"pr_id": pr.id, "feedback": req.feedback},
                )
            )
            db.commit()
            v_ok, v_msg = verify_delivered_solution(db, request.app.state.tool_registry, case)
            db.commit()
            return {"pr_id": pr.id, "status": pr.status, "verification_passed": v_ok, "verification_summary": v_msg}

        db.commit()
        return {"pr_id": pr.id, "status": pr.status}

    # Rejected PR -> record Continuous Learning lesson & escalate/reopen
    pr.status = "rejected"
    pr.reviewer_id = req.actor_id
    pr.review_feedback = req.feedback
    if gate:
        gate.status = "rejected"
        gate.decided_by = req.actor_id
        gate.decision_notes = req.feedback
        gate.decided_at = datetime.now(timezone.utc)

    if case:
        case.status = "escalated"
        record_feedback_lesson(
            db,
            case_id=case.id,
            feedback_type="pr_rejected",
            corrected_by=req.actor_id,
            ai_output=pr.title,
            human_correction=req.feedback or "Engineer rejected autonomous patch.",
        )
    db.commit()
    return {"pr_id": pr.id, "status": pr.status, "feedback_recorded": True}


@router.get("/tickets")
def list_tickets(case_id: int | None = None, db: Session = Depends(get_db)):
    q = db.query(Ticket)
    if case_id is not None:
        q = q.filter(Ticket.case_id == case_id)
    tickets = q.order_by(Ticket.id.desc()).all()
    return [
        {
            "id": t.id,
            "ticket_key": t.ticket_key,
            "case_id": t.case_id,
            "prd_id": t.prd_id,
            "title": t.title,
            "description": t.description,
            "ticket_type": t.ticket_type,
            "status": t.status,
            "assignee_role": t.assignee_role,
            "blocked_by_ticket_id": t.blocked_by_ticket_id,
            "blocked_by_conflict_id": t.blocked_by_conflict_id,
            "acceptance_criteria": t.acceptance_criteria_json,
            "created_at": t.created_at,
        }
        for t in tickets
    ]


@router.patch("/tickets/{ticket_id}")
def update_ticket(ticket_id: int, req: TicketStatusRequest, request: Request, db: Session = Depends(get_db)):
    check_permission(req.actor_role, "ticket:update")
    ticket = db.get(Ticket, ticket_id)
    if not ticket:
        raise HTTPException(status_code=404, detail="Ticket not found")
    if ticket.blocked_by_conflict_id and req.status == "done":
        raise HTTPException(status_code=400, detail="Ticket is blocked by an unresolved PRD conflict.")

    ticket.status = req.status
    db.add(
        AuditEvent(
            case_id=ticket.case_id,
            actor_id=req.actor_id,
            actor_role=req.actor_role,
            event_type="ticket_updated",
            summary=f"Ticket {ticket.ticket_key} transitioned to '{req.status}'.",
            details_json={"ticket_key": ticket.ticket_key, "status": req.status},
        )
    )
    db.commit()

    # Check if all tickets for case are done -> move case to verifying_resolution
    remaining = db.query(Ticket).filter(Ticket.case_id == ticket.case_id, Ticket.status != "done").count()
    case = db.get(Case, ticket.case_id)
    if case and remaining == 0 and case.status in {"in_engineering", "escalated", "reopened"}:
        case.status = "verifying_resolution"
        db.commit()
        verify_delivered_solution(db, request.app.state.tool_registry, case)
        db.commit()

    return {"id": ticket.id, "ticket_key": ticket.ticket_key, "status": ticket.status}
