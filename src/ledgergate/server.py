import asyncio
import hmac
import os
from datetime import date
from decimal import Decimal
from typing import Literal
from uuid import UUID

from mcp.server.fastmcp import FastMCP
from mcp.server.transport_security import TransportSecuritySettings
from mcp.types import ToolAnnotations
from starlette.responses import JSONResponse

from .models import Address, Contact, Invoice, Party, Payment
from .service import Finance
from .store import canonical, digest

InvoiceType = Literal["Sales Invoice", "Purchase Invoice"]
FinancialType = Literal[
    "Sales Invoice", "Purchase Invoice", "Payment Entry", "Journal Entry"
]


def transport_settings():
    return TransportSecuritySettings(
        enable_dns_rebinding_protection=True,
        allowed_hosts=["127.0.0.1:*", "localhost:*", "127.0.0.1", "localhost"]
        + [
            h.strip()
            for h in os.getenv("MCP_ALLOWED_HOSTS", "").split(",")
            if h.strip()
        ],
        allowed_origins=[],
    )


def create_server(f: Finance):
    m = FastMCP(
        "LedgerGate",
        instructions="Routine draft operations use stable source IDs. High-risk tools only prepare frozen requests; a trusted operator executes approved requests. Never claim a proposal is a submitted invoice.",
        stateless_http=True,
        json_response=True,
        max_request_body_size=262144,
        transport_security=transport_settings(),
    )

    def tool(read=False, destructive=False, description=None):
        def register(fn):
            return m.tool(
                description=description
                or (
                    fn.__name__.replace("_", " ").capitalize()
                    + ". Company-scoped; use stable source IDs for writes."
                ),
                annotations=ToolAnnotations(
                    readOnlyHint=read,
                    destructiveHint=destructive,
                    openWorldHint=True,
                    idempotentHint=False,
                ),
            )(fn)

        return register

    @tool(True)
    def find_customer(query: str = "", tax_id: str | None = None):
        return f.party_lookup("Customer", query, tax_id)

    @tool()
    def create_customer(data: Party, source_id: str):
        return f.party("Customer", data, source_id)

    @tool()
    def update_customer(name: str, expected_modified: str, data: Party, source_id: str):
        return f.party("Customer", data, source_id, name, expected_modified)

    @tool(True)
    def find_supplier(query: str = "", tax_id: str | None = None):
        return f.party_lookup("Supplier", query, tax_id)

    @tool()
    def create_supplier(data: Party, source_id: str):
        return f.party("Supplier", data, source_id)

    @tool()
    def update_supplier(name: str, expected_modified: str, data: Party, source_id: str):
        return f.party("Supplier", data, source_id, name, expected_modified)

    @tool()
    def create_billing_address(data: Address, source_id: str):
        return f.address(data, source_id)

    @tool()
    def create_contact(data: Contact, source_id: str):
        return f.contact(data, source_id)

    @tool(True)
    def list_invoices(doctype: InvoiceType, limit: int = 50, start: int = 0):
        if not 1 <= limit <= 100 or start < 0:
            raise ValueError("Invalid pagination")
        return f.invoices(doctype, limit, start)

    @tool(True)
    def get_invoice(doctype: InvoiceType, name: str):
        return f.scoped(doctype, name)

    @tool()
    def create_sales_invoice_draft(data: Invoice, source_id: str):
        return f.invoice("Sales Invoice", data, source_id)

    @tool()
    def update_sales_invoice_draft(
        name: str, expected_modified: str, data: Invoice, source_id: str
    ):
        return f.invoice("Sales Invoice", data, source_id, name, expected_modified)

    @tool()
    def create_purchase_invoice_draft(data: Invoice, source_id: str):
        return f.invoice("Purchase Invoice", data, source_id)

    @tool()
    def update_purchase_invoice_draft(
        name: str, expected_modified: str, data: Invoice, source_id: str
    ):
        return f.invoice("Purchase Invoice", data, source_id, name, expected_modified)

    @tool(True)
    def validate_invoice(doctype: InvoiceType, name: str, expected_total: Decimal):
        return f.validate(doctype, name, expected_total)

    @tool()
    def generate_invoice_pdf(doctype: InvoiceType, name: str):
        return f.pdf(doctype, name)

    @tool(
        destructive=True,
        description="Prepare a frozen sales invoice submission request. No ERP submission until trusted operator approval and execution.",
    )
    def submit_sales_invoice(
        name: str, expected_total: Decimal, tax_basis: str, reason: str, source_id: str
    ):
        return f.plan(
            "submit",
            "Sales Invoice",
            name,
            source_id,
            reason,
            expected_total=str(expected_total),
            tax_basis=tax_basis,
        )

    @tool(
        destructive=True,
        description="Prepare purchase invoice submission; operator execution required.",
    )
    def submit_purchase_invoice(
        name: str, expected_total: Decimal, tax_basis: str, reason: str, source_id: str
    ):
        return f.plan(
            "submit",
            "Purchase Invoice",
            name,
            source_id,
            reason,
            expected_total=str(expected_total),
            tax_basis=tax_basis,
        )

    @tool(
        destructive=True,
        description="Prepare sending a submitted sales invoice; operator SMTP execution required.",
    )
    def send_invoice(name: str, recipient: str, reason: str, source_id: str):
        if not __import__("re").fullmatch(r"[^\s@,;]+@[^\s@,;]+\.[^\s@,;]+", recipient):
            raise ValueError("Single recipient required")
        return f.plan(
            "send", "Sales Invoice", name, source_id, reason, recipient=recipient
        )

    @tool(True)
    def get_general_ledger(from_date: date, to_date: date):
        return f.report("General Ledger", from_date, to_date)

    @tool(True)
    def get_trial_balance(from_date: date, to_date: date, fiscal_year: str):
        return f.report("Trial Balance", from_date, to_date, fiscal_year)

    @tool(True)
    def get_profit_and_loss(from_date: date, to_date: date, fiscal_year: str):
        return f.report("Profit and Loss Statement", from_date, to_date, fiscal_year)

    @tool(True)
    def get_balance_sheet(from_date: date, to_date: date, fiscal_year: str):
        return f.report("Balance Sheet", from_date, to_date, fiscal_year)

    @tool()
    def create_payment_entry_draft(data: Payment, source_id: str):
        return f.payment(data, source_id)

    @tool(
        destructive=True,
        description="Find exact single-payment candidates or prepare a frozen bank reconciliation request. Actual allocation requires separate operator approval.",
    )
    def reconcile_bank_transactions(
        bank_transaction: str,
        payment_entry: str | None = None,
        source_id: str | None = None,
        reason: str | None = None,
    ):
        return f.bank_candidates(bank_transaction, payment_entry, source_id, reason)

    @tool(
        destructive=True,
        description="Prepare payment submission; operator execution required.",
    )
    def submit_payment_entry(name: str, reason: str, source_id: str):
        return f.plan("submit", "Payment Entry", name, source_id, reason)

    @tool(
        destructive=True,
        description="Prepare balanced journal submission; operator execution required.",
    )
    def submit_journal_entry(name: str, reason: str, source_id: str):
        return f.plan("submit", "Journal Entry", name, source_id, reason)

    @tool(
        destructive=True,
        description="Prepare cancellation of submitted invoice; operator execution required.",
    )
    def cancel_invoice(doctype: InvoiceType, name: str, reason: str, source_id: str):
        return f.plan("cancel", doctype, name, source_id, reason)

    @tool(
        destructive=True,
        description="Deletion disabled by default; only drafts may be proposed for operator-approved deletion.",
    )
    def delete_financial_document(
        doctype: FinancialType, name: str, reason: str, source_id: str
    ):
        return f.plan("delete", doctype, name, source_id, reason)

    @tool(True)
    def get_proposal_status(operation_id: str):
        return f.store.get(operation_id)

    @tool(True)
    def list_pending_proposals():
        return f.store.pending()

    @tool(True)
    def validate_transaction(doctype: FinancialType, name: str):
        return f.validate_transaction(doctype, name)

    @tool(True)
    def get_execution_receipt(operation_id: str):
        d = f.store.get(operation_id)
        return {"state": d["state"], "result": d["result"], "hash": d["hash"]}

    @tool(True)
    def reconcile_unknown_outcome(operation_id: str):
        return f.reconcile(operation_id)

    @m.resource("ledgergate://pdf/{artifact_id}", mime_type="application/pdf")
    def get_pdf(artifact_id: str) -> bytes:
        id = str(UUID(artifact_id))
        p = f.cfg.state / "pdf" / (id + ".pdf")
        if not p.is_file():
            raise ValueError("PDF not found")
        return p.read_bytes()

    @m.custom_route("/health", methods=["GET"])
    async def health(request):
        return JSONResponse({"status": "ok", "version": "0.1.0"})

    return m


class BearerASGI:
    def __init__(self, app, token):
        self.app = app
        self.expected = ("Bearer " + token).encode()

    async def __call__(self, scope, receive, send):
        if scope["type"] == "http":
            headers = dict(scope["headers"])
            if sum(1 for k, v in scope["headers"] if k == b"authorization") > 1:
                return await JSONResponse({"error": "ambiguous authorization"}, 400)(
                    scope, receive, send
                )
            if scope.get("path") != "/health":
                if not hmac.compare_digest(
                    headers.get(b"authorization", b""), self.expected
                ):
                    return await JSONResponse(
                        {"error": "unauthorized"},
                        401,
                        headers={"WWW-Authenticate": "Bearer"},
                    )(scope, receive, send)
                if b"origin" in headers:
                    return await JSONResponse(
                        {"error": "browser origin not permitted"}, 403
                    )(scope, receive, send)
        await self.app(scope, receive, send)


def serve(finance, host, port):
    import uvicorn

    app = BearerASGI(create_server(finance).streamable_http_app(), finance.cfg.token)
    uvicorn.run(
        app,
        host=host,
        port=port,
        access_log=False,
        limit_concurrency=32,
        proxy_headers=False,
    )


def create_operator_server(f: Finance, operator, broker_name):
    """Trust boundary: ONLY the configured external approval broker has this token.
    It attests authorization by calling; it does not transmit a signed human decision.
    Never put this token in an agent environment or allow the tool without review.
    """
    if not broker_name or len(broker_name) > 120:
        raise ValueError("Trusted broker name required")
    m = FastMCP(
        "LedgerGate Operator",
        instructions="Privileged endpoint for a separately configured trusted approval broker. Require per-call human approval of the complete reviewed_payload and hash. Never create an always-allow rule.",
        stateless_http=True,
        json_response=True,
        max_request_body_size=262144,
        transport_security=transport_settings(),
    )

    @m.tool(
        description="Execute exactly one frozen operation after external human approval. The connector must enforce Ask first; do not expose credentials to agents.",
        annotations=ToolAnnotations(
            readOnlyHint=False,
            destructiveHint=True,
            idempotentHint=True,
            openWorldHint=True,
        ),
    )
    def execute_frozen_operation(
        operation_id: str, request_hash: str, reviewed_payload: dict
    ):
        op = f.store.get(operation_id)
        if op["kind"] not in ("submit", "cancel", "delete", "send", "bank_reconcile"):
            raise ValueError("Not a privileged request")
        if (
            op["hash"] != request_hash
            or digest({"kind": op["kind"], "payload": reviewed_payload}) != request_hash
            or canonical(op["payload"]) != canonical(reviewed_payload)
        ):
            raise ValueError("Reviewed request does not match frozen operation")
        if op["state"] == "VERIFIED":
            return op
        if op["state"] != "PROPOSED":
            raise ValueError(
                "Operation already claimed, approved, or unresolved; inspect before retry"
            )
        f.store.approve(op["id"], request_hash, "trusted-broker:" + broker_name)
        return f.operator_execute(op["id"], operator)

    @m.custom_route("/health", methods=["GET"])
    async def health(request):
        return JSONResponse({"status": "ok", "version": "0.1.0", "mode": "privileged"})

    return m


def serve_operator(finance, operator, host, port, broker_name):
    import uvicorn

    app = BearerASGI(
        create_operator_server(finance, operator, broker_name).streamable_http_app(),
        finance.cfg.token,
    )
    uvicorn.run(
        app,
        host=host,
        port=port,
        access_log=False,
        limit_concurrency=8,
        proxy_headers=False,
    )

def create_print_server(archive):
    """Separate catalog, no financial mutations and no operator credentials."""
    m = FastMCP(
        "LedgerGate Print",
        instructions="Export only submitted invoices from the configured company. "
        "Read the authoritative revision first. Artifacts remain private. "
        "No tax clearance, signing, submission or sending is performed.",
        stateless_http=True,
        json_response=True,
        max_request_body_size=262144,
        transport_security=transport_settings(),
    )

    operation_lock = asyncio.Lock()

    async def run_io(fn, *args):
        await operation_lock.acquire()
        try:
            work = asyncio.create_task(asyncio.to_thread(fn, *args))
        except BaseException:
            operation_lock.release()
            raise

        def finish(task):
            try:
                # Observe failures even when the requesting client disconnected.
                if not task.cancelled():
                    task.exception()
            finally:
                operation_lock.release()

        # Cancelling the MCP caller cannot cancel a running worker thread.
        # Keep serialization until the worker has actually finished.
        work.add_done_callback(finish)
        return await asyncio.shield(work)

    @m.tool(
        description="Read the submitted invoice revision and financial summary.",
        annotations=ToolAnnotations(readOnlyHint=True, destructiveHint=False,
                                    idempotentHint=True, openWorldHint=True),
    )
    async def get_submitted_invoice_revision(doctype: InvoiceType, name: str):
        return await run_io(archive.snapshot, doctype, name)

    @m.tool(
        description="Export an exact submitted invoice revision to a private, immutable PDF artifact. "
        "Does not modify ERPNext or transmit the invoice to a recipient.",
        annotations=ToolAnnotations(readOnlyHint=False, destructiveHint=False,
                                    idempotentHint=True, openWorldHint=True),
    )
    async def export_submitted_invoice_pdf(doctype: InvoiceType, name: str, expected_revision: str):
        return await run_io(archive.export, doctype, name, expected_revision)

    @m.resource("ledgergate://print/{artifact_id}", mime_type="application/pdf")
    async def get_export(artifact_id: str) -> bytes:
        return await run_io(archive.resource, artifact_id)

    @m.custom_route("/health", methods=["GET"])
    async def health(request):
        return JSONResponse({"status": "ok", "mode": "print-only"})

    return m


def serve_print(archive, host, port):
    import uvicorn

    uvicorn.run(
        BearerASGI(create_print_server(archive).streamable_http_app(), archive.cfg.token),
        host=host, port=port, access_log=False, limit_concurrency=8,
        proxy_headers=False,
    )
