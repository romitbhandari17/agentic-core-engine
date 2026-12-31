# Email intake: SES stores each message in S3 and calls the router Lambda.
variable "name" { type = string }
variable "client_name" { type = string }
variable "region" { type = string }
variable "force_delete" { type = bool }
variable "kms_key_arn" { type = string }
variable "domain" { type = string }
variable "addresses" { type = map(string) }
variable "allowed_senders" { type = map(list(string)) }
variable "subject_filters" { type = map(list(string)) }
variable "keywords" { type = map(list(string)) }
variable "require_dmarc" { type = bool }
variable "rule_set_name" { type = string }
variable "create_identity" { type = bool }
variable "model_id" { type = string }
variable "agent_runtime_arn" { type = string }
variable "documents_bucket" { type = string }
variable "knowledge_base_id" { type = string }
variable "knowledge_base_arn" { type = string }
variable "data_source_id" { type = string }

data "aws_caller_identity" "current" {}

locals {
  account   = data.aws_caller_identity.current.account_id
  function  = "${var.name}-mail"
  own_set   = var.rule_set_name == ""
  rule_set  = local.own_set ? aws_ses_receipt_rule_set.this[0].rule_set_name : var.rule_set_name
  documents = "arn:aws:s3:::${var.documents_bucket}"
}

resource "aws_s3_bucket" "mail" {
  bucket        = "${var.name}-mail-${local.account}"
  force_destroy = var.force_delete
}

resource "aws_s3_bucket_public_access_block" "mail" {
  bucket                  = aws_s3_bucket.mail.id
  block_public_acls       = true
  block_public_policy     = true
  ignore_public_acls      = true
  restrict_public_buckets = true
}

resource "aws_s3_bucket_server_side_encryption_configuration" "mail" {
  bucket = aws_s3_bucket.mail.id
  rule {
    apply_server_side_encryption_by_default {
      sse_algorithm     = "aws:kms"
      kms_master_key_id = var.kms_key_arn
    }
    bucket_key_enabled = true
  }
}

resource "aws_s3_bucket_policy" "mail" {
  bucket = aws_s3_bucket.mail.id
  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [{
      Effect    = "Allow"
      Principal = { Service = "ses.amazonaws.com" }
      Action    = "s3:PutObject"
      Resource  = "${aws_s3_bucket.mail.arn}/raw/*"
      Condition = { StringEquals = { "aws:SourceAccount" = local.account } }
    }]
  })
}

resource "aws_dynamodb_table" "mail" {
  name         = local.function
  billing_mode = "PAY_PER_REQUEST"
  hash_key     = "id"
  attribute {
    name = "id"
    type = "S"
  }
  server_side_encryption {
    enabled     = true
    kms_key_arn = var.kms_key_arn
  }
}

resource "aws_iam_role" "mail" {
  name = local.function
  assume_role_policy = jsonencode({
    Version   = "2012-10-17"
    Statement = [{ Effect = "Allow", Principal = { Service = "lambda.amazonaws.com" }, Action = "sts:AssumeRole" }]
  })
}

resource "aws_iam_role_policy_attachment" "logs" {
  role       = aws_iam_role.mail.name
  policy_arn = "arn:aws:iam::aws:policy/service-role/AWSLambdaBasicExecutionRole"
}

resource "aws_iam_role_policy" "mail" {
  name = "mail"
  role = aws_iam_role.mail.id
  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [
      { Effect = "Allow", Action = ["s3:GetObject", "s3:PutObject", "s3:DeleteObject"], Resource = "${aws_s3_bucket.mail.arn}/*" },
      { Effect = "Allow", Action = ["s3:PutObject"], Resource = ["${local.documents}/${var.client_name}/inbound/*", "${local.documents}/knowledge/${var.client_name}/*"] },
      { Effect = "Allow", Action = ["dynamodb:GetItem", "dynamodb:PutItem"], Resource = aws_dynamodb_table.mail.arn },
      { Effect = "Allow", Action = ["bedrock:InvokeModel"], Resource = ["arn:aws:bedrock:*::foundation-model/*", "arn:aws:bedrock:*:${local.account}:inference-profile/*"] },
      { Effect = "Allow", Action = ["bedrock:StartIngestionJob"], Resource = var.knowledge_base_arn },
      { Effect = "Allow", Action = ["bedrock-agentcore:InvokeAgentRuntime"], Resource = [var.agent_runtime_arn, "${var.agent_runtime_arn}/*"] },
      { Effect = "Allow", Action = ["kms:Decrypt", "kms:GenerateDataKey"], Resource = var.kms_key_arn },
    ]
  })
}

# Defers the zip to apply when the source changes, so the file exists where Lambda needs it.
resource "terraform_data" "source" {
  triggers_replace = filesha256("${path.module}/../../../core/channels/email_router.py")
}

data "archive_file" "mail" {
  depends_on  = [terraform_data.source]
  type        = "zip"
  source_file = "${path.module}/../../../core/channels/email_router.py"
  output_path = "${path.module}/.build/mail.zip"
}

resource "aws_lambda_function" "mail" {
  function_name    = local.function
  role             = aws_iam_role.mail.arn
  runtime          = "python3.12"
  handler          = "email_router.handler"
  filename         = data.archive_file.mail.output_path
  source_code_hash = data.archive_file.mail.output_base64sha256
  timeout          = 900
  memory_size      = 512
  environment {
    variables = {
      MAIL_TABLE = aws_dynamodb_table.mail.name
      MAIL_CONFIG = jsonencode({
        tenant_id         = var.client_name
        addresses         = var.addresses
        allowed_senders   = var.allowed_senders
        subject_filters   = var.subject_filters
        keywords          = var.keywords
        require_dmarc     = var.require_dmarc
        model_id          = var.model_id
        mail_bucket       = aws_s3_bucket.mail.bucket
        documents_bucket  = var.documents_bucket
        agent_runtime_arn = var.agent_runtime_arn
        knowledge_base_id = var.knowledge_base_id
        data_source_id    = var.data_source_id
      })
    }
  }
  depends_on = [aws_iam_role_policy.mail]
}

resource "aws_lambda_permission" "ses" {
  statement_id   = "ses"
  action         = "lambda:InvokeFunction"
  function_name  = aws_lambda_function.mail.function_name
  principal      = "ses.amazonaws.com"
  source_account = local.account
}

resource "aws_ses_domain_identity" "this" {
  count  = var.create_identity ? 1 : 0
  domain = var.domain
}

# Only one rule set can be active per region, so an existing one is added to, never replaced.
resource "aws_ses_receipt_rule_set" "this" {
  count         = local.own_set ? 1 : 0
  rule_set_name = var.name
}

resource "aws_ses_active_receipt_rule_set" "this" {
  count         = local.own_set ? 1 : 0
  rule_set_name = aws_ses_receipt_rule_set.this[0].rule_set_name
}

resource "aws_ses_receipt_rule" "mail" {
  name          = local.function
  rule_set_name = local.rule_set
  recipients    = distinct(values(var.addresses))
  enabled       = true
  scan_enabled  = true

  s3_action {
    bucket_name       = aws_s3_bucket.mail.bucket
    object_key_prefix = "raw/"
    position          = 1
  }
  lambda_action {
    function_arn    = aws_lambda_function.mail.arn
    invocation_type = "Event"
    position        = 2
  }

  depends_on = [aws_s3_bucket_policy.mail, aws_lambda_permission.ses]
}

output "dns_records" {
  value = concat(
    var.create_identity ? [{ type = "TXT", name = "_amazonses.${var.domain}", value = aws_ses_domain_identity.this[0].verification_token }] : [],
    [{ type = "MX", name = var.domain, value = "10 inbound-smtp.${var.region}.amazonaws.com" }],
  )
}
