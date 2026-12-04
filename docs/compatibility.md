# Compatibility and verification

- API adapter: ERPNext/Frappe REST API v1 and specific documented RPCs.
- Actual read-only integration: ERPNext/Frappe 17 development instance; Company, Customer, Sales Invoice list/read, expected total validation, native PDF and General Ledger / Trial Balance / Profit and Loss / Balance Sheet reports passed. No identifying data is included in this repository.
- Fixture tests: synthetic in-memory ERP backend, actual MCP SDK ASGI Streamable HTTP transport and authentication. Includes exact single-payment bank reconciliation and SMTP acceptance simulation.
- Not yet certified: live Customer/Address/Invoice draft creation, draft role negative authorization, submit/cancel/delete, SMTP delivery, real bank allocation, actual Paperclip approval execution, version matrix for ERPNext 15/16/17.
- ERPNext compatibility depends on configured fields, custom reference field, tax templates, print format, roles and document naming conventions. An ERPNext staging acceptance checklist must precede production writes.

Native source endpoints inspected: frappe.client.submit/cancel; frappe.utils.print_format.download_pdf; frappe.desk.query_report.run; ERPNext bank_reconciliation_tool.reconcile_vouchers. See [Frappe REST API](https://docs.frappe.io/framework/user/en/guides/integration/rest_api), [Bank Reconciliation](https://docs.frappe.io/erpnext/bank-reconciliation), and [MCP SDK](https://github.com/modelcontextprotocol/python-sdk).

Known alpha limitations: serialized single-company writes; exact one-payment bank matching only; journal submission of an existing draft (not journal creation); no automated tax classification, payment initiation or electronic invoice transmission; not tamper-evident audit storage; no automatic crashed-claim recovery; no transactional CAS across independent ERP REST calls; generic MCP clients may not display PDF resources inline.
