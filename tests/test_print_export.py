import asyncio
import base64
import hashlib
from dataclasses import replace

import pytest
from starlette.testclient import TestClient

from ledgergate.print_export import PrintArchive, PrintSettings
from ledgergate.server import BearerASGI, create_print_server
from test_finance import FakeERP


@pytest.fixture
def archive(tmp_path):
    erp = FakeERP()
    erp.add("Sales Invoice", "INV-1", company="Example", docstatus=1,
            currency="EUR", grand_total="100")
    settings = PrintSettings("https://example.invalid", "Example", "read",
                             "key", "secret", "x"*40, tmp_path, "Standard", "v1")
    return PrintArchive(erp, settings)


def test_archive_is_frozen_and_reused(archive):
    a = archive.export("Sales Invoice", "INV-1", "r1")
    b = archive.export("Sales Invoice", "INV-1", "r1")
    assert a == b
    assert a["source"]["revision"] == "r1"
    assert a["source"]["docstatus"] == 1
    assert a["source"]["grand_total"] == "100"
    assert a["pages"] == 1
    assert not a["signature_verified"] and not a["tax_verified"] and not a["sent"]
    data = archive.resource(a["artifact_id"])
    assert hashlib.sha256(data).hexdigest() == a["sha256"]
    assert not archive.erp.writes
    assert (archive.root/a["artifact_id"]/"document.pdf").stat().st_mode & 0o777 == 0o600
    assert len(list(archive.root.glob("*/receipt.json"))) == 1


@pytest.mark.parametrize("changes", [{"docstatus":0}, {"docstatus":2},
                                      {"company":"Other"}, {"modified":"r2"}])
def test_rejects_wrong_scope_or_revision(archive, changes):
    archive.erp.rows["Sales Invoice", "INV-1"].update(changes)
    with pytest.raises(ValueError):
        archive.export("Sales Invoice", "INV-1", "r1")
    assert not list(archive.root.glob("*/receipt.json"))


def test_rejects_mid_render_mutation(archive, monkeypatch):
    original = archive.erp.pdf
    def render(*args):
        data = original(*args)
        archive.erp.rows["Sales Invoice", "INV-1"]["modified"] = "r2"
        return data
    monkeypatch.setattr(archive.erp, "pdf", render)
    with pytest.raises(ValueError, match="changed while rendering"):
        archive.export("Sales Invoice", "INV-1", "r1")
    assert not list(archive.root.glob("*/receipt.json"))


def test_rejects_bad_pdf_and_corrupted_archive(archive, monkeypatch):
    with monkeypatch.context() as m:
        m.setattr(archive.erp, "pdf", lambda *args: b"<html>not a PDF")
        with pytest.raises(ValueError, match="Invalid"):
            archive.export("Sales Invoice", "INV-1", "r1")
    a = archive.export("Sales Invoice", "INV-1", "r1")
    (archive.root/a["artifact_id"]/"document.pdf").write_bytes(b"tampered")
    with pytest.raises(ValueError, match="integrity"):
        archive.resource(a["artifact_id"])


def test_template_version_and_company_isolation(archive):
    a = archive.export("Sales Invoice", "INV-1", "r1")
    b = PrintArchive(archive.erp, replace(archive.cfg, format_revision="v2"))
    assert b.export("Sales Invoice", "INV-1", "r1")["artifact_id"] != a["artifact_id"]
    other = PrintArchive(archive.erp, replace(archive.cfg, company="Other"))
    with pytest.raises(ValueError, match="integrity"):
        other.resource(a["artifact_id"])
    with pytest.raises(ValueError, match="identifier"):
        archive.resource("../bad")


def test_print_catalog_and_mcp_resource(archive):
    m = create_print_server(archive)
    assert {t.name for t in asyncio.run(m.list_tools())} == {
        "get_submitted_invoice_revision", "export_submitted_invoice_pdf"
    }
    app = BearerASGI(m.streamable_http_app(), archive.cfg.token)
    h = {"Authorization":"Bearer "+archive.cfg.token,
         "Accept":"application/json, text/event-stream", "Content-Type":"application/json"}
    with TestClient(app, base_url="http://127.0.0.1:8082") as c:
        def rpc(method, params, headers=h):
            return c.post("/mcp", headers=headers, json={"jsonrpc":"2.0","id":1,
                         "method":method,"params":params})
        assert rpc("tools/list", {}, {}).status_code == 401
        assert rpc("tools/list", {}, dict(h, Origin="https://evil.invalid")).status_code == 403
        assert len(rpc("tools/list", {}).json()["result"]["tools"]) == 2
        r = rpc("tools/call", {"name":"export_submitted_invoice_pdf",
                "arguments":{"doctype":"Sales Invoice","name":"INV-1","expected_revision":"r1"}})
        assert not r.json()["result"].get("isError"), r.text
        a = archive.export("Sales Invoice", "INV-1", "r1")
        result = rpc("resources/read", {"uri":a["resource_uri"]})
        assert base64.b64decode(result.json()["result"]["contents"][0]["blob"]) == archive.resource(a["artifact_id"])
        r = rpc("tools/call", {"name":"submit_sales_invoice","arguments":{}})
        assert r.json()["result"]["isError"]
        assert not archive.erp.writes


def test_requires_dedicated_read_configuration(monkeypatch, tmp_path):
    for k,v in {"ERP_URL":"https://example.invalid","ERP_COMPANY":"Example",
                "ERP_DRAFT_USER":"draft","ERP_DRAFT_KEY":"x","ERP_DRAFT_SECRET":"x",
                "MCP_PRINT_TOKEN":"x"*40,"LEDGERGATE_PRINT_STATE":str(tmp_path),
                "ERP_PRINT_FORMAT":"Standard","ERP_PRINT_FORMAT_REVISION":"v1"}.items():
        monkeypatch.setenv(k,v)
    for k in ("ERP_READ_USER","ERP_READ_KEY","ERP_READ_SECRET"):
        monkeypatch.delenv(k, raising=False)
    with pytest.raises(ValueError,match="ERP_READ_USER"):
        PrintSettings.load()


def test_quota_includes_receipt_and_orphan_staging(archive, monkeypatch):
    import ledgergate.print_export as module

    data = archive.erp.pdf("Sales Invoice", "INV-1", "Standard")
    monkeypatch.setattr(archive.erp, "pdf", lambda *args: data)
    monkeypatch.setattr(module, "_MAX_ARCHIVE", len(data))
    with pytest.raises(ValueError, match="quota"):
        archive.export("Sales Invoice", "INV-1", "r1")
    orphan = archive.root / ".staging-orphan" / "partial"
    orphan.mkdir(parents=True)
    (orphan / "partial.pdf").write_bytes(b"x" * 2048)
    monkeypatch.setattr(module, "_MAX_ARCHIVE", len(data) + 2048)
    with pytest.raises(ValueError, match="quota"):
        archive.export("Sales Invoice", "INV-1", "r1")
    assert not list(archive.root.glob("*/receipt.json"))


def test_slow_print_does_not_block_health(archive, monkeypatch):
    import threading
    from concurrent.futures import ThreadPoolExecutor

    entered, release = threading.Event(), threading.Event()
    real = archive.export

    def slow(*args):
        entered.set()
        if not release.wait(5):
            raise RuntimeError("health check failed to complete")
        return real(*args)

    monkeypatch.setattr(archive, "export", slow)
    app = BearerASGI(create_print_server(archive).streamable_http_app(), archive.cfg.token)
    headers = {"Authorization": "Bearer " + archive.cfg.token,
               "Accept": "application/json, text/event-stream",
               "Content-Type": "application/json"}
    with TestClient(app, base_url="http://127.0.0.1:8082") as client:
        with ThreadPoolExecutor(max_workers=2) as pool:
            call = pool.submit(client.post, "/mcp", headers=headers, json={
                "jsonrpc": "2.0", "id": 1, "method": "tools/call",
                "params": {"name": "export_submitted_invoice_pdf",
                    "arguments": {"doctype": "Sales Invoice", "name": "INV-1",
                                  "expected_revision": "r1"}}})
            try:
                assert entered.wait(2)
                assert pool.submit(client.get, "/health").result(timeout=2).status_code == 200
            finally:
                release.set()
            assert not call.result(timeout=5).json()["result"].get("isError")

def test_cancelled_print_keeps_io_serialized(archive, monkeypatch):
    import threading

    entered, release, second_entered = (
        threading.Event(), threading.Event(), threading.Event()
    )
    original = archive.snapshot

    def slow_export(*args):
        entered.set()
        if not release.wait(5):
            raise RuntimeError("test release timed out")
        return {"finished": True}

    def next_snapshot(*args):
        second_entered.set()
        return original(*args)

    monkeypatch.setattr(archive, "export", slow_export)
    monkeypatch.setattr(archive, "snapshot", next_snapshot)
    m = create_print_server(archive)

    async def scenario():
        first = asyncio.create_task(m.call_tool("export_submitted_invoice_pdf", {
            "doctype": "Sales Invoice", "name": "INV-1", "expected_revision": "r1"}))
        second = None
        try:
            assert await asyncio.to_thread(entered.wait, 2)
            first.cancel()
            with pytest.raises(asyncio.CancelledError):
                await first
            second = asyncio.create_task(m.call_tool("get_submitted_invoice_revision", {
                "doctype": "Sales Invoice", "name": "INV-1"}))
            assert not await asyncio.to_thread(second_entered.wait, 0.2)
            release.set()
            await asyncio.wait_for(second, 3)
            assert second_entered.is_set()
        finally:
            release.set()
            if second is not None and not second.done():
                await asyncio.wait_for(second, 3)

    asyncio.run(scenario())
