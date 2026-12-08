"""Read-only ERP print adapter with immutable private exports.

The ERP remains authoritative. This archive freezes an observed submitted invoice
revision and template configuration; it is not evidence of tax clearance or signing.
"""

import fcntl
import hashlib
import json
import os
import re
import tempfile
from dataclasses import dataclass
from datetime import datetime, timezone
from io import BytesIO
from pathlib import Path
from urllib.parse import urlsplit

from pypdf import PdfReader

from .erp import ERP
from .store import canonical, digest

_MAX_PDF = 20_000_000
_MAX_ARCHIVE = 512 * 1024 * 1024
_INVOICES = ("Sales Invoice", "Purchase Invoice")


@dataclass(frozen=True)
class PrintSettings:
    url: str
    company: str
    user: str
    key: str
    secret: str
    token: str
    state: Path
    print_format: str
    format_revision: str

    @classmethod
    def load(cls):
        def required(name):
            value = os.environ.get(name, "").strip()
            if not value:
                raise ValueError(f"Missing {name}")
            return value

        url = required("ERP_URL").rstrip("/")
        u = urlsplit(url)
        if (
            u.scheme != "https"
            or not u.hostname
            or u.username
            or u.password
            or u.query
            or u.fragment
            or u.path
        ):
            raise ValueError("ERP_URL must be an HTTPS origin")
        token = required("MCP_PRINT_TOKEN")
        if len(token) < 32:
            raise ValueError("MCP_PRINT_TOKEN must have at least 32 characters")
        return cls(
            url,
            required("ERP_COMPANY"),
            required("ERP_READ_USER"),
            required("ERP_READ_KEY"),
            required("ERP_READ_SECRET"),
            token,
            Path(required("LEDGERGATE_PRINT_STATE")),
            required("ERP_PRINT_FORMAT"),
            required("ERP_PRINT_FORMAT_REVISION"),
        )

    def connect(self):
        return ERP(self.url, self.key, self.secret, self.user)


class PrintArchive:
    def __init__(self, erp, cfg: PrintSettings):
        self.erp = erp
        self.cfg = cfg
        self.root = cfg.state / "submitted-exports"
        self.root.mkdir(mode=0o700, parents=True, exist_ok=True)
        if self.root.is_symlink() or self.root.stat().st_mode & 0o077:
            raise ValueError("Export archive must be a private directory")

    def snapshot(self, doctype, name):
        if doctype not in _INVOICES:
            raise ValueError("Only invoice exports are supported")
        d = self.erp.get(doctype, name)
        if d.get("company") != self.cfg.company or d.get("name") != name:
            raise ValueError("Invoice identity or company mismatch")
        if d.get("docstatus") != 1:
            raise ValueError("Only submitted invoices can be exported here")
        if not d.get("modified") or not d.get("currency") or d.get("grand_total") is None:
            raise ValueError("Missing authoritative invoice fields")
        return {
            "company": self.cfg.company,
            "doctype": doctype,
            "name": name,
            "docstatus": 1,
            "revision": d["modified"],
            "document_sha256": digest(d),
            "currency": d["currency"],
            "grand_total": str(d["grand_total"]),
            "print_format": self.cfg.print_format,
            "format_revision": self.cfg.format_revision,
        }

    def _read(self, artifact_id):
        if not re.fullmatch(r"[a-f0-9]{64}", artifact_id):
            raise ValueError("Invalid artifact identifier")
        folder = self.root / artifact_id
        receipt = json.loads((folder / "receipt.json").read_text())
        data = (folder / "document.pdf").read_bytes()
        if (
            receipt.get("artifact_id") != artifact_id
            or receipt.get("source", {}).get("company") != self.cfg.company
            or digest(receipt["source"]) != artifact_id
            or len(data) != receipt.get("size")
            or hashlib.sha256(data).hexdigest() != receipt.get("sha256")
        ):
            raise ValueError("Archived export integrity mismatch")
        return receipt, data

    def resource(self, artifact_id):
        return self._read(artifact_id)[1]

    def export(self, doctype, name, expected_revision):
        # Serialized per private archive. Prevents simultaneous writers exceeding
        # the quota or creating competing copies of the same frozen revision.
        fd = os.open(self.root / ".export.lock", os.O_CREAT | os.O_RDWR, 0o600)
        with os.fdopen(fd, "rb+") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            source = self.snapshot(doctype, name)
            if source["revision"] != expected_revision:
                raise ValueError("Invoice revision changed; re-read before export")
            artifact_id = digest(source)
            target = self.root / artifact_id
            if target.exists():
                return self._read(artifact_id)[0]

            data = self.erp.pdf(doctype, name, self.cfg.print_format)
            if not data.startswith(b"%PDF-") or len(data) > _MAX_PDF:
                raise ValueError("Invalid or oversized PDF")
            reader = PdfReader(BytesIO(data), strict=True)
            if reader.is_encrypted or not 1 <= len(reader.pages) <= 500:
                raise ValueError("Unsupported PDF")
            if self.snapshot(doctype, name) != source:
                raise ValueError("Invoice changed while rendering; export discarded")
            receipt = {
                "artifact_id": artifact_id,
                "resource_uri": "ledgergate://print/" + artifact_id,
                "sha256": hashlib.sha256(data).hexdigest(),
                "size": len(data),
                "pages": len(reader.pages),
                "exported_at": datetime.now(timezone.utc).isoformat(),
                "source": source,
                "signature_verified": False,
                "tax_verified": False,
                "sent": False,
            }
            receipt_bytes = (canonical(receipt) + "\n").encode()
            # Count retained orphan staging files as well as completed exports.
            # Do not silently delete any archived material.
            used = sum(p.stat().st_size for p in self.root.rglob("*") if p.is_file())
            if used + len(data) + len(receipt_bytes) > _MAX_ARCHIVE:
                raise ValueError("Private archive quota reached")
            # Staging directory and atomic rename: consumers never see a
            # partially written PDF/receipt pair.
            with tempfile.TemporaryDirectory(prefix=".staging-", dir=self.root) as tmp:
                stage = Path(tmp) / artifact_id
                stage.mkdir(mode=0o700)
                for filename, payload in (
                    ("document.pdf", data),
                    ("receipt.json", receipt_bytes),
                ):
                    out = os.open(
                        stage / filename, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600
                    )
                    with os.fdopen(out, "wb") as file:
                        file.write(payload)
                        file.flush()
                        os.fsync(file.fileno())
                stage.rename(target)
            return self._read(artifact_id)[0]
