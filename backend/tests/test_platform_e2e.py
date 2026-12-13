"""Backend integration tests verifying API routes, all 5 scenarios, RBAC, and ownership sweep."""
from __future__ import annotations

import sys
from pathlib import Path
import pytest
from fastapi.testclient import TestClient

ROOT_DIR = Path(__file__).resolve().parents[2]
BACKEND_DIR = ROOT_DIR / "backend"
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app.config import settings  # noqa: E402
from app.main import app  # noqa: E402


@pytest.fixture()
def client(tmp_path: Path):
    from app.database import reconfigure_database
    from app.tools.sandbox_tools import sandbox_manager

    orig_provider = settings.llm_provider
    settings.llm_provider = "deterministic_fallback"
    reconfigure_database(f"sqlite:///{(tmp_path / 'test_api.db').as_posix()}")
    settings.sandbox_workspace_path = str(tmp_path / "sandbox_repo")
    sandbox_manager.workspace_dir = Path(settings.sandbox_workspace_path).resolve()

    with TestClient(app) as c:
        yield c
    settings.llm_provider = orig_provider


def test_scenario_1_bug_to_pr_merge_and_post_delivery_verification(client: TestClient):
    res = client.post("/api/cases", json={
        "message": "The collection dashboard is showing incorrect numbers.",
        "reporter_id": "ops_asha",
        "reporter_role": "ops_reporter",
    })
    assert res.status_code == 200
    data = res.json()
    assert data["category"] == "bug"
    assert data["status"] == "pr_review"
    case_id = data["case_id"]

    prs = client.get(f"/api/prs?case_id={case_id}").json()
    assert len(prs) == 1
    pr_id = prs[0]["id"]

    # Ops reporter must be blocked from merging PR (RBAC)
    denied = client.post(f"/api/prs/{pr_id}/review", json={
        "decision": "approve_merge",
        "actor_id": "ops_asha",
        "actor_role": "ops_reporter",
    })
    assert denied.status_code == 403

    # Engineer approves & merges PR -> triggers automated post-delivery verification!
    merged = client.post(f"/api/prs/{pr_id}/review", json={
        "decision": "approve_merge",
        "feedback": "Verified decimal settled filter",
        "actor_id": "eng_rohan",
        "actor_role": "engineer",
    })
    assert merged.status_code == 200
    assert merged.json()["verification_passed"] is True

    # Requester confirms closure
    closed = client.post(f"/api/cases/{case_id}/validate-resolution", json={
        "confirmed_resolved": True,
        "feedback": "Numbers match ledger now",
        "actor_id": "ops_asha",
        "actor_role": "ops_reporter",
    })
    assert closed.status_code == 200
    assert closed.json()["status"] == "closed"


def test_scenario_2_and_4_prd_conflict_protection(client: TestClient):
    # Create retry policy PRD
    c1 = client.post("/api/cases", json={
        "message": "We need configurable auto-dialer retry rules: 2 hour cooldown and max 3 attempts per day.",
        "reporter_id": "ops_asha",
        "reporter_role": "ops_reporter",
    }).json()
    case_id = c1["case_id"]
    prd_bundle = client.get(f"/api/cases/{case_id}/prd").json()
    retry_claim = next(c for c in prd_bundle["claims"] if c["claim_code"] == "REQ-RETRY-01")
    original_text = retry_claim["statement"]

    # Lock claim as PM
    lock = client.post(f"/api/prd-claims/{retry_claim['id']}/status", json={
        "status": "locked",
        "actor_id": "pm_vikram",
        "actor_role": "product_manager",
    })
    assert lock.status_code == 200

    # Conflicting stakeholder input must NOT overwrite locked claim
    conflict_turn = client.post(f"/api/cases/{case_id}/messages", json={
        "message": "Change retries to every 15 minutes up to 10 attempts per day.",
        "sender_id": "head_neha",
        "sender_role": "product_manager",
        "topic": "collections_head",
    }).json()
    assert conflict_turn["status"] == "conflict_paused"

    prd_after = client.get(f"/api/cases/{case_id}/prd").json()
    claim_after = next(c for c in prd_after["claims"] if c["id"] == retry_claim["id"])
    assert claim_after["statement"] == original_text
    assert len(prd_after["conflicts"]) == 1
    assert prd_after["conflicts"][0]["resolution_status"] == "open"


def test_scenario_3_and_5_and_ownership_sweep(client: TestClient):
    # Scenario 3
    s3 = client.post("/api/cases", json={
        "message": "The system is not allowing agents to call customers after 7 PM. Please fix this.",
        "reporter_id": "ops_asha",
        "reporter_role": "ops_reporter",
    }).json()
    assert s3["category"] == "intentional_behavior"
    assert "POLICY-TRAI-07" in s3["reply"]

    # Scenario 5
    s5 = client.post("/api/cases", json={
        "message": "Settlement report export totals and tenant cache have errors.",
        "reporter_id": "eng_rohan",
        "reporter_role": "engineer",
    }).json()
    assert s5["status"] == "escalated"

    # Ownership sweep nudges awaiting_user case
    sweep = client.post("/api/ownership/sweep?force_nudge=true")
    assert sweep.status_code == 200
    assert s3["case_key"] in sweep.json()["nudged"]
