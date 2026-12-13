from pathlib import Path
from collectflow.db import init_and_seed
from collectflow.dialer_service import initiate_call, get_agent_productivity_metrics


def test_compliance_blocks_calls_after_7pm():
    res = initiate_call(customer_id="CUST-402", agent_id="AGT-02", local_hour=19)
    assert res["allowed"] is False
    assert res["code"] == "BLOCKED_COMPLIANCE_DND_WINDOW"
    assert res["policy"] == "POLICY-TRAI-07"


def test_compliance_allows_daytime_calls():
    res = initiate_call(customer_id="CUST-101", agent_id="AGT-01", local_hour=14)
    assert res["allowed"] is True


def test_wrapup_metrics_seeded(tmp_path: Path):
    db_path = tmp_path / "test_cf.db"
    init_and_seed(db_path, reset=True)
    metrics = get_agent_productivity_metrics(db_path=db_path)
    assert metrics["total_calls_sampled"] == 5
    assert metrics["avg_wrapup_duration_sec"] > 100
