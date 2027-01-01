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

## ADR-027: One command to build and push images
- Date: 2026-12-28
- Status: Proposed
- Context: Building took several commands to read the repository addresses and pass them to the script.
- Change: `scripts/build_and_push.sh` takes only an optional tag. It reads the addresses from Terraform
  outputs and checks the AWS sign-in and Docker first. `docs/deploy-aws.md` is updated, including which
  AWS sign-in to use on a laptop.
- Consequences: The script needs Terraform connected to the workspace. Repository addresses can no
  longer be passed as arguments.

## ADR-028: One command to load the rate cards
- Date: 2026-12-28
- Status: Proposed
- Context: Loading the rate cards and approval policy took a long multi-line command.
- Change: Added `scripts/load_rate_cards.sh`, which uploads them, starts the sync and waits for it.
  It uses the deployment's region. `docs/deploy-aws.md` is updated.
- Consequences: It loads only the AP sample documents, for tenant `self`.

## ADR-029: One repository and workspace per client
- Date: 2026-12-28
- Status: Proposed
- Context: The owner is considering a separate GitHub project and workspace for each client, for custom
  changes.
- Change: Added `docs/client-onboarding.md`, with each client repository taking engine updates from the
  main one. `CLIENT_NAME` sets the tenant in the local scripts, and `load_rate_cards.sh` accepts a
  folder. `docs/deploy-aws.md` explains when to rebuild images.
- Consequences: Engine updates must be merged into each client repository. Client copies lack the tests,
  which git ignores. The process has not been run for a client account.

## ADR-030: Operator role for laptop steps
- Date: 2026-12-29
- Status: Proposed
- Context: Clients may not give administrator access, and the deploy role works only from HCP Terraform.
- Change: `bootstrap-tfe-role.yml` also creates `AgentOS-Operator-<client>`; `OperatorPrincipalArn` is required.
  It can push images, upload documents and invoices, run the agent and read its logs. The onboarding
  guide uses it.
- Consequences: The operator can see business data in logs and records, and can approve actions. Not yet
  created or tested in AWS. Entering secrets stays with the client.

## ADR-031: Onboarding guide as a single ordered process
- Date: 2026-12-29
- Status: Proposed
- Context: Onboarding must run smoothly, without going back to the client repeatedly.
- Change: Rewrote `docs/client-onboarding.md`: one request collects everything from the client, the
  exchanged values are listed, and each step ends with a check. Step 2 says which laptop profile to use. Extends ADR-029 and ADR-030.
- Consequences: Not yet run from start to end; rehearse it before the first client.

## ADR-032: Shorter onboarding guide
- Date: 2026-12-29
- Status: Proposed
- Context: The owner found the onboarding guide too detailed.
- Change: Cut `docs/client-onboarding.md` to the essential steps. Removed the sections on Slack setup,
  later changes, engine updates and removing a client. Supersedes the detail added in ADR-031.
- Consequences: Those tasks are no longer documented for clients.

## ADR-033: Advanced client steps in the onboarding guide
- Date: 2026-12-29
- Status: Proposed
- Context: The owner wants the removed topics kept in the same guide.
- Change: Added an "Advanced client steps" section to `docs/client-onboarding.md`: Slack approvals, later
  changes, engine updates and removing a client. Updates ADR-032.
- Consequences: The Slack and removal steps have not been run.

## ADR-034: Show each result's summary on the dashboard
- Date: 2026-12-29
- Status: Proposed
- Context: The agent's summaries appeared in the terminal but not on the dashboard.
- Change: The Activity table in `ui/index.html` shows the invoice number and summary. A mismatch with no
  bill or email shows as "Needs manual review". Model reasoning tags are hidden. The Activity summary lists
  the findings as points; the dispute email and bill details appear only under Approvals.
- Consequences: A page change only; no image rebuild or apply.

## ADR-035: Subscription licence for client deployments
- Date: 2026-12-29
- Status: Proposed (not built)
- Context: The owner wants to stop the product running for clients who do not pay.
- Change: Noted the design in `docs/client-onboarding.md`: a signed licence with an expiry date and grace
  period. No code change.
- Consequences: A deterrent only, since the engine runs in the client's account. The behaviour belongs in
  the contract.

## ADR-036: Visual refresh of the dashboard
- Date: 2026-12-29
- Status: Proposed
- Context: The owner found the dashboard flat.
- Change: Added styles to `ui/index.html` for depth, colour, tables and the approval cards and buttons.
  Removed the "Built" badges from the agent cards on
  Overview. Behaviour is unchanged.
- Consequences: A page change only; no image rebuild or apply.

## ADR-037: Record the email ingestion design
- Date: 2026-12-30
- Status: Proposed (not built)
- Context: The owner wants invoices, rate cards and SOPs ingested from email later.
- Change: Added `docs/future-features.md` with the design: SES in the client account, settings in tfvars,
  and approval before documents are ingested. No code change.
- Consequences: Nothing receives email yet.

## ADR-038: Customer support pack on sample data
- Date: 2026-12-31
- Status: Proposed
- Context: The dashboard showed a support agent that had no code (ADR-023).
- Change: Added `packs/customer_support/`, the `helpdesk` and `order_system` connectors,
  `scripts/demo_support.py` and tests. The engine now sets `customer_email` on tools that declare it, from
  the request's sender, so the model cannot choose another customer. Order status replies are written by
  code and sent without approval; other replies, refunds and replacements need approval. `variables.tf`
  allows the two new servers. Updated the support wording in `ui/index.html`.
- Consequences: Sample data only; nothing is sent or paid. The pack is not enabled in any deployment. The
  dashboard's support records are still sample data. The sender address is trusted, so email intake must
  verify it. Deploying needs both images rebuilt.

## ADR-039: Support agent document
- Date: 2026-12-31
- Status: Proposed
- Context: The owner found the support flow and the chat behaviour unclear.
- Change: Added `docs/support.md` (what is automated, the flow, how follow-up messages work, what chat would
  need) and linked it from `docs/architecture.md`. No code change.
- Consequences: Update it as the dashboard, ticket intake and real connectors are built.

## ADR-040: Support tickets from a local folder
- Date: 2026-12-31
- Status: Proposed
- Context: The owner wants the support agent run like the AP agent, with email ingestion later.
- Change: Added `scripts/process_support_inbox.py`, `scripts/load_support_policies.sh` (reuses
  `load_rate_cards.sh`, which now takes `DOMAIN`), sample tickets and section 7 of `docs/deploy-aws.md`. The
  message is now the ticket: the engine sets `ticket_id` from the session, and `get_ticket` is removed. The
  dashboard shows each agent's own records and pending approvals. Updates ADR-038.
- Consequences: Not run against AWS. The sender in a ticket file is trusted. Orders are still sample data.

## ADR-041: Plain-language support records on the dashboard
- Date: 2026-12-31
- Status: Proposed
- Context: Support activity had no summary, and approvals showed raw tool names and JSON.
- Change: In `ui/index.html`, support summaries are built from tool results, approval cards read as
  sentences, and Activity shows the ticket number.
- Consequences: A page change only; no image rebuild or apply.

## ADR-042: Email intake through SES
- Date: 2026-12-31
- Status: Proposed
- Context: The owner wants email ingestion, keeping the client's mailbox as it is, including addresses shared
  with another app.
- Change: Added `core/channels/email_router.py`, `infra/modules/email` (SES rule, mail bucket, table, Lambda),
  `email_*` variables, a KMS key policy for SES, a held-email list on the dashboard, operator permissions in
  the bootstrap and `docs/email-setup.md`. The router is standalone (standard library and boto3) so Terraform
  can zip it; `email_adapter.py` stays unused. Unverified senders (no DMARC pass) are held. Rate cards and
  policies always need approval. Subject filters allow a shared address.
- Consequences: Offline tests and `terraform test` only. Off by default. No notifications, no retention rule
  and no outgoing email. Update the bootstrap stack for the operator role.

## ADR-043: One email address for several agents
- Date: 2026-12-31
- Status: Proposed
- Context: The owner wants invoices and support on one address, separated by configurable subject words.
- Change: `email_router.py` picks the agent by `email_subject_filters` among those sharing the address; one
  without a filter takes the rest. Unclear mail is held, and the dashboard offers either agent. The SES rule
  lists each address once. Updated `docs/email-setup.md`. Extends ADR-042.
- Consequences: Not run in AWS. Needs an apply; no image rebuild for this change alone.
- Also: added `email_keywords` (invoice, rate_card, sop) from the design note, which ADR-042 had left
  hard-coded. This part needs no image rebuild either.

## ADR-044: Email failure and dashboard tests
- Date: 2026-12-31
- Status: Proposed
- Context: The owner asked for the missing email and dashboard tests.
- Change: Added router failure tests and `tests/unit/test_dashboard.py`. Fixed a bug they found: an email
  with an unknown character set crashed the router before it was recorded. Any email that cannot be read is
  now held.
- Consequences: Offline only. `tests/` is no longer in `.gitignore`, so the tests can be committed.

## ADR-045: Fuller email setup guide
- Date: 2026-12-31
- Status: Proposed
- Context: The owner wants more detail, especially DNS setup at the client.
- Change: Rewrote `docs/email-setup.md`: client checklist, DNS by provider with checks, Microsoft 365 and
  Google forwarding, test plan, troubleshooting and switching off. No code change.
- Consequences: Provider menu paths are not verified on a live account. Confirm them at the first client.

## ADR-046: Record the appicenter.in email setup
- Date: 2026-12-31
- Status: Proposed
- Context: The owner's domain already feeds another app, and its MX record had been pointed at SES.
- Change: Added section 11 to `docs/email-setup.md` (DNS, tfvars, second forwarder, behaviour) and warnings
  on the subdomain and the active rule set. No code or infrastructure change.
- Consequences: Not yet applied or tested. `self.tfvars` still needs the changes in section 11.2.

## ADR-047: Use agentos.appicenter.in for email intake
- Date: 2026-12-31
- Status: Proposed
- Context: The owner chose `agentos` as the intake subdomain.
- Change: Section 11 of `docs/email-setup.md` uses `agentos.appicenter.in` instead of `ap.appicenter.in`.
  Updates ADR-046. No code change.
- Consequences: `self.tfvars`, the DNS records and the forwarder must use the same subdomain.

## ADR-048: Actual AWS spend on the Costs tab
- Date: 2027-01-01
- Status: Proposed
- Context: The owner wants real costs by service, not only estimates.
- Change: `scripts/dashboard.py` serves `/api/costs` from Cost Explorer, cached for six hours. The Costs tab
  shows last month and this month by service.
- Consequences: Covers the whole account and is not split by agent. The AWS identity needs
  `ce:GetCostAndUsage`. Each fetch costs $0.01.

## ADR-049: Costs for this platform and its AI models
- Date: 2027-01-01
- Status: Proposed
- Context: The owner wants cost per AWS service for this platform, and for the primary and extraction models.
- Change: The engine records model and token counts with each model call. The Costs tab prices them by agent
  and model, and shows services tagged `Client`, or the whole account until that tag is active. Extends
  ADR-048.
- Consequences: Token counts need a new agent image. Earlier calls have none. The email router's model calls
  are not counted.

## ADR-050: Optional cost access for the operator role
- Date: 2027-01-01
- Status: Proposed
- Context: The owner wants billed costs on the dashboard, and estimates where a client does not agree.
- Change: `bootstrap-tfe-role.yml` has `AllowCostAccess` (default `yes`), which grants the operator role
  `ce:GetCostAndUsage`. The Costs tab explains when billing is not shared. Extends ADR-030 and ADR-048.
- Consequences: With the default, the operator sees the whole account's costs. Existing stacks must be
  updated. Enabling billed costs is an optional step after onboarding.

## ADR-051: Show costs before AWS credits
- Date: 2027-01-01
- Status: Proposed
- Context: Credits offset all usage, so the Costs tab would have shown about zero.
- Change: `scripts/dashboard.py` leaves out credits and refunds. Extends ADR-049.
- Consequences: The figures are usage cost, which can be more than the amount charged.

## ADR-052: Explain how the agents use AI
- Date: 2027-01-01
- Status: Proposed
- Context: The owner wants to know what each agent does with code and what with AI.
- Change: Added `docs/how-agents-work.md`. No code change.
- Consequences: It records that customer support has no rules and uses the model for every step.

## ADR-053: More detail on waiting approvals
- Date: 2027-01-01
- Status: Proposed
- Context: The owner found the waiting approval cards too basic to tell what they were deciding.
- Change: Each card in `ui/index.html` has a title, the agent, vendor or customer, order, total, times,
  requester and findings.
- Consequences: A page change only; no image rebuild or apply.

## ADR-054: Send approved dispute emails
- Date: 2027-01-01
- Status: Proposed
- Context: Approving a dispute only saved a draft.
- Change: With `email_send_from` set, `draft_vendor_dispute_email` sends through SES once approved.
  `email_test_recipient` redirects all mail. `self.tfvars` sends to the owner only.
- Consequences: Removing the tool from the approval list would let it send unattended. Support replies are
  still not sent. In private network mode SES needs internet access. Not yet applied or sent for real.

## ADR-055: Document dispute email sending
- Date: 2027-01-01
- Status: Proposed
- Context: The owner wants the sender and reply settings written down.
- Change: Added a sending section to `docs/email-setup.md` and corrected outdated "not sent" statements in
  the README and other docs.
- Consequences: No code change.

## ADR-056: Note what SES verification covers
- Date: 2027-01-01
- Status: Proposed
- Context: The owner asked whether each sender address needs verifying.
- Change: `docs/email-setup.md` says a verified domain covers all its addresses.
- Consequences: No code change.
