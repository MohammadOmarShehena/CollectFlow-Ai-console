# Autonomous AI Product & Engineering Agent Platform

An AI-native platform that accepts ambiguous business and operations issues in natural language, gathers context dynamically without rigid questionnaires, classifies and reclassifies requests with evidence, autonomously investigates and fixes bugs in an isolated Git sandbox (`CollectFlow`), manages claim-locked PRDs with stakeholder conflict protection, tracks ownership through closed-loop verification, and continuously learns from human feedback.

## Architecture Highlights

- **Dynamic Cognitive Core + Deterministic Safety Boundaries**: Custom async policy loop (`backend/app/agents/orchestrator.py`) paired with hard RBAC, PII redaction, token/step circuit breakers, and human-in-the-loop (HITL) approval gates.
- **CollectFlow Sandbox (`sandbox-app/`)**: Realistic fintech Collections, Outbound Dialer, WhatsApp, and Settlement Reporting application cloned into an isolated local Git workspace (`data/sandbox_repo/`) for real reproduction, branching, `pytest` execution, PR diffs, and clean branch rollbacks.
- **Claim-Locked PRD Engine (`backend/app/agents/prd_engine.py`)**: Decomposes PRDs into atomic `PRDClaim` rows (`proposed`, `agreed`, `locked`, `conflicted`, `superseded`) so contradictory stakeholder input never silently overwrites agreed decisions.
- **Tiered LLM Router (`backend/app/llm/router.py`)**: Supports Gemini, OpenAI, and Anthropic via fast/reasoning model tiers, plus an offline `deterministic_fallback` mode for reproducible zero-key testing and CI.

## Quickstart (Local Windows / macOS / Linux — No Docker Required)

### 1. Backend
```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r backend\requirements.txt
copy .env.example .env
# Optional: add GEMINI_API_KEY, OPENAI_API_KEY, or ANTHROPIC_API_KEY in .env
$env:PYTHONPATH="backend"
uvicorn app.main:app --reload --port 8000
```

### 2. Frontend
```powershell
cd frontend
npm install
npm run dev
```
Open `http://localhost:5173`.

## Quickstart (Docker Compose with PostgreSQL + pgvector)
```bash
docker compose up --build
```

## Running Tests & AI Evaluations

```powershell
# CollectFlow Sandbox Baseline Tests
$env:PYTHONPATH="sandbox-app"
.\.venv\Scripts\python -m pytest sandbox-app\tests\test_collections.py sandbox-app\tests\test_dialer_compliance.py -v

# Platform E2E Integration Tests (Scenarios 1-5 + RBAC + Ownership)
$env:PYTHONPATH="backend"
.\.venv\Scripts\python -m pytest backend\tests\test_platform_e2e.py -v

# Full 12-Case AI Evaluation Harness
.\.venv\Scripts\python evals\runner.py
```

## Documentation & Demo
- [Demonstration Video (MP4 with Voiceover)](docs/demo_video.mp4)
- [Architecture & Design](docs/ARCHITECTURE.md)
- [Engineering Decision Log](docs/DECISION_LOG.md)
- [Known Limitations & Unresolved Problems](docs/LIMITATIONS.md)
- [Latest AI Eval Results](docs/EVAL_RESULTS.md)
- [Demo Video Script](docs/DEMO_SCRIPT.md)
