# Agent OS: agentic RAG core (Phase 1)

A use case is a folder in `packs/`; the engine in `core/` has no use-case logic.

## Run locally (no AWS)

    python3 -m venv .venv && .venv/bin/pip install -e . pytest
    .venv/bin/pytest
    .venv/bin/python -m scripts.demo_local

The demo runs the deterministic 3-way match on fixtures. Tests drive the agent loop with a scripted model.

## Deploy

For the phase 1 demo (local invoices, dashboard approvals), follow `docs/deploy-aws.md`.
For a client's account, follow `docs/client-onboarding.md`.

See `infra/bootstrap/README.md` first. Deployment takes two applies, because images need a registry:

1. Apply with `agent_image_uri` and `mcp_image_uri` empty. This creates network, Aurora,
   Knowledge Base, memory, gateway and ECR repositories.
2. `scripts/build_and_push.sh`, set the two image variables it prints, apply again.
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

## Connect Zoho

Needs Zoho Books (orders, vendors, bills) and Zoho Inventory (goods receipts) in one organization.

1. In the Zoho API console create a Self Client and get a refresh token with these scopes:
   `ZohoBooks.purchaseorders.READ,ZohoBooks.contacts.READ,ZohoBooks.settings.READ,ZohoBooks.bills.READ,ZohoBooks.bills.CREATE,ZohoInventory.purchaseorders.READ`
2. In the client's tfvars set `mock_erp = false`, `zoho_organization_id` and `zoho_region`, then apply.
3. Set the `/<client>/erp/credentials` secret to
   `{"client_id": "...", "client_secret": "...", "refresh_token": "..."}`.
4. Test the reads first. Then set `zoho_allow_bill_creation = true` to let the agent create bills.
   Zoho documents no draft option in its bill API, so check what status a test bill gets.

Data the account needs: a SKU on every item, GSTIN and a contact email on each vendor, and agreed freight
in a purchase order custom field labelled `Freight`. Orders with discounts or tax-inclusive prices are
refused. In private network mode the connector needs internet egress (NAT).

## Not in Phase 1

- Live email sending (mock only). Live Zoho is written but not yet run against a real account.
- SES receipt wiring: `core/channels/email_adapter.py` normalizes messages, but nothing calls it yet.
- Textract / Step Functions ingestion (invoices are read directly by the extraction model).
- Teams button callbacks (Teams cards are notification only; approve through the IAM API).
- Voice bridge and the ops-debugging pack.
- Customer support runs on sample data only (`python -m scripts.demo_support`): no helpdesk or order system
  is connected, and it is not enabled in any deployment.

## Security notes

- The caller of the runtime is trusted to set `tenant_id`; restrict `InvokeAgentRuntime` accordingly.
- With `slack_approver_ids` empty, anyone who can see a card can approve it.
- Auto-approval (bills up to 10,000 matching the PO) relies on the model copying invoice values
  correctly. Remove `auto_approve_rules` from the manifest to require approval for every bill.
- The deploy role's data-read denies are a guard rail, not a hard boundary: it can create Lambda
  functions and `agent-os-*` roles. Use a permissions boundary if a customer needs a hard one.
- An approved action that fails mid-run is marked `FAILED` and is not retried automatically.
