# Agent OS: agentic RAG core (Phase 1)

A use case is a folder in `packs/`; the engine in `core/` has no use-case logic.

## Run locally (no AWS)

    python3 -m venv .venv && .venv/bin/pip install -e . pytest
    .venv/bin/pytest
    .venv/bin/python -m scripts.demo_local

The demo runs the deterministic 3-way match on fixtures. Tests drive the agent loop with a scripted model.

## Deploy

See `infra/bootstrap/README.md` first. Deployment takes two applies, because images need a registry:

1. Apply with `agent_image_uri` and `mcp_image_uri` empty. This creates network, Aurora,
   Knowledge Base, memory, gateway and ECR repositories.
2. `scripts/build_and_push.sh <agent_repo_url> <mcp_repo_url>`, set the two image variables, apply again.
3. In the AWS console, set the `/<client>/hitl/slack_webhook` secret to
   `{"webhook_url": "...", "signing_secret": "..."}` and set the Slack app's Interactivity URL to the
   `slack_interactions_url` output.
4. Load the sample policies (with the customer's credentials):

       python scripts/ingest_documents.py <folder> --bucket <documents_bucket> --tenant <tenant> \
         --domain ap_contracts --kb-id <knowledge_base_id> --data-source-id <data_source_id>

   Keep the sample invoice out of that folder.
5. Upload an invoice to `s3://<documents_bucket>/<tenant>/inbound/` and send an event:

       aws bedrock-agentcore invoke-agent-runtime --agent-runtime-arn <agent_runtime_arn> \
         --runtime-session-id demo-session-000000000000000000000001 \
         --cli-binary-format raw-in-base64-out --payload file://event.json out.json

   `event.json`:

       {"action": "event", "event": {"event_id": "inv-1", "tenant_id": "acme",
        "use_case_id": "ap_reconciliation", "channel": "webhook", "session_id": "inv-1",
        "actor_id": "ops@acme.example", "text_content": "Reconcile this invoice.",
        "attachments": ["s3://<documents_bucket>/acme/inbound/invoice_DP-778.txt"]}}

## Not in Phase 1

- Live Zoho and live email sending (both are mock only).
- SES receipt wiring: `core/channels/email_adapter.py` normalizes messages, but nothing calls it yet.
- Textract / Step Functions ingestion (invoices are read directly by the extraction model).
- Teams button callbacks (Teams cards are notification only; approve through the IAM API).
- Voice bridge and the support and ops-debugging packs (Phases 2 and 3).

## Security notes

- The caller of the runtime is trusted to set `tenant_id`; restrict `InvokeAgentRuntime` accordingly.
- With `slack_approver_ids` empty, anyone who can see a card can approve it.
- Auto-approval (bills up to 10,000 matching the PO) relies on the model copying invoice values
  correctly. Remove `auto_approve_rules` from the manifest to require approval for every bill.
- The deploy role's data-read denies are a guard rail, not a hard boundary: it can create Lambda
  functions and `agent-os-*` roles. Use a permissions boundary if a customer needs a hard one.
- An approved action that fails mid-run is marked `FAILED` and is not retried automatically.
