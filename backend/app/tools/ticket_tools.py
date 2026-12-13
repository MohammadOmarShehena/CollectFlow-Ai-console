"""Internal Ticket, Approval Gate, and Stakeholder Notification helpers."""
from __future__ import annotations

from sqlalchemy.orm import Session
from app.models import ApprovalGate, AuditEvent, Ticket


def create_ticket(
    db: Session,
    *,
    case_id: int,
    title: str,
    description: str,
    prd_id: int | None = None,
    ticket_type: str = "engineering",
    assignee_role: str = "engineer",
    blocked_by_conflict_id: int | None = None,
    acceptance_criteria: list[str] | None = None,
) -> Ticket:
    count = db.query(Ticket).count() + 1
    ticket_key = f"ENG-{100 + count}"
    status = "blocked" if blocked_by_conflict_id else "open"
    t = Ticket(
        ticket_key=ticket_key,
        case_id=case_id,
        prd_id=prd_id,
        title=title,
        description=description,
        ticket_type=ticket_type,
        status=status,
        assignee_role=assignee_role,
        blocked_by_conflict_id=blocked_by_conflict_id,
        acceptance_criteria_json=acceptance_criteria or [],
    )
    db.add(t)
    db.flush()
    db.add(
        AuditEvent(
            case_id=case_id,
            actor_id="agent_pm",
            actor_role="agent_system",
            event_type="ticket_created",
            summary=f"Created ticket {ticket_key}: {title} (status={status})",
            details_json={"ticket_key": ticket_key, "status": status},
        )
    )
    return t


def create_approval_gate(
    db: Session,
    *,
    case_id: int,
    gate_type: str,
    target_ref_id: int,
    required_role: str,
) -> ApprovalGate:
    existing = (
        db.query(ApprovalGate)
        .filter_by(case_id=case_id, gate_type=gate_type, target_ref_id=target_ref_id, status="pending")
        .first()
    )
    if existing:
        return existing
    gate = ApprovalGate(
        case_id=case_id,
        gate_type=gate_type,
        target_ref_id=target_ref_id,
        required_role=required_role,
        status="pending",
    )
    db.add(gate)
    db.flush()
    return gate
