# Initial alpha verification

Evidence collected 2026-12-04. All tests are against synthetic data except the separately described read-only ERP smoke checks. No identifying production data is included.

| Check | Result |
|---|---|
| Runtime MCP catalog | 34 routine tools + 1 separately gated operator tool |
| Actual MCP HTTP invocation | All 34 routine tools exercised, including expected default deletion denial |
| Local locked Python 3.14 environment | 27 pytest cases passed |
| Linux Python 3.13 Docker test image | 27 pytest cases passed with no network, capabilities dropped and non-root UID |
| Runtime image | Built successfully |
| Source lint and formatting | Ruff checks passed |
| Dependency lock consistency | uv lock check passed |
| Dependency vulnerability database | pip-audit checked 35 applicable runtime dependencies, no known vulnerabilities reported at that time |
| ERPNext/Frappe 17 development instance | Actual read-only checks: Company, Customer, Sales Invoice list/read, expected total, native PDF, GL, Trial Balance, P&L, Balance Sheet |
| Sensitive data | Independent Git history; source/docs/config scan for known private hostnames, identifiers and common key patterns passed |

Not a security certification. Database vulnerability feeds and pattern scans have limited coverage. Live writes, operator privileges, Paperclip integration and production deployment have not been accepted. See [staging acceptance](staging-acceptance.md). The optional external broker endpoint trusts its separate bearer, not a signed human decision; keep it disabled until the actual approval boundary is verified.
