# Security and threat model

LedgerGate complements, never bypasses, ERPNext RBAC. It uses fixed routes and typed schemas, not arbitrary SQL or caller-controlled credentials. Separate runtime identities and transport tokens are necessary. Draft service must not possess operator credentials. Do not install a shell or privileged host credentials into finance agent contexts.

| Threat | Control | Residual risk |
|---|---|---|
| Prompt injection or overprivileged agent | Dedicated tool schemas, explicit operation types, separate draft/operator endpoints | A leaked operator bearer bypasses broker review |
| Replayed requests | SQLite unique source ID, canonical payload hash, exclusive write claim | Different source IDs can bypass semantic matching unless domain duplicate checks catch them |
| Duplicate invoice | Stable ERP reference marker and supplier invoice duplicate check | Configure unique custom reference field for stronger cross-service enforcement; concurrent external clients are not locked |
| Changed invoice after review | Frozen full-document hash and revision, re-read before operation | External ERP writes can race separate HTTP requests; server-side atomic CAS/Workflow is recommended |
| Uncertain network result | No automatic retry for mutations; UNKNOWN quarantine | Requires manual reconciliation |
| Stolen PDF/PII | Private state directory, authenticated resource, no public artifact URLs, visible draft watermark | Authorized finance clients can read data; protect backups and logs |
| SSRF | Fixed HTTPS ERP origin, no redirects, fixed route names, validated path segments | Administrator controls configured ERP origin |
| Host/Origin attacks | Bearer auth, strict allowed hosts, browser origin rejected | TLS and network ingress enforcement are operator responsibility |
| Cross-company access | Fixed company filter and document checks; ERP User Permissions | Party master data is global; single-company supported |
| Tax/compliance error | Expected totals and explicit tax basis, reviewed submission | No automatic VAT law determination or e-invoice compliance certification |

All privileged operations require a frozen proposal and trusted operator execution. The optional broker mode delegates actual human authentication/approval to the configured external system. It is not proof of human identity. The journal is durable but not tamper-proof against filesystem administrators. Use externally retained audit logs for regulated environments.

Financial data must not be sent to telemetry, public issues or synthetic test fixtures. No production credentials in examples, screenshots, CI or Git. Do not expose default local services to the public internet.

This alpha is not a bank or payments processor, not tax advice, and not a guarantee of regulatory compliance. LedgerGate uses existing ERPNext validation and does not guarantee atomic transactions across remote systems.
