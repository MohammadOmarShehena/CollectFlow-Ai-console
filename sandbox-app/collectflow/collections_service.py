"""Collections reconciliation and dashboard aggregation service."""
from __future__ import annotations

from pathlib import Path
from collectflow.db import get_connection


def get_collection_summary(
    tenant_id: str = "finserve_a",
    branch_id: str | None = None,
    db_path: Path | None = None,
) -> dict:
    """Compute dashboard summary metrics for a tenant and optional branch.

    Intentional Scenario 1 Bug:
    The query currently includes `'reversed'` transactions in `total_collected`,
    causing dashboard totals to be inflated relative to settled ledger amounts.
    """
    conn = get_connection(db_path)
    try:
        query = """
            SELECT status, COUNT(*) as cnt, COALESCE(SUM(amount_inr), 0.0) as total
            FROM transactions
            WHERE tenant_id = ?
        """
        params: list = [tenant_id]
        if branch_id:
            query += " AND branch_id = ?"
            params.append(branch_id)
        query += " GROUP BY status"

        rows = conn.execute(query, params).fetchall()
        by_status = {row["status"]: {"count": row["cnt"], "amount": float(row["total"])} for row in rows}

        settled = by_status.get("settled", {"count": 0, "amount": 0.0})
        reversed_tx = by_status.get("reversed", {"count": 0, "amount": 0.0})
        pending = by_status.get("pending", {"count": 0, "amount": 0.0})

        # BUG: reversed transactions are erroneously counted in total_collected!
        total_collected = settled["amount"] + reversed_tx["amount"]

        return {
            "tenant_id": tenant_id,
            "branch_id": branch_id or "ALL",
            "total_collected_inr": round(total_collected, 2),
            "settled_count": settled["count"],
            "reversed_amount_inr": round(reversed_tx["amount"], 2),
            "pending_amount_inr": round(pending["amount"], 2),
        }
    finally:
        conn.close()
