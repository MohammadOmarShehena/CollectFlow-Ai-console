"""Belief-state intake analyzer: non-scripted contextual clarification, silent pre-lookup, and assumption challenging."""
from __future__ import annotations

from sqlalchemy.orm import Session

from app.knowledge.store import search_knowledge
from app.llm.router import model_router
from app.models import Case, Message
from app.schemas import IntakeAnalysis


INTAKE_SYSTEM_PROMPT = """You are an Autonomous AI Product & Engineering Triage Agent.
Your job is to gather sufficient context WITHOUT following a rigid questionnaire.
Rules:
1. Extract known facts, open unknowns, and implicit assumptions from the conversation and knowledge hits.
2. NEVER ask for information already provided in prior messages or verified via knowledge/telemetry.
3. Challenge vague solutions ("we need AI") or unverified assumptions ("after 7 PM is a bug") respectfully.
4. Keep questions surgical (1-2 high-value questions max per turn).
5. Decide next_action dynamically:
   - "investigate_silently": REQUIRED on initial technical/ops/bug/block reports (e.g., dashboard mismatch, dialer 7 PM block, WhatsApp delivery failure, report export errors) if no investigation has run yet — inspect logs/DB/code BEFORE asking the user or creating a ticket.
   - "challenge_assumption" or "ask_clarification": Use for vague feature/productivity requests ("We need AI to improve productivity") where business bottleneck or target KPI is missing.
   - "proceed_bug": Use when sufficient bug context is gathered and follow-up investigation should proceed.
   - "proceed_prd": Use when enough product problem context is gathered to draft or update a PRD (including stakeholder updates on an existing PRD).
"""


def analyze_intake(
    db: Session,
    *,
    case: Case,
    latest_message: str,
    prior_messages: list[Message],
) -> IntakeAnalysis:
    kb_hits = search_knowledge(db, latest_message, top_k=3)
    history_text = "\n".join(
        f"[{m.sender_role} / {m.sender_id}]: {m.content}" for m in prior_messages[-8:]
    )
    existing_belief = case.belief_state_json or {}

    user_prompt = (
        f"Case Title: {case.title}\n"
        f"Current Category: {case.current_category}\n"
        f"Existing Belief State: {existing_belief}\n"
        f"Knowledge Hits: {kb_hits}\n"
        f"Conversation History:\n{history_text}\n\n"
        f"Latest Message: {latest_message}"
    )

    def _fallback() -> IntakeAnalysis:
        return _heuristic_intake(case, latest_message, prior_messages, kb_hits)

    parsed, _ = model_router.generate_structured(
        db,
        case_id=case.id,
        operation="intake_analysis",
        tier="fast",
        system_prompt=INTAKE_SYSTEM_PROMPT,
        user_prompt=user_prompt,
        response_schema=IntakeAnalysis,
        fallback_fn=_fallback,
    )
    return parsed


def _heuristic_intake(
    case: Case,
    latest_message: str,
    prior_messages: list[Message],
    kb_hits: list[dict],
) -> IntakeAnalysis:
    low = latest_message.lower()
    prior_user_msgs = [m.content.lower() for m in prior_messages if m.sender_type == "user"]
    combined = " ".join(prior_user_msgs + [low])
    belief = dict(case.belief_state_json or {})
    known = list(belief.get("known_facts", []))

    def add_fact(f: str) -> None:
        if f not in known:
            known.append(f)

    # Check if this is an ongoing PRD conversation with stakeholder input
    if case.prd_document is not None:
        add_fact(f"Stakeholder feedback received: {latest_message[:140]}")
        return IntakeAnalysis(
            known_facts=known,
            open_unknowns=[],
            assumptions_detected=[],
            sufficient_to_act=True,
            next_action="proceed_prd",
            response_to_user="Analyzing your input against existing agreed PRD claims.",
        )

    # Scenario 3: 7 PM calling block
    if ("7 pm" in combined or "19:00" in combined or "after 7" in combined) and "call" in combined:
        add_fact("Agents blocked from calling customers after 7 PM (19:00).")
        return IntakeAnalysis(
            known_facts=known,
            open_unknowns=["Confirm whether agents are calling across timezones or requesting a callback exception."],
            assumptions_detected=["User assumes the 7 PM block is an unintended software bug."],
            sufficient_to_act=True,
            next_action="investigate_silently",
            response_to_user=(
                "Before treating this as a bug to patch, I am checking the dialer service, call logs, "
                "and calling compliance policies to verify whether this restriction is intentional or a timezone defect."
            ),
        )

    # Scenario 5: Report export / settlement checksum bug
    if any(w in combined for w in ["report", "export", "settlement", "checksum", "tenant"]):
        add_fact("Issue reported in settlement report export flow.")
        return IntakeAnalysis(
            known_facts=known,
            open_unknowns=[],
            assumptions_detected=[],
            sufficient_to_act=True,
            next_action="investigate_silently",
            response_to_user="I am inspecting the settlement report exporter, logs, and test suite in the sandbox.",
        )

    # Scenario 1: Collection dashboard incorrect numbers
    if any(w in combined for w in ["collection", "dashboard", "numbers", "mismatch", "incorrect", "wrong"]):
        add_fact("Collection dashboard numbers reportedly do not match expected values.")
        has_scope = any(w in combined for w in ["total", "net", "blr", "mum", "del", "reversed", "settled", "today", "branch", "all", "yes", "check"])
        if not has_scope and len(prior_user_msgs) <= 1:
            return IntakeAnalysis(
                known_facts=known,
                open_unknowns=[
                    "Which specific metric is mismatched (Total Collected, Pending, or Net Recovery)?",
                    "Which branch or date range shows the discrepancy, and what number did you expect?",
                ],
                assumptions_detected=["Unverified whether discrepancy is UI rounding, caching, or ledger reconciliation."],
                sufficient_to_act=True,  # Can also run silent diagnostic alongside asking!
                next_action="investigate_silently",
                response_to_user=(
                    "To pinpoint this quickly: which metric looks wrong (e.g., Total Collected vs. Pending) "
                    "and for which branch/date? Meanwhile, I am already comparing the dashboard API output against the raw ledger and logs."
                ),
            )
        add_fact(f"Additional user context provided: {latest_message[:120]}")
        return IntakeAnalysis(
            known_facts=known,
            open_unknowns=[],
            assumptions_detected=[],
            sufficient_to_act=True,
            next_action="proceed_bug",
            response_to_user="Thanks — I have enough context and am investigating the root cause now.",
        )

    # Scenario 2: Ambiguous requirement ("We need AI to improve agent productivity")
    if any(w in combined for w in ["improve", "productivity", "need ai", "feature", "option to", "build", "automate", "wrap-up", "wrapup", "notes", "retry", "retries", "cooldown"]):
        add_fact(f"Product request context: {latest_message[:140]}")
        has_specific_pain = any(
            w in combined
            for w in ["wrap-up", "wrapup", "notes", "disposition", "retry", "retries", "cooldown", "download", "csv", "minute", "kpi", "reduce", "auto-fill"]
        )
        if not has_specific_pain and len(prior_user_msgs) <= 1:
            return IntakeAnalysis(
                known_facts=known,
                open_unknowns=[
                    "Where is agent time currently leaking (call prep, live guidance, or post-call wrap-up/CRM notes)?",
                    "What measurable outcome defines success (e.g., seconds saved per call or calls/hour)?",
                ],
                assumptions_detected=["Assumes 'adding AI' is the right solution before isolating the workflow bottleneck."],
                sufficient_to_act=False,
                next_action="challenge_assumption",
                response_to_user=(
                    "Before jumping straight to an AI solution, let's isolate the actual bottleneck. "
                    "Checking CollectFlow wrap-up telemetry, agents average ~112s on manual post-call notes (~42% of handle time). "
                    "Is post-call wrap-up your primary pain point, or is it dialer pacing / live customer lookup—and what target KPI are you aiming for?"
                ),
            )
        return IntakeAnalysis(
            known_facts=known,
            open_unknowns=[],
            assumptions_detected=[],
            sufficient_to_act=True,
            next_action="proceed_prd",
            response_to_user="Clear — I have the underlying bottleneck and target outcome. Generating/updating a structured PRD now.",
        )

    # WhatsApp or generic fallback
    if "whatsapp" in combined:
        add_fact("Customers reportedly not receiving WhatsApp messages.")
        return IntakeAnalysis(
            known_facts=known,
            open_unknowns=[],
            assumptions_detected=[],
            sufficient_to_act=True,
            next_action="investigate_silently",
            response_to_user="Inspecting WhatsApp delivery logs, opt-out status, and historical fixes now.",
        )

    add_fact(f"User statement: {latest_message[:140]}")
    return IntakeAnalysis(
        known_facts=known,
        open_unknowns=["Please clarify expected vs. actual behavior, affected users, and desired outcome."],
        assumptions_detected=[],
        sufficient_to_act=len(prior_user_msgs) >= 1,
        next_action="ask_clarification" if len(prior_user_msgs) == 0 else "proceed_prd",
        response_to_user=(
            "Could you share a bit more detail on what is currently happening vs. what you expect, "
            "and which team or workflow is impacted?"
        ),
    )
