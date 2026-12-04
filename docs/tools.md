# Tool catalog

Generated from the running MCP SDK. The routine service exposes 34 tools. The separately enabled privileged service exposes one additional tool.

| Tool | Recommended Paperclip policy | Description |
|---|---|---|
| `find_customer` | Allowed after staging | Find customer. Company-scoped; use stable source IDs for writes. |
| `create_customer` | Allowed after staging | Create customer. Company-scoped; use stable source IDs for writes. |
| `update_customer` | Allowed after staging | Update customer. Company-scoped; use stable source IDs for writes. |
| `find_supplier` | Allowed after staging | Find supplier. Company-scoped; use stable source IDs for writes. |
| `create_supplier` | Allowed after staging | Create supplier. Company-scoped; use stable source IDs for writes. |
| `update_supplier` | Allowed after staging | Update supplier. Company-scoped; use stable source IDs for writes. |
| `create_billing_address` | Allowed after staging | Create billing address. Company-scoped; use stable source IDs for writes. |
| `create_contact` | Allowed after staging | Create contact. Company-scoped; use stable source IDs for writes. |
| `list_invoices` | Allowed after staging | List invoices. Company-scoped; use stable source IDs for writes. |
| `get_invoice` | Allowed after staging | Get invoice. Company-scoped; use stable source IDs for writes. |
| `create_sales_invoice_draft` | Allowed after staging | Create sales invoice draft. Company-scoped; use stable source IDs for writes. |
| `update_sales_invoice_draft` | Allowed after staging | Update sales invoice draft. Company-scoped; use stable source IDs for writes. |
| `create_purchase_invoice_draft` | Allowed after staging | Create purchase invoice draft. Company-scoped; use stable source IDs for writes. |
| `update_purchase_invoice_draft` | Allowed after staging | Update purchase invoice draft. Company-scoped; use stable source IDs for writes. |
| `validate_invoice` | Allowed after staging | Validate invoice. Company-scoped; use stable source IDs for writes. |
| `generate_invoice_pdf` | Allowed after staging | Generate invoice pdf. Company-scoped; use stable source IDs for writes. |
| `submit_sales_invoice` | Allowed (prepare only) | Prepare a frozen sales invoice submission request. No ERP submission until trusted operator approval and execution. |
| `submit_purchase_invoice` | Allowed (prepare only) | Prepare purchase invoice submission; operator execution required. |
| `send_invoice` | Allowed (prepare only) | Prepare sending a submitted sales invoice; operator SMTP execution required. |
| `get_general_ledger` | Allowed after staging | Get general ledger. Company-scoped; use stable source IDs for writes. |
| `get_trial_balance` | Allowed after staging | Get trial balance. Company-scoped; use stable source IDs for writes. |
| `get_profit_and_loss` | Allowed after staging | Get profit and loss. Company-scoped; use stable source IDs for writes. |
| `get_balance_sheet` | Allowed after staging | Get balance sheet. Company-scoped; use stable source IDs for writes. |
| `create_payment_entry_draft` | Allowed after staging | Create payment entry draft. Company-scoped; use stable source IDs for writes. |
| `reconcile_bank_transactions` | Allowed (prepare only) | Find exact single-payment candidates or prepare a frozen bank reconciliation request. Actual allocation requires separate operator approval. |
| `submit_payment_entry` | Allowed (prepare only) | Prepare payment submission; operator execution required. |
| `submit_journal_entry` | Allowed (prepare only) | Prepare balanced journal submission; operator execution required. |
| `cancel_invoice` | Allowed (prepare only) | Prepare cancellation of submitted invoice; operator execution required. |
| `delete_financial_document` | Off | Deletion disabled by default; only drafts may be proposed for operator-approved deletion. |
| `get_proposal_status` | Allowed after staging | Get proposal status. Company-scoped; use stable source IDs for writes. |
| `list_pending_proposals` | Allowed after staging | List pending proposals. Company-scoped; use stable source IDs for writes. |
| `validate_transaction` | Allowed after staging | Validate transaction. Company-scoped; use stable source IDs for writes. |
| `get_execution_receipt` | Allowed after staging | Get execution receipt. Company-scoped; use stable source IDs for writes. |
| `reconcile_unknown_outcome` | Allowed after staging | Reconcile unknown outcome. Company-scoped; use stable source IDs for writes. |

## Privileged service

| Tool | Policy |
|---|---|
| `execute_frozen_operation` | **Ask first, never Always allow** |

The routine tool's success does not prove that a privileged action has executed. Inspect operation state and receipt. Deletion is disabled by default. See [Paperclip integration](paperclip.md).
