"""FastAPI application entrypoint, startup initialization, background ownership scheduler, and router mounting."""
from __future__ import annotations

import sys
from contextlib import asynccontextmanager
from pathlib import Path

from apscheduler.schedulers.background import BackgroundScheduler
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app import database
from app.agents.ownership import run_ownership_sweep
from app.api import cases, engineering, evals, knowledge, prds
from app.config import ROOT_DIR, settings
from app.knowledge.store import seed_initial_knowledge
from app.tools.registry import ToolRegistry
from app.tools.sandbox_tools import register_sandbox_tools, sandbox_manager

# Ensure ROOT_DIR is importable for evals package
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))


def build_tool_registry() -> ToolRegistry:
    reg = ToolRegistry()
    register_sandbox_tools(reg)
    return reg


@asynccontextmanager
async def lifespan(app: FastAPI):
    database.init_db()
    sandbox_manager.ensure_initialized()
    with database.SessionLocal() as db:
        seed_initial_knowledge(db)

    registry = build_tool_registry()
    app.state.tool_registry = registry

    scheduler = BackgroundScheduler()
    scheduler.add_job(
        _scheduled_ownership_job,
        "interval",
        seconds=max(10, settings.ownership_poll_interval_seconds),
        args=[registry],
        id="ownership_sweep",
        replace_existing=True,
    )
    scheduler.start()
    try:
        yield
    finally:
        scheduler.shutdown(wait=False)


def _scheduled_ownership_job(registry: ToolRegistry) -> None:
    with database.SessionLocal() as db:
        run_ownership_sweep(db, registry, force_nudge=False)


app = FastAPI(
    title="Autonomous AI Product & Engineering Agent Platform",
    version="1.0.0",
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(cases.router)
app.include_router(prds.router)
app.include_router(engineering.router)
app.include_router(knowledge.router)
app.include_router(evals.router)


@app.get("/health")
def health():
    return {"status": "ok", "sandbox_initialized": Path(settings.sandbox_workspace_path).exists()}
