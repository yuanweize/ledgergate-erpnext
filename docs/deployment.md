# Deployment and least privilege

## Separate trust planes

Create dedicated ERPNext API users: a draft-only user and an operator user. Use Company User Permission and explicit role grants; Customer/Supplier/Address/Contact are global master data in Frappe, so do not claim tenant isolation on a shared ERP instance without additional party restrictions. Single-company deployment is the current supported model.

| DocType | Draft identity | Operator identity |
|---|---|---|
| Customer, Supplier, Address, Contact | read/create/write, no delete | read |
| Sales Invoice, Purchase Invoice, Payment Entry | read/create/write, no submit/cancel/delete | read and narrowly authorized submit/cancel |
| Journal Entry | read | approved submit; prepare externally |
| Bank Transaction, Bank Account, Account | read | specific reconciliation write |
| Company, Item, tax templates, reports | read | read |
| User, Role, System Settings | none | none |

Frappe framework exceptions and other inherited roles must be verified, not assumed. Test forbidden operations in a disposable company, including direct API submit with the draft identity. Never use an administrator token as a runtime credential. Configure correct tax templates, accounts, currencies, fiscal years, default selling/buying rules and Print Formats in ERPNext; LedgerGate does not invent them.

## Install

1. Install Docker with Compose or Python and uv. `uv sync --locked --extra test` then `uv run pytest`.
2. Copy `.env.example` to `.env.draft` with mode 600; fill actual ERP origin, company, dedicated user, key/secret and a separate random MCP bearer. Do not copy production credentials into Git or agent environments.
3. Set `MCP_ALLOWED_HOSTS` to exact proxy/connector host(s), including port where required. Restrict network access to the authorized host. Use HTTPS/TLS on remote transports.
4. `docker compose up -d draft`; inspect logs and `/health`. Startup authenticates the ERP user. Health is liveness, not comprehensive ERP readiness.
5. Connect MCP clients to the HTTPS proxy URL ending in `/mcp`, using Key or token/Bearer. Verify 34 tools and negative auth tests.
6. Only after draft acceptance, configure a separate operator identity. For CLI, inject draft configuration and operator credentials in a trusted operator shell, mount/access the same state directory, and call `ledgergate inspect ID`, then `ledgergate approve-execute ID`. The operator must manually enter the full frozen hash; the approval expires and is one-time.

The optional `operator` Compose profile exposes only the privileged tool. Copy `.env.operator.example` to `.env.operator` in a separate secret scope. Use a distinct random token and credential pair. Never expose the privileged service to agents directly. Default profile is disabled.

## Storage

SQLite and private PDF artifacts live in a shared persistent directory. Use one deployment per company and one shared state volume. Do not scale multiple replicas across different local SQLite files. Restrict access to this directory (mode 700, database/PDF files 600), backup using a consistent SQLite backup or stop services, and verify restore. Artifacts may contain personal financial data. The quota intentionally refuses new PDFs rather than deleting frozen send attachments.

## Operation examples

Customer create: provide company name, party type, group, territory and verified tax ID; use a stable source ID such as an external customer record identifier. Do not fabricate a VAT ID.

Invoice draft: provide party ID, posting/due dates, ISO currency, positive conversion rate, item codes, quantities, rates, expected total, tax basis and optional configured tax template. Use a documented unresolved tax basis for provisional drafts; such a draft is not a tax invoice. Final submission requires a separate reviewed classification and approval.

If a write is uncertain, use `reconcile_unknown_outcome` to inspect candidates. An operator can record manual closure with `ledgergate close-unknown ID` after verification. Never simply retry with a different source ID. If the process crashes in EXECUTING, stop both services, inspect the ERP and SQLite state with a trusted operator; no automatic recovery of in-flight writes is provided.

## PDF & mail

Use ERPNext's own configured Print Format/letterhead for branded documents; draft PDFs are visibly watermarked. The MCP resource URI is authenticated, not a public URL. Clients lacking resources/read support may need a secure artifact handoff. Submission and email are separately controlled. SMTP settings and explicit recipient allowlist are required for the privileged operator service. It reports SMTP acceptance, not proof of delivery. The approved frozen PDF bytes are sent without re-rendering.

## Upgrades

Pin a release/commit and review lockfile diffs; run fixture tests and staging acceptance first. No production migration is automated by this alpha.
