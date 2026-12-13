# Architecture & Design Documentation

## 1. System Overview

The platform separates **probabilistic cognitive reasoning** from **deterministic governance & state enforcement**:

1. **Control Plane (`backend/app/api/`, `rbac.py`, `database.py`)**: FastAPI REST surface with server-side RBAC (`ops_reporter`, `product_manager`, `engineer`, `compliance_admin`), role-based PII masking, and ACID persistence via SQLAlchemy 2.0 (SQLite WAL locally, PostgreSQL + `pgvector` in Docker).
2. **Cognitive Core (`backend/app/agents/`)**:
   - `intake.py`: Maintains a structured `CaseBeliefState` (`known_facts`, `open_unknowns`, `assumptions_detected`) and selects the next action dynamically (`investigate_silently`, `challenge_assumption`, `ask_clarification`, `proceed_bug`, `proceed_prd`) rather than walking a hardcoded questionnaire.
   - `classifier.py`: Scores candidate categories (`bug`, `new_feature`, `enhancement`, `config_or_ops`, `duplicate`, `intentional_behavior`), checks semantic similarity against existing cases, and records append-only `ClassificationRevision` rows whenever new evidence flips the diagnosis.
   - `bug_investigator.py`: Runs read-only diagnostics (`read_app_logs`, `query_collectflow_db`, `read_sandbox_code`, `check_dialer_compliance`) through `ToolRegistry`, patches an isolated Git branch (`ai-fix/<case>`), executes `pytest`, and either opens a `PullRequest` for human engineer merge or rolls back cleanly and emits an **Escalation Dossier** when tests fail or retry budgets exhaust.
   - `prd_engine.py`: Stores PRDs as atomic `PRDClaim` records. Incoming stakeholder messages pass through semantic contradiction checking against `agreed`/`locked` claims before any update occurs, creating `ConflictRecord`s and blocking downstream tickets until human arbitration.
   - `ownership.py`: Background APScheduler job + on-demand sweep that detects ticket blockers, sends SLA-aware follow-up nudges, runs automated post-delivery checks against CollectFlow after merge/completion, and auto-reopens cases when resolution fails.
3. **Knowledge & Continuous Learning (`backend/app/knowledge/store.py`)**: Hybrid search weighted by a 5-level Authority Precedence Hierarchy (Code/Runtime > Active Policy Docs > Locked PRD Claims > Resolved Bugs/Human Feedback > Unverified/Deprecated Docs), explicitly surfacing deprecation warnings (e.g., `LEGACY-2023-CALLING-SOP` superseded by `POLICY-TRAI-07`).

## 2. Safety & Observability Guarantees

- **Zero Unauthorized Production Writes**: `ToolRegistry` denies `prod_db_write` and `prod_disable_compliance` unconditionally; sandbox mutations happen strictly on isolated branches inside `data/sandbox_repo/`, and merging to `main` requires an `engineer` approval via `POST /api/prs/{id}/review`.
- **Full Auditability & Telemetry**: Every tool invocation, RBAC denial, classification shift, PRD lock/conflict, PR decision, and LLM call (provider, tier, tokens, cost USD, latency ms) is persisted in `audit_events` and `telemetry_spans`.
