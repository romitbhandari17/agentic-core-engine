client_name         = "self"
aws_region          = "us-east-1"
create_vpc          = true
network_mode        = "public" # low cost: no NAT or interface endpoints
enabled_packs       = ["ap_reconciliation"]
enabled_mcp_servers = ["erp_zoho", "email_comms"]
mock_erp            = true
deletion_protection = false

# Models for this client. These override the pack's manifest.yaml.
primary_model_id    = "amazon.nova-lite-v1:0" # fallback reasoning
extraction_model_id = "amazon.nova-lite-v1:0" # reads invoices the rules cannot
