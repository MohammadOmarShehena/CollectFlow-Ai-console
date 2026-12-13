"""WhatsApp notification inspection service."""
from __future__ import annotations

from pathlib import Path
from collectflow.db import get_connection


def get_whatsapp_delivery_failures(db_path: Path | None = None) -> list[dict]:
    conn = get_connection(db_path)
    try:
        rows = conn.execute(
            """
            SELECT customer_id, template_name, status, failure_reason, created_at
            FROM whatsapp_deliveries
            WHERE status = 'failed'
            ORDER BY created_at DESC
            """
        ).fetchall()
        return [dict(r) for r in rows]
    finally:
        conn.close()
