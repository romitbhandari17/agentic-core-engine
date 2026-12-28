# Architecture decision and change records

Add a new record at the bottom for every change. Do not rewrite old records; if a decision changes,
add a new one and mark the old one "Superseded by ADR-nnn".

Status values: **Proposed** (implemented or suggested, not yet reviewed), **Accepted**, **Superseded**.

## ADR-001: Phase 1 code base
- Date: 2026-12-24
- Status: Proposed
- Context: Phase 1 of `context.txt`: core engine, TFE infrastructure and the AP reconciliation pack.
- Change: Added `core/` (schemas, engine, channels), `mcp_servers/` (`erp_zoho`, `email_comms`),
  `packs/ap_reconciliation/`, `infra/` (root, six modules, two tfvars files), `tests/`, `scripts/`,
  two Dockerfiles, `pyproject.toml` and `README.md`.
- Consequences: Zoho and email are mock only. Not yet deployed or run against real AWS or a real model.

## ADR-002: AWS provider 6.x
- Date: 2026-12-24
- Status: Proposed
- Context: The spec says `~> 5.x`, which has no AgentCore resources.
- Change: `infra/versions.tf` requires `~> 6.20`.
- Consequences: Departs from the spec.

## ADR-003: Wider TFE bootstrap role
- Date: 2026-12-24
- Status: Proposed
- Context: The existing role lacked permissions this stack needs.
- Change: `infra/bootstrap/bootstrap-tfe-role.yml` adds AgentCore, KMS, S3 configuration reads, IAM role
  update and service-linked role permissions, and denies DynamoDB data reads.
- Consequences: The CloudFormation stack must be updated before the first apply. The role can do more
  than before. Its data-read denies are a guard rail, not a hard boundary.

## ADR-004: Two-step deployment with container images
- Date: 2026-12-24
- Status: Proposed
- Context: The agent runtime and MCP servers need images, and the image repositories are created by Terraform.
- Change: With `agent_image_uri` and `mcp_image_uri` empty, the runtime, MCP functions and approval API
  are skipped. Push images with `scripts/build_and_push.sh`, set both variables and apply again.
- Consequences: A new client needs two applies. Image builds have not been tested (Docker was not running).

## ADR-005: Database setup through the RDS Data API
- Date: 2026-12-24
- Status: Proposed
- Context: TFE runners cannot reach a private Aurora cluster.
- Change: A Lambda function creates the pgvector schema through the Data API and generates the
  `bedrock_user` password into Secrets Manager.
- Consequences: The password never enters Terraform state. No PostgreSQL provider is used.

## ADR-006: Lambda zips rebuilt when their source changes
- Date: 2026-12-24
- Status: Proposed
- Context: HCP Terraform may apply on a different machine than it planned on, losing zips built during plan.
- Change: The `archive_file` data sources depend on a `terraform_data` hash of the source file.
- Consequences: Replacing a function without a source change could still miss the zip. Untested on HCP Terraform.

## ADR-007: Auto-approval needs matching evidence
- Date: 2026-12-24
- Status: Proposed
- Context: Amounts and variances stated by the model alone cannot be trusted.
- Change: A bill skips approval only if a clean `match_invoice` result has the same invoice number, PO,
  lines, freight, tax and total, within 10,000 and 1% variance.
- Consequences: It still relies on the model copying the invoice correctly. Removing `auto_approve_rules`
  from the manifest requires approval for every bill.

## ADR-008: Tenant isolation enforced by the engine
- Date: 2026-12-24
- Status: Proposed
- Context: The model must not be able to choose whose data it reads or writes.
- Change: The engine sets `tenant_id` on tool calls and hides it from the model, filters retrieval by tenant
  and domain, rechecks returned chunks, and limits attachments to the tenant's S3 prefix. Only
  `knowledge/` is indexed.
- Consequences: Whoever can invoke the runtime is trusted to state the tenant.

## ADR-009: Phase 1 simplifications
- Date: 2026-12-24
- Status: Proposed
- Context: Keeping Phase 1 small.
- Change: The extraction model reads invoices (no Textract or Step Functions). Teams cards are notification
  only. The email adapter is not connected to SES. `byoc_iam` creates an optional observe-only support role.
- Consequences: These remain open work.

## ADR-010: Detailed architecture document
- Date: 2026-12-24
- Status: Proposed
- Context: A detailed description of the architecture and of what was added in each folder was requested.
- Change: Added `docs/architecture.md`: flows, per-module changes, data and security, status and known limits.
  No code changed.
- Consequences: It must be updated when modules change.

## ADR-010: Route 53 permission for private DNS endpoints
- Date: 2026-12-24
- Status: Proposed
- Context: A review of the deploy role against the Terraform resources found that interface endpoints with
  private DNS can require `route53:AssociateVPCWithHostedZone`.
- Change: Added that action to `infra/bootstrap/bootstrap-tfe-role.yml`. Extends ADR-003.
- Consequences: Update the CloudFormation stack before the first apply. Not yet tested against AWS.

## ADR-011: Static cost and automation dashboard
- Date: 2026-12-24
- Status: Proposed
- Context: A static UI was requested to show clients the parts of the platform and their running costs.
- Change: Added `ui/index.html`, a self-contained page with a cost estimator. It is not deployed by Terraform
  and reads no live data.
- Consequences: Rates are typed into the page, several unconfirmed against AWS pricing. Verify before quoting.

## ADR-012: Model override examples in environment files
- Date: 2026-12-24
- Status: Proposed
- Context: The per-client model settings were not visible in `self.tfvars`.
- Change: Added commented overrides to `self.tfvars`; changed the template's Nova example from `apac.` to
  `us.` to match its region.
- Consequences: No behaviour change. Model ids are not verified against an AWS account.

## ADR-013: Rules first, model as fallback; Nova Lite as primary
- Date: 2026-12-24
- Status: Proposed
- Context: The POC should use as little AI as possible.
- Change: Added a per-pack `workflow` (`packs/ap_reconciliation/workflow.py`) that reads known text
  invoices and drives the tool calls with fixed rules; the model is called only when it returns nothing.
  Primary model default changed to Amazon Nova Lite. Model calls are audited as `model_call`. Dashboard
  updated. Extends ADR-012.
- Consequences: PDFs and images still need the extraction model. Rules act on the invoice and do not read
  instructions in the message body. Nova Lite is untested as the fallback. Approval rules are unchanged.

## ADR-014: Models set in environment files
- Date: 2026-12-24
- Status: Proposed
- Context: The model used for each client should be visible in its variables file.
- Change: Set both model ids to `amazon.nova-lite-v1:0` in `self.tfvars` and the client template.
- Consequences: These override the manifest. Clients outside us-east-1 may need an inference profile id.

## ADR-015: Public or private network mode per client
- Date: 2026-12-24
- Status: Proposed
- Context: Interface endpoints and NAT are most of the fixed cost, and not every client needs them.
- Change: Added `network_mode` (default `private`). `public` runs the agent and MCP Lambdas outside the
  VPC and creates no interface endpoints or NAT. Aurora stays in private subnets. `self.tfvars` uses
  `public`. Dashboard updated.
- Consequences: Public mode has no private path to on-premises systems and less control of outbound traffic.
  Not yet applied to AWS.

## ADR-016: Activity view in the dashboard
- Date: 2026-12-24
- Status: Proposed
- Context: Users want to see what their agents are doing.
- Change: `ui/index.html` shows runs and metrics from audit records: built-in sample data, or a JSON export
  of the audit table loaded in the browser.
- Consequences: No live feed; that needs a login and a read API. Token use and cost per run are not recorded.

## ADR-017: Public vs private security write-up
- Date: 2026-12-24
- Status: Proposed
- Context: Clients need to know what security each network mode gives.
- Change: Added `docs/public-vs-private.md`. No code changed. Describes the modes of ADR-015.
- Consequences: Written from the Terraform code, not tested on AWS. Update it when network settings change.

## ADR-018: Standard .gitignore
- Date: 2026-12-24
- Status: Proposed
- Context: Editor, OS, build and secret files should stay out of the repository.
- Change: Expanded `.gitignore` to cover version control leftovers, IDE files, OS files, Python, test
  reports, Terraform, secrets and logs.
- Consequences: XML is ignored only for IDE folders and test reports, not every `*.xml`.
  `*.tfvars` and `.terraform.lock.hcl` stay tracked.

## ADR-019: Code comments and tabbed platform dashboard
- Date: 2026-12-25
- Status: Proposed
- Context: Prospects should see that this is a configurable agent engine, with AP as the first pack, and
  the code needs to be easier to follow.
- Change: Added brief comments to Python, Terraform, Dockerfiles and the AP manifest. Rebuilt
  `ui/index.html` with tabs: overview, agents, connectors, activity, approvals, knowledge, security and
  costs. Extends ADR-016.
- Consequences: No behaviour change. Pack, connector and ERP details in the dashboard are a static copy
  (`DATA` in `ui/index.html`) and must be updated by hand until an API provides them. Prompt files have no
  comments because their whole text is sent to the model. JSON files cannot hold comments.

## ADR-020: Live Zoho connector
- Date: 2026-12-25
- Status: Proposed
- Context: The AP pack needs real purchase orders, goods receipts, vendors and bills.
- Change: Added `mcp_servers/erp_zoho/zoho.py` (Books, plus Inventory for receipts), used when
  `MOCK_ERP=false`. Keys come from the `erp` secret; organization id, region and the bill switch from
  tfvars. The ERP Lambda can read that secret. Idempotency records can be replaced and released.
- Consequences: Written from Zoho's API reference and tested only against a fake. Bill creation is off by
  default because Zoho documents no draft option. Matching does not subtract quantities already billed on
  a purchase order.

## ADR-021: Dashboard text for the Zoho connector
- Date: 2026-12-25
- Status: Proposed
- Context: The dashboard still said live Zoho was not connected and promised draft bills.
- Change: Updated the ERP status and bill wording in `ui/index.html`. Follows ADR-020.
- Consequences: Text only. Update again after the first test against a real Zoho account.

## ADR-022: Dashboard redesign and customer support preview
- Date: 2026-12-25
- Status: Proposed
- Context: Prospects should see that the platform can run more than one agentic workflow.
- Change: Restyled `ui/index.html`, added an agent switcher, and added a customer support pack made of
  static data, labelled as a preview. No backend code.
- Consequences: The support pack, its connectors and its figures do not exist. Keep the preview labels
  until they are built.

## ADR-023: Customer support shown as a built pack
- Date: 2026-12-28
- Status: Proposed
- Context: The owner wants both agents presented the same way in the dashboard. Replaces the labelling
  rule in ADR-022.
- Change: In `ui/index.html`, removed the preview banner and the preview and planned labels. The overview
  counts two agent packs and all connectors and tools. Support connectors are marked "Sample data".
- Consequences: The support pack and its connectors still have no code in `packs/` or `mcp_servers/`;
  the dashboard does not say so.

## ADR-024: Phase 1 on AWS with local invoices and dashboard approvals
- Date: 2026-12-28
- Status: Proposed
- Context: The owner wants the AP agent running on AWS at low cost, with invoices from a local folder and
  approval on the dashboard. Email and chat channels come later.
- Change: Added the `ui` approval channel (now used by the AP pack), `scripts/dashboard.py`,
  `scripts/process_inbox.py`, Zoho token and data check scripts, and sample invoices. `self.tfvars` uses
  live Zoho and pauses Aurora when idle. With deletion protection off, destroy removes files, images and
  secrets. Search retries while the database wakes. Sample GSTINs now have valid check digits.
  Commands are in `docs/deploy-aws.md`.
- Consequences: The dashboard is local only and trusts whoever can use the computer. Nothing notifies an
  approver. Dispute emails are drafted, not sent. Not yet deployed or run against real Zoho.

## ADR-025: Deploy through HCP Terraform
- Date: 2026-12-28
- Status: Proposed
- Context: The owner deploys through TFE, connected to GitHub, not from a laptop.
- Change: Rewrote `docs/deploy-aws.md` for that flow. The deploy role can now empty `agent-os-*`
  buckets, so destroy works with files present. Extends ADR-024.
- Consequences: Images are still built and pushed by hand. Existing bootstrap stacks must be updated.

## ADR-026: Fix first-apply failures for Aurora and the gateway
- Date: 2026-12-28
- Status: Proposed
- Context: The first HCP Terraform apply failed. Aurora PostgreSQL 16.6 was not available, and the
  gateway was created before its role could use the KMS key.
- Change: The default Aurora version is now 16.8. The gateway waits for its KMS policy, plus 30 seconds.
- Consequences: A first apply takes about 30 seconds longer. Not yet confirmed by a successful apply.
