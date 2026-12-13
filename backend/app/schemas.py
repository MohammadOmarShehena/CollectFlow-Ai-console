"""Pydantic API schemas and structured cognitive output contracts."""
from __future__ import annotations

from datetime import datetime
from typing import Literal
from pydantic import BaseModel, Field


RoleType = Literal["ops_reporter", "product_manager", "engineer", "compliance_admin"]
CategoryType = Literal[
    "unclassified",
    "bug",
    "new_feature",
    "enhancement",
    "config_or_ops",
    "duplicate",
    "intentional_behavior",
]


class CreateCaseRequest(BaseModel):
    message: str = Field(..., min_length=3, max_length=4000)
    title: str | None = None
    reporter_id: str = "ops_asha"
    reporter_role: RoleType = "ops_reporter"
    priority: Literal["low", "medium", "high", "critical"] = "medium"


class PostMessageRequest(BaseModel):
    message: str = Field(..., min_length=1, max_length=4000)
    thread_id: int | None = None
    sender_id: str = "ops_asha"
    sender_role: RoleType = "ops_reporter"
    topic: str = "primary"


class ReclassifyRequest(BaseModel):
    category: CategoryType
    reason: str = Field(..., min_length=3)
    actor_id: str = "pm_vikram"
    actor_role: RoleType = "product_manager"


class ConflictArbitrationRequest(BaseModel):
    resolution: Literal["keep_existing", "replace", "merge"]
    merged_statement: str | None = None
    notes: str = ""
    actor_id: str = "pm_vikram"
    actor_role: RoleType = "product_manager"


class PRReviewRequest(BaseModel):
    decision: Literal["approve_merge", "reject"]
    feedback: str = ""
    actor_id: str = "eng_rohan"
    actor_role: RoleType = "engineer"


class PRDApprovalRequest(BaseModel):
    decision: Literal["approve", "request_changes"]
    notes: str = ""
    actor_id: str = "pm_vikram"
    actor_role: RoleType = "product_manager"


class ClaimLockRequest(BaseModel):
    status: Literal["agreed", "locked", "proposed"]
    actor_id: str = "pm_vikram"
    actor_role: RoleType = "product_manager"


class TicketStatusRequest(BaseModel):
    status: Literal["open", "in_progress", "blocked", "done", "reopened"]
    actor_id: str = "eng_rohan"
    actor_role: RoleType = "engineer"


class ResolutionValidationRequest(BaseModel):
    confirmed_resolved: bool
    feedback: str = ""
    actor_id: str = "ops_asha"
    actor_role: RoleType = "ops_reporter"


class KnowledgeCreateRequest(BaseModel):
    doc_key: str
    title: str
    category: Literal["resolved_bug", "product_doc", "historical_prd", "business_rule", "feedback_lesson"]
    authority_tier: int = Field(default=3, ge=1, le=5)
    content: str
    tags: list[str] = Field(default_factory=list)
    source_ref: str = ""
    actor_id: str = "admin_meera"
    actor_role: RoleType = "compliance_admin"


class KnowledgeConflictResolveRequest(BaseModel):
    action: Literal["deprecate", "activate"]
    superseded_by_key: str | None = None
    actor_id: str = "admin_meera"
    actor_role: RoleType = "compliance_admin"


# --- Structured Cognitive Outputs ---


class IntakeAnalysis(BaseModel):
    known_facts: list[str] = Field(default_factory=list)
    open_unknowns: list[str] = Field(default_factory=list)
    assumptions_detected: list[str] = Field(default_factory=list)
    sufficient_to_act: bool = False
    next_action: Literal["ask_clarification", "challenge_assumption", "investigate_silently", "proceed_prd", "proceed_bug"] = "ask_clarification"
    response_to_user: str = ""


class ClassificationDecision(BaseModel):
    category: CategoryType
    confidence: float = Field(ge=0.0, le=1.0)
    reasoning: str
    evidence_refs: list[str] = Field(default_factory=list)
    duplicate_case_key: str | None = None


class AuditEventOut(BaseModel):
    id: int
    case_id: int | None
    actor_id: str
    actor_role: str
    event_type: str
    summary: str
    details_json: dict
    created_at: datetime

    model_config = {"from_attributes": True}
