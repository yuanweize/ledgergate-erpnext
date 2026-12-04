import os
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import urlsplit


@dataclass(frozen=True)
class Settings:
    url: str
    company: str
    draft_user: str
    draft_key: str
    draft_secret: str
    token: str
    state: Path
    print_format: str = "Standard"
    reference_field: str = "remarks"
    operator_user: str = ""
    operator_key: str = ""
    operator_secret: str = ""
    allow_delete: bool = False

    @classmethod
    def load(cls, *, operator_only=False):
        def required(k):
            v = os.environ.get(k, "").strip()
            if not v:
                raise ValueError(f"Missing {k}")
            return v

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
        token = required("MCP_OPERATOR_TOKEN" if operator_only else "MCP_TOKEN")
        if len(token) < 32:
            raise ValueError("MCP_TOKEN must have at least 32 characters")
        field = os.getenv("ERP_REFERENCE_FIELD", "remarks")
        if field != "remarks" and not field.startswith("custom_"):
            raise ValueError("Use remarks or a configured custom reference field")
        return cls(
            url,
            required("ERP_COMPANY"),
            "" if operator_only else required("ERP_DRAFT_USER"),
            "" if operator_only else required("ERP_DRAFT_KEY"),
            "" if operator_only else required("ERP_DRAFT_SECRET"),
            token,
            Path(os.getenv("LEDGERGATE_STATE", "./state")),
            os.getenv("ERP_PRINT_FORMAT", "Standard"),
            field,
            os.getenv("ERP_OPERATOR_USER", ""),
            os.getenv("ERP_OPERATOR_KEY", ""),
            os.getenv("ERP_OPERATOR_SECRET", ""),
            os.getenv("LEDGERGATE_ALLOW_DELETE") == "1",
        )
