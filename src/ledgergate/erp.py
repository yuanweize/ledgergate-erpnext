import json
from urllib.parse import quote

import requests


class ERPError(RuntimeError):
    pass


def segment(value):
    if (
        not isinstance(value, str)
        or not value
        or len(value) > 500
        or value in (".", "..")
        or "/" in value
        or "\\" in value
        or any(ord(c) < 32 for c in value)
    ):
        raise ValueError("Invalid ERP document identifier")
    return quote(value, safe="")


class ERP:
    def __init__(self, url, key, secret, expected_user):
        self.url = url
        self.session = requests.Session()
        self.session.trust_env = False
        self.session.headers.update(
            {"Authorization": f"token {key}:{secret}", "Accept": "application/json"}
        )
        if self.rpc("frappe.auth.get_logged_user") != expected_user:
            raise ERPError("Unexpected ERP identity")

    def request(self, method, path, **kwargs):
        try:
            r = self.session.request(
                method,
                self.url + "/" + path.lstrip("/"),
                timeout=(5, 40),
                allow_redirects=False,
                **kwargs,
            )
        except requests.RequestException:
            raise ERPError(
                "ERP transport failed; reconcile any write before retry"
            ) from None
        if not 200 <= r.status_code < 300:
            raise ERPError(f"ERP HTTP {r.status_code}; inspect document before retry")
        return r

    def rpc(self, method, params=None, *, write=False):
        r = self.request(
            "POST" if write else "GET",
            "api/method/" + method,
            **({"json": params or {}} if write else {"params": params or {}}),
        )
        return r.json().get("message")

    def get(self, dt, name):
        return self.request(
            "GET", "api/resource/" + segment(dt) + "/" + segment(name)
        ).json()["data"]

    def list(self, dt, fields, filters=None, *, limit=100, start=0):
        return self.request(
            "GET",
            "api/resource/" + segment(dt),
            params={
                "fields": json.dumps(fields),
                "filters": json.dumps(filters or []),
                "limit_page_length": limit,
                "limit_start": start,
                "order_by": "name asc",
            },
        ).json()["data"]

    def all(self, dt, fields, filters=None):
        for start in range(0, 100000, 100):
            rows = self.list(dt, fields, filters, start=start)
            yield from rows
            if len(rows) < 100:
                return
        raise ERPError("Inventory exceeds scan limit; narrow query")

    def create(self, dt, data):
        return self.request("POST", "api/resource/" + segment(dt), json=data).json()[
            "data"
        ]

    def update(self, dt, name, data):
        return self.request(
            "PUT", "api/resource/" + segment(dt) + "/" + segment(name), json=data
        ).json()["data"]

    def submit(self, dt, name, document=None):
        doc = document if document is not None else self.get(dt, name)
        return self.rpc("frappe.client.submit", {"doc": json.dumps(doc)}, write=True)

    def cancel(self, dt, name):
        return self.rpc(
            "frappe.client.cancel", {"doctype": dt, "name": name}, write=True
        )

    def delete(self, dt, name):
        self.request("DELETE", "api/resource/" + segment(dt) + "/" + segment(name))

    def report(self, name, filters):
        return self.rpc(
            "frappe.desk.query_report.run",
            {"report_name": name, "filters": json.dumps(filters)},
        )

    def pdf(self, dt, name, print_format):
        r = self.request(
            "GET",
            "api/method/frappe.utils.print_format.download_pdf",
            params={
                "doctype": dt,
                "name": name,
                "format": print_format,
                "no_letterhead": 0,
            },
            stream=True,
        )
        data = bytearray()
        try:
            for chunk in r.iter_content(65536):
                data.extend(chunk)
                if len(data) > 20_000_000:
                    raise ERPError("PDF exceeds size limit")
        finally:
            r.close()
        if not data.startswith(b"%PDF-"):
            raise ERPError("ERP did not return PDF")
        return bytes(data)
