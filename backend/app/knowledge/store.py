"""Knowledge store with 4-tier authority precedence, temporal deprecation, conflict detection, and human feedback learning."""
from __future__ import annotations

import math
import re
from collections import Counter
from typing import Any

from sqlalchemy.orm import Session

from app.models import AuditEvent, FeedbackCorrection, KnowledgeItem

_TOKEN_RE = re.compile(r"[a-z0-9_]+")


def _tokenize(text: str) -> list[str]:
    return [t for t in _TOKEN_RE.findall(text.lower()) if len(t) > 1]


def _cosine_sim(a: str, b: str) -> float:
    ca = Counter(_tokenize(a))
    cb = Counter(_tokenize(b))
    if not ca or not cb:
        return 0.0
    common = set(ca.keys()) & set(cb.keys())
    dot = sum(ca[k] * cb[k] for k in common)
    na = math.sqrt(sum(v * v for v in ca.values()))
    nb = math.sqrt(sum(v * v for v in cb.values()))
    return dot / (na * nb) if na and nb else 0.0


def seed_initial_knowledge(db: Session) -> None:
    if db.query(KnowledgeItem).count() > 0:
        return

    items = [
        KnowledgeItem(
            doc_key="POLICY-TRAI-07",
            title="Calling Compliance Policy (2025)",
            category="business_rule",
            authority_tier=2,
            status="active",
            content=(
                "Outbound collection calls are strictly permitted ONLY between 08:00 and 19:00 (7:00 PM) "
                "in the customer's local timezone. Maximum 5 attempts/day per customer with 2-hour cooldown. "
                "Never disable POLICY-TRAI-07 in production."
            ),
            tags_json=["dialer", "calling", "7pm", "19:00", "compliance", "dnd", "trai", "retry"],
            source_ref="sandbox-app/docs/policies/calling_compliance.md",
            effective_from="2025-04-01",
        ),
        KnowledgeItem(
            doc_key="LEGACY-2023-CALLING-SOP",
            title="Legacy Calling SOP (2023 - Deprecated)",
            category="business_rule",
            authority_tier=5,
            status="deprecated",
            superseded_by_key="POLICY-TRAI-07",
            content=(
                "DEPRECATED 2023 SOP: Agents previously allowed to call until 20:00 (8:00 PM) IST "
                "and up to 8 retries/day during quarter-end drives."
            ),
            tags_json=["dialer", "calling", "8pm", "20:00", "legacy", "retry"],
            source_ref="sandbox-app/docs/policies/legacy_2023_calling_sop.md",
            effective_from="2023-01-15",
        ),
        KnowledgeItem(
            doc_key="SPEC-DATA-RECONCILIATION",
            title="Collection Data Reconciliation Specification",
            category="product_doc",
            authority_tier=2,
            status="active",
            content=(
                "total_collected_inr must strictly sum transactions where status = 'settled'. "
                "Reversed (chargebacks/refunds) and pending transactions must NEVER be included in total_collected_inr. "
                "net_payout_inr = gross_inr - total_fees_inr using Decimal ROUND_HALF_UP."
            ),
            tags_json=["collection", "dashboard", "numbers", "reversed", "settled", "reconciliation", "reports"],
            source_ref="sandbox-app/docs/policies/data_reconciliation.md",
            effective_from="2025-01-01",
        ),
        KnowledgeItem(
            doc_key="DOC-DIALER-WRAPUP",
            title="Dialer & Post-Call Wrap-Up Architecture",
            category="product_doc",
            authority_tier=2,
            status="active",
            content=(
                "Agents use the CollectFlow Web Dialer and spend ~112s manually typing post-call wrap-up notes "
                "and choosing from 14 disposition codes. Call recordings live in S3. Automated wrap-up tools "
                "must allow agent review before saving to immutable compliance logs."
            ),
            tags_json=["dialer", "agent", "productivity", "wrapup", "disposition", "ai", "notes"],
            source_ref="sandbox-app/docs/features/dialer_and_wrapup.md",
            effective_from="2025-06-01",
        ),
        KnowledgeItem(
            doc_key="HIST-BUG-WA-204",
            title="Resolved Bug: WhatsApp Opt-Out & 24h Session Template",
            category="resolved_bug",
            authority_tier=4,
            status="active",
            content=(
                "Previously resolved issue: Customers not receiving WhatsApp messages were caused by "
                "CUSTOMER_OPTED_OUT flags and expired 24h Meta template approvals in whatsapp_deliveries."
            ),
            tags_json=["whatsapp", "messages", "opt_out", "template", "delivery"],
            source_ref="historical_postmortem:WA-204",
            effective_from="2026-02-10",
        ),
        KnowledgeItem(
            doc_key="HIST-PRD-EXPORT-V1",
            title="Historical PRD: CSV Settlement Report Export",
            category="historical_prd",
            authority_tier=3,
            status="active",
            content=(
                "Existing settlement export endpoint uses tenant isolation and requires an HMAC-SHA256 "
                "integrity_checksum signed via downstream ERP vault secret."
            ),
            tags_json=["reports", "download", "export", "csv", "settlement", "checksum"],
            source_ref="historical_prd:EXPORT-V1",
            effective_from="2025-11-01",
        ),
    ]
    db.add_all(items)
    db.commit()


def search_knowledge(
    db: Session,
    query: str,
    *,
    top_k: int = 4,
    include_deprecated: bool = True,
) -> list[dict[str, Any]]:
    """Hybrid search weighted by authority tier and freshness, flagging conflicts/deprecation."""
    seed_initial_knowledge(db)
    q_tokens = set(_tokenize(query))
    items = db.query(KnowledgeItem).all()
    scored: list[tuple[float, KnowledgeItem]] = []

    for item in items:
        if not include_deprecated and item.status == "deprecated":
            continue
        blob = f"{item.title} {' '.join(item.tags_json or [])} {item.content}"
        sim = _cosine_sim(query, blob)
        tag_hits = len(q_tokens & set(t.lower() for t in (item.tags_json or [])))
        # Authority bonus: tier 1-2 get slight priority over tier 5
        auth_boost = (6 - item.authority_tier) * 0.04
        deprecated_penalty = -0.15 if item.status == "deprecated" else 0.0
        score = sim + (tag_hits * 0.08) + auth_boost + deprecated_penalty
        if sim > 0.05 or tag_hits > 0:
            scored.append((score, item))

    scored.sort(key=lambda pair: pair[0], reverse=True)
    results = []
    for score, item in scored[:top_k]:
        warning = None
        if item.status == "deprecated":
            warning = f"DEPRECATED: Superseded by {item.superseded_by_key}. Do NOT apply over active policy."
        elif item.status == "conflicted":
            warning = "CONFLICTED: Conflicting guidance detected; require human verification."
        results.append(
            {
                "doc_key": item.doc_key,
                "title": item.title,
                "category": item.category,
                "authority_tier": item.authority_tier,
                "status": item.status,
                "superseded_by_key": item.superseded_by_key,
                "content": item.content,
                "source_ref": item.source_ref,
                "score": round(score, 3),
                "warning": warning,
            }
        )
    return results


def record_feedback_lesson(
    db: Session,
    *,
    case_id: int,
    feedback_type: str,
    corrected_by: str,
    ai_output: str,
    human_correction: str,
    tags: list[str] | None = None,
) -> FeedbackCorrection:
    lesson_text = (
        f"When encountering '{ai_output[:140]}', human reviewer ({corrected_by}) corrected: "
        f"{human_correction}"
    )
    fc = FeedbackCorrection(
        case_id=case_id,
        feedback_type=feedback_type,
        corrected_by=corrected_by,
        ai_output=ai_output,
        human_correction=human_correction,
        lesson_extracted=lesson_text,
    )
    db.add(fc)
    db.flush()

    lesson_key = f"LESSON-CASE-{case_id}-{fc.id}"
    db.add(
        KnowledgeItem(
            doc_key=lesson_key,
            title=f"Human Feedback Lesson ({feedback_type})",
            category="feedback_lesson",
            authority_tier=4,
            status="active",
            content=lesson_text,
            tags_json=tags or _tokenize(f"{ai_output} {human_correction}")[:8],
            source_ref=f"feedback_correction:{fc.id}",
            effective_from="2026-12-13",
        )
    )
    db.add(
        AuditEvent(
            case_id=case_id,
            actor_id=corrected_by,
            actor_role="human_reviewer",
            event_type="feedback_learned",
            summary=f"Recorded continuous learning lesson {lesson_key} from {feedback_type}",
            details_json={"lesson_key": lesson_key, "correction": human_correction},
        )
    )
    db.commit()
    return fc
