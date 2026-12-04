# Contributing

Use `uv sync --locked --extra test` and `uv run pytest -q`. Add synthetic fixtures and negative authorization cases for new operations. Keep tool schemas narrow, validate amounts as Decimal, do not add arbitrary SQL/RPC passthrough, do not add automatic retries for uncertain writes. Document supported ERPNext versions and actual evidence. Never include real ERP exports, credentials, private hostnames, or customer data. Follow the Apache-2.0 license and preserve third-party notices. New approval modes require a threat model and explicit trust boundary.
