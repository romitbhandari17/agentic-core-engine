# Onboard a new client

`acme` is the client's short name (lowercase). Use it everywhere.

## How access works

You use **your own AWS user** (profile `dev-base`). The client creates two roles in their account:

| Role | Who uses it |
|---|---|
| Deploy role | HCP Terraform, to build the infrastructure |
| Operator role | You, to push images, load documents and test |

## Step 1. Send this to the client

Attach `infra/bootstrap/bootstrap-tfe-role.yml`.

> 1. In the AWS console, choose region `<region>`.
> 2. **CloudFormation**, **Create stack**, upload the attached file. Name it `agent-os-bootstrap`.
>    - `TFEOrganization`: `<our HCP Terraform organization>`
>    - `ClientName`: `acme`
>    - `OperatorPrincipalArn`: `arn:aws:iam::968239734180:user/romit`
>    - `AllowCostAccess`: `yes` lets us see the costs of your **whole AWS account** (read only); choose
>      `no` if you prefer, and the dashboard shows estimates
> 3. In **Bedrock**, check that Amazon Nova Lite and Titan Text Embeddings V2 are available.
> 4. Send us:
>    - `DeployRoleArn` and `OperatorRoleArn` (stack **Outputs** tab)
>    - New network or yours? If yours: VPC, two private subnet and route table IDs
>    - Zoho data centre and organization ID, or "test data first"
>    - Who approves, and the largest bill that needs no approval
>    - Vendor rate cards and approval policy
>
> Please send no passwords or keys.

If the stack fails because `app.terraform.io` already exists in their account, the template needs a
small change to reuse it.

## Step 2. Connect your laptop to their account

```bash
aws configure set role_arn <OperatorRoleArn> --profile acme
aws configure set source_profile dev-base --profile acme
aws configure set region <region> --profile acme
aws sts get-caller-identity --profile acme
export AWS_PROFILE=acme ## to push images and cliudtrail debugging etc.
```

**Check:** it shows their account ID and `AgentOS-Operator-acme`.

## Step 3. Create their repository

Create an empty private GitHub repository `acme-agent-os`, then:

```bash
git clone https://github.com/romitbhandari17/agentic-core-engine.git acme-agent-os
cd acme-agent-os
git remote rename origin upstream
git remote add origin https://github.com/<you>/acme-agent-os.git
python3 -m venv .venv && .venv/bin/pip install -e . "botocore[crt]"
cp infra/environments/client_byoc_template.tfvars infra/environments/acme.tfvars
```

Fill in `acme.tfvars` from their answers. Start with `mock_erp = true`. Then:

```bash
git add infra/environments/acme.tfvars && git commit -m "Add acme" && git push -u origin main
```

## Step 4. Create the workspace and apply

In HCP Terraform, project `agentic-core-engine`, create a **Version Control** workspace:

| Setting | Value |
|---|---|
| Name | `agent-os-acme` |
| Repository | `acme-agent-os` |
| Working Directory | `infra` |
| Environment variable `TFC_AWS_PROVIDER_AUTH` | `true` |
| Environment variable `TFC_AWS_RUN_ROLE_ARN` | their `DeployRoleArn` |
| Environment variable `TF_CLI_ARGS_plan` | `-var-file=environments/acme.tfvars` |

Start a run, then **Confirm & apply**.

## Step 5. Build the images and apply again

Create `infra/cloud_override.tf`:

```hcl
terraform {
  cloud {
    organization = "<your-organization>"
    workspaces { name = "agent-os-acme" }
  }
}
```

```bash
export AWS_PROFILE=acme CLIENT_NAME=acme
terraform -chdir=infra init
scripts/build_and_push.sh
```

Add the two printed values as **Terraform variables** in the workspace, then apply again.

## Step 6. Load documents and test

Put their rate cards and policy (`.md` files) in one folder. Copy a test invoice into `../inbox2`.

```bash
scripts/load_rate_cards.sh /path/to/their-documents
.venv/bin/python -m scripts.process_inbox
.venv/bin/python -m scripts.dashboard     # http://127.0.0.1:8765/#approvals
```

## Step 7. Go live

1. The client puts their Zoho keys in **Secrets Manager**, secret `/acme/erp/credentials`
   (how to get them: `deploy-aws.md`, step 1):
   `{"client_id": "...", "client_secret": "...", "refresh_token": "..."}`
2. Set `mock_erp = false`, push, apply, and check real invoices with them.
3. When they agree, set `zoho_allow_bill_creation = true`. This creates real bills.

Approvals by their own people need Slack; see below.

## If something fails

| Problem | Fix |
|---|---|
| `get-caller-identity` is denied | The ARN in their stack is not your `dev-base` user |
| HCP Terraform cannot sign in to AWS | Check the workspace name and the two `TFC_AWS_` variables |
| First apply fails on the gateway or a Lambda | Start a new run |
| `AccessDenied` from a script | Send the error: the operator role may need one more permission |

---

# Advanced client steps

Only when you need them.

## Approvals in Slack

Their approvers cannot use your dashboard.

1. In `packs/ap_reconciliation/manifest.yaml`, set `hitl_channel` to:
   ```yaml
   type: "slack"
   destination_env: "FINANCE_APPROVAL_WEBHOOK"
   ```
2. In `acme.tfvars`, set `slack_approver_ids` to their approvers' user IDs. If it is empty, anyone who
   sees a request can approve it. With `network_mode = "private"`, the VPC also needs a NAT gateway.
3. The client sets the secret `/acme/hitl/slack_webhook` to
   `{"webhook_url": "...", "signing_secret": "..."}`.
4. Push, run `scripts/build_and_push.sh`, update both image variables and apply.
5. The client sets their Slack app's Interactivity URL to the value of
   `terraform -chdir=infra output -raw slack_interactions_url`.

## Billed costs on the dashboard (optional)

Not needed to deploy or run. Without it, the Costs tab shows estimates and measured AI model cost. Needs
`AllowCostAccess = yes` in their stack. Their administrator, once:

1. In **Billing and Cost Management**, opens **Cost Explorer**.
2. Under **Cost allocation tags**, selects `Client` and clicks **Activate**. Only needed if their account
   runs other things too; without it the page shows the whole account's costs.

## Later changes

| Change | Where | Then |
|---|---|---|
| Models, region, network, approvers | `infra/environments/acme.tfvars` | push, apply |
| Approval limit, allowed tools | `packs/<pack>/manifest.yaml` | push, build, apply |
| How invoices are read or matched | `packs/<pack>/prompts/`, `workflow.py` | push, build, apply |
| A different use case | new folder in `packs/`, add it to `enabled_packs` | push, build, apply |
| Another ERP or system | new server in `mcp_servers/`, plus Terraform changes | push, apply, build, apply |
| Rate cards, policy | their documents folder | `scripts/load_rate_cards.sh <folder>` |

"Build" means run `scripts/build_and_push.sh` and update both image variables.

## Engine updates

Fix engine bugs in your main repository, then bring them into the client's copy:

```bash
git fetch upstream
git merge upstream/main
git push
```

Apply, and build if `core/`, `mcp_servers/` or `packs/` changed. Keep client-only work in new files, to
avoid merge conflicts.

## Remove a client

This permanently deletes their documents, secrets, approval history and audit log. Get their written
agreement first.

1. Set `deletion_protection = false` in `acme.tfvars`, push and apply.
2. In the workspace: **Settings**, **Destruction and Deletion**, **Queue destroy plan**.
3. The client deletes the CloudFormation stack. Do this last, because the destroy needs its role.

---

# Planned: subscription licence (not built)

Internal note, to revisit. **Nothing here works yet:** the engine does not check any licence today.

Goal: stop new processing if a client stops paying the monthly subscription.

## How it would work

1. We keep a private signing key that never leaves our side.
2. Each paid month we issue a licence: client name and expiry date, signed with that key.
3. The licence goes into the client's workspace as a variable, such as `license_key`, then apply.
4. The engine holds only the public key, so it can check a licence but cannot create one.

| Licence state | Behaviour |
|---|---|
| Valid | Works normally |
| Expires within 7 days | Works, with a warning on the dashboard and in logs |
| Expired, within a 14-day grace period | Works, with a stronger warning |
| Past the grace period | Refuses new invoices. Data and past records stay readable; nothing is deleted |

## Limit

It deters but cannot force. The engine runs in the client's AWS account, so an administrator there
could remove the check and rebuild the image. The contract is what enforces payment.

| Option | Strength | Trade-off |
|---|---|---|
| Signed licence | Stops casual non-payment | Can be patched out |
| Also check our licence server | We can cut off early | Needs internet access; our outage must not stop their work |
| We host the engine | Real control | Their invoices pass through our account |

Start with the signed licence.

## To do when we build it

- [ ] Put the expiry and grace behaviour in the client contract. No hidden off switch.
- [ ] Licence check in `core/`
- [ ] Script to issue licences; keep the private key outside this repository
- [ ] Terraform variable `license_key`
- [ ] Dashboard warning
- [ ] Rebuild each client's image once; renewals then need only a variable change and apply
