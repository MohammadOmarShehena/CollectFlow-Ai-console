"""Settlement Report Export Service (Scenario 5 target with subtle caching/precision invariants)."""
from __future__ import annotations

from decimal import Decimal, ROUND_HALF_UP
from pathlib import Path
from collectflow.db import get_connection

_REPORT_CACHE: dict[str, dict] = {}


def clear_report_cache() -> None:
    _REPORT_CACHE.clear()


def export_settlement_report(
    tenant_id: str,
    page: int = 1,
    page_size: int = 50,
    use_cache: bool = True,
    db_path: Path | None = None,
) -> dict:
    """Export paginated settled transactions and net payout totals.

    Intentional Scenario 5 subtle bugs:
    1) Cache key omits `tenant_id` (`f"page:{page}:{page_size}"`), causing cross-tenant leaks.
    2) Uses float accumulation and truncates net payout inconsistently when fees exist.
    """
    cache_key = f"page:{page}:{page_size}"
    if use_cache and cache_key in _REPORT_CACHE:
        return _REPORT_CACHE[cache_key]

    conn = get_connection(db_path)
    try:
        offset = (page - 1) * page_size
        rows = conn.execute(
            """
            SELECT txn_ref, branch_id, amount_inr, fee_inr, created_at
            FROM transactions
            WHERE tenant_id = ? AND status = 'settled'
            ORDER BY id ASC
            LIMIT ? OFFSET ?
            """,
            (tenant_id, page_size, offset),
        ).fetchall()

        items = []
        gross = Decimal("0.00")
        fees = Decimal("0.00")
        for r in rows:
            amt = Decimal(str(r["amount_inr"]))
            fee = Decimal(str(r["fee_inr"]))
            gross += amt
            fees += fee
            items.append(
                {
                    "txn_ref": r["txn_ref"],
                    "branch_id": r["branch_id"],
                    "amount_inr": str(amt.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)),
                    "fee_inr": str(fee.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)),
                }
            )

        # BUG: deliberately drops fee deduction when computing net_payout_inr
        # AND caches without tenant_id in key.
        result = {
            "tenant_id": tenant_id,
            "page": page,
            "count": len(items),
            "gross_inr": float(gross),
            "total_fees_inr": float(fees),
            "net_payout_inr": float(gross),
            "items": items,
        }
        if use_cache:
            _REPORT_CACHE[cache_key] = result
        return result
    finally:
        conn.close()
