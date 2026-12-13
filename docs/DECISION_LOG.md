# Engineering Decision Log

Per Section 6 of the assignment, this log documents the key architectural approaches considered, rejected, and implemented.

## Decision 1: Custom Async Policy Loop vs. Heavy Agent Frameworks (LangGraph / CrewAI)
- **Considered**: Building multi-agent graphs in LangGraph or CrewAI.
- **Rejected**: Framework abstractions obscure control flow, complicate live workflow modification during interactive review, and add dependency friction on Python 3.14.
- **Implemented**: Clean, explicit Python modules (`intake.py`, `classifier.py`, `bug_investigator.py`, `prd_engine.py`, `orchestrator.py`) backed by typed Pydantic schemas and database state.
- **Trade-off**: Slightly more boilerplate for retry/routing plumbing, in exchange for 100% inspectable execution and effortless live modification.

## Decision 2: Atomic `PRDClaim` Rows vs. Monolithic Markdown PRD Blobs
- **Considered**: Letting the LLM rewrite a single Markdown PRD document on every stakeholder turn.
- **Rejected**: Monolithic rewriting inevitably causes silent overwrites or drift on previously agreed requirements when Stakeholder B contradicts Stakeholder A.
- **Implemented**: `PRDDocument` owns atomic `PRDClaim` rows (`proposed | agreed | locked | conflicted | superseded`) and a `ConflictRecord` table. Contradictions freeze updates, preserve the locked text verbatim, block downstream tickets, and require human arbitration.
- **Trade-off**: More relational schema complexity, but mathematically guarantees zero silent overwrites.

## Decision 3: Isolated Copy-on-Init Sandbox Workspace (`data/sandbox_repo`) vs. Nested `.git` Submodule
- **Considered**: Running `git branch` directly inside `sandbox-app/.git`.
- **Rejected**: Nested `.git` directories inside a parent Git repository create broken submodule gitlinks when pushing/cloning the main repository, and leave dirty test branches in the submitted source tree.
- **Implemented**: `sandbox-app/` source files stay cleanly tracked in the main repository; `SandboxGitManager` initializes an isolated Git repo under `data/sandbox_repo/` on startup for safe branching, diffing, `pytest` runs, merges, and rollbacks.

## Decision 4: Tiered LLM Router with Deterministic Offline Fallback
- **Considered**: Hardcoding a single frontier model (e.g., GPT-4o or Gemini Pro) for all calls.
- **Rejected**: Unnecessary latency/cost on lightweight tasks (intake extraction, classification) and impossible to run automated CI/evals without live API credits.
- **Implemented**: `ModelRouter` separates `fast` vs `reasoning` tiers across Gemini/OpenAI/Anthropic REST APIs, tracks per-case token budgets and USD cost, and cleanly falls back to `deterministic_fallback` (explicitly tagged in `telemetry_spans`) when no API key is configured.

## Decision 5: Dual Database Compatibility (SQLite WAL Locally + PostgreSQL/pgvector in Docker)
- **Considered**: Requiring Docker + Postgres exclusively.
- **Rejected**: Prevents quick local evaluation on environments without Docker Desktop running.
- **Implemented**: SQLAlchemy 2.0 schema compatible with both local SQLite WAL and `docker-compose.yml` PostgreSQL + `pgvector`.
