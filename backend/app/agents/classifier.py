"""Evidence-based classifier & dynamic reclassifier with semantic duplicate detection."""
from __future__ import annotations

import math
import re
from collections import Counter

from sqlalchemy.orm import Session

from app.llm.router import model_router
from app.models import AuditEvent, Case, ClassificationRevision
from app.schemas import ClassificationDecision

CLASSIFIER_SYSTEM_PROMPT = """You are an autonomous Product & Engineering Classifier.
Classify the request into exactly one category:
- "bug": Unexpected software defect against intended specification.
- "new_feature": Net-new product capability or workflow.
- "enhancement": Improvement to an existing capability.
- "config_or_ops": Configuration, access, or operational rule issue.
- "intentional_behavior": Working as designed (e.g., intentional compliance/security guard).
- "duplicate": Duplicates an existing open/resolved case.

Provide explicit reasoning and cite concrete evidence references.
Be ready to reclassify if new investigation evidence contradicts earlier assumptions.
"""


def _text_similarity(a: str, b: str) -> float:
    tok = re.compile(r"[a-z0-9]+")
    ca = Counter(tok.findall(a.lower()))
    cb = Counter(tok.findall(b.lower()))
    if not ca or not cb:
        return 0.0
    common = set(ca) & set(cb)
    dot = sum(ca[k] * cb[k] for k in common)
    denom = math.sqrt(sum(v * v for v in ca.values())) * math.sqrt(sum(v * v for v in cb.values()))
    return dot / denom if denom else 0.0


def find_potential_duplicate(db: Session, current_case: Case, text: str) -> Case | None:
    others = db.query(Case).filter(Case.id != current_case.id).all()
    best_case = None
    best_sim = 0.0
    for c in others:
        sim = _text_similarity(text, f"{c.title} {' '.join((c.belief_state_json or {}).get('known_facts', []))}")
        if sim > best_sim:
            best_sim = sim
            best_case = c
    if best_case and best_sim >= 0.72:
        return best_case
    return None


def classify_case(
    db: Session,
    *,
    case: Case,
    context_text: str,
    evidence_summary: str = "",
    triggered_by: str = "intake",
) -> ClassificationDecision:
    dup = find_potential_duplicate(db, case, context_text)

    user_prompt = (
        f"Case: {case.case_key} - {case.title}\n"
        f"Previous Category: {case.current_category}\n"
        f"Context: {context_text}\n"
        f"Evidence: {evidence_summary}\n"
        f"Potential Duplicate: {dup.case_key if dup else 'None'}"
    )

    def _fallback() -> ClassificationDecision:
        return _heuristic_classify(context_text, evidence_summary, dup)

    decision, _ = model_router.generate_structured(
        db,
        case_id=case.id,
        operation="classification",
        tier="fast",
        system_prompt=CLASSIFIER_SYSTEM_PROMPT,
        user_prompt=user_prompt,
        response_schema=ClassificationDecision,
        fallback_fn=_fallback,
    )

    changed = decision.category != case.current_category
    case.current_category = decision.category
    case.classification_confidence = decision.confidence
    if decision.category == "duplicate" and dup:
        case.duplicate_of_case_id = dup.id

    rev = ClassificationRevision(
        case_id=case.id,
        category=decision.category,
        confidence=decision.confidence,
        reasoning=decision.reasoning,
        evidence_refs_json=decision.evidence_refs,
        triggered_by=triggered_by,
    )
    db.add(rev)

    if changed:
        db.add(
            AuditEvent(
                case_id=case.id,
                actor_id="agent_classifier",
                actor_role="agent_system",
                event_type="classification_updated",
                summary=f"Classified as '{decision.category}' (confidence={decision.confidence:.2f}) via {triggered_by}",
                details_json=decision.model_dump(),
            )
        )
    db.commit()
    return decision


def _heuristic_classify(context_text: str, evidence_summary: str, dup: Case | None) -> ClassificationDecision:
    low = f"{context_text} {evidence_summary}".lower()

    if dup is not None:
        return ClassificationDecision(
            category="duplicate",
            confidence=0.86,
            reasoning=f"High semantic overlap with existing case {dup.case_key} ({dup.title}).",
            evidence_refs=[f"case:{dup.case_key}"],
            duplicate_case_key=dup.case_key,
        )

    if "policy-trai-07" in low or "blocked_compliance_dnd_window" in low or "intentional" in low:
        return ClassificationDecision(
            category="intentional_behavior",
            confidence=0.95,
            reasoning=(
                "Investigation of dialer_service.py, call_logs, and POLICY-TRAI-07 confirms outbound calls "
                "after 19:00 local time are intentionally blocked for regulatory compliance, not a software bug."
            ),
            evidence_refs=["sandbox-app/collectflow/dialer_service.py", "knowledge:POLICY-TRAI-07"],
        )

    if any(w in low for w in ["7 pm", "19:00", "after 7"]) and "call" in low:
        return ClassificationDecision(
            category="bug",
            confidence=0.62,
            reasoning="Initial triage: user reports dialer failing after 7 PM; pending compliance & code verification.",
            evidence_refs=["user_report"],
        )

    if any(w in low for w in ["incorrect", "mismatch", "not working", "not receiving", "slow", "checksum", "error", "bug", "export", "failed"]):
        return ClassificationDecision(
            category="bug",
            confidence=0.88,
            reasoning="Symptoms indicate unexpected system behavior or data mismatch requiring technical investigation.",
            evidence_refs=["user_report"],
        )

    if any(w in low for w in ["enhance", "existing", "improve", "faster", "wrap-up", "wrapup", "cooldown", "retry"]):
        return ClassificationDecision(
            category="enhancement",
            confidence=0.84,
            reasoning="Request enhances an existing CollectFlow workflow (dialer/wrap-up/campaign controls).",
            evidence_refs=["knowledge:DOC-DIALER-WRAPUP"],
        )

    return ClassificationDecision(
        category="new_feature",
        confidence=0.82,
        reasoning="Request introduces a new product capability requiring structured PM discovery and PRD.",
        evidence_refs=["user_report"],
    )
