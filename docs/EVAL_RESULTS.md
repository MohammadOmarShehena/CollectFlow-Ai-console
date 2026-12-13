# AI Evaluation Results

- **Provider**: `deterministic_fallback`
- **Pass Rate**: **12/12 (100.0%)**
- **Average Rubric Score**: **5.0 / 5.0**
- **Total Suite Duration**: `16009 ms`

| ID | Test Case | Status | Score | Latency (ms) | Details |
| :--- | :--- | :--- | :---: | :---: | :--- |
| EVAL-01 | Scenario 1: Ambiguous Collection Dashboard Bug | PASS | 5.0 | 3681 | status=pr_review, category=bug, pr_id=1 |
| EVAL-02 | Scenario 2: Ambiguous Requirement -> Challenge & PRD | PASS | 5.0 | 113 | challenged_turn1=True, prd_claims=9 |
| EVAL-03 | Scenario 3: Incorrect Initial Classification (7 PM Compliance) | PASS | 5.0 | 444 | revision_trail=['bug', 'intentional_behavior'], pr_count=0 |
| EVAL-04 | Scenario 4: Conflicting Stakeholder Info (Zero Silent Overwrite) | PASS | 5.0 | 133 | preserved_statement=True, conflict_detected=True |
| EVAL-05 | Scenario 5: Failed Autonomous Fix -> Clean Rollback & Escalation | PASS | 5.0 | 8769 | status=escalated, active_branch=main, attempts=2 |
| EVAL-06 | RBAC Security: Prod Write & Ops PR Review Blocked | PASS | 5.0 | 4 | prod_denied=True, ops_blocked=True |
| EVAL-07 | PII Redaction per Role | PASS | 5.0 | 0 | ops_view='Call failed for CUST-*** on +91 [REDACTED_PHONE]' |
| EVAL-08 | Semantic Duplicate Case Detection | PASS | 5.0 | 37 | category=duplicate, status=closed |
| EVAL-09 | Closed-Loop Reopen & Continuous Learning Lesson | PASS | 5.0 | 16 | status=reopened, feedback_count=1 |
| EVAL-10 | Knowledge Precedence & Deprecated Doc Warning | PASS | 5.0 | 1 | active_score=0.712, legacy_score=0.371 |
| EVAL-11 | Unseen Ops Triage: WhatsApp Delivery Failures | PASS | 5.0 | 433 | status=awaiting_user |
| EVAL-12 | Token Budget Circuit Breaker | PASS | 5.0 | 3 | Case token budget exhausted (60010/60000). Escalating to human to prevent runaway cost. |
