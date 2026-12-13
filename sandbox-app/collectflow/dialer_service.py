"""Outbound Dialer & Compliance Guard Service."""
from __future__ import annotations

from pathlib import Path
from collectflow.db import get_connection

COMPLIANCE_POLICY_ID = "POLICY-TRAI-07"
CALLING_START_HOUR = 8   # 08:00 local customer time
CALLING_END_HOUR = 19    # 19:00 local customer time (7 PM)
MAX_DAILY_ATTEMPTS = 5


def initiate_call(
    customer_id: str,
    agent_id: str,
    local_hour: int,
    attempts_today: int = 0,
) -> dict:
    """Validate compliance policy before placing an outbound collection call."""
    if local_hour < CALLING_START_HOUR or local_hour >= CALLING_END_HOUR:
        return {
            "allowed": False,
            "customer_id": customer_id,
            "agent_id": agent_id,
            "code": "BLOCKED_COMPLIANCE_DND_WINDOW",
            "policy": COMPLIANCE_POLICY_ID,
            "message": (
                f"Outbound collection calls are restricted outside "
                f"{CALLING_START_HOUR:02d}:00-{CALLING_END_HOUR:02d}:00 customer local time."
            ),
        }

    if attempts_today >= MAX_DAILY_ATTEMPTS:
        return {
            "allowed": False,
            "customer_id": customer_id,
            "agent_id": agent_id,
            "code": "BLOCKED_MAX_DAILY_ATTEMPTS",
            "policy": COMPLIANCE_POLICY_ID,
            "message": f"Daily limit of {MAX_DAILY_ATTEMPTS} call attempts reached.",
        }

    return {
        "allowed": True,
        "customer_id": customer_id,
        "agent_id": agent_id,
        "code": "CALL_INITIATED",
        "policy": COMPLIANCE_POLICY_ID,
    }


def get_agent_productivity_metrics(db_path: Path | None = None) -> dict:
    """Return average call vs manual post-call wrap-up duration metrics."""
    conn = get_connection(db_path)
    try:
        row = conn.execute(
            """
            SELECT
                COUNT(*) as total_calls,
                AVG(call_duration_sec) as avg_call_sec,
                AVG(wrapup_duration_sec) as avg_wrapup_sec,
                AVG(manual_notes_length) as avg_notes_chars
            FROM agent_wrapup_stats
            """
        ).fetchone()
        avg_call = float(row["avg_call_sec"] or 0.0)
        avg_wrap = float(row["avg_wrapup_sec"] or 0.0)
        total_handle = avg_call + avg_wrap
        wrap_pct = round((avg_wrap / total_handle) * 100, 1) if total_handle > 0 else 0.0
        return {
            "total_calls_sampled": int(row["total_calls"]),
            "avg_call_duration_sec": round(avg_call, 1),
            "avg_wrapup_duration_sec": round(avg_wrap, 1),
            "wrapup_share_of_handle_time_pct": wrap_pct,
            "avg_manual_notes_chars": round(float(row["avg_notes_chars"] or 0.0), 1),
        }
    finally:
        conn.close()
