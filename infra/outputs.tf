# Values needed after apply: ids, URLs and repository addresses.
output "knowledge_base_id" { value = module.bedrock_kb.knowledge_base_id }
output "data_source_id" { value = module.bedrock_kb.data_source_id }
output "documents_bucket" { value = module.bedrock_kb.bucket_name }
output "agent_runtime_arn" { value = module.agentcore.runtime_arn }
output "agent_memory_id" { value = module.agentcore.memory_id }
output "gateway_url" { value = module.agentcore.gateway_url }
output "slack_interactions_url" { value = module.agentcore.slack_interactions_url }
output "approval_api_url" { value = module.agentcore.approval_api_url }
output "agent_ecr_repository_url" { value = module.agentcore.repository_url }
output "mcp_ecr_repository_url" { value = module.mcp_runtime.repository_url }
output "secret_arns" {
  value = { erp = aws_secretsmanager_secret.erp.arn, slack = aws_secretsmanager_secret.slack.arn }
}
output "support_role_arn" { value = module.byoc_iam.support_role_arn }
output "email_dns_records" { value = one(module.email[*].dns_records) }
