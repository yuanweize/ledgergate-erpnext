import asyncio
import json
from copy import deepcopy
from datetime import date
from decimal import Decimal

import pytest
from starlette.testclient import TestClient

from ledgergate.config import Settings
from ledgergate.erp import segment
from ledgergate.models import Address, Contact, Invoice, Party, Payment
from ledgergate.server import BearerASGI, create_server
from ledgergate.service import Finance


class FakeERP:
    def __init__(self):
        self.rows = {}
        self.writes = []
        self.n = 0
        self.add("Company", "Example", default_currency="EUR")
        self.add("Item", "SERVICE", disabled=0, is_sales_item=1, is_purchase_item=1)
        self.add("Account", "Bank", company="Example", account_currency="EUR")
        self.add("Account", "Receivable", company="Example", account_currency="EUR")
        self.add("Bank Account", "BA", company="Example", account="Bank")
        self.add("Customer", "C", customer_name="Customer C", tax_id="EU123")
        self.add("Supplier", "S", supplier_name="Supplier S", tax_id="EU456")
        self.add("Sales Taxes and Charges Template", "T", company="Example", disabled=0)
        self.add(
            "Purchase Taxes and Charges Template", "T", company="Example", disabled=0
        )

    def add(self, dt, name, **data):
        self.rows[dt, name] = {
            "doctype": dt,
            "name": name,
            "modified": "r1",
            "docstatus": 0,
            **data,
        }

    def get(self, dt, name):
        return deepcopy(self.rows[dt, name])

    def all(self, dt, fields, filters=None):
        for (t, _n), d in sorted(self.rows.items()):
            if t != dt:
                continue
            if any(
                (op == "=" and d.get(k) != v) or (op == "!=" and d.get(k) == v)
                for k, op, v in filters or []
            ):
                continue
            yield {k: d.get(k) for k in fields}

    def list(self, dt, fields, filters=None, limit=100, start=0):
        return list(self.all(dt, fields, filters))[start : start + limit]

    def create(self, dt, data):
        self.n += 1
        name = f"{dt}-{self.n}"
        self.add(dt, name, **deepcopy(data))
        self.calc(dt, name)
        self.writes.append(("create", dt, name))
        return self.get(dt, name)

    def calc(self, dt, name):
        d = self.rows[dt, name]
        if dt in ("Sales Invoice", "Purchase Invoice"):
            d["grand_total"] = str(
                sum(Decimal(x["qty"]) * Decimal(x["rate"]) for x in d["items"])
            )

    def update(self, dt, name, data):
        self.rows[dt, name].update(deepcopy(data), modified="r2")
        self.calc(dt, name)
        self.writes.append(("update", dt, name))
        return self.get(dt, name)

    def submit(self, dt, name, document=None):
        assert document == self.get(dt, name)
        self.rows[dt, name].update(docstatus=1, modified="r3")
        self.writes.append(("submit", dt, name))

    def cancel(self, dt, name):
        self.rows[dt, name].update(docstatus=2, modified="r4")
        self.writes.append(("cancel", dt, name))

    def delete(self, dt, name):
        del self.rows[dt, name]
        self.writes.append(("delete", dt, name))

    def report(self, name, filters):
        return {"report": name, "filters": filters}

    def pdf(self, dt, name, print_format):
        from io import BytesIO

        from reportlab.pdfgen.canvas import Canvas

        b = BytesIO()
        c = Canvas(b)
        c.drawString(40, 700, "Synthetic invoice")
        c.showPage()
        c.save()
        return b.getvalue()

    def rpc(self, method, params, write=False):
        assert method.endswith(".reconcile_vouchers") and write
        n = params["bank_transaction_name"]
        p = params["vouchers"][0]["payment_name"]
        d = self.rows["Bank Transaction", n]
        d["payment_entries"] = [
            {
                "payment_document": "Payment Entry",
                "payment_entry": p,
                "allocated_amount": d["unallocated_amount"],
            }
        ]
        d["unallocated_amount"] = 0
        self.writes.append(("reconcile", "Bank Transaction", n))
        return d


@pytest.fixture
def finance(tmp_path):
    return Finance(
        FakeERP(),
        Settings(
            "https://example.invalid",
            "Example",
            "draft",
            "key",
            "secret",
            "x" * 40,
            tmp_path,
        ),
    )


def party(name="New Company"):
    return Party(
        name=name, group="Commercial", territory="World", tax_id="EU789", currency="EUR"
    )


def invoice(party="C", **kw):
    d = {
        "party": party,
        "posting_date": date(2026, 1, 1),
        "due_date": date(2026, 1, 31),
        "currency": "EUR",
        "conversion_rate": 1,
        "lines": [{"item_code": "SERVICE", "quantity": 2, "rate": 50}],
        "expected_total": 100,
        "tax_basis": "reviewed exempt",
    }
    d.update(kw)
    return Invoice(**d)


def approve(f, op):
    f.store.approve(op["id"], op["hash"], "test-operator")
    return f.operator_execute(op["id"], f.erp)


def docname(op):
    return op["result"]["name"]


def test_party_create_update_and_replay(finance):
    f = finance
    op = f.party("Customer", party(), "c1")
    n = docname(op)
    assert op["state"] == "VERIFIED"
    assert f.party("Customer", party(), "c1")["id"] == op["id"]
    assert len(f.erp.writes) == 1
    r = f.party("Customer", party("Renamed"), "c2", n, "r1")
    assert docname(r) == n and f.erp.get("Customer", n)["customer_name"] == "Renamed"
    assert f.party_lookup("Customer", "Renamed")[0]["name"] == n


def test_supplier_create_update(finance):
    f = finance
    n = docname(f.party("Supplier", party(), "s1"))
    assert f.party_lookup("Supplier", tax_id="EU789")[0]["name"] == n
    assert docname(f.party("Supplier", party("Supplier New"), "s2", n, "r1")) == n


def test_duplicate_blocks_and_no_automatic_retry(finance):
    f = finance
    with pytest.raises(ValueError, match="duplicate"):
        f.party("Customer", party("Customer C"), "dup")
    assert not f.erp.writes and not f.store.pending()
    with pytest.raises(ValueError):
        f.party("Customer", party("Customer C"), "dup")


def test_changed_idempotency_payload(finance):
    f = finance
    f.party("Customer", party(), "same")
    with pytest.raises(ValueError, match="Source ID"):
        f.party("Customer", party("Different"), "same")


def test_address_contact(finance):
    f = finance
    a = Address(
        party_type="Customer",
        party="C",
        title="Billing C",
        line1="Example 1",
        city="Test",
        country="Example",
    )
    c = Contact(
        party_type="Customer",
        party="C",
        first_name="Example",
        email="example@example.invalid",
    )
    assert f.address(a, "a")["state"] == "VERIFIED"
    assert f.contact(c, "c")["state"] == "VERIFIED"
    assert f.address(a, "a2")["result"]["already_exists"] is True


def test_sales_draft_update_validate_submit_cancel(finance):
    f = finance
    op = f.invoice("Sales Invoice", invoice(), "i1")
    n = docname(op)
    assert f.erp.get("Sales Invoice", n)["docstatus"] == 0
    assert f.invoice("Sales Invoice", invoice(), "i1")["id"] == op["id"]
    r = f.invoice(
        "Sales Invoice",
        invoice(
            lines=[{"item_code": "SERVICE", "quantity": 3, "rate": 50}],
            expected_total=150,
        ),
        "i2",
        n,
        "r1",
    )
    assert r["result"]["total"] == "150"
    assert f.validate("Sales Invoice", n, Decimal(150))["valid"]
    assert f.invoices("Sales Invoice")[0]["name"] == n
    p = f.plan(
        "submit",
        "Sales Invoice",
        n,
        "sub",
        "review",
        expected_total="150",
        tax_basis="verified exempt",
    )
    assert p["state"] == "PROPOSED" and f.erp.get("Sales Invoice", n)["docstatus"] == 0
    with pytest.raises(ValueError):
        f.operator_execute(p["id"], f.erp)
    assert approve(f, p)["result"]["docstatus"] == 1
    assert approve_replay(f, p)["result"]["docstatus"] == 1
    c = f.plan("cancel", "Sales Invoice", n, "cancel", "verified reason")
    assert approve(f, c)["result"]["docstatus"] == 2


def approve_replay(f, p):
    return f.operator_execute(p["id"], f.erp)


def test_purchase_draft_update_submit(finance):
    f = finance
    m = invoice(
        "S", supplier_invoice_number="SUP-1", supplier_invoice_date=date(2026, 1, 1)
    )
    n = docname(f.invoice("Purchase Invoice", m, "p1"))
    assert docname(f.invoice("Purchase Invoice", m, "p2", n, "r1")) == n
    op = f.plan(
        "submit",
        "Purchase Invoice",
        n,
        "sub",
        "reason",
        expected_total="100",
        tax_basis="verified exempt",
    )
    assert approve(f, op)["result"]["docstatus"] == 1


def test_wrong_total_never_verified(finance):
    f = finance
    with pytest.raises(RuntimeError):
        f.invoice("Sales Invoice", invoice(expected_total=99), "wrong")
    assert f.store.pending()[0]["state"] == "UNKNOWN"
    assert f.erp.get("Sales Invoice", "Sales Invoice-1")["docstatus"] == 0
    assert (
        f.reconcile(f.store.pending()[0]["id"])["matches"][0]["name"]
        == "Sales Invoice-1"
    )


def test_unresolved_tax_and_scope(finance):
    f = finance
    n = docname(f.invoice("Sales Invoice", invoice(tax_basis="unresolved"), "i"))
    with pytest.raises(ValueError, match="Tax classification"):
        f.plan(
            "submit",
            "Sales Invoice",
            n,
            "s",
            "review",
            expected_total="100",
            tax_basis="pending",
        )
    f.erp.add(
        "Sales Invoice", "other", company="Other", grand_total=100, currency="EUR"
    )
    with pytest.raises(ValueError, match="Wrong company"):
        f.scoped("Sales Invoice", "other")
    with pytest.raises(ValueError, match="Deletion disabled"):
        f.plan("delete", "Sales Invoice", n, "d", "reason")


def test_freeze_and_wrong_hash(finance):
    f = finance
    n = docname(f.invoice("Sales Invoice", invoice(), "i"))
    p = f.plan(
        "submit",
        "Sales Invoice",
        n,
        "s",
        "reason",
        expected_total="100",
        tax_basis="reviewed",
    )
    with pytest.raises(ValueError):
        f.store.approve(p["id"], "bad", "operator")
    f.store.approve(p["id"], p["hash"], "operator")
    f.erp.rows["Sales Invoice", n]["modified"] = "changed"
    with pytest.raises(ValueError, match="changed"):
        f.operator_execute(p["id"], f.erp)
    assert f.erp.get("Sales Invoice", n)["docstatus"] == 0


def test_pdf_and_send_plan(finance):
    f = finance
    n = docname(f.invoice("Sales Invoice", invoice(), "i"))
    a = f.pdf("Sales Invoice", n)
    assert a["draft"] and a["size"] > 0
    from pypdf import PdfReader

    assert (
        "DRAFT"
        in PdfReader(f.cfg.state / "pdf" / (a["artifact_id"] + ".pdf"))
        .pages[0]
        .extract_text()
    )
    assert (
        f.cfg.state / "pdf" / (a["artifact_id"] + ".pdf")
    ).stat().st_mode & 0o777 == 0o600
    approve(
        f,
        f.plan(
            "submit",
            "Sales Invoice",
            n,
            "s",
            "reason",
            expected_total="100",
            tax_basis="verified",
        ),
    )
    p = f.plan(
        "send", "Sales Invoice", n, "email", "review", recipient="a@example.invalid"
    )
    assert p["state"] == "PROPOSED"
    assert (
        f.plan(
            "send", "Sales Invoice", n, "email", "review", recipient="a@example.invalid"
        )["id"]
        == p["id"]
    )
    assert not any(w[0] == "send" for w in f.erp.writes)


def test_payment_journal_and_reports(finance):
    f = finance
    m = Payment(
        party_type="Customer",
        party="C",
        posting_date=date(2026, 1, 1),
        paid_from="Receivable",
        paid_to="Bank",
        paid_amount=100,
        received_amount=100,
        source_exchange_rate=1,
        target_exchange_rate=1,
        reference_no="R",
        reference_date=date(2026, 1, 1),
    )
    n = docname(f.payment(m, "p"))
    assert (
        approve(f, f.plan("submit", "Payment Entry", n, "pay", "reason"))["result"][
            "docstatus"
        ]
        == 1
    )
    f.erp.add(
        "Journal Entry",
        "J",
        company="Example",
        accounts=[{"debit": 10, "credit": 0}, {"debit": 0, "credit": 10}],
    )
    assert (
        approve(f, f.plan("submit", "Journal Entry", "J", "journal", "reason"))[
            "result"
        ]["docstatus"]
        == 1
    )
    for name in (
        "General Ledger",
        "Trial Balance",
        "Profit and Loss Statement",
        "Balance Sheet",
    ):
        assert (
            f.report(name, date(2026, 1, 1), date(2026, 12, 31), "2026")["filters"][
                "company"
            ]
            == "Example"
        )


def test_bank_reconciliation(finance):
    f = finance
    f.erp.add(
        "Bank Transaction",
        "B",
        company="Example",
        bank_account="BA",
        deposit=100,
        withdrawal=0,
        unallocated_amount=100,
        payment_entries=[],
        docstatus=1,
    )
    f.erp.add(
        "Payment Entry",
        "P",
        company="Example",
        payment_type="Receive",
        paid_to="Bank",
        paid_to_account_currency="EUR",
        received_amount=100,
        docstatus=1,
    )
    assert f.bank_candidates("B")["candidates"][0]["name"] == "P"
    p = f.bank_candidates("B", "P", "recon", "exact voucher")
    assert p["state"] == "PROPOSED"
    assert approve(f, p)["result"]["allocated_amount"] == "100"
    assert f.erp.get("Bank Transaction", "B")["unallocated_amount"] == 0


@pytest.mark.parametrize("bad", ["../x", "..", "x/y", "x\\y", "", None])
def test_bad_path(bad):
    with pytest.raises(ValueError):
        segment(bad)


def test_tool_catalog_and_http(finance):
    f = finance
    m = create_server(f)
    ts = asyncio.run(m.list_tools())
    assert len(ts) == 34
    assert len({t.name for t in ts}) == 34 and all(
        t.inputSchema and t.description for t in ts
    )
    assert all(
        t.annotations.readOnlyHint is False for t in ts if t.name.startswith("submit")
    )
    app = BearerASGI(m.streamable_http_app(), f.cfg.token)
    headers = {
        "Authorization": "Bearer " + f.cfg.token,
        "Accept": "application/json, text/event-stream",
        "Content-Type": "application/json",
        "Host": "127.0.0.1:8080",
    }

    def rpc(c, method, params, h=headers):
        return c.post(
            "/mcp",
            headers=h,
            json={"jsonrpc": "2.0", "id": 1, "method": method, "params": params},
        )

    with TestClient(app, base_url="http://127.0.0.1:8080") as c:
        assert c.get("/health").status_code == 200
        assert rpc(c, "tools/list", {}, {}).status_code == 401
        assert (
            rpc(
                c, "tools/list", {}, dict(headers, Origin="https://evil.invalid")
            ).status_code
            == 403
        )
        assert (
            rpc(c, "tools/list", {}, dict(headers, Host="evil.invalid")).status_code
            == 421
        )
        init = rpc(
            c,
            "initialize",
            {
                "protocolVersion": "2025-03-26",
                "capabilities": {},
                "clientInfo": {"name": "fixture", "version": "1"},
            },
        )
        assert init.status_code == 200, init.text
        assert len(rpc(c, "tools/list", {}).json()["result"]["tools"]) == 34
        call = rpc(
            c,
            "tools/call",
            {"name": "find_customer", "arguments": {"query": "Customer"}},
        )
        assert not call.json()["result"].get("isError"), call.text
        bad = rpc(
            c,
            "tools/call",
            {
                "name": "create_customer",
                "arguments": {
                    "data": {
                        "name": "bad",
                        "group": "x",
                        "territory": "World",
                        "docstatus": 1,
                    },
                    "source_id": "bad",
                },
            },
        )
        assert bad.json()["result"]["isError"]
        assert not f.erp.writes


def test_unknown_quarantine_and_manual_close(finance):
    f = finance
    with pytest.raises(RuntimeError):
        f.invoice("Sales Invoice", invoice(expected_total=99), "wrong")
    op = f.store.pending()[0]
    with pytest.raises(ValueError, match="Unresolved"):
        f.party("Customer", party(), "blocked")
    f.store.close_unknown(
        op["id"], "operator", "Verified existing draft manually; no retry authorized"
    )
    assert f.store.get(op["id"])["state"] == "RECONCILED_MANUALLY"
    with pytest.raises(ValueError):
        f.invoice("Sales Invoice", invoice(expected_total=99), "wrong")


def test_broker_isolated_and_exact_payload(finance):
    from ledgergate.server import create_operator_server

    f = finance
    n = docname(f.invoice("Sales Invoice", invoice(), "i"))
    p = f.plan(
        "submit",
        "Sales Invoice",
        n,
        "s",
        "review",
        expected_total="100",
        tax_basis="verified",
    )
    server = create_operator_server(f, f.erp, "test-broker")
    ts = asyncio.run(server.list_tools())
    assert [x.name for x in ts] == ["execute_frozen_operation"]
    assert ts[0].annotations.destructiveHint
    with TestClient(
        BearerASGI(server.streamable_http_app(), "operator-token" * 4),
        base_url="http://127.0.0.1:8081",
    ) as c:

        def call(token, payload):
            return c.post(
                "/mcp",
                headers={
                    "Authorization": "Bearer " + token,
                    "Content-Type": "application/json",
                    "Accept": "application/json, text/event-stream",
                },
                json={
                    "jsonrpc": "2.0",
                    "id": 1,
                    "method": "tools/call",
                    "params": {
                        "name": "execute_frozen_operation",
                        "arguments": {
                            "operation_id": p["id"],
                            "request_hash": p["hash"],
                            "reviewed_payload": payload,
                        },
                    },
                },
            )

        assert call(f.cfg.token, p["payload"]).status_code == 401
        bad = call("operator-token" * 4, {**p["payload"], "expected_total": "999"})
        assert bad.json()["result"]["isError"]
        assert f.erp.get("Sales Invoice", n)["docstatus"] == 0
        ok = call("operator-token" * 4, p["payload"])
        assert not ok.json()["result"].get("isError"), ok.text
        assert f.erp.get("Sales Invoice", n)["docstatus"] == 1
        again = call("operator-token" * 4, p["payload"])
        assert not again.json()["result"].get("isError")
        assert sum(w[0] == "submit" for w in f.erp.writes) == 1
    assert f.store.get(p["id"])["approved_by"] == "trusted-broker:test-broker"


def test_optional_delete(finance):
    from dataclasses import replace

    f = finance
    f.cfg = replace(f.cfg, allow_delete=True)
    n = docname(f.invoice("Sales Invoice", invoice(), "i"))
    p = f.plan("delete", "Sales Invoice", n, "d", "test reviewed deletion")
    assert approve(f, p)["result"]["deleted"]
    assert ("Sales Invoice", n) not in f.erp.rows


def test_smtp_only_operator_and_frozen_pdf(finance, monkeypatch):
    f = finance
    n = docname(f.invoice("Sales Invoice", invoice(), "i"))
    approve(
        f,
        f.plan(
            "submit",
            "Sales Invoice",
            n,
            "sub",
            "review",
            expected_total="100",
            tax_basis="verified",
        ),
    )
    p = f.plan(
        "send", "Sales Invoice", n, "send", "review", recipient="a@example.invalid"
    )
    calls = []

    class SMTP:
        def __init__(self, *args, **kw):
            pass

        def __enter__(self):
            return self

        def __exit__(self, *args):
            pass

        def login(self, *args):
            pass

        def send_message(self, msg):
            calls.append(msg)
            assert str(msg["To"]) == "a@example.invalid"
            assert len(list(msg.iter_attachments())) == 1
            assert (
                next(iter(msg.iter_attachments()))
                .get_payload(decode=True)
                .startswith(b"%PDF-")
            )
            return {}

    import smtplib

    monkeypatch.setattr(smtplib, "SMTP_SSL", SMTP)
    for k, v in {
        "LEDGERGATE_ALLOWED_RECIPIENTS": "a@example.invalid",
        "SMTP_FROM": "sender@example.invalid",
        "SMTP_HOST": "smtp.example.invalid",
        "SMTP_USER": "fixture",
        "SMTP_PASSWORD": "fixture",
    }.items():
        monkeypatch.setenv(k, v)
    with pytest.raises(ValueError):
        f.operator_execute(p["id"], f.erp)
    assert not calls
    assert approve(f, p)["result"]["smtp_accepted"]
    assert len(calls) == 1


def test_mcp_pdf_resource(finance):
    f = finance
    n = docname(f.invoice("Sales Invoice", invoice(), "i"))
    a = f.pdf("Sales Invoice", n)
    m = create_server(f)
    with TestClient(
        BearerASGI(m.streamable_http_app(), f.cfg.token),
        base_url="http://127.0.0.1:8080",
    ) as c:
        r = c.post(
            "/mcp",
            headers={
                "Authorization": "Bearer " + f.cfg.token,
                "Accept": "application/json, text/event-stream",
                "Content-Type": "application/json",
            },
            json={
                "jsonrpc": "2.0",
                "id": 1,
                "method": "resources/read",
                "params": {"uri": a["resource_uri"]},
            },
        )
        assert r.status_code == 200, r.text
        import base64

        data = base64.b64decode(r.json()["result"]["contents"][0]["blob"])
        assert data.startswith(b"%PDF-")


def test_all_34_tools_over_mcp(finance):
    f = finance
    m = create_server(f)
    catalog = {t.name for t in asyncio.run(m.list_tools())}
    seen = set()
    with TestClient(
        BearerASGI(m.streamable_http_app(), f.cfg.token),
        base_url="http://127.0.0.1:8080",
    ) as c:

        def call(name, args=None, fail=False):
            seen.add(name)
            r = c.post(
                "/mcp",
                headers={
                    "Authorization": "Bearer " + f.cfg.token,
                    "Content-Type": "application/json",
                    "Accept": "application/json, text/event-stream",
                },
                json={
                    "jsonrpc": "2.0",
                    "id": 1,
                    "method": "tools/call",
                    "params": {"name": name, "arguments": args or {}},
                },
            )
            assert r.status_code == 200, r.text
            result = r.json()["result"]
            assert bool(result.get("isError")) == fail, (name, result)
            if fail:
                return None
            if result.get("structuredContent") is not None:
                return result["structuredContent"]
            if len(result["content"]) == 1:
                return json.loads(result["content"][0]["text"])
            return [json.loads(x["text"]) for x in result["content"]]

        call("find_customer", {"query": "Customer"})
        c1 = call(
            "create_customer",
            {"data": party().model_dump(mode="json"), "source_id": "c1"},
        )
        cn = c1["result"]["name"]
        call(
            "update_customer",
            {
                "name": cn,
                "expected_modified": "r1",
                "data": party("Changed").model_dump(mode="json"),
                "source_id": "c2",
            },
        )
        call("find_supplier", {"query": "Supplier"})
        s1 = call(
            "create_supplier",
            {"data": party("Vendor").model_dump(mode="json"), "source_id": "s1"},
        )
        call(
            "update_supplier",
            {
                "name": s1["result"]["name"],
                "expected_modified": "r1",
                "data": party("Vendor New").model_dump(mode="json"),
                "source_id": "s2",
            },
        )
        a = call(
            "create_billing_address",
            {
                "data": {
                    "party_type": "Customer",
                    "party": cn,
                    "title": "Billing",
                    "line1": "Street 1",
                    "city": "Test",
                    "country": "Example",
                },
                "source_id": "a",
            },
        )
        call(
            "create_contact",
            {
                "data": {
                    "party_type": "Customer",
                    "party": cn,
                    "first_name": "Example",
                    "email": "a@example.invalid",
                },
                "source_id": "contact",
            },
        )
        i = call(
            "create_sales_invoice_draft",
            {
                "data": invoice(cn, billing_address=a["result"]["name"]).model_dump(
                    mode="json"
                ),
                "source_id": "i",
            },
        )
        n = i["result"]["name"]
        call(
            "update_sales_invoice_draft",
            {
                "name": n,
                "expected_modified": "r1",
                "data": invoice(cn).model_dump(mode="json"),
                "source_id": "i2",
            },
        )
        call("list_invoices", {"doctype": "Sales Invoice"})
        call("get_invoice", {"doctype": "Sales Invoice", "name": n})
        call(
            "validate_invoice",
            {"doctype": "Sales Invoice", "name": n, "expected_total": "100"},
        )
        call("generate_invoice_pdf", {"doctype": "Sales Invoice", "name": n})
        p = call(
            "submit_sales_invoice",
            {
                "name": n,
                "expected_total": "100",
                "tax_basis": "reviewed exempt",
                "reason": "approved test",
                "source_id": "submit",
            },
        )
        assert f.erp.get("Sales Invoice", n)["docstatus"] == 0
        approve(f, p)
        call(
            "send_invoice",
            {
                "name": n,
                "recipient": "a@example.invalid",
                "reason": "send test",
                "source_id": "mail",
            },
        )
        pi = invoice(
            "S", supplier_invoice_number="SUP-1", supplier_invoice_date=date(2026, 1, 1)
        ).model_dump(mode="json")
        pn = call("create_purchase_invoice_draft", {"data": pi, "source_id": "pi"})[
            "result"
        ]["name"]
        call(
            "update_purchase_invoice_draft",
            {"name": pn, "expected_modified": "r1", "data": pi, "source_id": "pi2"},
        )
        call(
            "submit_purchase_invoice",
            {
                "name": pn,
                "expected_total": "100",
                "tax_basis": "reviewed exempt",
                "reason": "review",
                "source_id": "pis",
            },
        )
        for tool in (
            "get_general_ledger",
            "get_trial_balance",
            "get_profit_and_loss",
            "get_balance_sheet",
        ):
            args = {"from_date": "2026-01-01", "to_date": "2026-12-31"}
            if tool != "get_general_ledger":
                args["fiscal_year"] = "2026"
            call(tool, args)
        pay = call(
            "create_payment_entry_draft",
            {
                "source_id": "pay",
                "data": {
                    "party_type": "Customer",
                    "party": "C",
                    "posting_date": "2026-01-01",
                    "paid_from": "Receivable",
                    "paid_to": "Bank",
                    "paid_amount": "100",
                    "received_amount": "100",
                    "source_exchange_rate": "1",
                    "target_exchange_rate": "1",
                    "reference_no": "P1",
                    "reference_date": "2026-01-01",
                },
            },
        )
        p = call(
            "submit_payment_entry",
            {"name": pay["result"]["name"], "reason": "review", "source_id": "pays"},
        )
        approve(f, p)
        f.erp.add(
            "Bank Transaction",
            "B",
            company="Example",
            bank_account="BA",
            deposit=100,
            withdrawal=0,
            unallocated_amount=100,
            payment_entries=[],
            docstatus=1,
        )
        f.erp.add(
            "Payment Entry",
            "P",
            company="Example",
            payment_type="Receive",
            paid_to="Bank",
            paid_to_account_currency="EUR",
            received_amount=100,
            docstatus=1,
        )
        call(
            "reconcile_bank_transactions",
            {
                "bank_transaction": "B",
                "payment_entry": "P",
                "source_id": "bank",
                "reason": "review",
            },
        )
        f.erp.add(
            "Journal Entry",
            "J",
            company="Example",
            accounts=[{"debit": 10, "credit": 0}, {"debit": 0, "credit": 10}],
        )
        call(
            "submit_journal_entry",
            {"name": "J", "reason": "review", "source_id": "journal"},
        )
        call(
            "cancel_invoice",
            {
                "doctype": "Sales Invoice",
                "name": n,
                "reason": "review",
                "source_id": "cancel",
            },
        )
        call(
            "delete_financial_document",
            {
                "doctype": "Purchase Invoice",
                "name": pn,
                "reason": "review",
                "source_id": "delete",
            },
            fail=True,
        )
        call("get_proposal_status", {"operation_id": i["id"]})
        call("list_pending_proposals")
        call("validate_transaction", {"doctype": "Sales Invoice", "name": n})
        call("get_execution_receipt", {"operation_id": i["id"]})
        call("reconcile_unknown_outcome", {"operation_id": i["id"]})
    assert seen == catalog


def test_expired_approval_and_single_claim(finance):
    f = finance
    n = docname(f.invoice("Sales Invoice", invoice(), "i"))
    p = f.plan(
        "submit",
        "Sales Invoice",
        n,
        "s",
        "review",
        expected_total="100",
        tax_basis="verified",
    )
    f.store.approve(p["id"], p["hash"], "operator")
    with f.store.db() as c:
        c.execute("UPDATE operations SET approved_at=0 WHERE id=?", (p["id"],))
    with pytest.raises(ValueError):
        f.operator_execute(p["id"], f.erp)
    assert f.erp.get("Sales Invoice", n)["docstatus"] == 0
