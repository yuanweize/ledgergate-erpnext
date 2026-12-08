import argparse
import getpass
import json
import os
import sys

from .config import Settings
from .erp import ERP
from .server import serve
from .service import Finance


def main():
    p = argparse.ArgumentParser(prog="ledgergate")
    sub = p.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("serve")
    s.add_argument("--host", default="127.0.0.1")
    s.add_argument("--port", type=int, default=8080)
    sub.add_parser("stdio")
    pr = sub.add_parser("serve-print")
    pr.add_argument("--host", default="127.0.0.1")
    pr.add_argument("--port", type=int, default=8082)
    b = sub.add_parser("serve-operator")
    b.add_argument("--host", default="127.0.0.1")
    b.add_argument("--port", type=int, default=8081)
    q = sub.add_parser("inspect")
    q.add_argument("id")
    q = sub.add_parser("approve-execute")
    q.add_argument("id")
    q = sub.add_parser("close-unknown")
    q.add_argument("id")
    args = p.parse_args()
    if args.cmd == "serve-print":
        from .print_export import PrintArchive, PrintSettings
        from .server import serve_print

        cfg = PrintSettings.load()
        return serve_print(PrintArchive(cfg.connect(), cfg), args.host, args.port)
    if args.cmd == "serve-operator":
        if os.getenv("LEDGERGATE_TRUST_EXTERNAL_APPROVAL_BROKER") != "1":
            raise SystemExit(
                "Privileged broker mode disabled; explicit trust configuration required"
            )
        cfg = Settings.load(operator_only=True)
        if not (cfg.operator_user and cfg.operator_key and cfg.operator_secret):
            raise SystemExit("Dedicated operator identity required")
        operator = ERP(
            cfg.url, cfg.operator_key, cfg.operator_secret, cfg.operator_user
        )
        from .server import serve_operator

        return serve_operator(
            Finance(operator, cfg),
            operator,
            args.host,
            args.port,
            os.environ.get("LEDGERGATE_BROKER_NAME", ""),
        )
    cfg = Settings.load()
    erp = ERP(cfg.url, cfg.draft_key, cfg.draft_secret, cfg.draft_user)
    f = Finance(erp, cfg)
    if args.cmd == "serve":
        return serve(f, args.host, args.port)
    if args.cmd == "stdio":
        from .server import create_server

        return create_server(f).run()
    op = f.store.get(args.id)
    if args.cmd == "inspect":
        print(json.dumps(op, indent=2))
        return
    if not sys.stdin.isatty() or not sys.stderr.isatty():
        raise SystemExit("Interactive trusted operator terminal required")
    if args.cmd == "close-unknown":
        print(json.dumps(f.reconcile(args.id), indent=2))
        if (
            getpass.getpass("Enter full request hash after manual reconciliation: ")
            != op["hash"]
        ):
            raise SystemExit("Reconciliation rejected")
        evidence = input("Describe verified external outcome and evidence: ")
        print(
            json.dumps(
                f.store.close_unknown(args.id, getpass.getuser(), evidence), indent=2
            )
        )
        return
    if op["kind"] not in ("submit", "cancel", "delete", "send", "bank_reconcile"):
        raise SystemExit("Not a privileged request")
    if not (cfg.operator_key and cfg.operator_secret and cfg.operator_user):
        raise SystemExit("Operator credentials not configured")
    if cfg.operator_user == cfg.draft_user:
        raise SystemExit("Use separate operator identity")
    print(json.dumps(op, indent=2))
    if getpass.getpass("Enter full request hash to approve: ") != op["hash"]:
        raise SystemExit("Approval rejected")
    actor = getpass.getuser()
    operator = ERP(cfg.url, cfg.operator_key, cfg.operator_secret, cfg.operator_user)
    f.store.approve(op["id"], op["hash"], actor)
    print(json.dumps(f.operator_execute(op["id"], operator), indent=2))


if __name__ == "__main__":
    main()
