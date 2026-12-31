#!/usr/bin/env bash
# Loads the AP rate cards and approval policy into the Knowledge Base and waits for indexing.
# Usage: scripts/load_rate_cards.sh [folder]    (default: the sample documents)
# Set CLIENT_NAME for a client other than "self", and DOMAIN for another agent's documents.
set -euo pipefail
source_dir=${1:-}
[[ -z $source_dir ]] || source_dir=$(cd "$source_dir" && pwd)
cd "$(dirname "$0")/.."
source_dir=${source_dir:-packs/ap_reconciliation/sample_docs}

fail() { echo "error: $*" >&2; exit 1; }
python=${PYTHON:-.venv/bin/python}

[[ -x $(command -v "$python") ]] || fail "$python not found. See step 0 of docs/deploy-aws.md."
aws sts get-caller-identity >/dev/null 2>&1 || fail "not signed in to AWS. Run: aws login"

output() {
  local value
  value=$(terraform -chdir=infra output -raw "$1") && [[ -n $value ]] ||
    fail "cannot read $1. Apply in TFE first, then see 'Connect your laptop' in docs/deploy-aws.md."
  echo "$value"
}
bucket=$(output documents_bucket)
kb_id=$(output knowledge_base_id)
data_source_id=$(output data_source_id)
repo=$(output agent_ecr_repository_url)
# Use the region of the deployment, whatever the AWS profile's default is.
export AWS_REGION=$(echo "$repo" | cut -d. -f4)

folder=$(mktemp -d)
trap 'rm -rf "$folder"' EXIT
cp "$source_dir"/*.md "$folder"

result=$("$python" scripts/ingest_documents.py "$folder" --bucket "$bucket" --tenant "${CLIENT_NAME:-self}" \
  --domain "${DOMAIN:-ap_contracts}" --kb-id "$kb_id" --data-source-id "$data_source_id")
echo "$result"
job_id=$(echo "$result" | awk '/^ingestion job/ {print $3}')

echo "Waiting for indexing to finish..."
for _ in $(seq 60); do
  read -r status failed <<<"$(aws bedrock-agent get-ingestion-job --knowledge-base-id "$kb_id" \
    --data-source-id "$data_source_id" --ingestion-job-id "$job_id" --output text \
    --query 'ingestionJob.[status,statistics.numberOfDocumentsFailed]')"
  case $status in
    COMPLETE)
      [[ $failed == 0 ]] || fail "$failed documents were not indexed. Check the data source in the Bedrock console."
      echo "Done. The documents are searchable."
      exit 0 ;;
    FAILED | STOPPED) fail "indexing $status. Check the data source in the Bedrock console." ;;
  esac
  sleep 10
done
fail "indexing is still running after 10 minutes. Check the Bedrock console."
