# Optional operations role for support staff: can see that things run, never what is in them.
# The TFE deploy role itself is created by bootstrap/bootstrap-tfe-role.yml.
variable "name" { type = string }
variable "principal_arns" { type = list(string) }

locals { enabled = length(var.principal_arns) > 0 }

resource "aws_iam_role" "support" {
  count = local.enabled ? 1 : 0
  name  = "${var.name}-support"
  assume_role_policy = jsonencode({
    Version   = "2012-10-17"
    Statement = [{ Effect = "Allow", Principal = { AWS = var.principal_arns }, Action = "sts:AssumeRole" }]
  })
}

resource "aws_iam_role_policy" "support" {
  count = local.enabled ? 1 : 0
  name  = "observe-only"
  role  = aws_iam_role.support[0].id
  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [
      {
        Effect = "Allow"
        Action = [
          "cloudwatch:GetMetricData", "cloudwatch:ListMetrics", "lambda:GetFunctionConfiguration",
          "rds:DescribeDBClusters", "dynamodb:DescribeTable", "bedrock:GetKnowledgeBase", "bedrock:ListIngestionJobs",
        ]
        Resource = "*"
      },
      {
        Effect = "Deny"
        Action = [
          "s3:GetObject", "secretsmanager:GetSecretValue", "dynamodb:GetItem", "dynamodb:Query",
          "dynamodb:Scan", "dynamodb:BatchGetItem", "rds-data:*", "kms:Decrypt", "logs:GetLogEvents",
          "logs:FilterLogEvents", "logs:StartQuery",
        ]
        Resource = "*"
      },
    ]
  })
}

output "support_role_arn" { value = one(aws_iam_role.support[*].arn) }
