"""Dynamic Policy Orchestrator connecting Intake, Classifier, Bug Investigator, and Claim-Locked PRD Engine."""
from __future__ import annotations

from typing import Any
from sqlalchemy.orm import Session

from app.agents.bug_investigator import investigate_and_resolve_bug
from app.agents.classifier import classify_case
from app.agents.intake import analyze_intake
from app.agents.prd_engine import generate_or_update_prd
from app.models import AuditEvent, Case, ConversationThread, Message
from app.rbac import redact_for_role
from app.tools.registry import ToolRegistry


def handle_new_case(
    db: Session,
    registry: ToolRegistry,
    *,
    message_text: str,
    title: str | None,
    reporter_id: str,
    reporter_role: str,
    priority: str = "medium",
) -> dict[str, Any]:
    count = db.query(Case).count() + 1
    case_key = f"CASE-{100 + count}"
    inferred_title = title or message_text.strip().split("\n")[0][:90]

    case = Case(
        case_key=case_key,
        title=inferred_title,
        reporter_id=reporter_id,
        reporter_role=reporter_role,
        priority=priority,
        status="intake",
        belief_state_json={"known_facts": [], "open_unknowns": [], "assumptions_detected": []},
    )
    db.add(case)
    db.flush()

    thread = ConversationThread(
        case_id=case.id,
        topic="primary",
        stakeholder_id=reporter_id,
        stakeholder_role=reporter_role,
    )
    db.add(thread)
    db.flush()

    db.add(
        AuditEvent(
            case_id=case.id,
            actor_id=reporter_id,
            actor_role=reporter_role,
            event_type="case_created",
            summary=f"Created {case_key} ({priority}) by {reporter_id}",
            details_json={"title": inferred_title},
        )
    )
    db.commit()

    return process_message_turn(
        db,
        registry,
        case=case,
        thread=thread,
        sender_id=reporter_id,
        sender_role=reporter_role,
        message_text=message_text,
    )


def process_message_turn(
    db: Session,
    registry: ToolRegistry,
    *,
    case: Case,
    thread: ConversationThread,
    sender_id: str,
    sender_role: str,
    message_text: str,
) -> dict[str, Any]:
    user_msg = Message(
        thread_id=thread.id,
        case_id=case.id,
        sender_type="user",
        sender_id=sender_id,
        sender_role=sender_role,
        content=message_text,
    )
    db.add(user_msg)
    db.commit()

    prior_msgs = (
        db.query(Message)
        .filter(Message.case_id == case.id)
        .order_by(Message.id.asc())
        .all()
    )

    intake_res = analyze_intake(db, case=case, latest_message=message_text, prior_messages=prior_msgs)
    case.belief_state_json = {
        "known_facts": intake_res.known_facts,
        "open_unknowns": intake_res.open_unknowns,
        "assumptions_detected": intake_res.assumptions_detected,
    }
    db.commit()

    combined_context = " | ".join(m.content for m in prior_msgs if m.sender_type == "user")
    if case.prd_document is None:
        classification = classify_case(
            db,
            case=case,
            context_text=combined_context,
            triggered_by="intake_turn",
        )
    else:
        classification = None

    agent_replies: list[str] = []
    if intake_res.response_to_user:
        agent_replies.append(intake_res.response_to_user)

    action_result: dict[str, Any] = {"action": intake_res.next_action}

    if classification and classification.category == "duplicate" and case.duplicate_of_case_id:
        orig = db.get(Case, case.duplicate_of_case_id)
        case.status = "closed"
        agent_replies.append(
            f"Linked as duplicate of **{orig.case_key}** ({orig.title}, current status: `{orig.status}`)."
        )
    elif intake_res.next_action in {"investigate_silently", "proceed_bug"} or (
        classification and classification.category == "bug" and intake_res.sufficient_to_act
    ):
        case.status = "investigating"
        db.commit()
        inv_res = investigate_and_resolve_bug(db, registry, case=case, context_text=combined_context)
        action_result["investigation"] = inv_res
        if inv_res.get("summary"):
            agent_replies.append(inv_res["summary"])
    elif intake_res.next_action == "proceed_prd" or (
        case.prd_document is not None or (classification and classification.category in {"new_feature", "enhancement"} and intake_res.sufficient_to_act)
    ):
        prd_res = generate_or_update_prd(
            db,
            case=case,
            stakeholder_id=sender_id,
            context_text=message_text if case.prd_document is not None else combined_context,
        )
        action_result["prd"] = prd_res
        if prd_res.get("summary"):
            agent_replies.append(prd_res["summary"])
    else:
        case.status = "awaiting_user"
        db.commit()

    full_reply = redact_for_role("\n\n".join(agent_replies), sender_role)
    agent_msg = Message(
        thread_id=thread.id,
        case_id=case.id,
        sender_type="agent",
        sender_id="autonomous_agent",
        sender_role="agent_system",
        content=full_reply,
        metadata_json={"next_action": intake_res.next_action, "case_status": case.status},
    )
    db.add(agent_msg)
    db.commit()

    return {
        "case_id": case.id,
        "case_key": case.case_key,
        "thread_id": thread.id,
        "status": case.status,
        "category": case.current_category,
        "confidence": case.classification_confidence,
        "belief_state": case.belief_state_json,
        "reply": full_reply,
        "action_result": action_result,
    }
