# Known Limitations & Unresolved Problems

1. **Simulated External Connectors (Slack / Jira / GitHub)**:
   - Multi-stakeholder conversations, engineering tickets, and Pull Requests are managed inside the platform's persistent database and local Git sandbox rather than calling live Slack, Jira, or GitHub OAuth APIs. Implementing real connectors is straightforward behind `tools/ticket_tools.py` and `tools/sandbox_tools.py`.

2. **Hybrid Vector Search Implementation in Local Mode**:
   - To run with zero external services on Windows/Python 3.14, local knowledge search uses n-gram/token cosine similarity + authority-tier weighting rather than dense neural embeddings (`pgvector` column). Upgrading to dense embeddings inside `knowledge/store.py` requires calling an embedding endpoint and storing vectors in Postgres `pgvector`.

3. **Process-Level Sandbox Isolation vs. Ephemeral Containers**:
   - `sandbox_run_pytest` executes tests in a subprocess with path-traversal protection inside `data/sandbox_repo/`. In a multi-tenant production deployment, arbitrary AI-generated code patches must run inside ephemeral rootless containers (e.g., gVisor / Firecracker / isolated Docker jobs) with zero network egress.

4. **LLM-as-Judge Eval Coverage When Offline**:
   - Without an external LLM API key configured in `.env`, `ModelRouter` uses the deterministic heuristic engine. While this validates all invariants, state transitions, RBAC, and sandbox Git/pytest mechanics deterministically, live semantic paraphrasing on unseen natural-language phrasing is strongest when `GEMINI_API_KEY`, `OPENAI_API_KEY`, or `ANTHROPIC_API_KEY` is active.

5. **Single-Process APScheduler Ownership Loop**:
   - The background follow-up and post-delivery verification scheduler runs in-process inside FastAPI's lifespan. Scaling to multiple backend replicas would require moving the ownership sweep to a distributed lock or external job queue (e.g., Temporal / Celery / Postgres advisory locks).
