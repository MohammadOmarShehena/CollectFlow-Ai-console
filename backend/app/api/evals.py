"""AI Evaluation API routes."""
from __future__ import annotations

import json
from pathlib import Path
from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.config import ROOT_DIR
from app.database import get_db
from app.rbac import check_permission

router = APIRouter(prefix="/api/evals", tags=["evals"])


@router.post("/run")
def run_eval_suite(actor_role: str = "engineer"):
    check_permission(actor_role, "eval:run")
    from evals.runner import run_all_evals
    return run_all_evals()


@router.get("/latest")
def get_latest_evals(db: Session = Depends(get_db)):
    latest_path = Path(ROOT_DIR) / "evals" / "results" / "latest.json"
    if not latest_path.exists():
        return {"ran": False, "summary": None, "results": []}
    return {"ran": True, **json.loads(latest_path.read_text(encoding="utf-8"))}
