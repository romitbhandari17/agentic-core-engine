# Connectors: one ARM64 Lambda per enabled MCP server, registered on the gateway.
variable "name" { type = string }
variable "force_delete" { type = bool } # lets destroy remove non-empty stores
variable "kms_key_arn" { type = string }
variable "enabled_servers" { type = list(string) }
variable "image_uri" { type = string }
variable "network_mode" { type = string }
variable "gateway_id" { type = string }
variable "gateway_role_name" { type = string }
variable "idempotency_table" { type = object({ name = string, arn = string }) }
variable "subnet_ids" { type = list(string) }
variable "security_group_id" { type = string }
variable "mock_erp" { type = bool }
variable "email_send_from" { type = string }
variable "email_test_recipient" { type = string }
variable "email_reply_to" { type = string }
variable "erp_secret_arn" { type = string }
variable "zoho_organization_id" { type = string }
variable "zoho_region" { type = string }
variable "zoho_allow_bill_creation" { type = bool }

locals {
  servers = var.image_uri == "" ? toset([]) : toset(var.enabled_servers)
  schemas = { for s in local.servers : s => jsondecode(file("${path.module}/../../../mcp_servers/${s}/tool_schema.json")) }
}

resource "aws_ecr_repository" "mcp" {
  name                 = "${var.name}-mcp"
  force_delete         = var.force_delete
  image_tag_mutability = "IMMUTABLE"
  image_scanning_configuration { scan_on_push = true }
}

resource "aws_iam_role" "server" {
  for_each = local.servers
  name     = "${var.name}-mcp-${replace(each.key, "_", "-")}"
  assume_role_policy = jsonencode({
    Version   = "2012-10-17"
    Statement = [{ Effect = "Allow", Principal = { Service = "lambda.amazonaws.com" }, Action = "sts:AssumeRole" }]
  })
}

resource "aws_iam_role_policy_attachment" "vpc" {
  for_each   = local.servers
  role       = aws_iam_role.server[each.key].name
  policy_arn = "arn:aws:iam::aws:policy/service-role/AWSLambdaVPCAccessExecutionRole"
}

resource "aws_iam_role_policy" "server" {
  for_each = local.servers
  name     = "server"
  role     = aws_iam_role.server[each.key].id
  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [
      { Effect = "Allow", Action = ["dynamodb:GetItem", "dynamodb:PutItem", "dynamodb:DeleteItem"], Resource = var.idempotency_table.arn },
      { Effect = "Allow", Action = ["kms:Decrypt", "kms:GenerateDataKey"], Resource = var.kms_key_arn },
    ]
  })
}

# Only the email connector may send, and only from the configured address.
resource "aws_iam_role_policy" "send_email" {
  for_each = var.email_send_from == "" ? toset([]) : setintersection(local.servers, ["email_comms"])
  name     = "send-email"
  role     = aws_iam_role.server[each.key].id
  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [{
      Effect    = "Allow"
      Action    = ["ses:SendEmail"]
      Resource  = "*"
      Condition = { StringEquals = { "ses:FromAddress" = var.email_send_from } }
    }]
  })
}

# Only the ERP connector may read the ERP credentials.
resource "aws_iam_role_policy" "erp_secret" {
  for_each = setintersection(local.servers, ["erp_zoho"])
  name     = "erp-secret"
  role     = aws_iam_role.server[each.key].id
  policy = jsonencode({
    Version   = "2012-10-17"
    Statement = [{ Effect = "Allow", Action = ["secretsmanager:GetSecretValue"], Resource = var.erp_secret_arn }]
  })
}

resource "aws_lambda_function" "server" {
  for_each      = local.servers
  function_name = "${var.name}-mcp-${replace(each.key, "_", "-")}"
  role          = aws_iam_role.server[each.key].arn
  package_type  = "Image"
  image_uri     = var.image_uri
  architectures = ["arm64"]
  timeout       = 30
  memory_size   = 512

  image_config {
    command = ["mcp_servers.${each.key}.server.lambda_handler"]
  }

  dynamic "vpc_config" {
    for_each = var.network_mode == "private" ? [1] : []
    content {
      subnet_ids         = var.subnet_ids
      security_group_ids = [var.security_group_id]
    }
  }

  environment {
    variables = merge(
      {
        IDEMPOTENCY_TABLE = var.idempotency_table.name
        MOCK_ERP          = tostring(var.mock_erp)
        MOCK_EMAIL        = "true"
      },
      each.key == "email_comms" ? {
        EMAIL_FROM           = var.email_send_from
        EMAIL_TEST_RECIPIENT = var.email_test_recipient
        EMAIL_REPLY_TO       = var.email_reply_to
      } : {},
      each.key == "erp_zoho" ? {
        ZOHO_SECRET_ARN          = var.erp_secret_arn
        ZOHO_ORGANIZATION_ID     = var.zoho_organization_id
        ZOHO_REGION              = var.zoho_region
        ZOHO_ALLOW_BILL_CREATION = tostring(var.zoho_allow_bill_creation)
      } : {}
    )
  }

  depends_on = [aws_iam_role_policy_attachment.vpc, aws_iam_role_policy.server, aws_iam_role_policy.erp_secret, aws_iam_role_policy.send_email]
}

resource "aws_iam_role_policy" "gateway_invoke" {
  count = length(local.servers) > 0 ? 1 : 0
  name  = "invoke-mcp"
  role  = var.gateway_role_name
  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [{
      Effect   = "Allow"
      Action   = ["lambda:InvokeFunction"]
      Resource = [for f in aws_lambda_function.server : f.arn]
    }]
  })
}

resource "aws_bedrockagentcore_gateway_target" "server" {
  for_each           = local.servers
  name               = replace(each.key, "_", "-")
  gateway_identifier = var.gateway_id

  credential_provider_configuration {
    gateway_iam_role {}
  }

  target_configuration {
    mcp {
      lambda {
        lambda_arn = aws_lambda_function.server[each.key].arn

        tool_schema {
          dynamic "inline_payload" {
            for_each = local.schemas[each.key]
            content {
              name        = inline_payload.value.name
              description = inline_payload.value.description

              input_schema {
                type = "object"

                dynamic "property" {
                  for_each = inline_payload.value.inputSchema.properties
                  content {
                    name        = property.key
                    type        = property.value.type
                    description = try(property.value.description, null)
                    required    = contains(inline_payload.value.inputSchema.required, property.key)

                    dynamic "items" {
                      for_each = try([property.value.items], [])
                      content {
                        type = items.value.type

                        dynamic "property" {
                          for_each = try(items.value.properties, {})
                          iterator = field
                          content {
                            name     = field.key
                            type     = field.value.type
                            required = contains(items.value.required, field.key)
                          }
                        }
                      }
                    }
                  }
                }
              }
            }
          }
        }
      }
    }
  }

  depends_on = [aws_iam_role_policy.gateway_invoke]
}

output "repository_url" { value = aws_ecr_repository.mcp.repository_url }
