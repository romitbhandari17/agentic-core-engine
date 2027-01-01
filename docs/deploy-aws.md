# Deploy the AP agent to AWS (phase 1)

This is for your own account. For a client's account, see [client-onboarding.md](client-onboarding.md).

HCP Terraform (TFE) deploys from GitHub. Invoices come from a local folder, approvals happen on a
local dashboard, bills go to Zoho, and the database pauses when idle. Email intake and sending dispute emails are optional: see [email-setup.md](email-setup.md).

Run every command from the repository root unless a step says otherwise.

## 0. Before you start

- An AWS account and an administrator sign-in
- An HCP Terraform (app.terraform.io) organization, and this repository on GitHub
- Terraform 1.8 or later, AWS CLI, Docker Desktop (running), Python 3.12 or later
- Zoho Books and Zoho Inventory in one organization

```bash
aws login
aws sts get-caller-identity          # shows the account you will deploy into
export AWS_REGION=us-east-1
python3 -m venv .venv && .venv/bin/pip install -e . pytest "botocore[crt]" && .venv/bin/pytest -q
```

## 1. Get the Zoho keys

Zoho calls this a **Self Client**. The addresses below are for the India data centre. If you sign in
at zoho.com, use `zoho.com` and `--region com`.

1. Open <https://api-console.zoho.in>, choose **Add Client**, then **Self Client**, then **Create**.
2. The **Client Secret** tab shows the Client ID and Client Secret.
3. On the **Generate Code** tab, paste this as the scope (one line):

   ```
   ZohoBooks.purchaseorders.READ,ZohoBooks.contacts.READ,ZohoBooks.settings.READ,ZohoBooks.bills.READ,ZohoBooks.bills.CREATE,ZohoInventory.purchaseorders.READ
   ```

   Pick a 10 minute duration, enter any description, choose **Create**, then pick your organization.
4. Within 10 minutes, exchange the code. It saves `.env.zoho`, which git ignores:

   ```bash
   .venv/bin/python -m scripts.zoho_token --region in
   ```

5. Find the **organization ID**: in Zoho Books, click the organization name (top right), then
   **Manage** organizations.

## 2. Check the sample data

This only reads from Zoho.

```bash
.venv/bin/python -m scripts.check_zoho --org <organization_id> --region in
```

Expected:

| PO | Vendor | Lines | Freight | Received |
|---|---|---|---|---|
| first | Bharat | BOLT-M8 1000 at 4.5, NUT-M8 1000 at 1.5 | 200 | all |
| second | Deccan | CARTON-L 500 at 42 | 500 | 450 |
| third | Bharat | BOLT-M8 2000 at 4.5, NUT-M8 2000 at 1.5 | 300 | all |

Tax should be 18% on every line. Vendor GSTINs: Bharat `27AABCB1234F1Z8`, Deccan `29AAGFD5678K1ZS`.
Fix anything shown as `PROBLEM` or `MISSING`. Note the three PO numbers for step 6.

## 3. Configure and push

Edit `infra/environments/self.tfvars`:

```hcl
zoho_organization_id     = "<organization_id>"
zoho_region              = "in"
zoho_allow_bill_creation = true   # creates real bills; use a test organization
```

Commit and push to `main`. TFE only sees what is on GitHub.

## 4. Set up TFE and apply for the first time

**AWS role (once).** In the AWS console, in `us-east-1`, create a CloudFormation stack from
`infra/bootstrap/bootstrap-tfe-role.yml` with your TFE organization name, `ClientName` = `self` and
`OperatorPrincipalArn` = the ARN of the IAM user or role you use on your laptop. Copy the
`DeployRoleArn` and `OperatorRoleArn` outputs. If the stack already exists, **update** it with this file.

**Workspace.** In HCP Terraform, create it with these settings:

| Setting | Value |
|---|---|
| Name | `agent-os-self` (the role trusts only this name) |
| Workflow | Version Control, this repository, branch `main` |
| Working Directory | `infra` |
| Environment variable | `TFC_AWS_PROVIDER_AUTH` = `true` |
| Environment variable | `TFC_AWS_RUN_ROLE_ARN` = the `DeployRoleArn` |
| Environment variable | `TF_CLI_ARGS_plan` = `-var-file=environments/self.tfvars` |

The last variable makes TFE use `self.tfvars`, so do not also enter those values by hand.

Start a run, review the plan, then **Confirm & apply**. This creates everything except the agent,
because its images do not exist yet.

**Connect your laptop** so the local commands can read the outputs. Create
`infra/cloud_override.tf` (git ignores it):

```hcl
terraform {
  cloud {
    organization = "<your-tfe-organization>"
    workspaces { name = "agent-os-self" }
  }
}
```

```bash
terraform login
terraform -chdir=infra init
terraform -chdir=infra output
```

Store the Zoho keys in AWS:

```bash
aws secretsmanager put-secret-value --secret-id /self/erp/credentials --secret-string file://.env.zoho
```

## 5. Build the images and apply again

TFE does not build images, so do this from your laptop:

Before the first build:

- The apply in step 4 has succeeded, so the two image repositories exist.
- Terraform is connected to the workspace (**Connect your laptop**, step 4).
- You are signed in to AWS with `aws login`, in the account you deployed into. Use your own
  administrator sign-in, not the deploy role: only HCP Terraform can assume that role.
  The operator role from step 4 also works for building, loading documents and the demo, but not
  for storing secrets.
  To keep it in a separate profile, run `aws login --profile agent-os`, then
  `export AWS_PROFILE=agent-os` in each terminal.
- Docker Desktop is running.

```bash
scripts/build_and_push.sh          # or give a tag: scripts/build_and_push.sh v2
```

The script reads the repository addresses from Terraform and prints `agent_image_uri` and
`mcp_image_uri`. Each tag can be used only once; the default is the current date and time.

In the workspace, add those two as **Terraform variables**, then start a run and apply it. This
creates the agent runtime and the tool Lambdas.

After a code change: push, build with a new tag, update both variables, apply. A push that only
changes `core/` or `mcp_servers/` may not start a run by itself; start one by hand.

### When to rebuild the images

An image is a packaged copy of the code. AWS runs that copy, not the files on GitHub or your laptop.

| Image | Runs | Contains |
|---|---|---|
| Agent | The agent | `core/`, `mcp_servers/`, `packs/`, `pyproject.toml`, `Dockerfile.agent` |
| MCP | The tools, such as the Zoho calls | `mcp_servers/`, `Dockerfile.mcp` |

| You changed | What to do |
|---|---|
| Anything listed in the table above | Push, `scripts/build_and_push.sh`, update both variables, apply |
| Terraform files in `infra/` | Push and apply |
| Rate cards or approval policy | `scripts/load_rate_cards.sh` |
| Scripts you run locally, such as the dashboard | Run it again |
| Docs | Nothing |

Each variable names one exact build (`<repository>:<tag>`). Terraform updates AWS only when that text
changes, and a tag cannot be reused.

Load the rate cards and approval policy:

```bash
scripts/load_rate_cards.sh
```

It waits until the documents are searchable. Run it again only if you change one of them, or after
destroying and rebuilding the stack.

you'll see the files in S3 under knowledge/self/ap_contracts/. Each has a small .metadata.json beside it that labels it with the tenant and domain.

The chunks are in Aurora, in the table bedrock_integration.bedrock_kb. To see them:

In the AWS console (us-east-1), open RDS → Query Editor.
Connect with:
Cluster: agent-os-self

Authentication: Connect with a Secrets Manager ARN. Use the cluster's master secret, shown on the cluster's Configuration tab.

Database: agentos

Run:
SELECT metadata, chunks
FROM bedrock_integration.bedrock_kb
LIMIT 20;

Each row is one chunk: chunks holds the text, embedding the vector (long, so I left it out), and the metadata columns say which file and tenant it came from.

## 6. Run the demo

Terminal 1:

```bash
.venv/bin/python -m scripts.dashboard      # http://127.0.0.1:8765/#approvals
```

Terminal 2 (replace the PO numbers with yours, in the order of the table in step 2):

```bash
.venv/bin/python -m scripts.make_sample_invoices --po PO-1001 PO-1002 PO-1003
.venv/bin/python -m scripts.process_inbox
```

Command	What it does

scripts.dashboard	
#### Starts a web page on your laptop where you see results and approve or reject. Leave it running.

scripts.make_sample_invoices --po ...	
#### Creates three fake vendor invoices in inbox/, matched to your three Zoho purchase orders

scripts.process_inbox	
#### Sends each invoice in inbox/ to the agent running in AWS and prints its answer

| Invoice | Expected |
|---|---|
| BF/24-25/101, 7,280 | Bill created in Zoho without approval |
| BF/24-25/102, 14,460 | Waits on the dashboard; approve to create the bill |
| DP-778, 27,050 | Price and short receipt; approve the dispute email (sent only if `email_send_from` is set) |

Put your own PDFs or images in `../inbox2` to have the AI model read them. `--watch` keeps checking the
folder. `--rerun` processes a file again.

## 7. Add the support agent

Do steps 0, 4 and 5 first. Orders are sample data: nothing is sent to a customer and no money moves.

**a. Enable it** in `infra/environments/self.tfvars`:

```hcl
enabled_packs       = ["ap_reconciliation", "customer_support"]
enabled_mcp_servers = ["erp_zoho", "email_comms", "helpdesk", "order_system"]
```

**b. Deploy it.** Commit and push to `main`, including `packs/customer_support/`, `mcp_servers/helpdesk/` and
`mcp_servers/order_system/`. Then run `scripts/build_and_push.sh`, update both image variables in the
workspace and apply.

**c. Load the policies.** This uploads them to S3 and waits until they are indexed in Aurora:

```bash
scripts/load_support_policies.sh
```

The files appear under `knowledge/self/support_policies/`. Run it again only if a policy changes.

**d. Run the tickets.**

Terminal 1:

```bash
.venv/bin/python -m scripts.dashboard      # http://127.0.0.1:8765/#approvals, then choose Customer support
```

Terminal 2:

```bash
mkdir -p support_inbox && cp packs/customer_support/sample_tickets/*.txt support_inbox/
.venv/bin/python -m scripts.process_support_inbox
```

| Ticket | Expected |
|---|---|
| T-3001, damaged kettle | Refund waits on the dashboard |
| T-3002, where is my order | Status and tracking number recorded without approval |
| T-3003, broken chair after 30 days | No refund; handed to a person, or a reply waits for approval |

The model chooses the steps, so its results can differ from this table. A written reply always waits for
approval, including the confirmation after an approved refund.

Your own ticket is a text file in `support_inbox/`, named with the ticket number. The sender must match the
order's customer in `mcp_servers/order_system/fixtures.json`:

```
From: asha@example.com
Subject: Damaged kettle

My kettle from order SO-5512 arrived damaged. Please refund it.
```

`--watch` keeps checking the folder. `--rerun` processes a file again. An order gets one refund or one
replacement, so a rerun after an approved refund reports a duplicate.

## 8. Email intake

See [email-setup.md](email-setup.md) for the settings, the client's DNS records and mail forwarding.

## Pausing and removing

**Pause (automatic).** The database pauses after 10 idle minutes. The first request afterwards waits
for it to wake; if it fails, run it again. Keys, secrets and storage still cost a few dollars a month.
Set a budget alert in AWS Billing.

**Remove everything.** In the workspace: **Settings**, **Destruction and Deletion**, **Queue destroy
plan**, then confirm.

This permanently deletes documents, images, secrets, approval history and the audit log. Bills already
created in Zoho stay. The encryption key is deleted after 30 days. To rebuild, remove the two image
variables and start again at the first run in step 4.

## If something fails

| Symptom | Check |
|---|---|
| `Zoho sign-in failed` | Region matches your account; repeat step 4's secret command |
| TFE cannot get AWS credentials | Workspace name, organization name and the two `TFC_AWS_` variables |
| `creating bills in Zoho is switched off` | Step 3, push, apply, then use `--rerun` |
| Errors about the database resuming | Wait a minute and retry |
| Model access denied | Bedrock console: Amazon Nova Lite and Titan Text Embeddings V2 in us-east-1 |
| Agent errors with no detail | CloudWatch log groups under `/aws/bedrock-agentcore/` |
