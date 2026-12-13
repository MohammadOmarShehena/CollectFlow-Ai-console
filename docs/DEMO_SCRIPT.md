# Short Demonstration Video Script (~4 Minutes)

1. **0:00–0:35 — Architecture & Problem Framing**:
   - Show the 5-tab console and explain how dynamic cognitive loops sit inside deterministic RBAC, claim-locking, and Git sandbox guardrails.
2. **0:35–1:25 — Scenario 1 (Ambiguous Bug -> Autonomous Fix -> Post-Merge Verification)**:
   - As `ops_asha`, click **S1: Dashboard Bug** (*"The collection dashboard is showing incorrect numbers."*).
   - Switch to **Case Brain** to show DB/log reproduction (`₹365,000` vs `₹320,000` settled).
   - Switch to **Engineering Sandbox & PRs** -> inspect `git diff` + passing `pytest` -> switch persona to `eng_rohan` -> click **Approve & Merge to Main** -> show automated post-delivery ledger verification + requester closure!
3. **1:25–2:05 — Scenario 3 (Incorrect Initial Classification)**:
   - Submit **S3: 7 PM Call Block** -> show Classification Revision history flipping from `bug` -> `intentional_behavior` citing `POLICY-TRAI-07` and flagging `LEGACY-2023-CALLING-SOP` as deprecated.
4. **2:05–3:05 — Scenarios 2 & 4 (Ambiguous Requirement + Stakeholder Conflict Preservation)**:
   - Submit **S2: AI Productivity** -> show the agent challenging assumptions with real `112s` wrap-up data before generating PRD.
   - Submit **S4: Retry Policy PRD**, lock `REQ-RETRY-01` as `pm_vikram`, switch persona to `head_neha`, send contradictory *"15 minutes / 10 attempts"*.
   - Open **PRD Studio & Conflicts** -> show original locked claim preserved intact, `ConflictRecord` opened, and arbitrate via **Keep Existing** or **Merge**.
5. **3:05–3:45 — Scenario 5 (Failed Fix Rollback) & AI Evaluation Suite**:
   - Submit **S5: Report Export Bug** -> show `pytest` failure on vault `integrity_checksum`, clean rollback to `main`, and complete **Escalation Dossier**.
   - Open **Knowledge, Learning & Evals** -> click **Run 12-Case Eval Suite** -> show 12/12 passing benchmarks + latency/cost telemetry.
