# Onboarding a client account

1. Deploy `bootstrap-tfe-role.yml` as a CloudFormation stack **in the region you will deploy to**, with
   `TFEOrganization`, `ClientName` and `OperatorPrincipalArn` (who may use the operator role from a
   laptop). Set `AllowCostAccess` to `no` to keep billing private. Copy the `DeployRoleArn` and `OperatorRoleArn` outputs.
2. Create a workspace named exactly `agent-os-<ClientName>` (the role trusts only that name),
   with Working Directory `infra`. Connect it to Git so the whole repository is uploaded:
   the stack reads files from `core/` and `mcp_servers/`.
3. Environment variables: `TFC_AWS_PROVIDER_AUTH=true`, `TFC_AWS_RUN_ROLE_ARN=<DeployRoleArn>`.
4. Terraform variables: at least `client_name` and `aws_region`. TFE does not load
   `environments/*.tfvars` by itself; copy the values into the workspace, or set the environment
   variable `TF_CLI_ARGS_plan=-var-file=environments/<file>.tfvars`.

The full process is in `../../docs/client-onboarding.md`.
