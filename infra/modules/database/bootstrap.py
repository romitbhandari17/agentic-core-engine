"""Idempotent pgvector setup through the RDS Data API."""

import json
import os
import secrets
import time

import boto3

USER = "bedrock_user"
TABLE = "bedrock_integration.bedrock_kb"


def handler(event, context):
    sm = boto3.client("secretsmanager")
    rds = boto3.client("rds-data")

    def sql(statement):
        for attempt in range(20):
            try:
                return rds.execute_statement(
                    resourceArn=os.environ["CLUSTER_ARN"], secretArn=os.environ["MASTER_SECRET_ARN"],
                    database=os.environ["DATABASE"], sql=statement,
                )
            except (rds.exceptions.DatabaseResumingException, rds.exceptions.InternalServerErrorException):
                time.sleep(10)
        raise RuntimeError("database did not become ready")

    try:
        value = sm.get_secret_value(SecretId=os.environ["USER_SECRET_ARN"])["SecretString"]
        password = json.loads(value)["password"]
    except sm.exceptions.ResourceNotFoundException:
        password = secrets.token_hex(24)  # hex, so it is safe inside a SQL literal
        sm.put_secret_value(
            SecretId=os.environ["USER_SECRET_ARN"],
            SecretString=json.dumps({"username": USER, "password": password}),
        )

    statements = [
        "CREATE EXTENSION IF NOT EXISTS vector",
        "CREATE SCHEMA IF NOT EXISTS bedrock_integration",
        f"DO $$ BEGIN IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = '{USER}') "
        f"THEN CREATE ROLE {USER} LOGIN; END IF; END $$",
        f"ALTER ROLE {USER} WITH PASSWORD '{password}'",
        f"CREATE TABLE IF NOT EXISTS {TABLE} (id uuid PRIMARY KEY, embedding vector(1024), "
        "chunks text, metadata jsonb, custom_metadata jsonb)",
        f"CREATE INDEX IF NOT EXISTS bedrock_kb_embedding_idx ON {TABLE} USING hnsw (embedding vector_cosine_ops)",
        f"CREATE INDEX IF NOT EXISTS bedrock_kb_chunks_idx ON {TABLE} USING gin (to_tsvector('simple', chunks))",
        f"CREATE INDEX IF NOT EXISTS bedrock_kb_metadata_idx ON {TABLE} USING gin (custom_metadata)",
        f"GRANT USAGE ON SCHEMA bedrock_integration TO {USER}",
        f"GRANT SELECT, INSERT, UPDATE, DELETE ON {TABLE} TO {USER}",
    ]
    for statement in statements:
        sql(statement)
    return {"status": "ok"}
