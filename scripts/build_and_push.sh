#!/usr/bin/env bash
# Usage: scripts/build_and_push.sh <agent_ecr_repo_url> <mcp_ecr_repo_url> [tag]
set -euo pipefail
agent_repo=$1 mcp_repo=$2 tag=${3:-$(date +%Y%m%d%H%M%S)}
registry=${agent_repo%%/*}
region=$(echo "$registry" | cut -d. -f4)
aws ecr get-login-password --region "$region" | docker login --username AWS --password-stdin "$registry"
cd "$(dirname "$0")/.."
docker buildx build --platform linux/arm64 --provenance=false -f Dockerfile.agent -t "$agent_repo:$tag" --push .
docker buildx build --platform linux/arm64 --provenance=false -f Dockerfile.mcp -t "$mcp_repo:$tag" --push .
echo "Set these TFE workspace variables:"
echo "  agent_image_uri = $agent_repo:$tag"
echo "  mcp_image_uri   = $mcp_repo:$tag"
