#!/usr/bin/env bash
# Builds both images and pushes them to the ECR repositories Terraform created.
# Usage: scripts/build_and_push.sh [tag]    (default tag: the current date and time)
set -euo pipefail
cd "$(dirname "$0")/.."

fail() { echo "error: $*" >&2; exit 1; }
tag=${1:-$(date +%Y%m%d%H%M%S)}

aws sts get-caller-identity >/dev/null 2>&1 || fail "not signed in to AWS. Run: aws login"
docker info >/dev/null 2>&1 || fail "Docker is not running. Start Docker Desktop."

repo_url() {
  local url
  url=$(terraform -chdir=infra output -raw "$1") && [[ $url == *.dkr.ecr.* ]] ||
    fail "cannot read $1. Apply in TFE first, then see 'Connect your laptop' in docs/deploy-aws.md."
  echo "$url"
}
agent_repo=$(repo_url agent_ecr_repository_url)
mcp_repo=$(repo_url mcp_ecr_repository_url)

registry=${agent_repo%%/*}
region=$(echo "$registry" | cut -d. -f4)
aws ecr get-login-password --region "$region" | docker login --username AWS --password-stdin "$registry"
docker buildx build --platform linux/arm64 --provenance=false -f Dockerfile.agent -t "$agent_repo:$tag" --push .
docker buildx build --platform linux/arm64 --provenance=false -f Dockerfile.mcp -t "$mcp_repo:$tag" --push .
echo "Set these TFE workspace variables:"
echo "  agent_image_uri = $agent_repo:$tag"
echo "  mcp_image_uri   = $mcp_repo:$tag"
