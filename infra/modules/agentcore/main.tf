# Agent runtime and what it depends on. Runtime and approval API exist only once an image is set.
variable "name" { type = string }
variable "force_delete" { type = bool } # lets destroy remove non-empty stores
variable "client_name" { type = string }
variable "region" { type = string }
variable "kms_key_arn" { type = string }
variable "image_uri" { type = string }
variable "network_mode" { type = string }
variable "subnet_ids" { type = list(string) }
variable "security_group_id" { type = string }
variable "knowledge_base_id" { type = string }
variable "knowledge_base_arn" { type = string }
variable "documents_bucket" { type = string }
variable "tables" { type = map(object({ name = string, arn = string })) }
variable "slack_secret_arn" { type = string }
variable "slack_approver_ids" { type = list(string) }
variable "primary_model_id" { type = string }
variable "extraction_model_id" { type = string }
variable "enabled_packs" { type = list(string) }

data "aws_caller_identity" "current" {}

locals {
  account    = data.aws_caller_identity.current.account_id
  agent_name = replace(var.name, "-", "_") # runtime and memory names disallow hyphens
  deploy     = var.image_uri != ""
  assume_agentcore = jsonencode({
    Version = "2012-10-17"
    Statement = [{
      Effect    = "Allow"
      Principal = { Service = "bedrock-agentcore.amazonaws.com" }
      Action    = "sts:AssumeRole"
      Condition = { StringEquals = { "aws:SourceAccount" = local.account } }
    }]
  })
}

resource "aws_ecr_repository" "agent" {
  name                 = "${var.name}-agent"
  force_delete         = var.force_delete
  image_tag_mutability = "IMMUTABLE"
  image_scanning_configuration { scan_on_push = true }
}

# Conversation memory.
resource "aws_bedrockagentcore_memory" "this" {
  name                  = local.agent_name
  event_expiry_duration = 30
  encryption_key_arn    = var.kms_key_arn
}

# Prompt-attack filter.
resource "aws_bedrock_guardrail" "this" {
  name                      = var.name
  blocked_input_messaging   = "This request was blocked by policy."
  blocked_outputs_messaging = "This response was blocked by policy."
  kms_key_arn               = var.kms_key_arn
  content_policy_config {
    filters_config {
      type            = "PROMPT_ATTACK"
      input_strength  = "HIGH"
      output_strength = "NONE"
    }
  }
}

resource "aws_bedrock_guardrail_version" "this" {
  guardrail_arn = aws_bedrock_guardrail.this.guardrail_arn
}

resource "aws_iam_role" "gateway" {
  name               = "${var.name}-gateway"
  assume_role_policy = local.assume_agentcore
}

resource "aws_iam_role_policy" "gateway_kms" {
  name = "kms"
  role = aws_iam_role.gateway.id
  policy = jsonencode({
    Version   = "2012-10-17"
    Statement = [{ Effect = "Allow", Action = ["kms:Decrypt", "kms:GenerateDataKey"], Resource = var.kms_key_arn }]
  })
}

# IAM changes take a few seconds to apply, and the gateway checks its key access on create.
resource "terraform_data" "gateway_iam_wait" {
  triggers_replace = aws_iam_role_policy.gateway_kms.id
  provisioner "local-exec" {
    command = "sleep 30"
  }
}

# MCP gateway the agent calls tools through.
resource "aws_bedrockagentcore_gateway" "this" {
  name            = var.name
  role_arn        = aws_iam_role.gateway.arn
  authorizer_type = "AWS_IAM"
  protocol_type   = "MCP"
  kms_key_arn     = var.kms_key_arn
  depends_on      = [terraform_data.gateway_iam_wait]
}

# Least-privilege role for the agent.
resource "aws_iam_role" "runtime" {
  name               = "${var.name}-runtime"
  assume_role_policy = local.assume_agentcore
}

resource "aws_iam_role_policy" "runtime" {
  name = "runtime"
  role = aws_iam_role.runtime.id
  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [
      { Effect = "Allow", Action = ["ecr:BatchGetImage", "ecr:GetDownloadUrlForLayer"], Resource = aws_ecr_repository.agent.arn },
      { Effect = "Allow", Action = ["ecr:GetAuthorizationToken"], Resource = "*" },
      { Effect = "Allow", Action = ["logs:CreateLogGroup", "logs:CreateLogStream", "logs:PutLogEvents", "logs:DescribeLogStreams"], Resource = "arn:aws:logs:${var.region}:${local.account}:log-group:/aws/bedrock-agentcore/*" },
      { Effect = "Allow", Action = ["logs:DescribeLogGroups"], Resource = "*" },
      {
        Effect = "Allow"
        Action = ["bedrock:InvokeModel"]
        # Cross-region inference profiles route to foundation models in other regions.
        Resource = ["arn:aws:bedrock:*::foundation-model/*", "arn:aws:bedrock:*:${local.account}:inference-profile/*"]
      },
      { Effect = "Allow", Action = ["bedrock:ApplyGuardrail"], Resource = aws_bedrock_guardrail.this.guardrail_arn },
      { Effect = "Allow", Action = ["bedrock:Retrieve"], Resource = var.knowledge_base_arn },
      { Effect = "Allow", Action = ["bedrock-agentcore:InvokeGateway"], Resource = aws_bedrockagentcore_gateway.this.gateway_arn },
      { Effect = "Allow", Action = ["bedrock-agentcore:CreateEvent", "bedrock-agentcore:ListEvents"], Resource = aws_bedrockagentcore_memory.this.arn },
      { Effect = "Allow", Action = ["dynamodb:GetItem", "dynamodb:PutItem", "dynamodb:UpdateItem"], Resource = var.tables.approvals.arn },
      { Effect = "Allow", Action = ["dynamodb:GetItem", "dynamodb:PutItem", "dynamodb:UpdateItem", "dynamodb:DeleteItem"], Resource = var.tables.idempotency.arn },
      { Effect = "Allow", Action = ["dynamodb:PutItem"], Resource = var.tables.audit.arn }, # append only
      { Effect = "Allow", Action = ["s3:GetObject"], Resource = "arn:aws:s3:::${var.documents_bucket}/*" },
      { Effect = "Allow", Action = ["secretsmanager:GetSecretValue"], Resource = var.slack_secret_arn },
      { Effect = "Allow", Action = ["kms:Decrypt", "kms:GenerateDataKey"], Resource = var.kms_key_arn },
    ]
  })
}

# The engine container.
resource "aws_bedrockagentcore_agent_runtime" "this" {
  count              = local.deploy ? 1 : 0
  agent_runtime_name = local.agent_name
  role_arn           = aws_iam_role.runtime.arn

  agent_runtime_artifact {
    container_configuration {
      container_uri = var.image_uri
    }
  }

  network_configuration {
    network_mode = var.network_mode == "private" ? "VPC" : "PUBLIC"
    dynamic "network_mode_config" {
      for_each = var.network_mode == "private" ? [1] : []
      content {
        subnets         = var.subnet_ids
        security_groups = [var.security_group_id]
      }
    }
  }

  protocol_configuration {
    server_protocol = "HTTP"
  }

  environment_variables = merge(
    {
      AWS_REGION                = var.region
      BEDROCK_KB_ID             = var.knowledge_base_id
      BEDROCK_GUARDRAIL_ID      = aws_bedrock_guardrail.this.guardrail_id
      BEDROCK_GUARDRAIL_VERSION = aws_bedrock_guardrail_version.this.version
      GATEWAY_URL               = aws_bedrockagentcore_gateway.this.gateway_url
      MEMORY_ID                 = aws_bedrockagentcore_memory.this.id
      APPROVAL_TABLE            = var.tables.approvals.name
      AUDIT_TABLE               = var.tables.audit.name
      IDEMPOTENCY_TABLE         = var.tables.idempotency.name
      ATTACHMENTS_BUCKET        = var.documents_bucket
      FINANCE_APPROVAL_WEBHOOK  = var.slack_secret_arn
      ENABLED_PACKS             = join(",", var.enabled_packs)
    },
    var.primary_model_id == "" ? {} : { PRIMARY_MODEL_ID = var.primary_model_id },
    var.extraction_model_id == "" ? {} : { EXTRACTION_MODEL_ID = var.extraction_model_id },
  )

  depends_on = [aws_iam_role_policy.runtime]
}

# ---- approval callbacks (created together with the runtime) ----

# HCP Terraform / TFE may apply on a different machine than it planned on. Deferring the
# zip to apply whenever the source changes keeps the file present when Lambda needs it.
resource "terraform_data" "callback_source" {
  triggers_replace = filesha256("${path.module}/../../../core/channels/callback_lambda.py")
}

data "archive_file" "callback" {
  depends_on  = [terraform_data.callback_source]
  type        = "zip"
  source_file = "${path.module}/../../../core/channels/callback_lambda.py"
  output_path = "${path.module}/.build/callback.zip"
}

resource "aws_iam_role" "callback" {
  count = local.deploy ? 1 : 0
  name  = "${var.name}-callback"
  assume_role_policy = jsonencode({
    Version   = "2012-10-17"
    Statement = [{ Effect = "Allow", Principal = { Service = "lambda.amazonaws.com" }, Action = "sts:AssumeRole" }]
  })
}

resource "aws_iam_role_policy_attachment" "callback_logs" {
  count      = local.deploy ? 1 : 0
  role       = aws_iam_role.callback[0].name
  policy_arn = "arn:aws:iam::aws:policy/service-role/AWSLambdaBasicExecutionRole"
}

resource "aws_iam_role_policy" "callback" {
  count = local.deploy ? 1 : 0
  name  = "callback"
  role  = aws_iam_role.callback[0].id
  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [
      {
        Effect = "Allow"
        Action = ["bedrock-agentcore:InvokeAgentRuntime"]
        Resource = [
          aws_bedrockagentcore_agent_runtime.this[0].agent_runtime_arn,
          "${aws_bedrockagentcore_agent_runtime.this[0].agent_runtime_arn}/*",
        ]
      },
      { Effect = "Allow", Action = ["lambda:InvokeFunction"], Resource = "arn:aws:lambda:${var.region}:${local.account}:function:${var.name}-callback" },
      { Effect = "Allow", Action = ["secretsmanager:GetSecretValue"], Resource = var.slack_secret_arn },
      { Effect = "Allow", Action = ["kms:Decrypt"], Resource = var.kms_key_arn },
    ]
  })
}

resource "aws_lambda_function" "callback" {
  count            = local.deploy ? 1 : 0
  function_name    = "${var.name}-callback"
  role             = aws_iam_role.callback[0].arn
  runtime          = "python3.12"
  handler          = "callback_lambda.handler"
  filename         = data.archive_file.callback.output_path
  source_code_hash = data.archive_file.callback.output_base64sha256
  timeout          = 900
  environment {
    variables = {
      AGENT_RUNTIME_ARN    = aws_bedrockagentcore_agent_runtime.this[0].agent_runtime_arn
      SLACK_SECRET_ARN     = var.slack_secret_arn
      ALLOWED_APPROVER_IDS = join(",", var.slack_approver_ids)
    }
  }
}

resource "aws_lambda_function_event_invoke_config" "callback" {
  count                  = local.deploy ? 1 : 0
  function_name          = aws_lambda_function.callback[0].function_name
  maximum_retry_attempts = 0
}

resource "aws_apigatewayv2_api" "approvals" {
  count         = local.deploy ? 1 : 0
  name          = "${var.name}-approvals"
  protocol_type = "HTTP"
}

resource "aws_apigatewayv2_integration" "callback" {
  count                  = local.deploy ? 1 : 0
  api_id                 = aws_apigatewayv2_api.approvals[0].id
  integration_type       = "AWS_PROXY"
  integration_uri        = aws_lambda_function.callback[0].invoke_arn
  payload_format_version = "2.0"
}

resource "aws_apigatewayv2_route" "slack" {
  count     = local.deploy ? 1 : 0
  api_id    = aws_apigatewayv2_api.approvals[0].id
  route_key = "POST /slack/interactions" # authenticated by Slack signature in the function
  target    = "integrations/${aws_apigatewayv2_integration.callback[0].id}"
}

resource "aws_apigatewayv2_route" "approve" {
  count              = local.deploy ? 1 : 0
  api_id             = aws_apigatewayv2_api.approvals[0].id
  route_key          = "POST /approve/{approval_id}"
  authorization_type = "AWS_IAM"
  target             = "integrations/${aws_apigatewayv2_integration.callback[0].id}"
}

resource "aws_apigatewayv2_stage" "default" {
  count       = local.deploy ? 1 : 0
  api_id      = aws_apigatewayv2_api.approvals[0].id
  name        = "$default"
  auto_deploy = true
  default_route_settings {
    throttling_burst_limit = 20
    throttling_rate_limit  = 10
  }
}

resource "aws_lambda_permission" "api" {
  count         = local.deploy ? 1 : 0
  statement_id  = "apigateway"
  action        = "lambda:InvokeFunction"
  function_name = aws_lambda_function.callback[0].function_name
  principal     = "apigateway.amazonaws.com"
  source_arn    = "${aws_apigatewayv2_api.approvals[0].execution_arn}/*"
}

output "gateway_id" { value = aws_bedrockagentcore_gateway.this.gateway_id }
output "gateway_url" { value = aws_bedrockagentcore_gateway.this.gateway_url }
output "gateway_role_name" { value = aws_iam_role.gateway.name }
output "memory_id" { value = aws_bedrockagentcore_memory.this.id }
output "repository_url" { value = aws_ecr_repository.agent.repository_url }
output "runtime_arn" { value = one(aws_bedrockagentcore_agent_runtime.this[*].agent_runtime_arn) }
output "slack_interactions_url" {
  value = local.deploy ? "${aws_apigatewayv2_api.approvals[0].api_endpoint}/slack/interactions" : null
}
output "approval_api_url" {
  value = local.deploy ? "${aws_apigatewayv2_api.approvals[0].api_endpoint}/approve/{approval_id}" : null
}
