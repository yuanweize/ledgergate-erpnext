# Paperclip native approvals

Official references: [Tool Gateway API](https://docs.paperclip.ing/reference/api/tool-gateway/) and [MCP access governance](https://github.com/paperclipai/paperclip/blob/master/doc/MCP-ACCESS-GOVERNANCE.md).

Use Paperclip's **native** Tool Gateway / connector permissions, not a custom approval UI.

## Routine connector

Create a remote Streamable HTTP MCP connector called LedgerGate — Drafts. Authentication: Key or token. Use the private HTTPS endpoint and the routine bearer. Select finance agents only. Allow routine tools after staging acceptance; set high-risk preparation tools to Allowed or Ask first according to policy (they cannot commit financial records). Keep deletion off. The tool schema returns exact IDs and frozen request hashes.

## Optional single-approval execution connector

The default local CLI path is the stronger standalone separation. To avoid a second manual step when Paperclip itself is the approval authority, enable the optional operator service with explicit trusted-broker mode. It is not enabled by default.

1. Run operator service on a separate endpoint, separate bearer and distinct ERP credentials. Only the trusted Paperclip Tool Gateway stores this bearer. No Agent may receive it as an environment variable or retrieve it from a secrets tool.
2. Connect LedgerGate — Operator. It exposes exactly one tool, `execute_frozen_operation(operation_id, request_hash, reviewed_payload)`.
3. Configure that action **Ask first**, never Allowed or Always allow. Disable trust-rule promotion for this tool operationally. Limit connector access to finance agents and reviewers. Restrict network ingress to Paperclip's gateway identity.
4. The agent first prepares a frozen request using Drafts, then calls the operator tool with exact payload and hash. Review the complete payload, document revision/hash, amount, tax basis, recipient/attachment hash (if applicable) in Paperclip. Approve once in the native UI.
5. Paperclip validates its own canonical argument hash and executes the same tool. LedgerGate checks the frozen hash, unchanged ERP document, state, operation kind, expiry, exclusive claim and read-back.
6. The receipt records the configured trusted broker identity, not an independently proven human identity. Paperclip retains actual human approval audit. Correlate by operation ID/hash.

**Trust limitation:** generic remote MCP does not transmit a signed Paperclip human approval assertion by default. In this mode possession of the operator bearer authorizes the operation. Native approval enforcement, broker isolation and secret non-disclosure are deployment prerequisites. If any of these cannot be demonstrated, do not enable operator MCP; use the local interactive CLI instead. A signed external approval protocol is a future enhancement, not a currently shipped feature.

## Required staging acceptance

Unauthenticated operator call rejects; routine bearer rejects; unapproved Paperclip action produces a review request and **no ERP write**; changed payload rejects; approval submits a synthetic draft exactly once; repeated click returns existing receipt; denied/expired/revoked approval does not execute; restart preserves journal; token cannot be resolved by agents; wrong-company and stale documents reject. This suite is partly covered by isolated fixtures; actual Paperclip-to-ERP end-to-end approval remains unverified.

Telegram may notify and link to Paperclip native review. No Telegram bot can independently approve privileged actions in this release.
