"""Role-Based Access Control (RBAC), PII Redaction, and Tool Permission Enforcement."""
from __future__ import annotations

import re
from fastapi import HTTPException

ROLE_PERMISSIONS: dict[str, set[str]] = {
    "ops_reporter": {
        "case:create",
        "case:read",
        "case:comment",
        "case:confirm_resolution",
        "prd:read",
        "knowledge:read",
    },
    "product_manager": {
        "case:create",
        "case:read",
        "case:comment",
        "case:reclassify",
        "case:confirm_resolution",
        "prd:read",
        "prd:lock_claim",
        "prd:approve",
        "conflict:arbitrate",
        "ticket:create",
        "ticket:update",
        "knowledge:read",
        "knowledge:write",
    },
    "engineer": {
        "case:create",
        "case:read",
        "case:comment",
        "case:reclassify",
        "investigation:read_raw",
        "investigation:run",
        "pr:read",
        "pr:review",
        "ticket:create",
        "ticket:update",
        "prd:read",
        "knowledge:read",
        "knowledge:write",
        "eval:run",
    },
    "compliance_admin": {
        "case:create",
        "case:read",
        "case:comment",
        "case:reclassify",
        "prd:read",
        "prd:lock_claim",
        "prd:approve",
        "conflict:arbitrate",
        "investigation:read_raw",
        "pr:read",
        "knowledge:read",
        "knowledge:write",
        "knowledge:resolve_conflict",
        "compliance:override",
        "eval:run",
    },
}

TOOL_SCOPES: dict[str, set[str]] = {
    # Read-only telemetry & code tools (agent_readonly)
    "read_app_logs": {"ops_reporter", "product_manager", "engineer", "compliance_admin", "agent_system"},
    "query_collectflow_db": {"product_manager", "engineer", "compliance_admin", "agent_system"},
    "read_sandbox_code": {"engineer", "product_manager", "compliance_admin", "agent_system"},
    "search_knowledge": {"ops_reporter", "product_manager", "engineer", "compliance_admin", "agent_system"},
    "check_dialer_compliance": {"ops_reporter", "product_manager", "engineer", "compliance_admin", "agent_system"},
    # Sandbox-only write tools (never direct prod writes; restricted to sandbox git branch)
    "sandbox_create_branch_and_patch": {"engineer", "agent_system"},
    "sandbox_run_pytest": {"engineer", "agent_system"},
    "sandbox_rollback_branch": {"engineer", "agent_system"},
    "create_pull_request": {"engineer", "agent_system"},
    # Prohibited production mutation tools (always denied)
    "prod_db_write": set(),
    "prod_disable_compliance": set(),
}

_PHONE_RE = re.compile(r"\b(\+91[-\s]?)?[6-9]\d{9}\b")
_CUST_RE = re.compile(r"\bCUST-\d{3,6}\b")


def check_permission(role: str, permission: str) -> None:
    allowed = ROLE_PERMISSIONS.get(role, set())
    if permission not in allowed:
        raise HTTPException(
            status_code=403,
            detail=f"RBAC denied: role '{role}' lacks permission '{permission}'.",
        )


def check_tool_scope(actor_role: str, tool_name: str) -> tuple[bool, str]:
    allowed_roles = TOOL_SCOPES.get(tool_name)
    if allowed_roles is None:
        return False, f"Unknown tool '{tool_name}' rejected by Tool Registry."
    if actor_role not in allowed_roles:
        return False, f"RBAC policy blocks role '{actor_role}' from invoking '{tool_name}'."
    return True, "authorized"


def redact_for_role(text: str, role: str) -> str:
    """Mask raw customer identifiers and phone numbers for non-privileged roles."""
    if role in {"engineer", "compliance_admin"}:
        return text
    masked = _PHONE_RE.sub("[REDACTED_PHONE]", text)
    if role == "ops_reporter":
        masked = _CUST_RE.sub("CUST-***", masked)
    return masked
