client_name         = "self"
aws_region          = "us-east-1"
create_vpc          = true
network_mode        = "public" # low cost: no NAT or interface endpoints
enabled_packs       = ["ap_reconciliation"]
enabled_mcp_servers = ["erp_zoho", "email_comms"]
mock_erp            = true

# Live Zoho: set mock_erp = false, fill these in, then put the keys in the erp secret.
zoho_organization_id     = ""
zoho_region              = "in"  # in, com, eu, com.au or jp
zoho_allow_bill_creation = false # true creates real bills in Zoho Books

deletion_protection = false

# Models for this client. These override the pack's manifest.yaml.
primary_model_id    = "amazon.nova-lite-v1:0" # fallback reasoning
extraction_model_id = "amazon.nova-lite-v1:0" # reads invoices the rules cannot
