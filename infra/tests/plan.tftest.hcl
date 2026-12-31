# Offline plan of both deployment modes. Run: terraform init -backend=false && terraform test
mock_provider "aws" {
  mock_data "aws_availability_zones" {
    defaults = { names = ["ap-south-1a", "ap-south-1b"] }
  }
  mock_data "aws_vpc" {
    defaults = { cidr_block = "10.0.0.0/16" }
  }
  mock_data "aws_caller_identity" {
    defaults = { account_id = "123456789012" }
  }
}

run "greenfield_first_apply" {
  command = plan
  variables {
    client_name = "sandbox"
  }
  assert {
    condition     = output.agent_runtime_arn == null
    error_message = "No runtime before the image exists."
  }
}

run "byoc_existing_vpc_with_images" {
  command = plan
  variables {
    client_name                      = "acme"
    create_vpc                       = false
    existing_vpc_id                  = "vpc-123"
    existing_private_subnet_ids      = ["subnet-a", "subnet-b"]
    existing_private_route_table_ids = ["rtb-1"]
    agent_image_uri                  = "123456789012.dkr.ecr.ap-south-1.amazonaws.com/agent-os-acme-agent:1"
    mcp_image_uri                    = "123456789012.dkr.ecr.ap-south-1.amazonaws.com/agent-os-acme-mcp:1"
    support_principal_arns           = ["arn:aws:iam::123456789012:root"]
  }
}

run "private_mode_has_endpoints_and_nat" {
  command = plan
  variables {
    client_name = "secure"
  }
  assert {
    condition     = module.network.interface_endpoint_count == 9 && module.network.nat_gateway_count == 1
    error_message = "Private mode needs the interface endpoints and NAT."
  }
}

run "public_mode_has_neither" {
  command = plan
  variables {
    client_name     = "lowcost"
    network_mode    = "public"
    agent_image_uri = "123456789012.dkr.ecr.ap-south-1.amazonaws.com/agent-os-lowcost-agent:1"
    mcp_image_uri   = "123456789012.dkr.ecr.ap-south-1.amazonaws.com/agent-os-lowcost-mcp:1"
  }
  assert {
    condition     = module.network.interface_endpoint_count == 0 && module.network.nat_gateway_count == 0
    error_message = "Public mode must not create interface endpoints or NAT."
  }
}

run "email_intake" {
  command = plan
  variables {
    client_name          = "mailer"
    agent_image_uri      = "123456789012.dkr.ecr.ap-south-1.amazonaws.com/agent-os-mailer-agent:1"
    email_ingest_enabled = true
    email_domain         = "ap.example.com"
    email_addresses      = { invoices = "hi@ap.example.com", support = "hi@ap.example.com" }
  }
}
