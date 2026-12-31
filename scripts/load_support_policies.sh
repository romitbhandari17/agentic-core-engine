#!/usr/bin/env bash
# Loads the support policies into the Knowledge Base (S3, then Aurora) and waits for indexing.
# Usage: scripts/load_support_policies.sh [folder]    (default: the sample policies)
set -euo pipefail
folder=${1:-"$(dirname "$0")/../packs/customer_support/sample_docs"}
DOMAIN=support_policies exec "$(dirname "$0")/load_rate_cards.sh" "$folder"
