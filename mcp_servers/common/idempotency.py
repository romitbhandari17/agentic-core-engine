"""Exactly-once writes, keyed by the caller. DynamoDB when configured, else memory."""

import json
import os
from typing import Any

_memory: dict[str, dict[str, Any]] = {}


def once(key: str, record: dict[str, Any]) -> tuple[dict[str, Any], bool]:
    """Store record under key. Returns (stored record, created)."""
    table_name = os.getenv("IDEMPOTENCY_TABLE")
    if not table_name:
        created = key not in _memory
        return _memory.setdefault(key, record), created

    import boto3

    table = boto3.resource("dynamodb").Table(table_name)
    try:
        table.put_item(Item={"pk": key, "record": json.dumps(record)},
                       ConditionExpression="attribute_not_exists(pk)")
        return record, True
    except table.meta.client.exceptions.ConditionalCheckFailedException:
        item = table.get_item(Key={"pk": key}, ConsistentRead=True)["Item"]
        return json.loads(item["record"]), False


def _table() -> Any:
    name = os.getenv("IDEMPOTENCY_TABLE")
    if not name:
        return None
    import boto3

    return boto3.resource("dynamodb").Table(name)


def save(key: str, record: dict[str, Any]) -> None:
    """Replace the record under a key this caller claimed."""
    table = _table()
    if table is None:
        _memory[key] = record
    else:
        table.put_item(Item={"pk": key, "record": json.dumps(record)})


def release(key: str) -> None:
    """Drop a claim whose write failed, so it can be retried."""
    table = _table()
    if table is None:
        _memory.pop(key, None)
    else:
        table.delete_item(Key={"pk": key})


def reset() -> None:
    _memory.clear()
