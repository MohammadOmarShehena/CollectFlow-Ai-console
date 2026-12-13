"""Sandbox CollectFlow inspection, reproduction, isolated git branching, and pytest runner."""
from __future__ import annotations

import os
import shutil
import sqlite3
import subprocess
import sys
from pathlib import Path
from typing import Any

from app.config import settings


class SandboxGitManager:
    """Manages an isolated git-tracked copy of sandbox-app inside data/sandbox_repo."""

    def __init__(self) -> None:
        self.template_dir = Path(settings.sandbox_repo_path).resolve()
        self.workspace_dir = Path(settings.sandbox_workspace_path).resolve()

    def ensure_initialized(self, force_reset: bool = False) -> Path:
        if force_reset and self.workspace_dir.exists():
            shutil.rmtree(self.workspace_dir, ignore_errors=True)

        if not (self.workspace_dir / ".git").exists():
            self.workspace_dir.mkdir(parents=True, exist_ok=True)
            for item in self.template_dir.iterdir():
                if item.name in {".git", "__pycache__", ".pytest_cache", "data"}:
                    continue
                dest = self.workspace_dir / item.name
                if item.is_dir():
                    shutil.copytree(item, dest, dirs_exist_ok=True)
                else:
                    shutil.copy2(item, dest)

            self._git(["init", "-b", "main"])
            self._git(["config", "user.name", "CollectFlow Bot"])
            self._git(["config", "user.email", "bot@collectflow.local"])
            self._git(["add", "."])
            self._git(["commit", "-m", "chore: initial CollectFlow sandbox baseline"])

        self._ensure_seeded_db()
        return self.workspace_dir

    def _ensure_seeded_db(self) -> Path:
        db_file = self.workspace_dir / "data" / "collectflow.db"
        if not db_file.exists():
            env = os.environ.copy()
            env["PYTHONPATH"] = str(self.workspace_dir)
            env["COLLECTFLOW_DB_PATH"] = str(db_file)
            subprocess.run(
                [sys.executable, "-c", "from collectflow.db import init_and_seed; init_and_seed()"],
                cwd=str(self.workspace_dir),
                env=env,
                check=True,
                capture_output=True,
                text=True,
                timeout=15,
            )
        return db_file

    def _git(self, args: list[str]) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            ["git", *args],
            cwd=str(self.workspace_dir),
            check=True,
            capture_output=True,
            text=True,
            timeout=15,
        )

    def _resolve_safe_path(self, rel_path: str) -> Path:
        self.ensure_initialized()
        target = (self.workspace_dir / rel_path).resolve()
        if not str(target).startswith(str(self.workspace_dir)):
            raise ValueError(f"Path traversal blocked: {rel_path}")
        return target

    def read_code(self, rel_path: str) -> dict[str, Any]:
        target = self._resolve_safe_path(rel_path)
        if not target.exists():
            raise FileNotFoundError(f"Sandbox file not found: {rel_path}")
        return {"rel_path": rel_path, "content": target.read_text(encoding="utf-8")}

    def read_logs(self, filter_text: str = "") -> dict[str, Any]:
        log_file = self._resolve_safe_path("logs/app.log")
        lines = log_file.read_text(encoding="utf-8").splitlines()
        if filter_text:
            needle = filter_text.lower()
            lines = [ln for ln in lines if needle in ln.lower()]
        return {"lines": lines[-50:], "total_matched": len(lines)}

    def query_db(self, query_name: str, tenant_id: str = "finserve_a", branch_id: str | None = None) -> dict[str, Any]:
        self.ensure_initialized()
        db_file = self._ensure_seeded_db()
        conn = sqlite3.connect(str(db_file))
        conn.row_factory = sqlite3.Row
        try:
            if query_name == "collection_summary_vs_ledger":
                env = os.environ.copy()
                env["PYTHONPATH"] = str(self.workspace_dir)
                env["COLLECTFLOW_DB_PATH"] = str(db_file)
                code = (
                    f"import json; from collectflow.collections_service import get_collection_summary; "
                    f"print(json.dumps(get_collection_summary(tenant_id={tenant_id!r}, branch_id={branch_id!r})))"
                )
                proc = subprocess.run(
                    [sys.executable, "-c", code],
                    cwd=str(self.workspace_dir),
                    env=env,
                    capture_output=True,
                    text=True,
                    check=True,
                    timeout=10,
                )
                import json
                dashboard_out = json.loads(proc.stdout.strip())
                rows = conn.execute(
                    "SELECT status, COUNT(*) as cnt, SUM(amount_inr) as total FROM transactions WHERE tenant_id = ? GROUP BY status",
                    (tenant_id,),
                ).fetchall()
                ledger = {r["status"]: {"count": r["cnt"], "amount": r["total"]} for r in rows}
                return {"dashboard_output": dashboard_out, "raw_ledger_by_status": ledger}

            if query_name == "recent_call_blocks":
                rows = conn.execute(
                    "SELECT customer_id, agent_id, local_hour, status, block_reason, created_at FROM call_logs ORDER BY id DESC LIMIT 20"
                ).fetchall()
                return {"call_logs": [dict(r) for r in rows]}

            if query_name == "wrapup_metrics":
                rows = conn.execute(
                    "SELECT COUNT(*) as total_calls, ROUND(AVG(call_duration_sec),1) as avg_call_sec, "
                    "ROUND(AVG(wrapup_duration_sec),1) as avg_wrapup_sec FROM agent_wrapup_stats"
                ).fetchone()
                return dict(rows)

            if query_name == "whatsapp_failures":
                rows = conn.execute(
                    "SELECT customer_id, template_name, status, failure_reason, created_at FROM whatsapp_deliveries WHERE status='failed'"
                ).fetchall()
                return {"failures": [dict(r) for r in rows]}

            if query_name == "tenant_settlement_check":
                rows = conn.execute(
                    "SELECT tenant_id, SUM(amount_inr) as gross, SUM(fee_inr) as fees FROM transactions WHERE status='settled' GROUP BY tenant_id"
                ).fetchall()
                return {"tenants": [dict(r) for r in rows]}

            raise ValueError(f"Unknown safe query_name: {query_name}")
        finally:
            conn.close()

    def check_dialer_compliance(self, local_hour: int, attempts_today: int = 0) -> dict[str, Any]:
        self.ensure_initialized()
        env = os.environ.copy()
        env["PYTHONPATH"] = str(self.workspace_dir)
        code = (
            f"import json; from collectflow.dialer_service import initiate_call; "
            f"print(json.dumps(initiate_call('CUST-CHECK', 'AGT-CHECK', {int(local_hour)}, {int(attempts_today)})))"
        )
        proc = subprocess.run(
            [sys.executable, "-c", code],
            cwd=str(self.workspace_dir),
            env=env,
            capture_output=True,
            text=True,
            check=True,
            timeout=10,
        )
        import json
        return json.loads(proc.stdout.strip())

    def create_branch_and_patch(
        self,
        branch_name: str,
        patches: dict[str, str],
        commit_message: str,
    ) -> dict[str, Any]:
        self.ensure_initialized()
        # Reset any lingering uncommitted edits on main before branching
        self._git(["checkout", "main"])
        self._git(["checkout", "-B", branch_name])

        for rel_path, content in patches.items():
            target = self._resolve_safe_path(rel_path)
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(content, encoding="utf-8")

        self._git(["add", "."])
        self._git(["commit", "-m", commit_message])
        diff_proc = self._git(["diff", "main..HEAD"])
        return {
            "branch_name": branch_name,
            "files_patched": list(patches.keys()),
            "diff": diff_proc.stdout,
        }

    def run_pytest(self, test_target: str = "tests", branch_name: str | None = None) -> dict[str, Any]:
        self.ensure_initialized()
        if branch_name:
            self._git(["checkout", branch_name])
        env = os.environ.copy()
        env["PYTHONPATH"] = str(self.workspace_dir)
        proc = subprocess.run(
            [sys.executable, "-m", "pytest", test_target, "-v"],
            cwd=str(self.workspace_dir),
            env=env,
            capture_output=True,
            text=True,
            timeout=30,
        )
        return {
            "passed": proc.returncode == 0,
            "exit_code": proc.returncode,
            "output": (proc.stdout + "\n" + proc.stderr).strip(),
        }

    def rollback_branch(self, branch_name: str) -> dict[str, Any]:
        self.ensure_initialized()
        self._git(["checkout", "--", "."])
        self._git(["clean", "-fd"])
        self._git(["checkout", "main"])
        subprocess.run(
            ["git", "branch", "-D", branch_name],
            cwd=str(self.workspace_dir),
            capture_output=True,
            text=True,
            timeout=10,
        )
        return {"rolled_back_branch": branch_name, "active_branch": "main"}

    def merge_branch_to_main(self, branch_name: str) -> dict[str, Any]:
        self.ensure_initialized()
        self._git(["checkout", "main"])
        self._git(["merge", "--no-ff", branch_name, "-m", f"Merge PR from {branch_name}"])
        return {"merged": branch_name, "target": "main"}


sandbox_manager = SandboxGitManager()


def register_sandbox_tools(registry) -> None:
    registry.register("read_app_logs", sandbox_manager.read_logs)
    registry.register("query_collectflow_db", sandbox_manager.query_db)
    registry.register("read_sandbox_code", sandbox_manager.read_code)
    registry.register("check_dialer_compliance", sandbox_manager.check_dialer_compliance)
    registry.register("sandbox_create_branch_and_patch", sandbox_manager.create_branch_and_patch)
    registry.register("sandbox_run_pytest", sandbox_manager.run_pytest)
    registry.register("sandbox_rollback_branch", sandbox_manager.rollback_branch)
