"""Generate the public tool catalog directly from the MCP runtime."""

import asyncio
import json
import tempfile
from pathlib import Path

from ledgergate.config import Settings
from ledgergate.server import create_operator_server, create_server
from ledgergate.service import Finance


async def main():
    with tempfile.TemporaryDirectory() as d:
        f = Finance(
            None,
            Settings(
                "https://example.invalid",
                "Example",
                "draft",
                "fixture",
                "fixture",
                "x" * 40,
                Path(d),
            ),
        )
        routine = await create_server(f).list_tools()
        operator = await create_operator_server(f, None, "fixture").list_tools()
    data = {
        "routine": [
            t.model_dump(mode="json", exclude_none=True, by_alias=True) for t in routine
        ],
        "operator": [
            t.model_dump(mode="json", exclude_none=True, by_alias=True)
            for t in operator
        ],
    }
    Path("docs/tool-catalog.json").write_text(
        json.dumps(data, indent=2, ensure_ascii=False) + "\n"
    )
    lines = [
        "# Tool catalog",
        "",
        "Generated from the running MCP SDK. The routine service exposes 34 tools. The separately enabled privileged service exposes one additional tool.",
        "",
        "| Tool | Recommended Paperclip policy | Description |",
        "|---|---|---|",
    ]
    for t in routine:
        policy = (
            "Off"
            if t.name == "delete_financial_document"
            else "Allowed (prepare only)"
            if t.annotations.destructiveHint
            else "Allowed after staging"
        )
        lines.append(f"| `{t.name}` | {policy} | {t.description} |")
    lines.extend(
        [
            "",
            "## Privileged service",
            "",
            "| Tool | Policy |",
            "|---|---|",
            "| `execute_frozen_operation` | **Ask first, never Always allow** |",
            "",
            "The routine tool's success does not prove that a privileged action has executed. Inspect operation state and receipt. Deletion is disabled by default. See [Paperclip integration](paperclip.md).",
        ]
    )
    Path("docs/tools.md").write_text("\n".join(lines) + "\n")
    print(f"Generated {len(routine)} routine and {len(operator)} operator schemas")


if __name__ == "__main__":
    asyncio.run(main())
