# Creates a VPC or uses the customer's; endpoints and NAT only in private mode.
variable "name" { type = string }
variable "region" { type = string }
variable "network_mode" { type = string }
variable "create_vpc" { type = bool }
variable "vpc_cidr" { type = string }
variable "enable_nat_gateway" { type = bool }
variable "existing_vpc_id" { type = string }
variable "existing_private_subnet_ids" { type = list(string) }
variable "existing_private_route_table_ids" { type = list(string) }

data "aws_availability_zones" "available" { state = "available" }

locals {
  azs             = slice(data.aws_availability_zones.available.names, 0, 2)
  private         = var.network_mode == "private"
  nat             = local.private && var.create_vpc && var.enable_nat_gateway
  vpc_id          = var.create_vpc ? aws_vpc.this[0].id : var.existing_vpc_id
  subnet_ids      = var.create_vpc ? aws_subnet.private[*].id : var.existing_private_subnet_ids
  route_table_ids = var.create_vpc ? aws_route_table.private[*].id : var.existing_private_route_table_ids
}

data "aws_vpc" "selected" { id = local.vpc_id }

resource "aws_vpc" "this" {
  count                = var.create_vpc ? 1 : 0
  cidr_block           = var.vpc_cidr
  enable_dns_support   = true
  enable_dns_hostnames = true
  tags                 = { Name = var.name }
}

resource "aws_subnet" "private" {
  count             = var.create_vpc ? 2 : 0
  vpc_id            = aws_vpc.this[0].id
  availability_zone = local.azs[count.index]
  cidr_block        = cidrsubnet(var.vpc_cidr, 4, count.index)
  tags              = { Name = "${var.name}-private-${count.index}" }
}

resource "aws_route_table" "private" {
  count  = var.create_vpc ? 1 : 0
  vpc_id = aws_vpc.this[0].id
  tags   = { Name = "${var.name}-private" }
}

resource "aws_route_table_association" "private" {
  count          = var.create_vpc ? 2 : 0
  subnet_id      = aws_subnet.private[count.index].id
  route_table_id = aws_route_table.private[0].id
}

resource "aws_subnet" "public" {
  count             = local.nat ? 1 : 0
  vpc_id            = aws_vpc.this[0].id
  availability_zone = local.azs[0]
  cidr_block        = cidrsubnet(var.vpc_cidr, 4, 8)
  tags              = { Name = "${var.name}-public" }
}

resource "aws_internet_gateway" "this" {
  count  = local.nat ? 1 : 0
  vpc_id = aws_vpc.this[0].id
}

resource "aws_route_table" "public" {
  count  = local.nat ? 1 : 0
  vpc_id = aws_vpc.this[0].id
  route {
    cidr_block = "0.0.0.0/0"
    gateway_id = aws_internet_gateway.this[0].id
  }
}

resource "aws_route_table_association" "public" {
  count          = local.nat ? 1 : 0
  subnet_id      = aws_subnet.public[0].id
  route_table_id = aws_route_table.public[0].id
}

resource "aws_eip" "nat" {
  count  = local.nat ? 1 : 0
  domain = "vpc"
}

resource "aws_nat_gateway" "this" {
  count         = local.nat ? 1 : 0
  allocation_id = aws_eip.nat[0].id
  subnet_id     = aws_subnet.public[0].id
  depends_on    = [aws_internet_gateway.this]
}

resource "aws_route" "nat" {
  count                  = local.nat ? 1 : 0
  route_table_id         = aws_route_table.private[0].id
  destination_cidr_block = "0.0.0.0/0"
  nat_gateway_id         = aws_nat_gateway.this[0].id
}

resource "aws_security_group" "app" {
  name        = "${var.name}-app"
  description = "Agent runtime and MCP servers"
  vpc_id      = local.vpc_id
  egress {
    from_port   = 0
    to_port     = 0
    protocol    = "-1"
    cidr_blocks = ["0.0.0.0/0"]
  }
}

resource "aws_security_group" "endpoints" {
  name        = "${var.name}-endpoints"
  description = "VPC interface endpoints"
  vpc_id      = local.vpc_id
  ingress {
    from_port   = 443
    to_port     = 443
    protocol    = "tcp"
    cidr_blocks = [data.aws_vpc.selected.cidr_block]
  }
}

resource "aws_vpc_endpoint" "interface" {
  for_each = toset([for service in [
    "bedrock-runtime", "bedrock-agent-runtime", "secretsmanager", "sts",
    "bedrock-agentcore", "bedrock-agentcore.gateway", "ecr.api", "ecr.dkr", "logs",
  ] : service if local.private])
  vpc_id              = local.vpc_id
  service_name        = "com.amazonaws.${var.region}.${each.value}"
  vpc_endpoint_type   = "Interface"
  subnet_ids          = local.subnet_ids
  security_group_ids  = [aws_security_group.endpoints.id]
  private_dns_enabled = true
  tags                = { Name = "${var.name}-${each.value}" }
}

resource "aws_vpc_endpoint" "gateway" {
  for_each          = toset(["s3", "dynamodb"])
  vpc_id            = local.vpc_id
  service_name      = "com.amazonaws.${var.region}.${each.value}"
  vpc_endpoint_type = "Gateway"
  route_table_ids   = local.route_table_ids
  tags              = { Name = "${var.name}-${each.value}" }
}

output "vpc_id" { value = local.vpc_id }
output "interface_endpoint_count" { value = length(aws_vpc_endpoint.interface) }
output "nat_gateway_count" { value = length(aws_nat_gateway.this) }
output "private_subnet_ids" {
  value      = local.subnet_ids
  depends_on = [aws_vpc_endpoint.interface, aws_vpc_endpoint.gateway, aws_route.nat]
  precondition {
    condition     = var.create_vpc || (var.existing_vpc_id != null && length(var.existing_private_subnet_ids) >= 2)
    error_message = "create_vpc = false needs existing_vpc_id and at least two private subnets."
  }
}
output "app_security_group_id" { value = aws_security_group.app.id }
