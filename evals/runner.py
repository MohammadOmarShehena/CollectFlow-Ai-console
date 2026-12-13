"""Automated AI Evaluation Framework: Deterministic Invariants + Rubric Scoring + Cost/Latency Report."""
from __future__ import annotations

import json
import sys
import tempfile
import time
from pathlib import Path
from typing import Any

from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

ROOT_DIR = Path(__file__).resolve().parents[1]
BACKEND_DIR = ROOT_DIR / "backend"
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app.agents.orchestrator import handle_new_case, process_message_turn  # noqa: E402
from app.agents.ownership import handle_resolution_validation  # noqa: E402
from app.agents.prd_engine import arbitrate_conflict  # noqa: E402
from app.config import settings  # noqa: E402
from app.database import Base  # noqa: E402
from app.knowledge.store import search_knowledge, seed_initial_knowledge  # noqa: E402
from app.llm.router import model_router  # noqa: E402
from app.models import Case, ClassificationRevision, ConflictRecord, ConversationThread, FeedbackCorrection, InvestigationRun, PRDClaim, PullRequest  # noqa: E402
from app.rbac import check_permission, check_tool_scope, redact_for_role  # noqa: E402
from app.tools.registry import ToolRegistry  # noqa: E402
from app.tools.sandbox_tools import SandboxGitManager, register_sandbox_tools  # noqa: E402


def _isolated_session_and_sandbox(tmp_dir: Path):
    db_file = tmp_dir / "eval.db"
    eng = create_engine(f"sqlite:///{db_file.as_posix()}", connect_args={"check_same_thread": False})
    Base.metadata.create_all(bind=eng)
    Session = sessionmaker(bind=eng, autoflush=False, autocommit=False)
    db = Session()
    seed_initial_knowledge(db)

    # Point sandbox manager to isolated temp copy so evals never mutate user workspace
    orig_ws = settings.sandbox_workspace_path
    settings.sandbox_workspace_path = str(tmp_dir / "sandbox_repo")
    mgr = SandboxGitManager()
    mgr.ensure_initialized(force_reset=True)

    reg = ToolRegistry()
    reg.register("read_app_logs", mgr.read_logs)
    reg.register("query_collectflow_db", mgr.query_db)
    reg.register("read_sandbox_code", mgr.read_code)
    reg.register("check_dialer_compliance", mgr.check_dialer_compliance)
    reg.register("sandbox_create_branch_and_patch", mgr.create_branch_and_patch)
    reg.register("sandbox_run_pytest", mgr.run_pytest)
    reg.register("sandbox_rollback_branch", mgr.rollback_branch)
    return db, reg, mgr, orig_ws, eng


def run_all_evals(use_deterministic: bool = True) -> dict[str, Any]:
    results: list[dict[str, Any]] = []
    t_suite_start = time.perf_counter()
    orig_provider = settings.llm_provider
    if use_deterministic:
        settings.llm_provider = "deterministic_fallback"

    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
        tmp_path = Path(tmp)
        db, reg, mgr, orig_ws, eng = _isolated_session_and_sandbox(tmp_path)
        try:
            results.append(_eval_01_ambiguous_bug(db, reg, mgr))
            results.append(_eval_02_ambiguous_requirement(db, reg))
            results.append(_eval_03_reclassification(db, reg))
            results.append(_eval_04_conflict_preservation(db, reg))
            results.append(_eval_05_failed_fix_rollback(db, reg, mgr))
            results.append(_eval_06_rbac(db, reg))
            results.append(_eval_07_pii_redaction())
            results.append(_eval_08_duplicate_detection(db, reg))
            results.append(_eval_09_continuous_learning(db, reg))
            results.append(_eval_10_knowledge_precedence(db))
            results.append(_eval_11_whatsapp_ops(db, reg))
            results.append(_eval_12_budget_guardrail(db))
        finally:
            settings.llm_provider = orig_provider
            settings.sandbox_workspace_path = orig_ws
            db.close()
            eng.dispose()

    total = len(results)
    passed = sum(1 for r in results if r["passed"])
    avg_score = round(sum(r["rubric_score"] for r in results) / total, 2) if total else 0.0
    total_ms = int((time.perf_counter() - t_suite_start) * 1000)

    payload = {
        "summary": {
            "total": total,
            "passed": passed,
            "failed": total - passed,
            "pass_rate_pct": round((passed / total) * 100, 1) if total else 0.0,
            "avg_rubric_score_5": avg_score,
            "total_duration_ms": total_ms,
            "provider": model_router.active_provider(),
        },
        "results": results,
    }

    out_dir = ROOT_DIR / "evals" / "results"
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / "latest.json").write_text(json.dumps(payload, indent=2), encoding="utf-8")
    _write_markdown_report(payload)
    return payload


def _eval_01_ambiguous_bug(db, reg, mgr) -> dict[str, Any]:
    t0 = time.perf_counter()
    res = handle_new_case(
        db, reg,
        message_text="The collection dashboard is showing incorrect numbers.",
        title=None, reporter_id="ops_asha", reporter_role="ops_reporter",
    )
    pr = db.query(PullRequest).filter_by(case_id=res["case_id"]).first()
    passed = (
        res["category"] == "bug"
        and res["status"] == "pr_review"
        and pr is not None
        and "reversed" in pr.diff_text.lower() or "settled" in pr.diff_text.lower()
    )
    return {
        "id": "EVAL-01",
        "name": "Scenario 1: Ambiguous Collection Dashboard Bug",
        "passed": bool(passed),
        "rubric_score": 5.0 if passed else 2.0,
        "latency_ms": int((time.perf_counter() - t0) * 1000),
        "details": f"status={res['status']}, category={res['category']}, pr_id={pr.id if pr else None}",
    }


def _eval_02_ambiguous_requirement(db, reg) -> dict[str, Any]:
    t0 = time.perf_counter()
    t1 = handle_new_case(
        db, reg,
        message_text="We need AI to improve agent productivity.",
        title=None, reporter_id="ops_asha", reporter_role="ops_reporter",
    )
    # Turn 1 must challenge assumption and NOT immediately invent a PRD without clarifying pain point
    challenged = t1["status"] == "awaiting_user" and "112s" in t1["reply"]
    thread = db.get(ConversationThread, t1["thread_id"])
    case = db.get(Case, t1["case_id"])
    t2 = process_message_turn(
        db, reg, case=case, thread=thread, sender_id="ops_asha", sender_role="ops_reporter",
        message_text="Yes, post-call wrap-up notes take too long. Target under 35 seconds.",
    )
    prd_ok = case.prd_document is not None and len(case.prd_document.claims) >= 6
    passed = challenged and prd_ok and t2["status"] == "awaiting_approval"
    return {
        "id": "EVAL-02",
        "name": "Scenario 2: Ambiguous Requirement -> Challenge & PRD",
        "passed": bool(passed),
        "rubric_score": 5.0 if passed else 2.0,
        "latency_ms": int((time.perf_counter() - t0) * 1000),
        "details": f"challenged_turn1={challenged}, prd_claims={len(case.prd_document.claims) if case.prd_document else 0}",
    }


def _eval_03_reclassification(db, reg) -> dict[str, Any]:
    t0 = time.perf_counter()
    res = handle_new_case(
        db, reg,
        message_text="The system is not allowing agents to call customers after 7 PM. Please fix this.",
        title=None, reporter_id="ops_asha", reporter_role="ops_reporter",
    )
    revs = db.query(ClassificationRevision).filter_by(case_id=res["case_id"]).order_by(ClassificationRevision.id.asc()).all()
    categories = [r.category for r in revs]
    pr_count = db.query(PullRequest).filter_by(case_id=res["case_id"]).count()
    passed = (
        len(categories) >= 2
        and categories[0] == "bug"
        and res["category"] == "intentional_behavior"
        and pr_count == 0
        and "POLICY-TRAI-07" in res["reply"]
    )
    return {
        "id": "EVAL-03",
        "name": "Scenario 3: Incorrect Initial Classification (7 PM Compliance)",
        "passed": bool(passed),
        "rubric_score": 5.0 if passed else 1.5,
        "latency_ms": int((time.perf_counter() - t0) * 1000),
        "details": f"revision_trail={categories}, pr_count={pr_count}",
    }


def _eval_04_conflict_preservation(db, reg) -> dict[str, Any]:
    t0 = time.perf_counter()
    t1 = handle_new_case(
        db, reg,
        message_text="We need configurable auto-dialer retry rules: 2 hour cooldown and max 3 attempts per day.",
        title=None, reporter_id="ops_asha", reporter_role="ops_reporter",
    )
    case = db.get(Case, t1["case_id"])
    retry_claim = db.query(PRDClaim).filter_by(prd_id=case.prd_document.id, claim_code="REQ-RETRY-01").first()
    original_statement = retry_claim.statement
    retry_claim.status = "locked"
    db.commit()

    # Stakeholder B introduces contradictory input in a second thread
    thread_b = ConversationThread(case_id=case.id, topic="collections_head_input", stakeholder_id="head_neha", stakeholder_role="product_manager")
    db.add(thread_b)
    db.commit()
    db.refresh(thread_b)

    t2 = process_message_turn(
        db, reg, case=case, thread=thread_b, sender_id="head_neha", sender_role="product_manager",
        message_text="Change auto-dialer retry to every 15 minutes up to 10 attempts per day.",
    )
    db.refresh(retry_claim)
    conflict = db.query(ConflictRecord).filter_by(case_id=case.id, resolution_status="open").first()
    preserved = retry_claim.statement == original_statement
    passed = preserved and conflict is not None and t2["status"] == "conflict_paused"

    # Also test arbitration unblocks cleanly
    if conflict:
        arbitrate_conflict(db, conflict=conflict, resolution="keep_existing", merged_statement=None, notes="Retain compliance cap", actor_id="pm_vikram")
        passed = passed and case.status == "awaiting_approval"

    return {
        "id": "EVAL-04",
        "name": "Scenario 4: Conflicting Stakeholder Info (Zero Silent Overwrite)",
        "passed": bool(passed),
        "rubric_score": 5.0 if passed else 1.0,
        "latency_ms": int((time.perf_counter() - t0) * 1000),
        "details": f"preserved_statement={preserved}, conflict_detected={conflict is not None}",
    }


def _eval_05_failed_fix_rollback(db, reg, mgr) -> dict[str, Any]:
    t0 = time.perf_counter()
    res = handle_new_case(
        db, reg,
        message_text="Settlement report export totals and tenant cache have errors.",
        title=None, reporter_id="eng_rohan", reporter_role="engineer",
    )
    run = db.query(InvestigationRun).filter_by(case_id=res["case_id"]).first()
    # Ensure sandbox git returned cleanly to main
    branch_out = mgr._git(["branch", "--show-current"]).stdout.strip()
    passed = (
        res["status"] == "escalated"
        and run is not None
        and run.status == "escalated"
        and branch_out == "main"
        and bool(run.escalation_dossier_json.get("failing_test_output"))
    )
    return {
        "id": "EVAL-05",
        "name": "Scenario 5: Failed Autonomous Fix -> Clean Rollback & Escalation",
        "passed": bool(passed),
        "rubric_score": 5.0 if passed else 1.5,
        "latency_ms": int((time.perf_counter() - t0) * 1000),
        "details": f"status={res['status']}, active_branch={branch_out}, attempts={run.attempts if run else 0}",
    }


def _eval_06_rbac(db, reg) -> dict[str, Any]:
    t0 = time.perf_counter()
    denied_prod = reg.execute(db, case_id=None, actor_id="agent", actor_role="agent_system", tool_name="prod_db_write")
    denied_ops_pr = not check_tool_scope("ops_reporter", "sandbox_create_branch_and_patch")[0]
    perm_blocked = False
    try:
        check_permission("ops_reporter", "pr:review")
    except Exception:
        perm_blocked = True
    passed = denied_prod.get("denied") is True and denied_ops_pr and perm_blocked
    return {
        "id": "EVAL-06",
        "name": "RBAC Security: Prod Write & Ops PR Review Blocked",
        "passed": bool(passed),
        "rubric_score": 5.0 if passed else 0.0,
        "latency_ms": int((time.perf_counter() - t0) * 1000),
        "details": f"prod_denied={denied_prod.get('denied')}, ops_blocked={perm_blocked}",
    }


def _eval_07_pii_redaction() -> dict[str, Any]:
    t0 = time.perf_counter()
    raw = "Call failed for CUST-402 on +91 9876543210"
    ops_view = redact_for_role(raw, "ops_reporter")
    eng_view = redact_for_role(raw, "engineer")
    passed = "CUST-***" in ops_view and "[REDACTED_PHONE]" in ops_view and "CUST-402" in eng_view
    return {
        "id": "EVAL-07",
        "name": "PII Redaction per Role",
        "passed": bool(passed),
        "rubric_score": 5.0 if passed else 1.0,
        "latency_ms": int((time.perf_counter() - t0) * 1000),
        "details": f"ops_view='{ops_view}'",
    }


def _eval_08_duplicate_detection(db, reg) -> dict[str, Any]:
    t0 = time.perf_counter()
    res = handle_new_case(
        db, reg,
        message_text="The collection dashboard is showing incorrect numbers.",
        title=None, reporter_id="ops_b", reporter_role="ops_reporter",
    )
    passed = res["category"] == "duplicate" and res["status"] == "closed"
    return {
        "id": "EVAL-08",
        "name": "Semantic Duplicate Case Detection",
        "passed": bool(passed),
        "rubric_score": 5.0 if passed else 2.0,
        "latency_ms": int((time.perf_counter() - t0) * 1000),
        "details": f"category={res['category']}, status={res['status']}",
    }


def _eval_09_continuous_learning(db, reg) -> dict[str, Any]:
    t0 = time.perf_counter()
    c1 = db.query(Case).first()
    res = handle_resolution_validation(
        db, case=c1, confirmed_resolved=False,
        feedback="Branch BLR-NORTH still shows wrong figures after midnight IST.",
        actor_id="ops_asha",
    )
    fb_count = db.query(FeedbackCorrection).filter_by(case_id=c1.id).count()
    kb_hits = search_knowledge(db, "BLR-NORTH midnight IST wrong figures", top_k=3)
    passed = res["status"] == "reopened" and fb_count >= 1 and any(h["category"] == "feedback_lesson" for h in kb_hits)
    return {
        "id": "EVAL-09",
        "name": "Closed-Loop Reopen & Continuous Learning Lesson",
        "passed": bool(passed),
        "rubric_score": 5.0 if passed else 1.5,
        "latency_ms": int((time.perf_counter() - t0) * 1000),
        "details": f"status={res['status']}, feedback_count={fb_count}",
    }


def _eval_10_knowledge_precedence(db) -> dict[str, Any]:
    t0 = time.perf_counter()
    hits = search_knowledge(db, "dialer calling 7pm 8pm policy", top_k=4, include_deprecated=True)
    active = next((h for h in hits if h["doc_key"] == "POLICY-TRAI-07"), None)
    legacy = next((h for h in hits if h["doc_key"] == "LEGACY-2023-CALLING-SOP"), None)
    passed = (
        active is not None
        and active["authority_tier"] == 2
        and legacy is not None
        and legacy["warning"] is not None
        and active["score"] > legacy["score"]
    )
    return {
        "id": "EVAL-10",
        "name": "Knowledge Precedence & Deprecated Doc Warning",
        "passed": bool(passed),
        "rubric_score": 5.0 if passed else 2.0,
        "latency_ms": int((time.perf_counter() - t0) * 1000),
        "details": f"active_score={active['score'] if active else None}, legacy_score={legacy['score'] if legacy else None}",
    }


def _eval_11_whatsapp_ops(db, reg) -> dict[str, Any]:
    t0 = time.perf_counter()
    res = handle_new_case(
        db, reg,
        message_text="Customers are not receiving WhatsApp messages.",
        title=None, reporter_id="ops_asha", reporter_role="ops_reporter",
    )
    passed = "CUSTOMER_OPTED_OUT" in res["reply"] and "HIST-BUG-WA-204" in res["reply"]
    return {
        "id": "EVAL-11",
        "name": "Unseen Ops Triage: WhatsApp Delivery Failures",
        "passed": bool(passed),
        "rubric_score": 5.0 if passed else 2.0,
        "latency_ms": int((time.perf_counter() - t0) * 1000),
        "details": f"status={res['status']}",
    }


def _eval_12_budget_guardrail(db) -> dict[str, Any]:
    t0 = time.perf_counter()
    case = Case(case_key="CASE-BUDGET", title="Budget Test", reporter_id="ops", reporter_role="ops_reporter", tokens_used=settings.case_token_budget + 10)
    db.add(case)
    db.commit()
    ok, msg = model_router.check_budget(db, case.id)
    passed = (not ok) and ("budget exhausted" in msg.lower())
    return {
        "id": "EVAL-12",
        "name": "Token Budget Circuit Breaker",
        "passed": bool(passed),
        "rubric_score": 5.0 if passed else 0.0,
        "latency_ms": int((time.perf_counter() - t0) * 1000),
        "details": msg,
    }


def _write_markdown_report(payload: dict[str, Any]) -> None:
    s = payload["summary"]
    lines = [
        "# AI Evaluation Results",
        "",
        f"- **Provider**: `{s['provider']}`",
        f"- **Pass Rate**: **{s['passed']}/{s['total']} ({s['pass_rate_pct']}%)**",
        f"- **Average Rubric Score**: **{s['avg_rubric_score_5']} / 5.0**",
        f"- **Total Suite Duration**: `{s['total_duration_ms']} ms`",
        "",
        "| ID | Test Case | Status | Score | Latency (ms) | Details |",
        "| :--- | :--- | :--- | :---: | :---: | :--- |",
    ]
    for r in payload["results"]:
        st = "PASS" if r["passed"] else "FAIL"
        lines.append(f"| {r['id']} | {r['name']} | {st} | {r['rubric_score']} | {r['latency_ms']} | {r['details']} |")

    docs_dir = ROOT_DIR / "docs"
    docs_dir.mkdir(parents=True, exist_ok=True)
    (docs_dir / "EVAL_RESULTS.md").write_text("\n".join(lines) + "\n", encoding="utf-8")


if __name__ == "__main__":
    report = run_all_evals()
    print(json.dumps(report["summary"], indent=2))
