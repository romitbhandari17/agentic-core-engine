# Per-customer inputs, set in environments/*.tfvars or the TFE workspace.
variable "client_name" {
  type        = string
  description = "Short client id; prefixes every resource."
  validation {
    condition     = can(regex("^[a-z][a-z0-9-]{1,19}$", var.client_name))
    error_message = "Use 2-20 lowercase letters, digits or hyphens, starting with a letter."
  }
}

variable "aws_region" {
  type    = string
  default = "us-east-1"
}

variable "network_mode" {
  type        = string
  default     = "private"
  description = "private: agent and connectors run in the VPC with interface endpoints (and NAT for a new VPC). public: AWS-managed networking, much cheaper; Aurora stays in private subnets."
  validation {
    condition     = contains(["private", "public"], var.network_mode)
    error_message = "network_mode must be private or public."
  }
}

variable "create_vpc" {
  type    = bool
  default = true
}

variable "vpc_cidr" {
  type    = string
  default = "10.40.0.0/16"
}

variable "enable_nat_gateway" {
  type        = bool
  default     = true
  description = "Greenfield only. The agent needs internet egress to post Slack/Teams cards."
}

variable "existing_vpc_id" {
  type    = string
  default = null
}

variable "existing_private_subnet_ids" {
  type    = list(string)
  default = []
}

variable "existing_private_route_table_ids" {
  type        = list(string)
  default     = []
  description = "For the S3 and DynamoDB gateway endpoints in an existing VPC."
}

variable "enabled_packs" {
  type    = list(string)
  default = ["ap_reconciliation"]
}

variable "enabled_mcp_servers" {
  type    = list(string)
  default = ["erp_zoho", "email_comms"]
  validation {
    condition     = alltrue([for s in var.enabled_mcp_servers : contains(["erp_zoho", "email_comms", "helpdesk", "order_system"], s)])
    error_message = "Allowed servers: erp_zoho, email_comms, helpdesk, order_system."
  }
}

variable "enable_voice_agent" {
  type    = bool
  default = false
  validation {
    condition     = !var.enable_voice_agent
    error_message = "The voice bridge arrives in Phase 3."
  }
}

variable "agent_image_uri" {
  type        = string
  default     = ""
  description = "ARM64 agent image in ECR. Leave empty on the first apply, then push and set."
}

variable "mcp_image_uri" {
  type        = string
  default     = ""
  description = "ARM64 MCP Lambda image in ECR. Leave empty on the first apply."
}

variable "mock_erp" {
  type    = bool
  default = true
}

variable "zoho_organization_id" {
  type        = string
  default     = ""
  description = "Needed when mock_erp is false."
}

variable "zoho_region" {
  type        = string
  default     = "in"
  description = "Zoho data centre of the account."
  validation {
    condition     = contains(["in", "com", "eu", "com.au", "jp"], var.zoho_region)
    error_message = "zoho_region must be in, com, eu, com.au or jp."
  }
}

variable "zoho_allow_bill_creation" {
  type        = bool
  default     = false
  description = "Lets the agent create real bills in Zoho Books. They are not guaranteed to be drafts."
}

variable "primary_model_id" {
  type        = string
  default     = ""
  description = "Overrides the manifest, e.g. with an inference profile id valid in your region."
}

variable "extraction_model_id" {
  type    = string
  default = ""
}

variable "embedding_model_id" {
  type    = string
  default = "amazon.titan-embed-text-v2:0"
}

variable "aurora_engine_version" {
  type    = string
  default = "16.8" # long-term support release
}

variable "aurora_min_capacity" {
  type    = number
  default = 0.5
}

variable "aurora_max_capacity" {
  type    = number
  default = 4
}

variable "slack_approver_ids" {
  type        = list(string)
  default     = []
  description = "Slack user ids allowed to approve. Empty means anyone who sees the card."
}

variable "support_principal_arns" {
  type        = list(string)
  default     = []
  description = "Principals allowed to assume a read-only operations role (no data access)."
}

variable "deletion_protection" {
  type    = bool
  default = true
}

variable "email_ingest_enabled" {
  type        = bool
  default     = false
  description = "Receive email through SES. See docs/email-setup.md."
}

variable "email_domain" {
  type        = string
  default     = ""
  description = "Subdomain that receives the forwarded mail, e.g. ap.acme.com."
}

variable "email_addresses" {
  type        = map(string)
  default     = {}
  description = "Keys: invoices, documents, support. Values: the address on email_domain."
  validation {
    condition     = alltrue([for k in keys(var.email_addresses) : contains(["invoices", "documents", "support"], k)])
    error_message = "email_addresses keys are invoices, documents and support."
  }
}

variable "email_allowed_senders" {
  type        = map(list(string))
  default     = {}
  description = "Per key: addresses or @domains. Empty holds all invoices and documents; support accepts anyone."
}

variable "email_subject_filters" {
  type        = map(list(string))
  default     = {}
  description = "Per key: take only mail whose subject contains one of these. Empty takes all."
}

variable "email_require_dmarc" {
  type    = bool
  default = true
}

variable "email_rule_set_name" {
  type        = string
  default     = ""
  description = "The active SES receipt rule set, if the account already has one."
}

variable "email_create_identity" {
  type        = bool
  default     = true
  description = "false if email_domain is already verified in SES by another app."
}

variable "email_keywords" {
  type        = map(list(string))
  default     = {}
  description = "Words that mark an email as invoice, rate_card or sop. A key given here replaces its defaults."
  validation {
    condition     = alltrue([for k in keys(var.email_keywords) : contains(["invoice", "rate_card", "sop"], k)])
    error_message = "email_keywords keys are invoice, rate_card and sop."
  }
}

variable "email_send_from" {
  type        = string
  default     = ""
  description = "Sender of approved dispute emails, on a domain or address verified in SES. Empty: drafts only."
}

variable "email_test_recipient" {
  type        = string
  default     = ""
  description = "If set, every outgoing email goes here instead of the vendor."
}

variable "email_reply_to" {
  type        = string
  default     = ""
  description = "Where vendors' replies go, e.g. the accounts mailbox."
}
