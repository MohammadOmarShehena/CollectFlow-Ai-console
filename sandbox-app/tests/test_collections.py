from pathlib import Path
from collectflow.db import init_and_seed, get_connection
from collectflow.collections_service import get_collection_summary


def test_settled_only_branch_summary(tmp_path: Path):
    db_path = tmp_path / "test_cf.db"
    init_and_seed(db_path, reset=True)
    # DEL-CENTRAL has 30000 + 60000 settled and 15000 pending (no reversed)
    summary = get_collection_summary(tenant_id="finserve_a", branch_id="DEL-CENTRAL", db_path=db_path)
    assert summary["total_collected_inr"] == 90000.0
    assert summary["pending_amount_inr"] == 15000.0
