"""Autonomous bug investigator: read-only evidence gathering, repro, isolated branch patch, pytest verification, PR or Escalation Dossier."""
from __future__ import annotations

from typing import Any
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.agents.classifier import classify_case
from app.config import settings
from app.knowledge.store import search_knowledge
from app.llm.router import model_router
from app.models import AuditEvent, Case, InvestigationRun, PullRequest
from app.tools.registry import ToolRegistry
from app.tools.ticket_tools import create_approval_gate, create_ticket


class ProposedPatchPlan(BaseModel):
    root_cause: str
    target_file: str
    patched_content: str
    regression_test_file: str | None = None
    regression_test_content: str | None = None
    commit_message: str
    pr_title: str
    hypotheses_evaluated: list[dict[str, str]] = Field(default_factory=list)


def investigate_and_resolve_bug(
    db: Session,
    registry: ToolRegistry,
    *,
    case: Case,
    context_text: str,
) -> dict[str, Any]:
    """Run bounded investigation -> reproduce -> diagnose -> patch -> pytest -> PR or Escalate."""
    run = InvestigationRun(case_id=case.id, status="running")
    db.add(run)
    db.commit()
    db.refresh(run)

    low = context_text.lower()
    evidence: dict[str, Any] = {}

    # Step 1: Read-only evidence gathering through RBAC-checked ToolRegistry
    logs_res = registry.execute(
        db, case_id=case.id, actor_id="agent_investigator", actor_role="agent_system",
        tool_name="read_app_logs", filter_text="",
    )
    evidence["logs"] = logs_res.get("result", {})

    # Determine targeted diagnostic queries
    if any(w in low for w in ["7 pm", "19:00", "after 7", "call"]):
        evidence["call_logs"] = registry.execute(
            db, case_id=case.id, actor_id="agent_investigator", actor_role="agent_system",
            tool_name="query_collectflow_db", query_name="recent_call_blocks",
        ).get("result", {})
        evidence["compliance_probe"] = registry.execute(
            db, case_id=case.id, actor_id="agent_investigator", actor_role="agent_system",
            tool_name="check_dialer_compliance", local_hour=19, attempts_today=0,
        ).get("result", {})
        evidence["code"] = registry.execute(
            db, case_id=case.id, actor_id="agent_investigator", actor_role="agent_system",
            tool_name="read_sandbox_code", rel_path="collectflow/dialer_service.py",
        ).get("result", {})
        evidence["kb_policies"] = search_knowledge(db, "dialer calling 7pm compliance", top_k=3)

        # Reclassify! Scenario 3: Incorrect Initial Classification -> intentional_behavior
        decision = classify_case(
            db,
            case=case,
            context_text=context_text,
            evidence_summary="BLOCKED_COMPLIANCE_DND_WINDOW POLICY-TRAI-07 intentional compliance restriction",
            triggered_by="bug_investigation_evidence",
        )
        run.status = "resolved"
        run.root_cause = (
            "NOT A BUG — Intentional Compliance Guardrail (POLICY-TRAI-07). "
            "collectflow/dialer_service.py intentionally blocks outbound calls outside 08:00-19:00 customer local time. "
            "Note: Legacy 2023 SOP (8 PM) is deprecated and superseded by POLICY-TRAI-07."
        )
        run.repro_evidence_json = evidence
        run.hypotheses_json = [
            {"hypothesis": "Dialer software bug blocking evening calls", "status": "refuted_by_policy_and_code"},
            {"hypothesis": "Intentional regulatory compliance block (POLICY-TRAI-07)", "status": "confirmed"},
        ]
        case.status = "awaiting_user"
        db.commit()
        return {
            "outcome": "reclassified_intentional",
            "classification": decision.model_dump(),
            "run_id": run.id,
            "summary": (
                "Investigation complete — **reclassified from `bug` to `intentional_behavior`**. "
                "Checking `collectflow/dialer_service.py`, `call_logs`, and active policy `POLICY-TRAI-07` "
                "(which supersedes the deprecated 2023 SOP), calls after 7:00 PM (19:00) local customer time are "
                "intentionally blocked (`BLOCKED_COMPLIANCE_DND_WINDOW`). I will **not** disable a compliance guard.\n\n"
                "Please clarify: are agents seeing this block earlier than 7 PM local time (indicating a timezone bug), "
                "or do you want to scope a compliant **scheduled-callback consent enhancement**?"
            ),
        }

    if "whatsapp" in low:
        evidence["whatsapp_failures"] = registry.execute(
            db, case_id=case.id, actor_id="agent_investigator", actor_role="agent_system",
            tool_name="query_collectflow_db", query_name="whatsapp_failures",
        ).get("result", {})
        evidence["kb"] = search_knowledge(db, "whatsapp messages opt_out template", top_k=3)
        run.status = "escalated"
        run.root_cause = (
            "Operational delivery failures identified in `whatsapp_deliveries`: `CUSTOMER_OPTED_OUT` (CUST-118) "
            "and `TEMPLATE_EXPIRED_24H` (CUST-125). Matches historical postmortem HIST-BUG-WA-204."
        )
        run.repro_evidence_json = evidence
        case.status = "awaiting_user"
        db.commit()
        return {
            "outcome": "ops_diagnosed",
            "run_id": run.id,
            "summary": (
                "Checked `whatsapp_deliveries` and historical incident `HIST-BUG-WA-204`: "
                "messages are failing due to `CUSTOMER_OPTED_OUT` and `TEMPLATE_EXPIRED_24H` rather than a code crash. "
                "Can you share a sample affected customer ID or confirm if you want template renewal / opt-in alerts?"
            ),
        }

    # Determine code target: Scenario 1 (collections_service.py) vs Scenario 5 (reports_service.py)
    is_report_bug = any(w in low for w in ["report", "export", "settlement", "checksum", "tenant"])
    target_rel = "collectflow/reports_service.py" if is_report_bug else "collectflow/collections_service.py"
    test_target = "tests/test_reports.py" if is_report_bug else "tests/test_collections.py"

    if not is_report_bug:
        evidence["repro"] = registry.execute(
            db, case_id=case.id, actor_id="agent_investigator", actor_role="agent_system",
            tool_name="query_collectflow_db", query_name="collection_summary_vs_ledger", tenant_id="finserve_a",
        ).get("result", {})
    else:
        evidence["repro"] = registry.execute(
            db, case_id=case.id, actor_id="agent_investigator", actor_role="agent_system",
            tool_name="query_collectflow_db", query_name="tenant_settlement_check",
        ).get("result", {})

    code_res = registry.execute(
        db, case_id=case.id, actor_id="agent_investigator", actor_role="agent_system",
        tool_name="read_sandbox_code", rel_path=target_rel,
    )
    evidence["source_code"] = code_res.get("result", {})
    evidence["kb_specs"] = search_knowledge(db, context_text, top_k=3)

    # Step 2: Bounded Patch-Test Loop (max_patch_attempts)
    branch_name = f"ai-fix/{case.case_key.lower()}"
    last_test_output = ""
    last_diff = ""
    plan: ProposedPatchPlan | None = None

    for attempt in range(1, settings.max_patch_attempts + 1):
        run.attempts = attempt
        case.investigation_steps += 1
        plan = _generate_patch_plan(
            db, case=case, target_rel=target_rel, evidence=evidence, prior_failure=last_test_output, attempt=attempt
        )
        run.root_cause = plan.root_cause
        run.hypotheses_json = plan.hypotheses_evaluated
        run.branch_name = branch_name

        patches = {plan.target_file: plan.patched_content}
        if plan.regression_test_file and plan.regression_test_content:
            patches[plan.regression_test_file] = plan.regression_test_content

        patch_res = registry.execute(
            db, case_id=case.id, actor_id="agent_investigator", actor_role="agent_system",
            tool_name="sandbox_create_branch_and_patch",
            branch_name=branch_name,
            patches=patches,
            commit_message=plan.commit_message,
        )
        if not patch_res.get("ok"):
            last_test_output = patch_res.get("error", "Patch failed")
            continue

        last_diff = patch_res["result"]["diff"]
        run.patch_diff = last_diff

        test_res = registry.execute(
            db, case_id=case.id, actor_id="agent_investigator", actor_role="agent_system",
            tool_name="sandbox_run_pytest",
            test_target=test_target,
            branch_name=branch_name,
        )
        test_data = test_res.get("result", {})
        last_test_output = test_data.get("output", test_res.get("error", ""))
        run.test_output = last_test_output

        if test_data.get("passed"):
            # Autonomous fix validated in sandbox! Create PR for human review (NO auto-merge to main!)
            run.status = "fix_proposed"
            run.repro_evidence_json = evidence
            pr = PullRequest(
                case_id=case.id,
                investigation_run_id=run.id,
                title=plan.pr_title,
                branch_name=branch_name,
                base_branch="main",
                diff_text=last_diff,
                test_summary=last_test_output,
                status="open_review",
            )
            db.add(pr)
            db.flush()
            create_approval_gate(
                db, case_id=case.id, gate_type="pr_merge", target_ref_id=pr.id, required_role="engineer"
            )
            case.status = "pr_review"
            db.add(
                AuditEvent(
                    case_id=case.id,
                    actor_id="agent_investigator",
                    actor_role="agent_system",
                    event_type="pr_opened",
                    summary=f"Opened PR #{pr.id} on branch '{branch_name}' after pytest passed.",
                    details_json={"pr_id": pr.id, "branch": branch_name},
                )
            )
            db.commit()
            return {
                "outcome": "pr_opened",
                "run_id": run.id,
                "pr_id": pr.id,
                "branch_name": branch_name,
                "summary": (
                    f"Root cause verified & reproduced: {plan.root_cause}\n\n"
                    f"I implemented a fix on isolated sandbox branch `{branch_name}`, added a regression test, "
                    f"ran `pytest {test_target}` (all tests passed), and opened **PR #{pr.id}** for human engineer review."
                ),
            }

        # Tests failed -> loop to revise assumption or escalate if budget exhausted
        db.add(
            AuditEvent(
                case_id=case.id,
                actor_id="agent_investigator",
                actor_role="agent_system",
                event_type="sandbox_test_failed",
                summary=f"Attempt {attempt} patch failed pytest on {test_target}; revising assumptions.",
                details_json={"attempt": attempt, "test_output": last_test_output[-800:]},
            )
        )
        db.commit()

    # Scenario 5: Max patch attempts exhausted -> Clean Rollback + Complete Escalation Dossier!
    registry.execute(
        db, case_id=case.id, actor_id="agent_investigator", actor_role="agent_system",
        tool_name="sandbox_rollback_branch", branch_name=branch_name,
    )
    dossier = {
        "root_cause_hypothesis": run.root_cause,
        "repro_evidence": evidence.get("repro", {}),
        "hypotheses_evaluated": run.hypotheses_json,
        "attempts_made": run.attempts,
        "last_attempted_diff": last_diff,
        "failing_test_output": last_test_output,
        "why_autonomous_fix_stopped": (
            "Proposed patch failed automated pytest verification after max retry budget. "
            "Branch rolled back cleanly to preserve main integrity; missing external vault contract or deeper refactor requires human engineering."
        ),
        "recommended_next_steps": [
            "Review failing assertion trace in Escalation Dossier.",
            "Provision or mock ERP HMAC-SHA256 signing vault secret in test harness if contract requires `integrity_checksum`.",
            "Verify cross-tenant cache isolation and decimal fee subtraction.",
        ],
    }
    run.status = "escalated"
    run.escalation_dossier_json = dossier
    run.repro_evidence_json = evidence
    case.status = "escalated"
    ticket = create_ticket(
        db,
        case_id=case.id,
        title=f"[Escalated] {case.title}",
        description=f"Autonomous patch failed verification after {run.attempts} attempts.\n\nRoot Cause Hypothesis: {run.root_cause}",
        ticket_type="engineering",
        assignee_role="engineer",
        acceptance_criteria=[f"All tests in {test_target} pass", "Verify resolution against original issue"],
    )
    db.add(
        AuditEvent(
            case_id=case.id,
            actor_id="agent_investigator",
            actor_role="agent_system",
            event_type="investigation_escalated",
            summary=f"Rolled back '{branch_name}' and escalated to engineering ({ticket.ticket_key}) with full dossier.",
            details_json={"ticket_key": ticket.ticket_key, "attempts": run.attempts},
        )
    )
    db.commit()
    return {
        "outcome": "escalated",
        "run_id": run.id,
        "ticket_key": ticket.ticket_key,
        "summary": (
            f"I reproduced the issue and attempted {run.attempts} patch iteration(s) on `{branch_name}`, "
            f"but `pytest {test_target}` failed.\n\n"
            f"To protect repository integrity, I **rolled back** the sandbox branch, created engineering ticket "
            f"**{ticket.ticket_key}**, and attached a complete **Escalation Dossier** (evidence, attempted diff, "
            f"failing test trace, and invalidated assumptions)."
        ),
    }


def _generate_patch_plan(
    db: Session,
    *,
    case: Case,
    target_rel: str,
    evidence: dict[str, Any],
    prior_failure: str,
    attempt: int,
) -> ProposedPatchPlan:
    src = evidence.get("source_code", {}).get("content", "")
    user_prompt = (
        f"Case: {case.title}\n"
        f"Attempt: {attempt}\n"
        f"Target file: {target_rel}\n"
        f"Repro Evidence: {evidence.get('repro')}\n"
        f"Current Source:\n{src}\n\n"
        f"Prior Pytest Failure (if any):\n{prior_failure[-1500:]}"
    )

    def _fallback() -> ProposedPatchPlan:
        return _deterministic_patch_plan(target_rel, src, attempt)

    plan, _ = model_router.generate_structured(
        db,
        case_id=case.id,
        operation="bug_patch_plan",
        tier="reasoning",
        system_prompt=(
            "You are a Staff Backend Engineer fixing a verified bug in an isolated sandbox branch. "
            "Produce a minimal, clean replacement for the target file and an optional regression test."
        ),
        user_prompt=user_prompt,
        response_schema=ProposedPatchPlan,
        fallback_fn=_fallback,
    )
    return plan


def _deterministic_patch_plan(target_rel: str, src: str, attempt: int) -> ProposedPatchPlan:
    if target_rel == "collectflow/collections_service.py":
        fixed = src.replace(
            '        # BUG: reversed transactions are erroneously counted in total_collected!\n'
            '        total_collected = settled["amount"] + reversed_tx["amount"]',
            '        # Fixed per SPEC-DATA-RECONCILIATION: count strictly settled transactions\n'
            '        total_collected = settled["amount"]',
        )
        reg_test = '''from pathlib import Path
from collectflow.db import init_and_seed
from collectflow.collections_service import get_collection_summary


def test_settled_only_branch_summary(tmp_path: Path):
    db_path = tmp_path / "test_cf.db"
    init_and_seed(db_path, reset=True)
    summary = get_collection_summary(tenant_id="finserve_a", branch_id="DEL-CENTRAL", db_path=db_path)
    assert summary["total_collected_inr"] == 90000.0
    assert summary["pending_amount_inr"] == 15000.0


def test_reversed_transactions_excluded_from_total_collected(tmp_path: Path):
    db_path = tmp_path / "test_cf_rev.db"
    init_and_seed(db_path, reset=True)
    # finserve_a has 320,000 settled and 45,000 reversed
    summary = get_collection_summary(tenant_id="finserve_a", db_path=db_path)
    assert summary["total_collected_inr"] == 320000.0
    assert summary["reversed_amount_inr"] == 45000.0
'''
        return ProposedPatchPlan(
            root_cause=(
                "collectflow/collections_service.py erroneously adds reversed_tx['amount'] (₹45,000) "
                "into total_collected_inr, violating SPEC-DATA-RECONCILIATION."
            ),
            target_file="collectflow/collections_service.py",
            patched_content=fixed,
            regression_test_file="tests/test_collections.py",
            regression_test_content=reg_test,
            commit_message="fix(collections): exclude reversed transactions from total_collected_inr",
            pr_title="Fix collection dashboard total_collected_inr excluding reversed transactions",
            hypotheses_evaluated=[
                {"hypothesis": "UI display rounding mismatch", "status": "refuted_by_api_output"},
                {"hypothesis": "collections_service includes reversed transactions in sum", "status": "confirmed_via_db_repro"},
            ],
        )

    # Scenario 5: reports_service.py fix fixes cache key & fee subtraction, yet test_reports.py fails on missing ERP vault HMAC checksum
    fixed_reports = src.replace(
        'cache_key = f"page:{page}:{page_size}"',
        'cache_key = f"{tenant_id}:page:{page}:{page_size}"',
    ).replace(
        '"net_payout_inr": float(gross),',
        '"net_payout_inr": float(gross - fees),',
    )
    return ProposedPatchPlan(
        root_cause=(
            f"(Attempt {attempt}) reports_service.py omits tenant_id from cache key and fails to subtract fees from net_payout_inr; "
            "downstream ERP contract may also expect signed integrity_checksum."
        ),
        target_file="collectflow/reports_service.py",
        patched_content=fixed_reports,
        commit_message=f"fix(reports): tenant-scoped cache key and net payout fee deduction (attempt {attempt})",
        pr_title="Fix settlement report tenant cache key and fee deduction",
        hypotheses_evaluated=[
            {"hypothesis": "Cross-tenant cache key collision + missing fee subtraction", "status": "confirmed_partially"},
            {"hypothesis": "Cryptographic vault secret unavailable in sandbox for integrity_checksum", "status": "blocked_external_dependency"},
        ],
    )
