client_name         = "self"
aws_region          = "us-east-1"
create_vpc          = true
network_mode        = "public" # low cost: no NAT or interface endpoints
enabled_packs       = ["ap_reconciliation", "customer_support"]
enabled_mcp_servers = ["erp_zoho", "email_comms", "helpdesk", "order_system"]
mock_erp            = false

# Live Zoho: set mock_erp = false, fill these in, then put the keys in the erp secret.
zoho_organization_id     = "60102862591"
zoho_region              = "in"  # in, com, eu, com.au or jp
zoho_allow_bill_creation = true # true creates real bills in Zoho Books

deletion_protection = false # also lets "terraform destroy" remove files, images and secrets
aurora_min_capacity = 0     # database pauses after 10 idle minutes

# Models for this client. These override the pack's manifest.yaml.
primary_model_id    = "amazon.nova-lite-v1:0" # fallback reasoning
extraction_model_id = "amazon.nova-lite-v1:0" # reads invoices the rules cannot
