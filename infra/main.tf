# Root module: one deployment per customer, wiring the modules below.
locals {
  name = "agent-os-${var.client_name}" # IAM roles must match the bootstrap's agent-os-* scope
}

resource "aws_kms_key" "main" {
  description             = "${local.name} customer-owned data key"
  enable_key_rotation     = true
  deletion_window_in_days = 30
}

resource "aws_kms_alias" "main" {
  name          = "alias/${local.name}"
  target_key_id = aws_kms_key.main.key_id
}

# Empty placeholders. The customer's admin sets the values in their own console.
resource "aws_secretsmanager_secret" "erp" {
  name        = "/${var.client_name}/erp/credentials"
  description = "JSON: {\"client_id\": \"\", \"client_secret\": \"\", \"refresh_token\": \"\"}"
  kms_key_id  = aws_kms_key.main.arn

  recovery_window_in_days = var.deletion_protection ? 30 : 0
}

resource "aws_secretsmanager_secret" "slack" {
  name        = "/${var.client_name}/hitl/slack_webhook"
  description = "JSON: {\"webhook_url\": \"...\", \"signing_secret\": \"...\"}"
  kms_key_id  = aws_kms_key.main.arn

  recovery_window_in_days = var.deletion_protection ? 30 : 0
}

# VPC and endpoints.
module "network" {
  source                           = "./modules/network"
  network_mode                     = var.network_mode
  name                             = local.name
  region                           = var.aws_region
  create_vpc                       = var.create_vpc
  vpc_cidr                         = var.vpc_cidr
  enable_nat_gateway               = var.enable_nat_gateway
  existing_vpc_id                  = var.existing_vpc_id
  existing_private_subnet_ids      = var.existing_private_subnet_ids
  existing_private_route_table_ids = var.existing_private_route_table_ids
}

# Aurora pgvector and DynamoDB tables.
module "database" {
  source              = "./modules/database"
  name                = local.name
  client_name         = var.client_name
  kms_key_arn         = aws_kms_key.main.arn
  vpc_id              = module.network.vpc_id
  subnet_ids          = module.network.private_subnet_ids
  engine_version      = var.aurora_engine_version
  min_capacity        = var.aurora_min_capacity
  max_capacity        = var.aurora_max_capacity
  deletion_protection = var.deletion_protection
}

# Document bucket and Knowledge Base.
module "bedrock_kb" {
  source             = "./modules/bedrock_kb"
  force_delete       = !var.deletion_protection
  name               = local.name
  region             = var.aws_region
  kms_key_arn        = aws_kms_key.main.arn
  embedding_model_id = var.embedding_model_id
  cluster_arn        = module.database.cluster_arn
  database_name      = module.database.database_name
  table_name         = module.database.kb_table_name
  db_secret_arn      = module.database.bedrock_user_secret_arn
}

# Agent runtime, memory, guardrail, gateway, approval API.
module "agentcore" {
  source              = "./modules/agentcore"
  force_delete        = !var.deletion_protection
  network_mode        = var.network_mode
  name                = local.name
  client_name         = var.client_name
  region              = var.aws_region
  kms_key_arn         = aws_kms_key.main.arn
  image_uri           = var.agent_image_uri
  subnet_ids          = module.network.private_subnet_ids
  security_group_id   = module.network.app_security_group_id
  knowledge_base_id   = module.bedrock_kb.knowledge_base_id
  knowledge_base_arn  = module.bedrock_kb.knowledge_base_arn
  documents_bucket    = module.bedrock_kb.bucket_name
  tables              = module.database.tables
  slack_secret_arn    = aws_secretsmanager_secret.slack.arn
  slack_approver_ids  = var.slack_approver_ids
  primary_model_id    = var.primary_model_id
  extraction_model_id = var.extraction_model_id
  enabled_packs       = var.enabled_packs
}

# One Lambda and gateway target per enabled connector.
module "mcp_runtime" {
  source            = "./modules/mcp_runtime"
  force_delete      = !var.deletion_protection
  network_mode      = var.network_mode
  name              = local.name
  kms_key_arn       = aws_kms_key.main.arn
  enabled_servers   = var.enabled_mcp_servers
  image_uri         = var.mcp_image_uri
  gateway_id        = module.agentcore.gateway_id
  gateway_role_name = module.agentcore.gateway_role_name
  idempotency_table = module.database.tables["idempotency"]
  subnet_ids        = module.network.private_subnet_ids
  security_group_id = module.network.app_security_group_id
  mock_erp          = var.mock_erp

  email_send_from      = var.email_send_from
  email_test_recipient = var.email_test_recipient
  email_reply_to       = var.email_reply_to

  erp_secret_arn           = aws_secretsmanager_secret.erp.arn
  zoho_organization_id     = var.zoho_organization_id
  zoho_region              = var.zoho_region
  zoho_allow_bill_creation = var.zoho_allow_bill_creation
}

# Optional support role.
module "byoc_iam" {
  source         = "./modules/byoc_iam"
  name           = local.name
  principal_arns = var.support_principal_arns
}

# SES may encrypt stored mail with the customer key. The first statement keeps the default access.
data "aws_caller_identity" "current" {}

resource "aws_kms_key_policy" "email" {
  count  = var.email_ingest_enabled ? 1 : 0
  key_id = aws_kms_key.main.key_id
  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [
      {
        Sid       = "AccountAccess"
        Effect    = "Allow"
        Principal = { AWS = "arn:aws:iam::${data.aws_caller_identity.current.account_id}:root" }
        Action    = "kms:*"
        Resource  = "*"
      },
      {
        Sid       = "SesWritesMail"
        Effect    = "Allow"
        Principal = { Service = "ses.amazonaws.com" }
        Action    = ["kms:GenerateDataKey", "kms:Decrypt"]
        Resource  = "*"
        Condition = { StringEquals = { "aws:SourceAccount" = data.aws_caller_identity.current.account_id } }
      },
    ]
  })
}

# Email intake, once the agent is deployed.
module "email" {
  count  = var.email_ingest_enabled && var.agent_image_uri != "" ? 1 : 0
  source = "./modules/email"

  name               = local.name
  client_name        = var.client_name
  region             = var.aws_region
  force_delete       = !var.deletion_protection
  kms_key_arn        = aws_kms_key.main.arn
  domain             = var.email_domain
  addresses          = var.email_addresses
  allowed_senders    = var.email_allowed_senders
  subject_filters    = var.email_subject_filters
  keywords           = var.email_keywords
  require_dmarc      = var.email_require_dmarc
  rule_set_name      = var.email_rule_set_name
  create_identity    = var.email_create_identity
  model_id           = var.extraction_model_id == "" ? "amazon.nova-lite-v1:0" : var.extraction_model_id
  agent_runtime_arn  = module.agentcore.runtime_arn
  documents_bucket   = module.bedrock_kb.bucket_name
  knowledge_base_id  = module.bedrock_kb.knowledge_base_id
  knowledge_base_arn = module.bedrock_kb.knowledge_base_arn
  data_source_id     = module.bedrock_kb.data_source_id

  depends_on = [aws_kms_key_policy.email]
}
