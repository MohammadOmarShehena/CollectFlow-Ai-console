"""RBAC-enforced Tool Registry with automatic audit logging and error containment."""
from __future__ import annotations

import time
from typing import Any, Callable
from sqlalchemy.orm import Session

from app.models import AuditEvent
from app.rbac import check_tool_scope


class ToolRegistry:
    def __init__(self) -> None:
        self._tools: dict[str, Callable[..., Any]] = {}

    def register(self, name: str, fn: Callable[..., Any]) -> None:
        self._tools[name] = fn

    def list_tools(self) -> list[str]:
        return sorted(self._tools.keys())

    def execute(
        self,
        db: Session,
        *,
        case_id: int | None,
        actor_id: str,
        actor_role: str,
        tool_name: str,
        **kwargs: Any,
    ) -> dict[str, Any]:
        allowed, reason = check_tool_scope(actor_role, tool_name)
        if not allowed:
            db.add(
                AuditEvent(
                    case_id=case_id,
                    actor_id=actor_id,
                    actor_role=actor_role,
                    event_type="tool_denied",
                    summary=f"RBAC blocked tool '{tool_name}': {reason}",
                    details_json={"tool_name": tool_name, "kwargs": _safe_kwargs(kwargs)},
                )
            )
            db.commit()
            return {"ok": False, "error": reason, "denied": True}

        fn = self._tools.get(tool_name)
        if fn is None:
            return {"ok": False, "error": f"Tool '{tool_name}' is not registered."}

        t0 = time.perf_counter()
        try:
            result = fn(**kwargs)
            latency_ms = int((time.perf_counter() - t0) * 1000)
            db.add(
                AuditEvent(
                    case_id=case_id,
                    actor_id=actor_id,
                    actor_role=actor_role,
                    event_type="tool_executed",
                    summary=f"Executed '{tool_name}' in {latency_ms}ms",
                    details_json={
                        "tool_name": tool_name,
                        "kwargs": _safe_kwargs(kwargs),
                        "latency_ms": latency_ms,
                    },
                )
            )
            db.commit()
            return {"ok": True, "result": result, "latency_ms": latency_ms}
        except Exception as exc:
            latency_ms = int((time.perf_counter() - t0) * 1000)
            db.add(
                AuditEvent(
                    case_id=case_id,
                    actor_id=actor_id,
                    actor_role=actor_role,
                    event_type="tool_failed",
                    summary=f"Tool '{tool_name}' failed: {exc}",
                    details_json={
                        "tool_name": tool_name,
                        "kwargs": _safe_kwargs(kwargs),
                        "error": str(exc),
                        "latency_ms": latency_ms,
                    },
                )
            )
            db.commit()
            return {"ok": False, "error": str(exc), "latency_ms": latency_ms}


def _safe_kwargs(kwargs: dict[str, Any]) -> dict[str, Any]:
    out: dict[str, Any] = {}
    for k, v in kwargs.items():
        if isinstance(v, str) and len(v) > 300:
            out[k] = v[:300] + "...[truncated]"
        else:
            out[k] = v
    return out
