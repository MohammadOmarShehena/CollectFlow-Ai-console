# Collection Data Reconciliation Specification

- **Status**: ACTIVE
- **Owner**: Finance & Data Engineering

## Metric Definitions
1. **`total_collected_inr`**: Sum of `amount_inr` strictly for transactions where `status = 'settled'`.
   - `reversed` (chargebacks/refunds) and `pending` transactions MUST NEVER be included in `total_collected_inr`.
2. **`reversed_amount_inr`**: Reported separately as an audit metric.
3. **Settlement Payout**: `net_payout_inr = gross_inr - total_fees_inr` using exact decimal arithmetic (`ROUND_HALF_UP`).
