"""Upload documents with tenant_id/domain metadata, then start a Knowledge Base sync.

Run with the customer's own credentials, not the Terraform deploy role.
"""

import argparse
import json
from pathlib import Path

import boto3

parser = argparse.ArgumentParser()
parser.add_argument("folder", type=Path)
for name in ("bucket", "tenant", "domain", "kb-id", "data-source-id"):
    parser.add_argument(f"--{name}", required=True)
args = parser.parse_args()

s3 = boto3.client("s3")
metadata = json.dumps({"metadataAttributes": {"tenant_id": args.tenant, "domain": args.domain}})
for path in sorted(p for p in args.folder.iterdir() if p.is_file() and not p.name.startswith(".")):
    key = f"knowledge/{args.tenant}/{args.domain}/{path.name}"
    s3.upload_file(str(path), args.bucket, key)
    s3.put_object(Bucket=args.bucket, Key=f"{key}.metadata.json", Body=metadata)
    print("uploaded", key)
job = boto3.client("bedrock-agent").start_ingestion_job(knowledgeBaseId=args.kb_id, dataSourceId=args.data_source_id)
print("ingestion job", job["ingestionJob"]["ingestionJobId"])
