client_name         = "self"
aws_region          = "us-east-1"
create_vpc          = true
network_mode        = "public" # low cost: no NAT or interface endpoints
enabled_packs       = ["ap_reconciliation", "customer_support"]
enabled_mcp_servers = ["erp_zoho", "email_comms", "helpdesk", "order_system"]
mock_erp            = false

# Live Zoho: set mock_erp = false, fill these in, then put the keys in the erp secret.
zoho_organization_id     = "60102862591"
zoho_region              = "in" # in, com, eu, com.au or jp
zoho_allow_bill_creation = true # true creates real bills in Zoho Books

deletion_protection = false # also lets "terraform destroy" remove files, images and secrets
aurora_min_capacity = 0     # database pauses after 10 idle minutes

# Models for this client. These override the pack's manifest.yaml.
primary_model_id    = "amazon.nova-lite-v1:0" # fallback reasoning
extraction_model_id = "amazon.nova-lite-v1:0" # reads invoices the rules cannot

email_ingest_enabled = true

email_domain        = "agentos.appicenter.in"
email_rule_set_name = "customer-reconcilition-automation-dev"
# email_addresses = {
#   invoices = "agentos-appicenter-9610d054@agentos.appicenter.in"
#   support  = "agentos-appicenter-9610d054@agentos.appicenter.in"
# }

email_addresses = {
  invoices = "recon-ingest-appicenter-e6d57f@ingest.appicenter.in"
  support  = "recon-ingest-appicenter-e6d57f@ingest.appicenter.in"
}

# Allowed subjects: these go to invoices, everything else to support
email_subject_filters = {
  invoices = ["invoice", "bill"]
  support  = ["support", "order"]
}

# Optional: words that decide the document type
email_keywords = {
  invoice   = ["invoice", "tax invoice", "bill"]
  rate_card = ["rate card", "price list"]
  sop       = ["sop", "policy", "procedure", "faq"]
}

email_allowed_senders = { invoices = ["romitbhandari17@gmail.com"] }

# Approved dispute emails are sent from this address. While the test recipient is set, vendors get nothing.
email_send_from      = "accounts@agentos.appicenter.in"
# email_test_recipient = "romitbhandari17@gmail.com"

email_reply_to = "info@appicenter.in"

