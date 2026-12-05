# LedgerGate Print

Optional standalone read-only ERP export connector, for Paperclip or any MCP client.
It does not issue invoices, determine tax, perform signatures, or send documents.

## Configure

1. Use a dedicated ERPNext API user restricted to reading the intended company's invoices, print formats and required linked records. Verify effective role and company permissions. Do not reuse the accounting/operator identity.
2. Copy .env.print.example to .env.print; use a private secure editor and chmod 600. Configure ERP_READ_USER/KEY/SECRET, a separate random MCP_PRINT_TOKEN (at least 32 characters), the approved company, and the Print Format name plus an operator-maintained version. Increment ERP_PRINT_FORMAT_REVISION when template or associated assets change. Do not put keys in a repository or agent context.
3. Start only the Print service:
   ```bash
   docker compose --profile print up -d --no-deps print
   curl -fsS http://127.0.0.1:8082/health
   ```
   The dedicated volume is separate from the finance journal. Loopback is intentional.
   For remote Paperclip, use a private HTTPS ingress with network restrictions and explicit MCP_ALLOWED_HOSTS. Do not expose an unauthenticated public endpoint.
4. In Paperclip register a dedicated Streamable HTTP MCP connector, LedgerGate Print, with the separate bearer stored in its secret facility. Scope only the required tools and authorized employees. ERP itself remains read-only. Creating a private local artifact is annotated as a non-destructive write; use the organization's supported policy rather than weakening approval checks.

## MCP flow

- get_submitted_invoice_revision(doctype, name) returns source identity and revision.
- export_submitted_invoice_pdf(doctype, name, expected_revision) returns private artifact ID, URI, source fields, page count, hash and receipt.
- resources/read on ledgergate://print/<artifact_id> returns the exact PDF bytes. Never send the bytes to the model unnecessarily. An authorized host-side adapter can fetch them for a preview or archive.

Repeat export reuses the exact frozen PDF for the same source snapshot and configured format revision. The source must still be a submitted document. An intervening invoice change rejects the first export. Do not treat the archive as a current ERP status check; subsequent cancellation or payment is an independent ERP event. A new approved format revision creates a new artifact; original bytes remain unchanged.

Private artifacts are stored under submitted-exports/<artifact_id> as document.pdf and receipt.json.
The local archive has a 512 MiB cap; it never silently deletes archived documents. Establish tenant backup/retention policy before production use.

## Security / acceptance

A real live read-only export through the MCP server was performed from an existing ERPNext v17 instance: catalog contained exactly two tools, submitted source read, real branded one-page PDF export, identical repeat receipt, and authenticated resource download with SHA256 verification. No ERP mutation, signature, email or customer data is committed. This was an in-process HTTP protocol test, not deployed remote Paperclip acceptance.

Before production, verify HTTPS, host allowlist, separate volume ownership, connector health and actual assigned-tool discovery, authenticated owner PDF download/preview, resource access and stable retention. Paperclip may expose tools without MCP resources; do not assume resource URI alone is a browser-download URL. Add a scoped attachment/preview adapter if necessary. Only authorized human users may access archived documents. Do not publish a public PDF URL.

The archive integrity check is a local corruption detection mechanism, not a cryptographic signature or independent proof of tax compliance. The template revision is operator-maintained, not a verified hash of all ERP dependencies. Rendering an already submitted record does not establish that it meets statutory requirements.
