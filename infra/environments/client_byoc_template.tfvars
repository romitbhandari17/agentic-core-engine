# Deploys into the customer's existing private VPC. No secrets belong in this file.
client_name = "acme"
aws_region  = "us-east-1"

network_mode                     = "private" # "public" is cheaper: no interface endpoints
create_vpc                       = false
existing_vpc_id                  = "vpc-REPLACE"
existing_private_subnet_ids      = ["subnet-REPLACE_A", "subnet-REPLACE_B"] # two AZs supported by AgentCore
existing_private_route_table_ids = ["rtb-REPLACE"]

enabled_packs       = ["ap_reconciliation"]
enabled_mcp_servers = ["erp_zoho", "email_comms"]
mock_erp            = true

# Live Zoho: set mock_erp = false, fill these in, then put the keys in the erp secret.
zoho_organization_id     = ""
zoho_region              = "in"  # in, com, eu, com.au or jp
zoho_allow_bill_creation = false # true creates real bills in Zoho Books

slack_approver_ids = ["U-REPLACE"]

# Models for this client. These override the pack's manifest.yaml.
primary_model_id    = "amazon.nova-lite-v1:0" # fallback reasoning
extraction_model_id = "amazon.nova-lite-v1:0" # reads invoices the rules cannot
