# Public vs private network mode: what security each one gives

Each client picks one mode with `network_mode` in their `.tfvars` file. The default is `private`.
The template for a client's own AWS account uses `private`; `self.tfvars` uses `public`.

This describes what the Terraform code configures. It has not been applied to AWS or security tested.

## In short

- **The mode changes the network path of the agent and the connectors (MCP Lambdas)**, not who can
  call them or how data is encrypted.
- **Public does not mean open to anyone.** Calls still need AWS IAM permission, the database takes no
  network connections and the documents bucket blocks public access.
- **Private adds network control:** AWS service calls stay on private endpoints inside the VPC, and the
  client can restrict and monitor outbound traffic and reach internal systems.

## Side by side

| Topic | `public` | `private` |
|---|---|---|
| Where the agent and connectors run | AWS-managed network, outside the client's VPC | Inside private subnets of the client's VPC |
| Calls to Bedrock, AgentCore, Secrets Manager, STS, ECR, Logs | AWS public service endpoints, over TLS | VPC interface endpoints (PrivateLink), over TLS |
| Calls to S3 and DynamoDB | AWS public service endpoints, over TLS | VPC gateway endpoints |
| Outbound internet from agent and connectors | Open; the VPC cannot filter or log it | Goes through the VPC, so routes, firewalls and flow logs apply |
| Reaching on-premises or internal systems (e.g. Tally, SAP) | No private path | Possible, if the client's VPC is connected to them (VPN or Direct Connect) |
| Interface endpoints and NAT (main fixed cost) | None | Endpoints always; NAT only for a new VPC |

## Security you get in both modes

| Area | Protection |
|---|---|
| Who can call the agent | AWS IAM permission to invoke the runtime |
| Who can call the tools | The AgentCore Gateway requires IAM authorization |
| Database | Aurora is in private subnets with no inbound rule; access is through the RDS Data API, controlled by IAM and Secrets Manager |
| Documents | S3 public access blocked, versioned, encrypted |
| Encryption at rest | A KMS key in the deploying account, with rotation, for S3, Aurora, DynamoDB, Secrets Manager and AgentCore Memory |
| Secrets | Held in Secrets Manager; values are not in Terraform state |
| Separation between tenants | The engine sets `tenant_id` and filters retrieval by tenant and domain; the model cannot choose it |
| Human approval | Write actions pause for approval, unless a pack's auto-approve rules apply |
| Audit | The agent's role can only write audit records, not read or delete them. A write with an existing key could overwrite one, so the log is not tamper-proof |
| Prompt attacks | Bedrock Guardrail prompt-attack filter on the reasoning model's calls; the invoice extraction call does not use it |

## What private mode does not do

- **The approval API is on the internet in both modes.** Slack has to reach it. The Slack route checks
  Slack's request signature, `POST /approve/{approval_id}` requires IAM, and requests are rate limited.
- **Outbound traffic is not blocked by default.** The security group allows all outbound traffic, and a
  new VPC gets a NAT gateway (needed to post Slack or Teams cards). To restrict it, add firewall or
  egress rules. Setting `enable_nat_gateway = false` removes the route, and cards then need another way out.
- **Not everything moves into the VPC.** The approval callback and database setup Lambdas run outside it,
  and Knowledge Base, model and other AWS services are managed by AWS.
- **It does not fix application-level risks,** listed below.

## Risks that apply to both modes

- Whoever can invoke the runtime is trusted to state the `tenant_id`. Restrict that permission.
- If `slack_approver_ids` is empty, anyone who can see an approval card can approve it.
- Auto-approval relies on the model copying invoice values correctly. Remove `auto_approve_rules` to
  require approval for every bill.

## Which to choose

| Choose `public` when | Choose `private` when |
|---|---|
| Demo, proof of concept or sample data | Real financial or personal data under a security review |
| All connected systems are internet services | Any system to connect is on-premises or internal |
| Keeping fixed cost low matters most | Policy requires private connectivity or control of outbound traffic |
