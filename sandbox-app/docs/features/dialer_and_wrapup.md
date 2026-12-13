# Dialer & Agent Wrap-Up Capabilities

- **Current State**: Agents use the CollectFlow Web Dialer to call borrowers and manually type call disposition summaries into the CRM after hanging up.
- **Observed Telemetry**: Average call duration is ~185 seconds; average post-call manual wrap-up takes ~112 seconds (~42% of total handle time).
- **Existing Integrations**: Call audio recordings are stored in S3; disposition dropdown supports 14 standard codes (`PROMISE_TO_PAY`, `CALLBACK_REQUESTED`, `DISPUTE`, etc.).
- **Dependencies**: Any automated wrap-up assistant must preserve manual agent review before saving to immutable compliance logs.
