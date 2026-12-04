import hashlib
import json
import sqlite3
import time
import uuid
from contextlib import contextmanager
from pathlib import Path


def canonical(x):
    return json.dumps(
        x, sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False
    )


def digest(x):
    return hashlib.sha256(canonical(x).encode()).hexdigest()


class PreflightRejected(ValueError):
    """A deterministic rejection before any write request was attempted."""


class Store:
    def __init__(self, path):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        with self.db() as c:
            c.executescript("""CREATE TABLE IF NOT EXISTS operations (
              id TEXT PRIMARY KEY, source TEXT UNIQUE NOT NULL, kind TEXT NOT NULL,
              payload TEXT NOT NULL, hash TEXT NOT NULL, state TEXT NOT NULL,
              result TEXT, created REAL NOT NULL, approved_by TEXT, approved_at REAL);
              CREATE TABLE IF NOT EXISTS audit (seq INTEGER PRIMARY KEY AUTOINCREMENT,
              operation_id TEXT, event TEXT, at REAL, actor TEXT);
            """)
        self.path.chmod(0o600)

    @contextmanager
    def db(self):
        c = sqlite3.connect(self.path, timeout=30)
        c.row_factory = sqlite3.Row
        try:
            with c:
                yield c
        finally:
            c.close()

    def event(self, c, id, event, actor):
        c.execute(
            "INSERT INTO audit(operation_id,event,at,actor) VALUES(?,?,?,?)",
            (id, event, time.time(), actor),
        )

    def get(self, id):
        with self.db() as c:
            r = c.execute("SELECT * FROM operations WHERE id=?", (id,)).fetchone()
        if not r:
            raise ValueError("Unknown operation")
        out = dict(r)
        out["payload"] = json.loads(out["payload"])
        out["result"] = json.loads(out["result"]) if out["result"] else None
        return out

    def create(self, source, kind, payload):
        if not source or len(source) > 250:
            raise ValueError("A stable source_id is required")
        h = digest({"kind": kind, "payload": payload})
        i = str(uuid.uuid4())
        with self.db() as c:
            c.execute("BEGIN IMMEDIATE")
            old = c.execute(
                "SELECT id,hash FROM operations WHERE source=?", (source,)
            ).fetchone()
            if old:
                if old["hash"] != h:
                    raise ValueError("Source ID reused with different content")
                i = old["id"]
            else:
                c.execute(
                    "INSERT INTO operations(id,source,kind,payload,hash,state,created) VALUES(?,?,?,?,?,'PROPOSED',?)",
                    (i, source, kind, canonical(payload), h, time.time()),
                )
                self.event(c, i, "PROPOSED", "gateway")
        return self.get(i)

    def approve(self, id, h, actor):
        with self.db() as c:
            n = c.execute(
                "UPDATE operations SET state='APPROVED',approved_by=?,approved_at=? WHERE id=? AND hash=? AND state='PROPOSED' AND created>?",
                (actor, time.time(), id, h, time.time() - 86400),
            ).rowcount
            if n != 1:
                raise ValueError("Approval mismatch, expired or already used")
            self.event(c, id, "APPROVED", actor)

    def execute(self, id, fn, *, routine=False):
        op = self.get(id)
        if op["state"] == "VERIFIED":
            return op
        expected = "PROPOSED" if routine else "APPROVED"
        with self.db() as c:
            # One writer across operations and processes; unknown outcome remains quarantined.
            c.execute("BEGIN IMMEDIATE")
            if c.execute(
                "SELECT 1 FROM operations WHERE state IN ('EXECUTING','UNKNOWN') LIMIT 1"
            ).fetchone():
                raise ValueError(
                    "Unresolved operation exists; reconcile before another write"
                )
            n = c.execute(
                "UPDATE operations SET state='EXECUTING' WHERE id=? AND state=? AND (? OR approved_at>?)",
                (id, expected, int(routine), time.time() - 900),
            ).rowcount
            if n != 1:
                raise ValueError("Operation not executable")
            self.event(
                c, id, "EXECUTING", "routine-policy" if routine else op["approved_by"]
            )
        try:
            result = fn(op["payload"])
            if not result.get("verified"):
                raise ValueError("Read-back unverified")
        except PreflightRejected:
            with self.db() as c:
                c.execute("UPDATE operations SET state='REJECTED' WHERE id=?", (id,))
                self.event(c, id, "REJECTED", "gateway")
            raise
        except Exception:  # noqa: BLE001 -- quarantine every uncertain mutation outcome
            with self.db() as c:
                c.execute("UPDATE operations SET state='UNKNOWN' WHERE id=?", (id,))
                self.event(c, id, "UNKNOWN", "gateway")
            raise RuntimeError(
                f"Operation {id} requires reconciliation; no automatic retry"
            ) from None
        with self.db() as c:
            c.execute(
                "UPDATE operations SET state='VERIFIED',result=? WHERE id=? AND state='EXECUTING'",
                (canonical(result), id),
            )
            self.event(c, id, "VERIFIED", "gateway")
        return self.get(id)

    def pending(self):
        with self.db() as c:
            rows = c.execute(
                "SELECT id,kind,state,hash,created FROM operations WHERE state IN ('PROPOSED','APPROVED','EXECUTING','UNKNOWN') ORDER BY created LIMIT 200"
            ).fetchall()
        return [dict(r) for r in rows]

    def close_unknown(self, id, actor, evidence):
        # Human records manual reconciliation; never turns uncertainty into an automatic retry.
        if len(evidence.strip()) < 20:
            raise ValueError("Detailed reconciliation evidence required")
        with self.db() as c:
            n = c.execute(
                "UPDATE operations SET state='RECONCILED_MANUALLY',result=? WHERE id=? AND state='UNKNOWN'",
                (
                    canonical(
                        {
                            "verified": False,
                            "manual_evidence": evidence,
                            "automatic_retry": False,
                        }
                    ),
                    id,
                ),
            ).rowcount
            if n != 1:
                raise ValueError("Operation not unresolved")
            self.event(c, id, "RECONCILED_MANUALLY", actor)
        return self.get(id)
