import hashlib
import os
import re
import unicodedata
import uuid
from decimal import Decimal

from .erp import ERPError
from .models import Address, Contact, Invoice, Party, Payment
from .pdf import draft_watermark
from .store import PreflightRejected, Store, digest

INVOICES = ("Sales Invoice", "Purchase Invoice")
FINANCIAL = INVOICES + ("Payment Entry", "Journal Entry")


def norm(x):
    return unicodedata.normalize("NFKC", str(x or "")).strip().casefold()


def taxnorm(x):
    return re.sub(r"[^a-z0-9]", "", norm(x))


def exact_amount(doc, amount):
    if Decimal(str(doc.get("grand_total"))) != Decimal(str(amount)):
        raise ValueError("ERP total differs from expected total")


def fields_match(doc, data):
    for k, v in data.items():
        a = doc.get(k)
        if isinstance(v, list):
            if not isinstance(a, list) or len(a) != len(v):
                return False
            if not all(fields_match(x, y) for x, y in zip(a, v, strict=True)):
                return False
        elif v is None:
            if a not in (None, ""):
                return False
        elif isinstance(v, (int, float, Decimal)):
            if Decimal(str(a)) != Decimal(str(v)):
                return False
        elif str(a or "") != str(v):
            return False
    return True


class Finance:
    def __init__(self, erp, settings, store=None):
        self.erp = erp
        self.cfg = settings
        self.store = store or Store(settings.state / "operations.sqlite3")

    def scoped(self, dt, name, *, draft=False, erp=None):
        doc = (erp or self.erp).get(dt, name)
        if doc.get("company") != self.cfg.company:
            raise ValueError("Wrong company")
        if draft and doc.get("docstatus") != 0:
            raise ValueError("Only unsubmitted drafts")
        return doc

    def party_lookup(self, dt, query="", tax_id=None):
        key = "customer_name" if dt == "Customer" else "supplier_name"
        if not query and not tax_id:
            raise ValueError("Search name or tax ID required")
        return [
            r
            for r in self.erp.all(dt, ["name", key, "tax_id"])
            if (query and norm(query) in norm(r.get(key)))
            or (tax_id and taxnorm(tax_id) == taxnorm(r.get("tax_id")))
        ]

    def _duplicate_party(self, dt, data, exclude=None):
        key = "customer_name" if dt == "Customer" else "supplier_name"
        for r in self.erp.all(dt, ["name", key, "tax_id"]):
            if r["name"] == exclude:
                continue
            if norm(r.get(key)) == norm(data.get(key)) or (
                taxnorm(data.get("tax_id"))
                and taxnorm(r.get("tax_id")) == taxnorm(data["tax_id"])
            ):
                raise PreflightRejected("Possible duplicate party")

    def routine(self, source, kind, payload, fn):
        op = self.store.create(source, kind, payload)
        return self.store.execute(op["id"], fn, routine=True)

    def party(self, dt, model: Party, source, name=None, modified=None):
        key = "customer" if dt == "Customer" else "supplier"
        data = {
            key + "_name": model.name,
            key + "_type": model.party_type,
            key + "_group": model.group,
        }
        if dt == "Customer":
            if not model.territory:
                raise ValueError("Customer territory required")
            data["territory"] = model.territory
        if model.tax_id is not None:
            data["tax_id"] = model.tax_id
        if model.currency:
            data["default_currency"] = model.currency
        payload = {"doctype": dt, "data": data, "name": name, "modified": modified}

        def run(p):
            if name:
                old = self.erp.get(dt, name)
                if old.get("modified") != modified:
                    raise PreflightRejected("Stale revision")
                self._duplicate_party(dt, {**old, **data}, name)
                ret = self.erp.update(dt, name, data)
            else:
                self._duplicate_party(dt, data)
                ret = self.erp.create(dt, data)
            doc = self.erp.get(dt, ret["name"])
            if not fields_match(doc, data):
                raise ValueError("Party read-back mismatch")
            return {
                "verified": True,
                "doctype": dt,
                "name": doc["name"],
                "modified": doc.get("modified"),
            }

        return self.routine(source, "party", payload, run)

    def address(self, m: Address, source):
        data = {
            "address_title": m.title,
            "address_type": "Billing",
            "address_line1": m.line1,
            "city": m.city,
            "country": m.country,
            "links": [{"link_doctype": m.party_type, "link_name": m.party}],
        }
        if m.line2:
            data["address_line2"] = m.line2
        if m.postal_code:
            data["pincode"] = m.postal_code
        return self.linked(
            "Address", data, m.party_type, m.party, source, "address_title"
        )

    def contact(self, m: Contact, source):
        data = {
            "first_name": m.first_name,
            "email_ids": [{"email_id": m.email, "is_primary": 1}],
            "links": [{"link_doctype": m.party_type, "link_name": m.party}],
        }
        if m.last_name:
            data["last_name"] = m.last_name
        return self.linked("Contact", data, m.party_type, m.party, source, "first_name")

    def linked(self, dt, data, party_type, party, source, field):
        self.erp.get(party_type, party)

        def run(p):
            for r in self.erp.all(dt, ["name"], [[field, "=", data[field]]]):
                old = self.erp.get(dt, r["name"])
                if fields_match(old, data):
                    return {
                        "verified": True,
                        "doctype": dt,
                        "name": old["name"],
                        "already_exists": True,
                    }
                raise PreflightRejected("Similar address/contact exists; review")
            ret = self.erp.create(dt, data)
            doc = self.erp.get(dt, ret["name"])
            if not fields_match(doc, data):
                raise ValueError("Linked record mismatch")
            return {"verified": True, "doctype": dt, "name": doc["name"]}

        return self.routine(source, dt, {"doctype": dt, "data": data}, run)

    def invoice_data(self, dt, m, source):
        party_type = "Customer" if dt == "Sales Invoice" else "Supplier"
        self.erp.get(party_type, m.party)
        company = self.erp.get("Company", self.cfg.company)
        if company.get("default_currency") == m.currency and m.conversion_rate != 1:
            raise ValueError("Base currency conversion rate must be 1")
        if m.tax_template:
            template = self.erp.get(
                "Sales Taxes and Charges Template"
                if dt == "Sales Invoice"
                else "Purchase Taxes and Charges Template",
                m.tax_template,
            )
            if template.get("company") != self.cfg.company or template.get("disabled"):
                raise ValueError("Wrong-company or disabled tax template")
        for line in m.lines:
            item = self.erp.get("Item", line.item_code)
            if (
                item.get("disabled")
                or (dt == "Sales Invoice" and not item.get("is_sales_item"))
                or (dt == "Purchase Invoice" and not item.get("is_purchase_item"))
            ):
                raise ValueError("Item unavailable for invoice type")
        if m.billing_address:
            addr = self.erp.get("Address", m.billing_address)
            if not any(
                r.get("link_doctype") == party_type and r.get("link_name") == m.party
                for r in addr.get("links", [])
            ):
                raise ValueError("Address belongs to another party")
        data = {
            "company": self.cfg.company,
            party_type.lower(): m.party,
            "posting_date": str(m.posting_date),
            "due_date": str(m.due_date),
            "currency": m.currency,
            "conversion_rate": str(m.conversion_rate),
            "docstatus": 0,
            "items": [
                {
                    "item_code": line.item_code,
                    "qty": str(line.quantity),
                    "rate": str(line.rate),
                    **({"description": line.description} if line.description else {}),
                }
                for line in m.lines
            ],
            self.cfg.reference_field: "LedgerGate:" + digest(source),
        }
        if m.billing_address:
            data[
                "customer_address" if dt == "Sales Invoice" else "supplier_address"
            ] = m.billing_address
        if m.tax_template:
            data["taxes_and_charges"] = m.tax_template
        if dt == "Purchase Invoice":
            if not m.supplier_invoice_number or not m.supplier_invoice_date:
                raise ValueError("Supplier bill number and date required")
            data.update(
                bill_no=m.supplier_invoice_number,
                bill_date=str(m.supplier_invoice_date),
            )
        return data

    def invoice(self, dt, m: Invoice, source, name=None, modified=None):
        data = self.invoice_data(dt, m, source)
        payload = {
            "doctype": dt,
            "data": data,
            "expected_total": str(m.expected_total),
            "tax_basis": m.tax_basis,
            "name": name,
            "modified": modified,
        }

        def run(p):
            if name:
                old = self.scoped(dt, name, draft=True)
                if old["modified"] != modified:
                    raise PreflightRejected("Stale invoice revision")
                party = "customer" if dt == "Sales Invoice" else "supplier"
                if old.get(party) != data[party]:
                    raise PreflightRejected("Changing invoice party is not allowed")
                # Retain original immutable source marker on edits.
                data[self.cfg.reference_field] = (
                    old.get(self.cfg.reference_field) or data[self.cfg.reference_field]
                )
                ret = self.erp.update(dt, name, data)
            else:
                filters = [
                    ["company", "=", self.cfg.company],
                    [self.cfg.reference_field, "=", data[self.cfg.reference_field]],
                ]
                if list(self.erp.all(dt, ["name"], filters)):
                    raise PreflightRejected(
                        "ERP source marker already exists; reconcile"
                    )
                if dt == "Purchase Invoice" and list(
                    self.erp.all(
                        dt,
                        ["name"],
                        [
                            ["company", "=", self.cfg.company],
                            ["supplier", "=", m.party],
                            ["bill_no", "=", m.supplier_invoice_number],
                            ["docstatus", "!=", 2],
                        ],
                    )
                ):
                    raise PreflightRejected("Duplicate supplier invoice")
                ret = self.erp.create(dt, data)
            doc = self.scoped(dt, ret["name"], draft=True)
            exact_amount(doc, m.expected_total)
            if doc.get("currency") != m.currency:
                raise ValueError("Currency mismatch")
            party_field = "customer" if dt == "Sales Invoice" else "supplier"
            if (
                doc.get(party_field) != m.party
                or str(doc.get("posting_date")) != str(m.posting_date)
                or str(doc.get("due_date")) != str(m.due_date)
                or Decimal(str(doc.get("conversion_rate"))) != m.conversion_rate
            ):
                raise ValueError("Invoice identity/date/rate mismatch")
            if m.tax_template and doc.get("taxes_and_charges") != m.tax_template:
                raise ValueError("Tax template mismatch")
            if (
                m.billing_address
                and doc.get(
                    "customer_address" if dt == "Sales Invoice" else "supplier_address"
                )
                != m.billing_address
            ):
                raise ValueError("Billing address mismatch")
            # Verify line content and identity; ERP may normalize numbers.
            if len(doc.get("items", [])) != len(m.lines):
                raise ValueError("Invoice lines mismatch")
            for row, line in zip(doc["items"], m.lines, strict=True):
                if (
                    row.get("item_code") != line.item_code
                    or Decimal(str(row.get("qty"))) != line.quantity
                    or Decimal(str(row.get("rate"))) != line.rate
                ):
                    raise ValueError("Invoice line mismatch")
            return {
                "verified": True,
                "doctype": dt,
                "name": doc["name"],
                "docstatus": 0,
                "total": str(doc["grand_total"]),
                "currency": doc["currency"],
                "modified": doc["modified"],
                "tax_basis": m.tax_basis,
            }

        return self.routine(source, "invoice_draft", payload, run)

    def invoices(self, dt, limit=50, start=0):
        return self.erp.list(
            dt,
            [
                "name",
                "company",
                "posting_date",
                "currency",
                "grand_total",
                "docstatus",
                "modified",
            ],
            [["company", "=", self.cfg.company]],
            limit=limit,
            start=start,
        )

    def validate(self, dt, name, expected_total):
        doc = self.scoped(dt, name)
        exact_amount(doc, expected_total)
        return {
            "valid": True,
            "name": name,
            "docstatus": doc["docstatus"],
            "total": str(doc["grand_total"]),
            "currency": doc["currency"],
            "revision": doc["modified"],
            "hash": digest(doc),
        }

    def pdf(self, dt, name):
        doc = self.scoped(dt, name)
        data = self.erp.pdf(dt, name, self.cfg.print_format)
        if doc["docstatus"] == 0:
            data = draft_watermark(data)
        if len(data) > 20_000_000:
            raise ValueError("PDF exceeds size limit")
        folder = self.cfg.state / "pdf"
        folder.mkdir(mode=0o700, parents=True, exist_ok=True)
        # Keep frozen approved artifacts; refuse new renders at quota rather than silently deleting them.
        if (
            sum(x.stat().st_size for x in folder.glob("*.pdf") if x.is_file())
            + len(data)
            > 512 * 1024 * 1024
        ):
            raise ValueError(
                "PDF storage quota reached; operator retention review required"
            )
        id = str(uuid.uuid4())
        path = folder / (id + ".pdf")
        fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(fd, "wb") as f:
            f.write(data)
        return {
            "artifact_id": id,
            "resource_uri": "ledgergate://pdf/" + id,
            "sha256": hashlib.sha256(data).hexdigest(),
            "size": len(data),
            "docstatus": doc["docstatus"],
            "draft": doc["docstatus"] == 0,
        }

    def payment(self, m: Payment, source):
        self.erp.get(m.party_type, m.party)
        for a in (m.paid_from, m.paid_to):
            if self.erp.get("Account", a).get("company") != self.cfg.company:
                raise ValueError("Wrong-company account")
        data = {
            "company": self.cfg.company,
            "docstatus": 0,
            "payment_type": "Receive" if m.party_type == "Customer" else "Pay",
            "party_type": m.party_type,
            "party": m.party,
            "posting_date": str(m.posting_date),
            "paid_from": m.paid_from,
            "paid_to": m.paid_to,
            "paid_amount": str(m.paid_amount),
            "received_amount": str(m.received_amount),
            "source_exchange_rate": str(m.source_exchange_rate),
            "target_exchange_rate": str(m.target_exchange_rate),
            "reference_no": m.reference_no,
            "reference_date": str(m.reference_date),
        }

        def run(p):
            if list(
                self.erp.all(
                    "Payment Entry",
                    ["name"],
                    [
                        ["company", "=", self.cfg.company],
                        ["party", "=", m.party],
                        ["reference_no", "=", m.reference_no],
                        ["docstatus", "!=", 2],
                    ],
                )
            ):
                raise PreflightRejected("Possible duplicate payment")
            d = self.scoped(
                "Payment Entry",
                self.erp.create("Payment Entry", data)["name"],
                draft=True,
            )
            for k in ("paid_amount", "received_amount"):
                if Decimal(str(d[k])) != Decimal(data[k]):
                    raise ValueError("Payment amount mismatch")
            return {
                "verified": True,
                "doctype": "Payment Entry",
                "name": d["name"],
                "docstatus": 0,
            }

        return self.routine(
            source, "payment_draft", {"doctype": "Payment Entry", "data": data}, run
        )

    def report(self, report, from_date, to_date, fiscal_year=None):
        if to_date < from_date:
            raise ValueError("Invalid date range")
        filters = {
            "company": self.cfg.company,
            "from_date": str(from_date),
            "to_date": str(to_date),
        }
        if fiscal_year:
            filters["fiscal_year"] = fiscal_year
        if report in ("Profit and Loss Statement", "Balance Sheet"):
            filters.update(
                filter_based_on="Date Range",
                period_start_date=str(from_date),
                period_end_date=str(to_date),
                periodicity="Yearly",
                from_fiscal_year=fiscal_year,
                to_fiscal_year=fiscal_year,
            )
        return self.erp.report(report, filters)

    def _bank_context(self, name, erp=None):
        e = erp or self.erp
        bank = e.get("Bank Transaction", name)
        account = e.get("Bank Account", bank["bank_account"])
        if (
            account.get("company") != self.cfg.company
            or bank.get("company", self.cfg.company) != self.cfg.company
        ):
            raise ValueError("Wrong bank company")
        ledger = e.get("Account", account["account"])
        if ledger.get("company") != self.cfg.company:
            raise ValueError("Wrong bank ledger company")
        dep = Decimal(str(bank.get("deposit") or 0))
        wd = Decimal(str(bank.get("withdrawal") or 0))
        if (dep > 0) == (wd > 0) or bank.get("docstatus") != 1:
            raise ValueError("Single-direction submitted bank transaction required")
        amount = Decimal(str(bank.get("unallocated_amount") or 0))
        if amount <= 0 or bank.get("payment_entries") or amount != max(dep, wd):
            raise ValueError("Only unallocated single transactions supported")
        return (
            bank,
            account["account"],
            ledger.get("account_currency"),
            "Receive" if dep else "Pay",
            amount,
        )

    def _match_payment(self, payment, account, currency, direction, amount, erp=None):
        d = self.scoped("Payment Entry", payment, erp=erp)
        field = "paid_to" if direction == "Receive" else "paid_from"
        amt = "received_amount" if direction == "Receive" else "paid_amount"
        cur = field + "_account_currency"
        if (
            d.get("docstatus") != 1
            or d.get("payment_type") != direction
            or d.get(field) != account
            or d.get(cur) != currency
            or Decimal(str(d[amt])) != amount
        ):
            raise ValueError("Voucher account, currency, direction or amount mismatch")
        if d.get("clearance_date"):
            raise ValueError("Voucher already cleared")
        return d

    def bank_candidates(
        self, bank_transaction, payment_entry=None, source_id=None, reason=None
    ):
        bank, account, currency, direction, amount = self._bank_context(
            bank_transaction
        )
        if payment_entry:
            if not source_id or not reason:
                raise ValueError("Source ID and reason required")
            payment = self._match_payment(
                payment_entry, account, currency, direction, amount
            )
            return self.store.create(
                source_id,
                "bank_reconcile",
                {
                    "doctype": "Bank Transaction",
                    "name": bank_transaction,
                    "document_hash": digest(bank),
                    "payment": payment_entry,
                    "payment_hash": digest(payment),
                    "amount": str(amount),
                    "reason": reason,
                },
            )
        candidates = []
        for r in self.erp.all(
            "Payment Entry",
            ["name"],
            [
                ["company", "=", self.cfg.company],
                ["docstatus", "=", 1],
                ["payment_type", "=", direction],
            ],
        ):
            try:
                d = self._match_payment(r["name"], account, currency, direction, amount)
                candidates.append(
                    {
                        "name": d["name"],
                        "reference_no": d.get("reference_no"),
                        "posting_date": d.get("posting_date"),
                    }
                )
            except ValueError:
                continue
            if len(candidates) >= 100:
                break
        return {
            "bank_transaction": bank_transaction,
            "amount": str(amount),
            "currency": currency,
            "candidates": candidates,
            "status": "REVIEW_REQUIRED",
            "executed": False,
        }

    def plan(self, kind, dt, name, source, reason, **extras):
        if dt not in FINANCIAL:
            raise ValueError("Unsupported document")
        doc = self.scoped(dt, name)
        expected = 0 if kind in ("submit", "delete") else 1
        if doc.get("docstatus") != expected:
            raise ValueError("Unexpected document status")
        if kind == "delete" and not self.cfg.allow_delete:
            raise ValueError("Deletion disabled")
        if kind == "send":
            # Repeated prepare with the same source must not regenerate a different PDF.
            with self.store.db() as c:
                old = c.execute(
                    "SELECT id FROM operations WHERE source=?", (source,)
                ).fetchone()
            if old:
                saved = self.store.get(old["id"])
                p = saved["payload"]
                if (
                    saved["kind"] != "send"
                    or p.get("name") != name
                    or p.get("document_hash") != digest(doc)
                    or p.get("recipient") != extras.get("recipient")
                    or p.get("reason") != reason
                ):
                    raise ValueError("Source ID reused with different send content")
                return saved
            artifact = self.pdf(dt, name)
            extras["pdf_sha256"] = artifact["sha256"]
            extras["pdf_artifact_id"] = artifact["artifact_id"]
        if kind == "submit" and dt in INVOICES:
            if not extras.get("tax_basis") or any(
                word in norm(extras["tax_basis"])
                for word in ("unresolved", "unknown", "pending", "unverified")
            ):
                raise ValueError("Tax classification required for submission")
            exact_amount(doc, extras["expected_total"])
        if kind == "submit" and dt == "Journal Entry":
            rows = doc.get("accounts", [])
            if not rows or sum(
                (Decimal(str(r.get("debit") or 0)) for r in rows), Decimal(0)
            ) != sum((Decimal(str(r.get("credit") or 0)) for r in rows), Decimal(0)):
                raise ValueError("Unbalanced journal")
        payload = {
            "doctype": dt,
            "name": name,
            "document_hash": digest(doc),
            "modified": doc.get("modified"),
            "reason": reason,
            **extras,
        }
        return self.store.create(source, kind, payload)

    def operator_execute(self, id, operator):
        op = self.store.get(id)

        def run(p):
            dt, name = p["doctype"], p["name"]
            kind = op["kind"]
            if kind == "bank_reconcile":
                bank, account, currency, direction, amount = self._bank_context(
                    name, operator
                )
                payment = self._match_payment(
                    p["payment"], account, currency, direction, amount, operator
                )
                if (
                    digest(bank) != p["document_hash"]
                    or digest(payment) != p["payment_hash"]
                    or amount != Decimal(p["amount"])
                ):
                    raise PreflightRejected("Bank/voucher changed since approval")
                operator.rpc(
                    "erpnext.accounts.doctype.bank_reconciliation_tool.bank_reconciliation_tool.reconcile_vouchers",
                    {
                        "bank_transaction_name": name,
                        "vouchers": [
                            {
                                "payment_doctype": "Payment Entry",
                                "payment_name": p["payment"],
                            }
                        ],
                    },
                    write=True,
                )
                actual = operator.get("Bank Transaction", name)
                matches = [
                    x
                    for x in actual.get("payment_entries", [])
                    if x.get("payment_document") == "Payment Entry"
                    and x.get("payment_entry") == p["payment"]
                ]
                if (
                    len(matches) != 1
                    or Decimal(str(matches[0]["allocated_amount"])) != amount
                    or Decimal(str(actual["unallocated_amount"])) != 0
                ):
                    raise ValueError("Bank reconciliation read-back mismatch")
                return {
                    "verified": True,
                    "doctype": dt,
                    "name": name,
                    "payment": p["payment"],
                    "allocated_amount": str(amount),
                }
            doc = self.scoped(dt, name, erp=operator)
            if digest(doc) != p["document_hash"]:
                raise PreflightRejected("Document changed since approval")
            kind = op["kind"]
            if kind == "submit":
                operator.submit(dt, name, document=doc)
                actual = self.scoped(dt, name, erp=operator)
                if actual.get("docstatus") != 1:
                    raise ValueError("Submit read-back failed")
                if dt in INVOICES:
                    exact_amount(actual, p["expected_total"])
            elif kind == "cancel":
                operator.cancel(dt, name)
                actual = self.scoped(dt, name, erp=operator)
                if actual.get("docstatus") != 2:
                    raise ValueError("Cancel read-back failed")
            elif kind == "delete":
                if not self.cfg.allow_delete:
                    raise ValueError("Deletion disabled")
                operator.delete(dt, name)
                if any(
                    r["name"] == name
                    for r in operator.all(dt, ["name"], [["name", "=", name]])
                ):
                    raise ValueError("Delete read-back failed")
                return {"verified": True, "doctype": dt, "name": name, "deleted": True}
            elif kind == "send":
                # Explicit operator SMTP configuration, no automatic retry.
                import smtplib
                import ssl
                from email.message import EmailMessage

                recipient = p["recipient"]
                allowed = {
                    x.strip().casefold()
                    for x in os.environ.get("LEDGERGATE_ALLOWED_RECIPIENTS", "").split(
                        ","
                    )
                    if x.strip()
                }
                if recipient.casefold() not in allowed:
                    raise ValueError("Recipient not allowlisted")
                sender = os.environ["SMTP_FROM"]
                msg = EmailMessage()
                msg["From"] = sender
                msg["To"] = recipient
                msg["Subject"] = "Invoice " + name
                msg.set_content("Please find the invoice attached.")
                pdf = (
                    self.cfg.state
                    / "pdf"
                    / (str(uuid.UUID(p["pdf_artifact_id"])) + ".pdf")
                ).read_bytes()
                if hashlib.sha256(pdf).hexdigest() != p["pdf_sha256"]:
                    raise ValueError("Rendered PDF differs from approved content")
                msg.add_attachment(
                    pdf, maintype="application", subtype="pdf", filename="invoice.pdf"
                )
                with smtplib.SMTP_SSL(
                    os.environ["SMTP_HOST"],
                    int(os.environ.get("SMTP_PORT", "465")),
                    context=ssl.create_default_context(),
                    timeout=30,
                ) as smtp:
                    smtp.login(os.environ["SMTP_USER"], os.environ["SMTP_PASSWORD"])
                    if smtp.send_message(msg):
                        raise ValueError("SMTP refused recipient")
                return {
                    "verified": True,
                    "doctype": dt,
                    "name": name,
                    "smtp_accepted": True,
                    "delivery_confirmed": False,
                }
            else:
                raise ValueError("Not an operator operation")
            return {
                "verified": True,
                "doctype": dt,
                "name": name,
                "docstatus": actual["docstatus"],
            }

        if op["kind"] not in ("submit", "cancel", "delete", "send", "bank_reconcile"):
            raise ValueError("Not a privileged operation")
        return self.store.execute(id, run)

    def validate_transaction(self, dt, name):
        d = self.scoped(dt, name)
        status = d.get("docstatus")
        if status not in (0, 1, 2):
            raise ValueError("Invalid docstatus")
        if dt in INVOICES and (
            not d.get("items") or Decimal(str(d.get("grand_total", -1))) < 0
        ):
            raise ValueError("Invalid invoice totals/lines")
        if (
            dt == "Payment Entry"
            and min(
                Decimal(str(d.get("paid_amount", 0))),
                Decimal(str(d.get("received_amount", 0))),
            )
            <= 0
        ):
            raise ValueError("Invalid payment amounts")
        if dt == "Journal Entry":
            rows = d.get("accounts", [])
            if len(rows) < 2 or sum(
                (Decimal(str(r.get("debit") or 0)) for r in rows), Decimal(0)
            ) != sum((Decimal(str(r.get("credit") or 0)) for r in rows), Decimal(0)):
                raise ValueError("Unbalanced journal")
        return {
            "valid": True,
            "name": name,
            "docstatus": status,
            "revision": d["modified"],
            "company": d["company"],
            "hash": digest(d),
            "scope": "structural validation; not tax advice or a posting authorization",
        }

    def reconcile(self, id):
        op = self.store.get(id)
        p = op["payload"]
        # Read only; never automatically clear unknown or reissue the operation.
        matches = []
        lookup_error = None
        if p.get("doctype") and p.get("name"):
            try:
                matches = [self.erp.get(p["doctype"], p["name"])]
            except (ERPError, KeyError) as exc:
                lookup_error = type(exc).__name__
        elif p.get("doctype") in INVOICES and p.get("data"):
            matches = list(
                self.erp.all(
                    p["doctype"],
                    ["name", "docstatus", "grand_total", "modified"],
                    [
                        [
                            self.cfg.reference_field,
                            "=",
                            p["data"][self.cfg.reference_field],
                        ],
                        ["company", "=", self.cfg.company],
                    ],
                )
            )
        elif p.get("doctype") in (
            "Customer",
            "Supplier",
            "Address",
            "Contact",
        ) and p.get("data"):
            field = {
                "Customer": "customer_name",
                "Supplier": "supplier_name",
                "Address": "address_title",
                "Contact": "first_name",
            }[p["doctype"]]
            matches = list(
                self.erp.all(
                    p["doctype"], ["name", "modified"], [[field, "=", p["data"][field]]]
                )
            )
        return {
            "operation_id": id,
            "state": op["state"],
            "matches": [
                {k: r.get(k) for k in ("name", "docstatus", "grand_total", "modified")}
                for r in matches
            ],
            "requires_operator_review": True,
            "lookup_error": lookup_error,
        }
