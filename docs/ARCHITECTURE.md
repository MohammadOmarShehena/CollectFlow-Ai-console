# Architecture & Design Documentation

## 1. System Philosophy & First Principles

This platform is architected around a strict separation between **probabilistic cognitive reasoning** and **deterministic governance, state, and safety guarantees**:

- **Dynamic Cognitive Core**: Understands ambiguous natural-language requests, maintains a live belief state, verifies telemetry silently before asking users redundant questions, revises classifications when evidence shifts, challenges flawed assumptions, and generates sandbox fixes or PRDs.
- **Deterministic Control & Safety Plane**: Enforces server-side RBAC, masks PII by role, locks agreed PRD claims against silent overwrites, isolates code mutations to sandbox Git branches, bounds token/step budgets, and records an append-only audit trail.

---

## 2. System Topology

```mermaid
flowchart TD
    UI["CollectFlow AI Console (React + TypeScript)"] --> Gateway["FastAPI Control Plane + RBAC Middleware"]
    Gateway --> Orchestrator["Dynamic Policy Orchestrator"]

    subgraph Cognitive ["Cognitive Core"]
        Orchestrator --> Intake["Belief-State Intake & Gap Analyzer"]
        Orchestrator --> Classifier["Evidence Classifier & Reclassifier"]
        Orchestrator --> Investigator["Hypothesis Bug Investigator"]
        Orchestrator --> PMEngine["Claim-Locked PRD & Conflict Engine"]
    end

    subgraph Governance ["Governance, Ownership & Memory"]
        Ownership["Ownership Worker (APScheduler)"]
        Audit["AuditEvent & TelemetrySpan Ledger"]
        KB["Hybrid Knowledge Store (Authority Tiers 1-5)"]
        Evals["12-Case AI Eval Harness"]
    end

    subgraph Execution ["Authorized Tool & Sandbox Layer"]
        ToolReg["RBAC-Scoped ToolRegistry"]
        ReadTools["Read-Only Diagnostics (Logs, DB, Code, Compliance)"]
        WriteSandbox["Sandbox Git & Pytest Tools (Branch/Patch/Rollback)"]
    end

    subgraph Sandbox ["CollectFlow Target App (Isolated Git Workspace)"]
        AppCode["collections_service, dialer_service, reports_service, whatsapp_service"]
        AppDB["CollectFlow SQLite DB & Structured Logs"]
        AppTests["Pytest Suite (Unit + Regression)"]
    end

    Cognitive --> ToolReg
    Cognitive --> KB
    Cognitive --> Audit
    Ownership --> Orchestrator
    ReadTools --> AppDB
    ReadTools --> AppCode
    WriteSandbox --> AppCode
    WriteSandbox --> AppTests
```

---

## 3. Core Data Model & Persistent State

```mermaid
erDiagram
    CASE ||--o{ CONVERSATION_THREAD : has
    CASE ||--o{ CLASSIFICATION_REVISION : tracks
    CASE ||--o| PRD_DOCUMENT : owns
    CASE ||--o{ INVESTIGATION_RUN : runs
    CASE ||--o{ TICKET : spawns
    CASE ||--o{ AUDIT_EVENT : logs
    CONVERSATION_THREAD ||--o{ MESSAGE : contains
    PRD_DOCUMENT ||--o{ PRD_CLAIM : decomposes_into
    PRD_DOCUMENT ||--o{ CONFLICT_RECORD : detects
    INVESTIGATION_RUN ||--o| PULL_REQUEST : opens
    KNOWLEDGE_ITEM ||--o{ FEEDBACK_CORRECTION : refined_by
```

- **`Case` (`backend/app/models.py`)**: Stores workflow `status`, `current_category`, `classification_confidence`, `belief_state_json` (`known_facts`, `open_unknowns`, `assumptions_detected`), cumulative `tokens_used`, `cost_usd`, and `duplicate_of_case_id`.
- **`ClassificationRevision`**: Append-only classification history enabling full auditability when new tool evidence flips an initial triage decision (e.g., `bug` → `intentional_behavior`).
- **`PRDDocument`, `PRDClaim` & `ConflictRecord`**: Decomposes PRDs into atomic claim records (`proposed | agreed | locked | conflicted | superseded`) so contradictory stakeholder inputs cannot silently overwrite agreed requirements.
- **`InvestigationRun` & `PullRequest`**: Captures repro evidence, ranked hypotheses, sandbox Git branch name, unified diff, `pytest` output, retry attempts, and complete Escalation Dossiers on failure.
- **`AuditEvent` & `TelemetrySpan`**: Tracks every tool invocation, RBAC denial, conflict arbitration, and LLM call (`provider`, `model`, `tier`, `input_tokens`, `output_tokens`, `cost_usd`, `latency_ms`).

---

## 4. Core Autonomous Workflows

### 4.1 Dynamic Intake & Reclassification (`intake.py`, `classifier.py`)
1. Parses user message + prior conversation turns + Knowledge Base hits into `CaseBeliefState`.
2. Selects the highest-leverage next action (`investigate_silently`, `challenge_assumption`, `ask_clarification`, `proceed_bug`, or `proceed_prd`) rather than executing a rigid questionnaire.
3. Checks cosine similarity across existing cases to link semantic duplicates automatically.

### 4.2 Autonomous Bug Resolution & Safe Escalation (`bug_investigator.py`)
```mermaid
flowchart TD
    Start["Bug / Ops Report"] --> Gather["Read-Only Tool Gathering (Logs, DB, Code)"]
    Gather --> CheckPolicy{"Intentional Policy / Compliance Guard?"}
    CheckPolicy -- Yes --> Reclassify["Reclassify -> intentional_behavior (No Code Edit)"]
    CheckPolicy -- No --> Branch["Create Isolated Branch ai-fix/<case>"]
    Branch --> Patch["Apply Minimal Fix + Regression Test"]
    Patch --> Pytest["Run pytest in Sandbox"]
    Pytest -- Pass --> PR["Open PullRequest + Engineer ApprovalGate"]
    Pytest -- Fail --> Retry{"Attempts < max_patch_attempts?"}
    Retry -- Yes --> Patch
    Retry -- No --> Rollback["Rollback Branch Cleanly -> Escalation Dossier + Ticket"]
```

### 4.3 Claim-Locked PRD & Stakeholder Conflict Arbitration (`prd_engine.py`)
- Incoming stakeholder messages are checked semantically against all `agreed` and `locked` `PRDClaim` rows before any mutation.
- On contradiction, the engine preserves the locked statement verbatim, creates a `ConflictRecord` (cross-checking regulatory rules such as `POLICY-TRAI-07`), pauses PRD progression, blocks downstream engineering tickets, and opens a Product Manager arbitration gate (`keep_existing`, `merge`, or `replace`).

### 4.4 Ownership, Follow-ups & Closed-Loop Verification (`ownership.py`)
```mermaid
stateDiagram-v2
    [*] --> intake
    intake --> investigating
    investigating --> pr_review: Sandbox pytest passes
    investigating --> escalated: Test fail / budget hit
    intake --> awaiting_approval: PRD generated
    awaiting_approval --> conflict_paused: Contradiction detected
    conflict_paused --> awaiting_approval: Human arbitrates
    awaiting_approval --> in_engineering: PRD approved -> tickets
    pr_review --> verifying_resolution: Engineer merges PR
    in_engineering --> verifying_resolution: All tickets done
    verifying_resolution --> closed: Automated check + requester confirm
    verifying_resolution --> reopened: Regression / failed validation
```

---

## 5. Knowledge Precedence & Continuous Learning (`knowledge/store.py`)

Retrieval combines token/n-gram cosine similarity and tag matching weighted by a **5-tier Authority Precedence Hierarchy**:
1. **Tier 1**: Live Codebase & Runtime Config
2. **Tier 2**: Active Business & Compliance Policies (`POLICY-TRAI-07`, `SPEC-DATA-RECONCILIATION`)
3. **Tier 3**: Approved / Locked PRD Decisions
4. **Tier 4**: Historical Resolved Bugs & Human Feedback Lessons (`FeedbackCorrection`)
5. **Tier 5**: Deprecated / Unverified Docs (`LEGACY-2023-CALLING-SOP`, explicitly surfaced with deprecation warnings)

When engineers reject a PR, PMs override a classification, or requesters reopen an unsuccessful resolution, `record_feedback_lesson()` converts the correction into a searchable `feedback_lesson` item.

---

## 6. RBAC, Security & Cost/Latency Controls

| Role | Allowed Capabilities | Blocked Actions / Redactions |
| :--- | :--- | :--- |
| `ops_reporter` | Create cases, comment, confirm/reopen resolution, read sanitized views | Blocked from PR merge, PRD claim lock, raw DB dumps; `CUST-###` and phones redacted |
| `product_manager` | Lock PRD claims, arbitrate conflicts, approve PRDs, create/update tickets | Blocked from merging code PRs |
| `engineer` | Inspect raw logs/repro traces, review/merge/reject PRs, run evals | Cannot override compliance policies |
| `compliance_admin` | Resolve knowledge conflicts, manage policies, full audit visibility | Direct prod DB mutation blocked at ToolRegistry |

- **Prohibited Production Writes**: `ToolRegistry` unconditionally denies `prod_db_write` and `prod_disable_compliance`.
- **Latency & Cost Awareness**: `ModelRouter` (`backend/app/llm/router.py`) routes lightweight triage/classification to the **fast tier** (`gemini-3.5-flash-lite`, `thinkingBudget=256`) and complex patching/PRD/conflict analysis to the **reasoning tier** (`gemini-3.5-flash`, `thinkingBudget=1024`), bounded by a per-case token budget (`CASE_TOKEN_BUDGET=60000`) and max retry limits (`MAX_PATCH_ATTEMPTS=2`).
