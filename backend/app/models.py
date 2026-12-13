"""Relational & JSONB data models for persistent workflow state, PRDs, investigations, knowledge, and audit."""
from __future__ import annotations

from datetime import datetime, timezone
from sqlalchemy import (
    Boolean,
    DateTime,
    Float,
    ForeignKey,
    Integer,
    JSON,
    String,
    Text,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database import Base


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


class Case(Base):
    __tablename__ = "cases"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    case_key: Mapped[str] = mapped_column(String(32), unique=True, index=True)
    title: Mapped[str] = mapped_column(String(255))
    reporter_id: Mapped[str] = mapped_column(String(64))
    reporter_role: Mapped[str] = mapped_column(String(32), default="ops_reporter")
    status: Mapped[str] = mapped_column(String(40), default="intake", index=True)
    priority: Mapped[str] = mapped_column(String(20), default="medium")
    current_category: Mapped[str] = mapped_column(String(40), default="unclassified")
    classification_confidence: Mapped[float] = mapped_column(Float, default=0.0)
    belief_state_json: Mapped[dict] = mapped_column(JSON, default=dict)
    tokens_used: Mapped[int] = mapped_column(Integer, default=0)
    cost_usd: Mapped[float] = mapped_column(Float, default=0.0)
    investigation_steps: Mapped[int] = mapped_column(Integer, default=0)
    duplicate_of_case_id: Mapped[int | None] = mapped_column(ForeignKey("cases.id"), nullable=True)
    sla_due_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    last_nudged_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow)

    threads: Mapped[list["ConversationThread"]] = relationship(back_populates="case", cascade="all, delete-orphan")
    classification_revisions: Mapped[list["ClassificationRevision"]] = relationship(back_populates="case", cascade="all, delete-orphan")
    prd_document: Mapped["PRDDocument | None"] = relationship(back_populates="case", uselist=False, cascade="all, delete-orphan")
    investigations: Mapped[list["InvestigationRun"]] = relationship(back_populates="case", cascade="all, delete-orphan")
    tickets: Mapped[list["Ticket"]] = relationship(back_populates="case", cascade="all, delete-orphan")
    audit_events: Mapped[list["AuditEvent"]] = relationship(back_populates="case", cascade="all, delete-orphan")


class ConversationThread(Base):
    __tablename__ = "conversation_threads"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    case_id: Mapped[int] = mapped_column(ForeignKey("cases.id"), index=True)
    topic: Mapped[str] = mapped_column(String(128), default="primary")
    stakeholder_id: Mapped[str] = mapped_column(String(64))
    stakeholder_role: Mapped[str] = mapped_column(String(32))
    status: Mapped[str] = mapped_column(String(32), default="active")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)

    case: Mapped["Case"] = relationship(back_populates="threads")
    messages: Mapped[list["Message"]] = relationship(back_populates="thread", cascade="all, delete-orphan")


class Message(Base):
    __tablename__ = "messages"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    thread_id: Mapped[int] = mapped_column(ForeignKey("conversation_threads.id"), index=True)
    case_id: Mapped[int] = mapped_column(ForeignKey("cases.id"), index=True)
    sender_type: Mapped[str] = mapped_column(String(20))  # user | agent | system
    sender_id: Mapped[str] = mapped_column(String(64))
    sender_role: Mapped[str] = mapped_column(String(32))
    content: Mapped[str] = mapped_column(Text)
    metadata_json: Mapped[dict] = mapped_column(JSON, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)

    thread: Mapped["ConversationThread"] = relationship(back_populates="messages")


class ClassificationRevision(Base):
    __tablename__ = "classification_revisions"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    case_id: Mapped[int] = mapped_column(ForeignKey("cases.id"), index=True)
    category: Mapped[str] = mapped_column(String(40))
    confidence: Mapped[float] = mapped_column(Float)
    reasoning: Mapped[str] = mapped_column(Text)
    evidence_refs_json: Mapped[list] = mapped_column(JSON, default=list)
    triggered_by: Mapped[str] = mapped_column(String(64), default="intake")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)

    case: Mapped["Case"] = relationship(back_populates="classification_revisions")


class PRDDocument(Base):
    __tablename__ = "prd_documents"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    case_id: Mapped[int] = mapped_column(ForeignKey("cases.id"), unique=True)
    title: Mapped[str] = mapped_column(String(255))
    version: Mapped[int] = mapped_column(Integer, default=1)
    status: Mapped[str] = mapped_column(String(32), default="draft")  # draft | conflict_paused | awaiting_approval | approved
    summary: Mapped[str] = mapped_column(Text, default="")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow)

    case: Mapped["Case"] = relationship(back_populates="prd_document")
    claims: Mapped[list["PRDClaim"]] = relationship(back_populates="prd", cascade="all, delete-orphan")
    conflicts: Mapped[list["ConflictRecord"]] = relationship(back_populates="prd", cascade="all, delete-orphan")


class PRDClaim(Base):
    __tablename__ = "prd_claims"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    prd_id: Mapped[int] = mapped_column(ForeignKey("prd_documents.id"), index=True)
    claim_code: Mapped[str] = mapped_column(String(32), index=True)
    section: Mapped[str] = mapped_column(String(40))  # problem | users | requirement | alternative | edge_case | acceptance_criteria | metric | open_question
    statement: Mapped[str] = mapped_column(Text)
    status: Mapped[str] = mapped_column(String(24), default="proposed")  # proposed | agreed | locked | conflicted | superseded
    stakeholder_id: Mapped[str] = mapped_column(String(64), default="ai_pm")
    rationale: Mapped[str] = mapped_column(Text, default="")
    version: Mapped[int] = mapped_column(Integer, default=1)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow)

    prd: Mapped["PRDDocument"] = relationship(back_populates="claims")


class ConflictRecord(Base):
    __tablename__ = "conflict_records"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    prd_id: Mapped[int] = mapped_column(ForeignKey("prd_documents.id"), index=True)
    case_id: Mapped[int] = mapped_column(ForeignKey("cases.id"), index=True)
    existing_claim_id: Mapped[int] = mapped_column(ForeignKey("prd_claims.id"))
    incoming_statement: Mapped[str] = mapped_column(Text)
    incoming_stakeholder_id: Mapped[str] = mapped_column(String(64))
    conflict_reason: Mapped[str] = mapped_column(Text)
    policy_impact: Mapped[str] = mapped_column(Text, default="")
    resolution_status: Mapped[str] = mapped_column(String(32), default="open")  # open | resolved_keep_existing | resolved_replace | resolved_merged
    resolution_notes: Mapped[str] = mapped_column(Text, default="")
    arbitrated_by: Mapped[str | None] = mapped_column(String(64), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    resolved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    prd: Mapped["PRDDocument"] = relationship(back_populates="conflicts")


class InvestigationRun(Base):
    __tablename__ = "investigation_runs"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    case_id: Mapped[int] = mapped_column(ForeignKey("cases.id"), index=True)
    status: Mapped[str] = mapped_column(String(32), default="running")  # running | fix_proposed | tests_failed | escalated | resolved
    root_cause: Mapped[str] = mapped_column(Text, default="")
    repro_evidence_json: Mapped[dict] = mapped_column(JSON, default=dict)
    hypotheses_json: Mapped[list] = mapped_column(JSON, default=list)
    branch_name: Mapped[str] = mapped_column(String(128), default="")
    patch_diff: Mapped[str] = mapped_column(Text, default="")
    test_output: Mapped[str] = mapped_column(Text, default="")
    attempts: Mapped[int] = mapped_column(Integer, default=0)
    escalation_dossier_json: Mapped[dict] = mapped_column(JSON, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow)

    case: Mapped["Case"] = relationship(back_populates="investigations")


class PullRequest(Base):
    __tablename__ = "pull_requests"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    case_id: Mapped[int] = mapped_column(ForeignKey("cases.id"), index=True)
    investigation_run_id: Mapped[int] = mapped_column(ForeignKey("investigation_runs.id"))
    title: Mapped[str] = mapped_column(String(255))
    branch_name: Mapped[str] = mapped_column(String(128))
    base_branch: Mapped[str] = mapped_column(String(64), default="main")
    diff_text: Mapped[str] = mapped_column(Text)
    test_summary: Mapped[str] = mapped_column(Text)
    status: Mapped[str] = mapped_column(String(32), default="open_review")  # open_review | approved_merged | rejected
    reviewer_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    review_feedback: Mapped[str] = mapped_column(Text, default="")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow)


class Ticket(Base):
    __tablename__ = "tickets"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    ticket_key: Mapped[str] = mapped_column(String(32), unique=True, index=True)
    case_id: Mapped[int] = mapped_column(ForeignKey("cases.id"), index=True)
    prd_id: Mapped[int | None] = mapped_column(ForeignKey("prd_documents.id"), nullable=True)
    title: Mapped[str] = mapped_column(String(255))
    description: Mapped[str] = mapped_column(Text)
    ticket_type: Mapped[str] = mapped_column(String(32), default="engineering")
    status: Mapped[str] = mapped_column(String(32), default="open")  # open | in_progress | blocked | done | reopened
    assignee_role: Mapped[str] = mapped_column(String(32), default="engineer")
    blocked_by_ticket_id: Mapped[int | None] = mapped_column(ForeignKey("tickets.id"), nullable=True)
    blocked_by_conflict_id: Mapped[int | None] = mapped_column(ForeignKey("conflict_records.id"), nullable=True)
    acceptance_criteria_json: Mapped[list] = mapped_column(JSON, default=list)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow)

    case: Mapped["Case"] = relationship(back_populates="tickets")


class ApprovalGate(Base):
    __tablename__ = "approval_gates"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    case_id: Mapped[int] = mapped_column(ForeignKey("cases.id"), index=True)
    gate_type: Mapped[str] = mapped_column(String(40))  # prd_approval | pr_merge | compliance_override | conflict_arbitration
    target_ref_id: Mapped[int] = mapped_column(Integer)
    required_role: Mapped[str] = mapped_column(String(32))
    status: Mapped[str] = mapped_column(String(24), default="pending")  # pending | approved | rejected
    decided_by: Mapped[str | None] = mapped_column(String(64), nullable=True)
    decision_notes: Mapped[str] = mapped_column(Text, default="")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    decided_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class KnowledgeItem(Base):
    __tablename__ = "knowledge_items"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    doc_key: Mapped[str] = mapped_column(String(64), unique=True, index=True)
    title: Mapped[str] = mapped_column(String(255))
    category: Mapped[str] = mapped_column(String(40))  # resolved_bug | product_doc | historical_prd | business_rule | feedback_lesson
    authority_tier: Mapped[int] = mapped_column(Integer, default=3)  # 1=code/runtime, 2=policy, 3=locked_prd, 4=resolved_bug/feedback, 5=unverified
    status: Mapped[str] = mapped_column(String(24), default="active")  # active | deprecated | conflicted
    superseded_by_key: Mapped[str | None] = mapped_column(String(64), nullable=True)
    content: Mapped[str] = mapped_column(Text)
    tags_json: Mapped[list] = mapped_column(JSON, default=list)
    source_ref: Mapped[str] = mapped_column(String(255), default="")
    effective_from: Mapped[str] = mapped_column(String(32), default="2025-01-01")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class FeedbackCorrection(Base):
    __tablename__ = "feedback_corrections"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    case_id: Mapped[int] = mapped_column(ForeignKey("cases.id"), index=True)
    feedback_type: Mapped[str] = mapped_column(String(40))
    corrected_by: Mapped[str] = mapped_column(String(64))
    ai_output: Mapped[str] = mapped_column(Text)
    human_correction: Mapped[str] = mapped_column(Text)
    lesson_extracted: Mapped[str] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class AuditEvent(Base):
    __tablename__ = "audit_events"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    case_id: Mapped[int | None] = mapped_column(ForeignKey("cases.id"), nullable=True, index=True)
    actor_id: Mapped[str] = mapped_column(String(64))
    actor_role: Mapped[str] = mapped_column(String(32))
    event_type: Mapped[str] = mapped_column(String(64), index=True)
    summary: Mapped[str] = mapped_column(String(500))
    details_json: Mapped[dict] = mapped_column(JSON, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)

    case: Mapped["Case | None"] = relationship(back_populates="audit_events")


class TelemetrySpan(Base):
    __tablename__ = "telemetry_spans"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    case_id: Mapped[int | None] = mapped_column(ForeignKey("cases.id"), nullable=True, index=True)
    operation: Mapped[str] = mapped_column(String(64))
    provider: Mapped[str] = mapped_column(String(32))
    model: Mapped[str] = mapped_column(String(64))
    tier: Mapped[str] = mapped_column(String(16))  # fast | reasoning
    input_tokens: Mapped[int] = mapped_column(Integer, default=0)
    output_tokens: Mapped[int] = mapped_column(Integer, default=0)
    cost_usd: Mapped[float] = mapped_column(Float, default=0.0)
    latency_ms: Mapped[int] = mapped_column(Integer, default=0)
    success: Mapped[bool] = mapped_column(Boolean, default=True)
    error_message: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
