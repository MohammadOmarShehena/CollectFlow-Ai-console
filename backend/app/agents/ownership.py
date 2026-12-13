"""Background Ownership & Follow-up Worker: SLA tracking, blocker detection, post-delivery verification, and auto-reopen."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Any
from sqlalchemy.orm import Session

from app.knowledge.store import record_feedback_lesson
from app.models import AuditEvent, Case, ConflictRecord, ConversationThread, KnowledgeItem, Message, Ticket
from app.tools.registry import ToolRegistry


def run_ownership_sweep(db: Session, registry: ToolRegistry, *, force_nudge: bool = False) -> dict[str, Any]:
    """Inspect active cases for blockers, pending approvals, stale requests, and post-delivery validation."""
    now = datetime.now(timezone.utc)
    nudged: list[str] = []
    verified: list[str] = []
    blockers_flagged: list[str] = []

    active_cases = (
        db.query(Case)
        .filter(Case.status.in_(["awaiting_user", "awaiting_approval", "conflict_paused", "pr_review", "in_engineering", "verifying_resolution"]))
        .all()
    )

    for case in active_cases:
        thread = db.query(ConversationThread).filter(ConversationThread.case_id == case.id).order_by(ConversationThread.id.asc()).first()
        if not thread:
            continue

        # 1. Automated post-delivery verification
        if case.status == "verifying_resolution":
            v_ok, v_summary = verify_delivered_solution(db, registry, case)
            verified.append(f"{case.case_key}:{'pass' if v_ok else 'reopened'}")
            db.add(
                Message(
                    thread_id=thread.id,
                    case_id=case.id,
                    sender_type="agent",
                    sender_id="agent_ownership",
                    sender_role="agent_system",
                    content=v_summary,
                )
            )
            continue

        # 2. Check ticket/conflict blockers
        blocked_tickets = db.query(Ticket).filter(Ticket.case_id == case.id, Ticket.status == "blocked").all()
        if blocked_tickets and case.status != "conflict_paused":
            blockers_flagged.append(case.case_key)

        # 3. Respect cooldown unless force_nudge=True
        cooldown_ok = force_nudge or case.last_nudged_at is None or (now - _aware(case.last_nudged_at)) >= timedelta(minutes=15)
        age_ok = force_nudge or (now - _aware(case.updated_at)) >= timedelta(minutes=5)
        if not (cooldown_ok and age_ok):
            continue

        nudge_text = _compose_follow_up_message(db, case)
        if nudge_text:
            case.last_nudged_at = now
            db.add(
                Message(
                    thread_id=thread.id,
                    case_id=case.id,
                    sender_type="agent",
                    sender_id="agent_ownership",
                    sender_role="agent_system",
                    content=nudge_text,
                )
            )
            db.add(
                AuditEvent(
                    case_id=case.id,
                    actor_id="agent_ownership",
                    actor_role="agent_system",
                    event_type="ownership_follow_up",
                    summary=f"Sent autonomous follow-up for {case.case_key} (status={case.status}).",
                    details_json={"status": case.status},
                )
            )
            nudged.append(case.case_key)

    db.commit()
    return {"nudged": nudged, "verified": verified, "blockers_flagged": blockers_flagged}


def verify_delivered_solution(db: Session, registry: ToolRegistry, case: Case) -> tuple[bool, str]:
    """Validate whether delivered fix/tickets actually resolved the underlying CollectFlow symptom."""
    low = f"{case.title} {' '.join((case.belief_state_json or {}).get('known_facts', []))}".lower()

    if any(w in low for w in ["collection", "dashboard", "numbers"]):
        res = registry.execute(
            db, case_id=case.id, actor_id="agent_ownership", actor_role="agent_system",
            tool_name="query_collectflow_db", query_name="collection_summary_vs_ledger", tenant_id="finserve_a",
        )
        data = res.get("result", {})
        dash = data.get("dashboard_output", {})
        ledger = data.get("raw_ledger_by_status", {})
        settled_amt = float((ledger.get("settled") or {}).get("amount", 0.0))
        dash_amt = float(dash.get("total_collected_inr", -1.0))

        if abs(dash_amt - settled_amt) < 0.01:
            db.add(
                AuditEvent(
                    case_id=case.id,
                    actor_id="agent_ownership",
                    actor_role="agent_system",
                    event_type="post_delivery_verified",
                    summary=f"Automated verification PASSED: dashboard ({dash_amt}) matches settled ledger ({settled_amt}).",
                    details_json={"dashboard": dash_amt, "settled_ledger": settled_amt},
                )
            )
            return True, (
                f"**Automated Post-Delivery Verification Passed**: Collection dashboard `total_collected_inr` "
                f"is now `₹{dash_amt:,.2f}`, matching the settled ledger (`₹{settled_amt:,.2f}`).\n\n"
                f"@{case.reporter_id}: Please confirm in the Case panel whether your issue is fully resolved to close this case."
            )

        # Verification failed -> Auto-reopen!
        case.status = "reopened"
        db.add(
            AuditEvent(
                case_id=case.id,
                actor_id="agent_ownership",
                actor_role="agent_system",
                event_type="case_reopened",
                summary=f"Automated verification FAILED (dashboard={dash_amt} vs ledger={settled_amt}); reopened {case.case_key}.",
                details_json={"dashboard": dash_amt, "settled_ledger": settled_amt},
            )
        )
        return False, (
            f"**Post-Delivery Verification Failed — Auto-Reopened**: Dashboard still reports `₹{dash_amt:,.2f}` "
            f"vs. settled ledger `₹{settled_amt:,.2f}`. Reopening investigation."
        )

    return True, (
        f"Engineering delivery completed for **{case.case_key}**. @{case.reporter_id}, please validate the delivered "
        f"outcome and confirm resolution (or report any remaining gap to reopen automatically)."
    )


def handle_resolution_validation(
    db: Session,
    *,
    case: Case,
    confirmed_resolved: bool,
    feedback: str,
    actor_id: str,
) -> dict[str, Any]:
    if confirmed_resolved:
        case.status = "closed"
        # Persist resolved knowledge for continuous learning
        kb_key = f"RESOLVED-{case.case_key}"
        if not db.query(KnowledgeItem).filter_by(doc_key=kb_key).first():
            db.add(
                KnowledgeItem(
                    doc_key=kb_key,
                    title=f"Resolved Case: {case.title}",
                    category="resolved_bug" if case.current_category == "bug" else "historical_prd",
                    authority_tier=4,
                    status="active",
                    content=f"Case {case.case_key} ({case.current_category}) resolved and verified by {actor_id}. Notes: {feedback or 'Confirmed working.'}",
                    tags_json=[case.current_category, case.case_key.lower()],
                    source_ref=f"case:{case.case_key}",
                    effective_from="2026-12-13",
                )
            )
        db.add(
            AuditEvent(
                case_id=case.id,
                actor_id=actor_id,
                actor_role="requester",
                event_type="case_closed_verified",
                summary=f"Requester {actor_id} confirmed {case.case_key} resolved and closed.",
                details_json={"feedback": feedback},
            )
        )
        db.commit()
        return {"status": case.status, "message": "Case verified and closed; outcome stored in Knowledge Base."}

    # Unsuccessful resolution -> reopen & record learning lesson!
    case.status = "reopened"
    record_feedback_lesson(
        db,
        case_id=case.id,
        feedback_type="resolution_failed",
        corrected_by=actor_id,
        ai_output=f"Marked {case.case_key} ready for closure",
        human_correction=feedback or "Delivered solution did not resolve original issue.",
    )
    db.add(
        AuditEvent(
            case_id=case.id,
            actor_id=actor_id,
            actor_role="requester",
            event_type="case_reopened",
            summary=f"Requester {actor_id} rejected resolution; case reopened.",
            details_json={"feedback": feedback},
        )
    )
    db.commit()
    return {"status": case.status, "message": "Case reopened and feedback recorded for continuous learning."}


def _compose_follow_up_message(db: Session, case: Case) -> str | None:
    if case.status == "awaiting_user":
        unknowns = (case.belief_state_json or {}).get("open_unknowns", [])
        q = unknowns[0] if unknowns else "additional context"
        return f"**Ownership Follow-Up**: Still waiting on @{case.reporter_id} for: *{q}* so we can progress {case.case_key}."
    if case.status == "conflict_paused":
        open_c = db.query(ConflictRecord).filter(ConflictRecord.case_id == case.id, ConflictRecord.resolution_status == "open").count()
        return f"**Blocker Follow-Up**: {case.case_key} has {open_c} unresolved stakeholder PRD conflict(s). Pinging Product Manager for arbitration."
    if case.status == "pr_review":
        return f"**PR Review Reminder**: Sandbox fix PR for {case.case_key} is awaiting human engineer review and merge approval."
    if case.status == "awaiting_approval":
        return f"**Approval Reminder**: PRD for {case.case_key} is awaiting Product Manager sign-off to unblock engineering tickets."
    if case.status == "in_engineering":
        open_t = db.query(Ticket).filter(Ticket.case_id == case.id, Ticket.status != "done").count()
        return f"**Progress Update for @{case.reporter_id}**: {case.case_key} is in engineering with {open_t} active ticket(s) remaining."
    return None


def _aware(dt: datetime) -> datetime:
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt
