# Ecosystem comparison

Research snapshot: 2026-12-04. This is a feature/design comparison, not a performance benchmark or independent security audit. Sources are project repositories and official documentation. Features marked "not verified" may exist; absence is not asserted.

| Solution | Strength | Fit for LedgerGate |
|---|---|---|
| [Frappe built-in MCP](https://docs.frappe.io/framework/guides-integration/mcp) (Frappe MIT) | Native REST v2 permission-aware document/RPC tools, schema discovery | Keep for general ERP work; LedgerGate adds finance-oriented semantics and persistent operation journal |
| [Frappe Assistant Core](https://github.com/buildswithpaul/Frappe_Assistant_Core) (AGPL-3.0) | Frappe-integrated assistant and tool management | Strong native integration; external Paperclip approval behavior not verified |
| [Cec1c ERPNext-MCP](https://github.com/Cec1c/ERPNext-MCP) | Safe Mode, immutable plans, sensitive-operation confirmation, full API results | Closest design reference; a user-provided approval text is not independent human identity proof. License not identified by GitHub at research time; no code copied |
| [Casys-AI mcp-erpnext](https://github.com/Casys-AI/mcp-erpnext) (MIT) | Rich ERP tools, workflows and interactive viewers | Complementary; reference tool UX and breadth |
| [hvgllc hvgerp-mcp](https://github.com/hvgllc/hvgerp-mcp) (MIT) | ERP-oriented MCP tools and financial workflows | Review for business-domain coverage |
| LedgerGate (Apache-2.0) | Explicit domain schemas, durable idempotency, draft/operator separation, frozen payload, PDF, private deployment | Focused on governed execution; live writes, actual Paperclip approval and broad version compatibility remain to be accepted |

## Differentiation

We intentionally do not compete on the number of generic CRUD tools. The design goal is to make common financial operations routine while keeping final commitments separately controlled. A dedicated draft-only ERP identity, deterministic checks and an isolated operator channel are complementary to client-side approval.

No claims that competing tools lack a capability unless their documentation explicitly says so. No benchmark or production certification is claimed. We reuse upstream API contracts and official libraries; no third-party implementation code has been incorporated. If future contributions reuse MIT code, preserve required copyright/license notices; AGPL code must be evaluated for license compatibility before reuse; unlicensed source must not be copied.
