# Required production acceptance

Run in a disposable ERPNext test company with its own API identities, synthetic parties, items, accounts, tax templates, and SMTP sink. Never run these write tests in a live company.

| Scenario | Required evidence |
|---|---|
| Identity preflight | Draft and operator authenticated identities differ; no System Manager; company restrictions verified |
| Negative RBAC | Draft account cannot submit/cancel/delete any financial document or create users/roles through ERPNext itself |
| Party master data | Customer/Supplier create/update; exact tax ID/name duplicate rejected; linked billing address and contact read-back |
| Invoice draft | Sales/Purchase draft correct party, currency, conversion rate, lines, totals, dates, tax template and docstatus=0 |
| Idempotency | Repeat identical source produces same document; changed payload rejects; concurrent call creates one document |
| Draft update | Stale modified or wrong party/company rejected; updated amount and child rows read back |
| PDF | Branded native print format works; draft watermark visible on each page; private MCP resource rejects wrong token |
| Approval | Frozen proposal remains unsubmitted until authorized; wrong hash, expired and modified document reject |
| Operator | Separate bearer; actual Paperclip Ask first blocks unauthenticated/unapproved calls; only approved exact arguments execute once |
| Submit | ERP docstatus=1 and totals/GL verified; not merely HTTP success |
| Cancel | Explicit reviewed request; docstatus=2 and ledger reversal verified |
| Payment | Draft amounts, accounts, direction, FX and references correct; no bank transfer initiated |
| Journal | Existing balanced journal only; submit after human review |
| Bank reconciliation | Exact single voucher account/currency/direction/amount; read back allocated amount and no duplicate clearing |
| Email | SMTP sandbox sink only, frozen approved PDF hash, one allowed recipient, SMTP acceptance not delivery proof |
| Unknown outcome | Simulate dropped response after ERP write; quarantine and reconcile rather than retry |
| Recovery | Restart preserves SQLite, approved payload and artifact; consistent backup and restore |
| Deployment | Non-root container, no Docker socket, no operator secret in draft, TLS, allowed Host, private ingress |

Record versions, test IDs, observed results and unresolved deviations. Validate real tax and accounting treatment with your accountant. No blanket production-ready claim until every applicable scenario is accepted.
