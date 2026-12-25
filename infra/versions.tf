# Terraform and provider versions.
terraform {
  required_version = ">= 1.8"
  # No backend or cloud block: the TFE workspace injects remote state.
  required_providers {
    # 6.x is required for the aws_bedrockagentcore_* resources.
    aws     = { source = "hashicorp/aws", version = "~> 6.20" }
    archive = { source = "hashicorp/archive", version = "~> 2.4" }
  }
}

# Credentials come from TFE dynamic provider credentials (OIDC).
provider "aws" {
  region = var.aws_region
  default_tags {
    tags = {
      Client    = var.client_name
      ManagedBy = "Terraform"
      Platform  = "AgentOS"
    }
  }
}
