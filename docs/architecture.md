# Agent OS architecture (Phase 1)

State of the code on 2026-12-24. The specification is `context.txt`; decisions and changes are recorded in
[adr.md](adr.md). Nothing here has been deployed to AWS or run against a real model yet.

## 1. Overview

Agent OS is a multi-tenant agentic RAG platform. A fixed engine (`core/`) runs any use case described by a
folder in `packs/`. External systems are reached only through MCP tool servers (`mcp_servers/`). All AWS
resources are Terraform (`infra/`), one HCP Terraform / TFE workspace per customer. Phase 1 ships one use
case: accounts payable (AP) reconciliation.

```mermaid
flowchart LR
  C[Caller: IAM invoke] --> RT[AgentCore Runtime<br/>core/engine]
  RT --> BR[Bedrock models + Guardrail]
  RT --> KB[Knowledge Base] --> AU[(Aurora pgvector)]
  S3[(S3 documents)] --> KB
  S3 --> RT
  RT --> GW[AgentCore Gateway] --> L[MCP Lambdas<br/>erp_zoho, email_comms]
  RT --> MEM[AgentCore Memory]
  RT --> DDB[(DynamoDB<br/>approvals, audit, idempotency)]
  L --> DDB
  RT -- approval card --> SL[Slack / Teams]
  SL -- button --> API[API Gateway] --> CB[Callback Lambda] -- resume --> RT
```

### Design rules and where they are enforced

| Rule | Enforced in |
|---|---|
| No use-case logic in the engine | `packs/<id>/` supplies prompts, models, tools, domain and approval rules |
| Tools only through MCP | `core/engine/mcp_registry.py`, `infra/modules/mcp_runtime` |
| Tenant and domain isolation | `rag_client.py`, `orchestrator.py`, `memory.py` |
| Human approval for risky writes | `hitl_manager.py`, manifest `guardrails` |
| Customer owns secrets and keys | `infra/main.tf`, `infra/modules/database` |

## 2. Request flows

### 2.1 Processing an event

1. `runtime.py` receives `POST /invocations` with `{"action": "event", "event": {...}}`, validates it and
   checks the pack is listed in `ENABLED_PACKS`.
2. The orchestrator claims `event#<tenant>#<event_id>` so a repeated event is not processed twice.
3. It loads the pack and writes an `inbound` audit record.
4. Each attachment must be under `s3://<documents bucket>/<tenant_id>/`. The extraction model turns it
   into text, which is appended inside `<attachment>` tags.
5. Earlier turns of the session are loaded from AgentCore Memory.
6. The loop calls Bedrock Converse until the model stops, up to `max_iterations` (12 by default).
7. The turn is saved to memory and the result returned: `completed`, `pending_approval` or `duplicate`.

For each tool the model asks for:

| Case | Action |
|---|---|
| Not in the pack's allow-list | Error returned to the model |
| `search_knowledge_base` | Run by the engine with tenant and domain filters |
| Gated, and auto-approval rules pass | Audited as `auto_approved`, then run |
| Gated otherwise | Held; the run is saved and a card is sent |
| Anything else | Run at once |

In one model turn, ungated tools run immediately and all gated calls are collected into one card.

### 2.2 Approval and resume

```mermaid
sequenceDiagram
  participant E as Engine
  participant D as DynamoDB
  participant S as Slack
  participant C as Callback Lambda
  E->>D: save run (PENDING, 72 h expiry)
  E->>S: card with Approve / Reject
  S->>C: button click (signed)
  C->>C: verify signature and approver, queue itself
  C-->>S: "Decision received"
  C->>E: invoke runtime, action = resume
  E->>D: PENDING to EXECUTING or REJECTED (conditional write)
  E->>E: run the held tools (or return rejection), continue the loop
  E->>D: COMPLETED or FAILED
  C->>S: post the result
```

The conditional write lets only one decision win. The approver can instead call the IAM-authorized
`POST /approve/{approval_id}` with `{"tenant_id": "...", "approve": true}`.

### 2.3 AP reconciliation

`extract invoice → search rate card and SOP → get PO and goods receipt → match_invoice`, then:

- **Clean match:** `create_draft_bill`. Automatic if it equals the match result, total is at most 10,000
  and price variance at most 1%; otherwise approval is required.
- **Discrepancy:** `get_vendor`, then `draft_vendor_dispute_email` (needs approval). Once approved, it is sent
  through SES if `email_send_from` is set, and otherwise only saved as a draft.

## 3. Changes by module and folder

The repository has no commits yet, so this lists what Phase 1 added (ADR-001) and the later decisions
that shaped each part.

### 3.1 `core/schemas/` (added)

| File | Contents |
|---|---|
| `event.py` | `UniversalInboundEvent`. `tenant_id` and `use_case_id` are restricted to safe characters because they become S3 prefixes, keys and filters |
| `manifest.py` | `UseCaseManifest` and sub-models. Unknown fields are rejected, so a typo cannot silently drop a guardrail |
| `approval.py` | `PendingToolCall`, `UniversalApprovalCard` |

### 3.2 `core/engine/` (added)

| File | Responsibility |
|---|---|
| `orchestrator.py` | Generic agent loop, attachment extraction, tool gating, resume (ADR-007, ADR-008) |
| `manifest_loader.py` | Loads and validates a pack; blocks prompt paths outside it; applies `PRIMARY_MODEL_ID` / `EXTRACTION_MODEL_ID` overrides |
| `rag_client.py` | Knowledge Base retrieval with a mandatory `tenant_id` + `domain` filter; drops returned chunks not labelled for both |
| `mcp_registry.py` | `GatewayRegistry` (MCP over HTTP, SigV4) for AWS; `LocalRegistry` for tests |
| `hitl_manager.py` | Auto-approval check, pause, single-winner claim, finish. Saved state is limited to 350 KB |
| `memory.py` | AgentCore Memory with `actorId = tenant_id`; in-memory variant for tests |
| `stores.py` | Conditional-write store for approvals and idempotency (DynamoDB or memory) |
| `audit_logger.py` | Append-only trace keyed `tenant#session`, plus JSON logs |
| `runtime.py` | HTTP server on port 8080 (`/invocations`, `/ping`); wires the AWS clients |
| `errors.py` | `SecurityError` (HTTP 403), `ApprovalError` (HTTP 409) |

### 3.3 `core/channels/` (added)

| File | Responsibility | State |
|---|---|---|
| `slack_teams_adapter.py` | Renders and sends cards. No buttons if the content is too large to show in full | Teams cards are notification only |
| `callback_lambda.py` | Slack signature check (5 minute window), approver allow-list, IAM approve route, resume | Used when images are deployed |
| `email_adapter.py` | Raw email to event; uploads attachments up to 4.5 MB under the tenant prefix | Not connected to SES |

The voice adapter is Phase 3 and does not exist yet.

### 3.4 `mcp_servers/` (added)

`common/base_mcp.py` defines each tool once and serves it three ways: MCP SDK server over stdio, AgentCore
Gateway Lambda, and direct local calls. `common/idempotency.py` gives write-once records.

| Server | Tools | Notes |
|---|---|---|
| `erp_zoho` | `get_purchase_order`, `get_goods_receipt`, `get_vendor`, `match_invoice`, `create_draft_bill` | Mock only, from `fixtures.json`. Bills are unique per tenant, vendor and invoice number |
| `email_comms` | `draft_vendor_dispute_email`, `send_approved_email` | The first sends through SES once approved, if `email_send_from` is set. The second is a mock |

`match_invoice` does the 3-way match in code, not in the model. It checks vendor GSTIN, SKUs on the PO,
unit price against the PO and supplied rate card prices, billed against ordered and received quantity,
freight, tax and total. Price rises up to 1% are reported but still count as clean.

Each server has a committed `tool_schema.json` that Terraform registers on the Gateway. Regenerate it with
`scripts/export_tool_schemas.py`; a test fails if it is out of date.

### 3.5 `packs/ap_reconciliation/` (added)

| Item | Contents |
|---|---|
| `manifest.yaml` | Claude Sonnet 4.6 (primary), Nova Lite (extraction), domain `ap_contracts`, hybrid search with 5 results, allowed tools, approval and auto-approval rules, Slack channel |
| `prompts/system.md` | The reconciliation steps; treats documents and tool results as data, not instructions |
| `prompts/extraction.md` | Strict JSON extraction; no guessing or calculating |
| `sample_docs/` | Two rate cards, an approval SOP and one invoice (`DP-778`) with a price and quantity problem |

The manifest also lists `voice_outbound`, which is skipped until that server exists.

### 3.6 `infra/` root (added)

`main.tf` creates the KMS key, two empty secrets (`/<client>/erp/credentials`,
`/<client>/hitl/slack_webhook`) and wires the modules. All resources are named `agent-os-<client>` and
tagged `Client`, `ManagedBy`, `Platform`. There is no backend block, so the workspace holds state.

- AWS provider `~> 6.20`, because 5.x has no AgentCore resources (ADR-002).
- `environments/sandbox.tfvars` creates a new VPC; `client_byoc_template.tfvars` uses an existing one.
- `tests/plan.tftest.hcl` plans both modes with a mock provider.

### 3.7 `infra/modules/` (added)

| Module | Creates | Notes |
|---|---|---|
| `network` | VPC with 2 private subnets and optional NAT, or attaches to an existing VPC; interface endpoints; S3 and DynamoDB gateway endpoints | An existing VPC needs at least 2 private subnets |
| `database` | Aurora PostgreSQL Serverless v2, `bootstrap.py` Lambda (pgvector schema via the Data API), `bedrock_user` secret, `approvals`, `audit` and `idempotency` tables | ADR-005, ADR-006 |
| `bedrock_kb` | Documents bucket (versioned, KMS, private), Knowledge Base, S3 data source limited to `knowledge/` | ADR-008 |
| `agentcore` | Agent image repository, memory, guardrail (prompt-attack filter), gateway, runtime and its role, callback Lambda, approval API | Runtime, callback and API only when `agent_image_uri` is set (ADR-004) |
| `mcp_runtime` | MCP image repository; per enabled server a role, ARM64 Lambda and Gateway target | Only when `mcp_image_uri` is set |
| `byoc_iam` | Optional observe-only support role with data reads denied | Only when `support_principal_arns` is set (ADR-009) |

`voice_bridge` is not built; `enable_voice_agent = true` is rejected.

### 3.8 `infra/bootstrap/` (existing, one change)

`bootstrap-tfe-role.yml` is a CloudFormation stack that creates the OIDC provider and the deploy role in
the customer account. ADR-003 added AgentCore, KMS, S3 configuration read, IAM role update and
service-linked role permissions, and a deny on DynamoDB data reads. Update the stack before the first
apply. `README.md` and `client-onboarding-steps.txt` describe onboarding.

### 3.9 `scripts/`, `tests/` and root files (added)

| Item | Purpose |
|---|---|
| `scripts/build_and_push.sh` | Builds and pushes both ARM64 images |
| `scripts/ingest_documents.py` | Uploads documents with `tenant_id` / `domain` metadata and starts a sync |
| `scripts/export_tool_schemas.py` | Regenerates the Gateway tool schemas |
| `scripts/demo_local.py` | Runs the 3-way match offline on fixtures |
| `tests/conftest.py` | Harness with a scripted model and fake Knowledge Base |
| `tests/unit/` | Matching, tenant isolation, pause/resume, auto-approval, Slack signature |
| `tests/integration/` | MCP SDK server and Gateway Lambda adapter (in process, no AWS) |
| `Dockerfile.agent`, `Dockerfile.mcp` | Agent runtime image and MCP Lambda image |
| `pyproject.toml`, `README.md` | Python 3.12+ package and usage notes |

## 4. Data and security

| Data | Where | Protection |
|---|---|---|
| Reference documents | S3 `knowledge/<tenant>/<domain>/`, Aurora | KMS; metadata filter on every query |
| Inbound attachments | S3 `<tenant>/...` | Engine refuses other prefixes; not indexed |
| Conversation turns | AgentCore Memory, 30 days | KMS; keyed by tenant and session |
| Pending approvals | DynamoDB `approvals` | Tenant checked on claim; 72 hour expiry |
| Audit trail | DynamoDB `audit` | Runtime role can only `PutItem` |
| Secrets | Secrets Manager | Values are never in Terraform state |

The model never sees or sets `tenant_id`; the engine writes it on every tool call. The engine trusts the
`tenant_id` in the inbound event, so access to `InvokeAgentRuntime` must be restricted.

## 5. Status and known limits

**Verified:** `pytest` passes (30 tests, Python 3.13, 2026-12-24).

**Not verified:** `terraform validate` / `terraform test` were not run while writing this document; image
builds, a real deployment and real model behaviour are untested.

**Not built yet:** live Zoho and email, SES intake, Textract ingestion, Teams buttons, voice, and the
ops-debugging pack. Customer support (ADR-038) uses sample data only. Its flow is in [support.md](support.md). Email intake (`core/channels/email_router.py`, `infra/modules/email`) is in [email-setup.md](email-setup.md).

**Limits to know about:**

- If the runtime dies mid-event, the idempotency claim stays `PROCESSING` and repeats of that event are
  refused until the record expires (7 days).
- An approved action that fails mid-run is marked `FAILED` and not retried.
- With `slack_approver_ids` empty, anyone who sees a card can approve it.
- Auto-approval relies on the model copying invoice values correctly.
- Rate card prices reach `match_invoice` through the model; if it omits them, only PO prices are compared.
- The 1% "clean match" tolerance is fixed in `erp_zoho/tools.py`, separately from the manifest's limit.
- Posting cards needs internet egress: NAT in a new VPC, or the customer's own route in an existing one.

## 6. Extending

To add a use case: create `packs/<id>/` with a manifest and prompts, add any MCP server under
`mcp_servers/<name>/` and export its schema, ingest documents under the new domain, and add the pack and
server to `enabled_packs` / `enabled_mcp_servers`. The engine should not change. In Terraform, the allowed
server list in `variables.tf` must be extended, and the Gateway schema block handles only one level of
nested objects.

## Rules first (ADR-013)

`packs/<use case>/workflow.py`, named by `workflow` in the manifest, proposes each tool call before the model
is asked. Its calls pass through the same approval, audit and tenant checks. It hands over to the model when
a field is missing, a SKU is not on the purchase order, a rate card cannot be read, a tool fails, or there
is not exactly one attachment. Messages without an attachment always go to the model.

## Network modes (ADR-015)

| `network_mode` | Agent and MCP Lambdas | Interface endpoints and NAT |
|---|---|---|
| `private` (default) | In the VPC | Created (NAT only for a new VPC) |
| `public` | AWS-managed networking | Not created |

Aurora is in private subnets in both modes and is reached through the RDS Data API.
