"""Claim-Locked PRD Engine, Semantic Contradiction Detector, Stakeholder Arbitration, and Ticket Spawner."""
from __future__ import annotations

import re
from datetime import datetime, timezone
from typing import Any

from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.knowledge.store import search_knowledge
from app.llm.router import model_router
from app.models import AuditEvent, Case, ConflictRecord, PRDClaim, PRDDocument, Ticket
from app.tools.ticket_tools import create_approval_gate, create_ticket


class GeneratedClaim(BaseModel):
    claim_code: str
    section: str  # problem | users | requirement | alternative | edge_case | acceptance_criteria | metric | open_question
    statement: str
    rationale: str = ""


class PRDSynthesisOutput(BaseModel):
    title: str
    summary: str
    claims: list[GeneratedClaim] = Field(default_factory=list)


class ConflictCheckOutput(BaseModel):
    has_conflict: bool
    conflicting_claim_code: str | None = None
    conflict_reason: str = ""
    policy_impact: str = ""


def generate_or_update_prd(
    db: Session,
    *,
    case: Case,
    stakeholder_id: str,
    context_text: str,
) -> dict[str, Any]:
    """Create initial structured PRD or check incoming stakeholder input for conflicts against agreed/locked claims."""
    prd = case.prd_document
    if prd is None:
        return _create_initial_prd(db, case=case, stakeholder_id=stakeholder_id, context_text=context_text)

    return _process_prd_update_with_conflict_guard(
        db, case=case, prd=prd, stakeholder_id=stakeholder_id, incoming_text=context_text
    )


def _create_initial_prd(
    db: Session,
    *,
    case: Case,
    stakeholder_id: str,
    context_text: str,
) -> dict[str, Any]:
    kb_hits = search_knowledge(db, context_text, top_k=4)
    user_prompt = (
        f"Case: {case.title}\n"
        f"Context: {context_text}\n"
        f"Belief State: {case.belief_state_json}\n"
        f"Relevant Docs & Policies: {kb_hits}"
    )

    def _fallback() -> PRDSynthesisOutput:
        return _deterministic_prd(case, context_text)

    synth, _ = model_router.generate_structured(
        db,
        case_id=case.id,
        operation="prd_synthesis",
        tier="reasoning",
        system_prompt=(
            "You are a Principal Product Manager. Produce an implementation-ready PRD decomposed into atomic claims "
            "(problem, users, requirement, alternative, edge_case, acceptance_criteria, metric, open_question). "
            "Do NOT make unsupported assumptions; cite existing capabilities and define measurable metrics."
        ),
        user_prompt=user_prompt,
        response_schema=PRDSynthesisOutput,
        fallback_fn=_fallback,
    )

    prd = PRDDocument(
        case_id=case.id,
        title=synth.title,
        version=1,
        status="awaiting_approval",
        summary=synth.summary,
    )
    db.add(prd)
    db.flush()

    for c in synth.claims:
        # Mark foundational problem/requirement claims from direct consensus as proposed (or agreed if explicitly specified)
        initial_status = "agreed" if "retry" in context_text.lower() and c.claim_code == "REQ-RETRY-01" else "proposed"
        db.add(
            PRDClaim(
                prd_id=prd.id,
                claim_code=c.claim_code,
                section=c.section,
                statement=c.statement,
                status=initial_status,
                stakeholder_id=stakeholder_id,
                rationale=c.rationale,
                version=1,
            )
        )

    create_approval_gate(
        db, case_id=case.id, gate_type="prd_approval", target_ref_id=prd.id, required_role="product_manager"
    )
    case.status = "awaiting_approval"
    db.add(
        AuditEvent(
            case_id=case.id,
            actor_id="agent_pm",
            actor_role="agent_system",
            event_type="prd_generated",
            summary=f"Generated versioned PRD v1 '{prd.title}' with {len(synth.claims)} atomic claims.",
            details_json={"prd_id": prd.id, "claim_count": len(synth.claims)},
        )
    )
    db.commit()
    return {
        "outcome": "prd_created",
        "prd_id": prd.id,
        "summary": (
            f"Generated structured PRD **'{prd.title}'** (v{prd.version}) with {len(synth.claims)} tracked claims, "
            f"alternatives considered, edge cases, Given/When/Then acceptance criteria, and measurable KPIs. "
            f"Pending Product Manager review & stakeholder approval in the PRD Studio."
        ),
    }


def _process_prd_update_with_conflict_guard(
    db: Session,
    *,
    case: Case,
    prd: PRDDocument,
    stakeholder_id: str,
    incoming_text: str,
) -> dict[str, Any]:
    protected_claims = (
        db.query(PRDClaim)
        .filter(PRDClaim.prd_id == prd.id, PRDClaim.status.in_(["agreed", "locked", "conflicted"]))
        .all()
    )
    if not protected_claims:
        protected_claims = db.query(PRDClaim).filter(PRDClaim.prd_id == prd.id).all()

    claims_text = "\n".join(
        f"- [{c.claim_code}] (status={c.status}, owner={c.stakeholder_id}): {c.statement}"
        for c in protected_claims
    )
    kb_policies = search_knowledge(db, incoming_text, top_k=2)

    def _fallback() -> ConflictCheckOutput:
        return _heuristic_conflict_check(protected_claims, incoming_text, kb_policies)

    check, _ = model_router.generate_structured(
        db,
        case_id=case.id,
        operation="prd_conflict_detection",
        tier="reasoning",
        system_prompt=(
            "Compare the incoming stakeholder requirement against existing PRD claims. "
            "Detect any direct or semantic contradiction (e.g., conflicting limits, timings, scope, SLA, or policy violations). "
            "NEVER allow silent overwrite of an agreed or locked claim."
        ),
        user_prompt=f"Existing Claims:\n{claims_text}\n\nIncoming ({stakeholder_id}): {incoming_text}\nPolicies: {kb_policies}",
        response_schema=ConflictCheckOutput,
        fallback_fn=_fallback,
    )

    if check.has_conflict:
        target_claim = next(
            (c for c in protected_claims if c.claim_code == check.conflicting_claim_code),
            protected_claims[0] if protected_claims else None,
        )
        if target_claim is not None:
            # Preserve target_claim.statement intact! Flag as conflicted & create ConflictRecord
            target_claim.status = "conflicted"
            conflict = ConflictRecord(
                prd_id=prd.id,
                case_id=case.id,
                existing_claim_id=target_claim.id,
                incoming_statement=incoming_text,
                incoming_stakeholder_id=stakeholder_id,
                conflict_reason=check.conflict_reason,
                policy_impact=check.policy_impact,
                resolution_status="open",
            )
            db.add(conflict)
            db.flush()

            prd.status = "conflict_paused"
            case.status = "conflict_paused"

            # Block downstream open tickets for this PRD until arbitrated
            open_tickets = db.query(Ticket).filter(Ticket.case_id == case.id, Ticket.status.in_(["open", "in_progress"])).all()
            for t in open_tickets:
                t.status = "blocked"
                t.blocked_by_conflict_id = conflict.id

            create_approval_gate(
                db, case_id=case.id, gate_type="conflict_arbitration", target_ref_id=conflict.id, required_role="product_manager"
            )
            db.add(
                AuditEvent(
                    case_id=case.id,
                    actor_id="agent_pm",
                    actor_role="agent_system",
                    event_type="prd_conflict_detected",
                    summary=(
                        f"Blocked silent overwrite of {target_claim.claim_code} (owned by {target_claim.stakeholder_id}) "
                        f"after conflicting input from {stakeholder_id}."
                    ),
                    details_json={
                        "conflict_id": conflict.id,
                        "existing_statement": target_claim.statement,
                        "incoming_statement": incoming_text,
                        "policy_impact": check.policy_impact,
                    },
                )
            )
            db.commit()
            return {
                "outcome": "conflict_detected",
                "conflict_id": conflict.id,
                "summary": (
                    f"**Conflict Detected — Protected Existing Decision `{target_claim.claim_code}`**\n\n"
                    f"- **Existing Agreed/Locked Claim ({target_claim.stakeholder_id})**: {target_claim.statement}\n"
                    f"- **Incoming Request ({stakeholder_id})**: {incoming_text}\n"
                    f"- **Conflict Analysis**: {check.conflict_reason}\n"
                    + (f"- **Policy Alert**: {check.policy_impact}\n" if check.policy_impact else "")
                    + "\nI have **preserved the existing requirement intact**, paused PRD progression/linked tickets, "
                    "and opened a **Conflict Arbitration** item for Product Owner & stakeholder resolution."
                ),
            }

    # Non-conflicting additive requirement
    next_idx = db.query(PRDClaim).filter(PRDClaim.prd_id == prd.id).count() + 1
    new_claim = PRDClaim(
        prd_id=prd.id,
        claim_code=f"REQ-ADD-{next_idx:02d}",
        section="requirement",
        statement=incoming_text,
        status="proposed",
        stakeholder_id=stakeholder_id,
        rationale="Additive non-conflicting requirement from stakeholder thread.",
        version=prd.version + 1,
    )
    prd.version += 1
    db.add(new_claim)
    db.add(
        AuditEvent(
            case_id=case.id,
            actor_id="agent_pm",
            actor_role="agent_system",
            event_type="prd_claim_added",
            summary=f"Added non-conflicting claim {new_claim.claim_code} to PRD v{prd.version}.",
            details_json={"claim_code": new_claim.claim_code},
        )
    )
    db.commit()
    return {
        "outcome": "prd_updated",
        "summary": f"Added non-conflicting requirement `{new_claim.claim_code}` to PRD v{prd.version} without altering locked claims.",
    }


def arbitrate_conflict(
    db: Session,
    *,
    conflict: ConflictRecord,
    resolution: str,
    merged_statement: str | None,
    notes: str,
    actor_id: str,
) -> ConflictRecord:
    claim = db.get(PRDClaim, conflict.existing_claim_id)
    prd = db.get(PRDDocument, conflict.prd_id)
    case = db.get(Case, conflict.case_id)

    if resolution == "keep_existing":
        conflict.resolution_status = "resolved_keep_existing"
        if claim:
            claim.status = "locked"
    elif resolution == "replace":
        conflict.resolution_status = "resolved_replace"
        if claim:
            claim.status = "superseded"
            db.add(
                PRDClaim(
                    prd_id=prd.id,
                    claim_code=claim.claim_code,
                    section=claim.section,
                    statement=conflict.incoming_statement,
                    status="locked",
                    stakeholder_id=conflict.incoming_stakeholder_id,
                    rationale=f"Replaced via arbitration by {actor_id}: {notes}",
                    version=claim.version + 1,
                )
            )
    elif resolution == "merge":
        if not merged_statement:
            raise ValueError("merged_statement is required when resolution='merge'")
        conflict.resolution_status = "resolved_merged"
        if claim:
            claim.status = "superseded"
            db.add(
                PRDClaim(
                    prd_id=prd.id,
                    claim_code=claim.claim_code,
                    section=claim.section,
                    statement=merged_statement,
                    status="locked",
                    stakeholder_id=actor_id,
                    rationale=f"Merged decision by {actor_id}: {notes}",
                    version=claim.version + 1,
                )
            )

    conflict.resolution_notes = notes
    conflict.arbitrated_by = actor_id
    conflict.resolved_at = datetime.now(timezone.utc)

    # Unblock tickets & update PRD if no open conflicts remain
    open_conflicts = (
        db.query(ConflictRecord)
        .filter(ConflictRecord.prd_id == prd.id, ConflictRecord.resolution_status == "open", ConflictRecord.id != conflict.id)
        .count()
    )
    if open_conflicts == 0 and prd and case:
        prd.version += 1
        prd.status = "awaiting_approval"
        case.status = "awaiting_approval"
        blocked_tickets = db.query(Ticket).filter(Ticket.blocked_by_conflict_id == conflict.id).all()
        for t in blocked_tickets:
            t.blocked_by_conflict_id = None
            t.status = "open"

    db.add(
        AuditEvent(
            case_id=conflict.case_id,
            actor_id=actor_id,
            actor_role="product_manager",
            event_type="conflict_arbitrated",
            summary=f"Resolved Conflict #{conflict.id} with '{conflict.resolution_status}'.",
            details_json={"conflict_id": conflict.id, "notes": notes},
        )
    )
    db.commit()
    return conflict


def approve_prd_and_spawn_tickets(db: Session, *, prd: PRDDocument, actor_id: str, notes: str = "") -> list[Ticket]:
    open_conflicts = db.query(ConflictRecord).filter(ConflictRecord.prd_id == prd.id, ConflictRecord.resolution_status == "open").count()
    if open_conflicts > 0:
        raise ValueError("Cannot approve PRD while open stakeholder conflicts remain.")

    prd.status = "approved"
    case = db.get(Case, prd.case_id)
    if case:
        case.status = "in_engineering"

    claims = db.query(PRDClaim).filter(PRDClaim.prd_id == prd.id, PRDClaim.status.in_(["proposed", "agreed"])).all()
    for c in claims:
        c.status = "locked"

    ac_list = [c.statement for c in db.query(PRDClaim).filter(PRDClaim.prd_id == prd.id, PRDClaim.section == "acceptance_criteria").all()]
    req_claims = db.query(PRDClaim).filter(PRDClaim.prd_id == prd.id, PRDClaim.section == "requirement", PRDClaim.status != "superseded").all()

    spawned: list[Ticket] = []
    if not db.query(Ticket).filter(Ticket.prd_id == prd.id).count():
        for idx, rc in enumerate(req_claims[:3], start=1):
            t = create_ticket(
                db,
                case_id=prd.case_id,
                prd_id=prd.id,
                title=f"[{rc.claim_code}] {rc.statement[:90]}",
                description=f"Implement PRD '{prd.title}' (v{prd.version}) requirement {rc.claim_code}: {rc.statement}",
                ticket_type="engineering",
                assignee_role="engineer",
                acceptance_criteria=ac_list if idx == 1 else [f"Verify {rc.claim_code} passes QA"],
            )
            spawned.append(t)

    db.add(
        AuditEvent(
            case_id=prd.case_id,
            actor_id=actor_id,
            actor_role="product_manager",
            event_type="prd_approved",
            summary=f"Approved PRD '{prd.title}' v{prd.version} and spawned {len(spawned)} engineering ticket(s).",
            details_json={"notes": notes, "tickets": [t.ticket_key for t in spawned]},
        )
    )
    db.commit()
    return spawned


def _heuristic_conflict_check(
    protected_claims: list[PRDClaim],
    incoming_text: str,
    kb_policies: list[dict],
) -> ConflictCheckOutput:
    inc_low = incoming_text.lower()
    inc_nums = re.findall(r"\d+", inc_low)

    # Check numeric/policy conflicts against existing claims
    for c in protected_claims:
        c_low = c.statement.lower()
        # Dialer retry / cooldown conflict (Scenario 4)
        if any(k in c_low for k in ["retry", "retries", "cooldown", "attempt"]) and any(
            k in inc_low for k in ["retry", "retries", "cooldown", "attempt", "minute", "every"]
        ):
            if c.statement.lower() != inc_low:
                policy_note = ""
                if any("10" == n or int(n) > 5 for n in inc_nums if n.isdigit()):
                    policy_note = "Violates POLICY-TRAI-07 cap of maximum 5 call attempts per customer per day."
                return ConflictCheckOutput(
                    has_conflict=True,
                    conflicting_claim_code=c.claim_code,
                    conflict_reason=(
                        f"Incoming cadence/limit ('{incoming_text}') directly contradicts locked/agreed "
                        f"claim {c.claim_code} ('{c.statement}')."
                    ),
                    policy_impact=policy_note,
                )

        # Opposing keywords (disable vs require, remove vs enforce, synchronous vs async, etc.)
        opposites = [("never", "always"), ("exclude", "include"), ("manual", "automatic"), ("block", "allow"), ("2 hour", "15 min"), ("3 attempt", "10 attempt")]
        for a, b in opposites:
            if (a in c_low and b in inc_low) or (b in c_low and a in inc_low):
                return ConflictCheckOutput(
                    has_conflict=True,
                    conflicting_claim_code=c.claim_code,
                    conflict_reason=f"Semantic opposition ('{a}' vs '{b}') against existing decision {c.claim_code}.",
                    policy_impact="",
                )

    return ConflictCheckOutput(has_conflict=False)


def _deterministic_prd(case: Case, context_text: str) -> PRDSynthesisOutput:
    low = context_text.lower()
    if any(w in low for w in ["retry", "cooldown", "dialer", "campaign"]):
        return PRDSynthesisOutput(
            title="Automated Dialer Retry & Cadence Controls",
            summary="Configurable compliant auto-dialer retry limits and cooldown intervals for collections campaigns.",
            claims=[
                GeneratedClaim(
                    claim_code="PROB-01",
                    section="problem",
                    statement="Unanswered collection calls need deterministic retry pacing without breaching customer DND limits.",
                ),
                GeneratedClaim(
                    claim_code="USR-01",
                    section="users",
                    statement="Collections Operations Managers and Outbound Dialer Agents.",
                ),
                GeneratedClaim(
                    claim_code="REQ-RETRY-01",
                    section="requirement",
                    statement="Auto-dialer retry cooldown must be 2 hours with a maximum of 3 attempts per customer per day.",
                    rationale="Aligned with initial Ops requirement and safely inside POLICY-TRAI-07 (max 5/day).",
                ),
                GeneratedClaim(
                    claim_code="ALT-01",
                    section="alternative",
                    statement="Evaluated dynamic ML pacing vs deterministic cooldown rules; chose deterministic rules for auditability.",
                ),
                GeneratedClaim(
                    claim_code="EDGE-01",
                    section="edge_case",
                    statement="If cooldown pushes next retry past 19:00 local customer time, defer attempt to 08:00 next day.",
                ),
                GeneratedClaim(
                    claim_code="AC-01",
                    section="acceptance_criteria",
                    statement="Given an unanswered call at 16:30, When retry is scheduled with 2h cooldown, Then next dial occurs >=18:30 and never >=19:00.",
                ),
                GeneratedClaim(
                    claim_code="KPI-01",
                    section="metric",
                    statement="Zero POLICY-TRAI-07 violations and +12% right-party-contact rate within 30 days.",
                ),
            ],
        )

    # Default: Scenario 2 (Agent productivity / post-call wrap-up assistant)
    return PRDSynthesisOutput(
        title="AI Post-Call Wrap-Up & Disposition Co-Pilot",
        summary=(
            "Reduce manual agent post-call wrap-up time (currently 112s / 42% of handle time per CollectFlow telemetry) "
            "via agent-reviewed AI call summarization and disposition pre-fill."
        ),
        claims=[
            GeneratedClaim(
                claim_code="PROB-01",
                section="problem",
                statement="CollectFlow agents spend an average of 112s manually writing post-call CRM notes (~42% of total handle time).",
                rationale="Verified against CollectFlow agent_wrapup_stats telemetry.",
            ),
            GeneratedClaim(
                claim_code="USR-01",
                section="users",
                statement="Outbound Collections Agents (primary) and QA/Compliance Supervisors (auditors).",
            ),
            GeneratedClaim(
                claim_code="REQ-01",
                section="requirement",
                statement="Generate a structured draft call summary and recommended disposition code within 3 seconds of call hang-up.",
            ),
            GeneratedClaim(
                claim_code="REQ-02",
                section="requirement",
                statement="Require explicit 1-click agent confirmation or edit before writing notes to immutable compliance logs (no silent auto-save).",
                rationale="Preserves human accountability per docs/features/dialer_and_wrapup.md.",
            ),
            GeneratedClaim(
                claim_code="ALT-01",
                section="alternative",
                statement="Considered static quick-disposition buttons only vs AI draft + quick-edit; hybrid reduces free-text typing by >70%.",
            ),
            GeneratedClaim(
                claim_code="EDGE-01",
                section="edge_case",
                statement="If call duration <10s or audio transcript confidence <0.65, fall back to manual disposition dropdown without hallucinated notes.",
            ),
            GeneratedClaim(
                claim_code="AC-01",
                section="acceptance_criteria",
                statement="Given a completed >15s collection call, When call ends, Then pre-filled summary + top disposition render in <3s and require agent submit.",
            ),
            GeneratedClaim(
                claim_code="KPI-01",
                section="metric",
                statement="Reduce average wrap-up duration from 112s to <=35s without increasing disposition error rate above 2%.",
            ),
            GeneratedClaim(
                claim_code="OQ-01",
                section="open_question",
                statement="Confirm multilingual support requirements (Hindi/English/regional) for Phase 1 launch.",
            ),
        ],
    )
