"""Approval queue and idempotency records (DynamoDB, or in memory for tests)."""

import copy
import time
from typing import Any, Protocol


# Interface: create once, and change status only from an expected value.
class Store(Protocol):
    def create(self, key: str, item: dict[str, Any]) -> bool: ...
    def get(self, key: str) -> dict[str, Any] | None: ...
    def transition(self, key: str, expected: str, updates: dict[str, Any]) -> bool: ...
    def delete(self, key: str) -> None: ...


# For tests and local runs.
class InMemoryStore:
    def __init__(self) -> None:
        self.items: dict[str, dict[str, Any]] = {}

    def create(self, key: str, item: dict[str, Any]) -> bool:
        if key in self.items:
            return False
        self.items[key] = copy.deepcopy(item)
        return True

    def get(self, key: str) -> dict[str, Any] | None:
        return copy.deepcopy(self.items.get(key))

    def transition(self, key: str, expected: str, updates: dict[str, Any]) -> bool:
        item = self.items.get(key)
        if not item or item.get("status") != expected or item.get("expires_at", 2**62) < time.time():
            return False
        item.update(updates)
        return True

    def delete(self, key: str) -> None:
        self.items.pop(key, None)


# DynamoDB implementation using conditional writes.
class DynamoStore:
    def __init__(self, table: Any, key_name: str) -> None:
        self._table = table
        self._key = key_name

    def create(self, key: str, item: dict[str, Any]) -> bool:
        try:
            self._table.put_item(
                Item={**item, self._key: key},
                ConditionExpression="attribute_not_exists(#k)",
                ExpressionAttributeNames={"#k": self._key},
            )
        except self._table.meta.client.exceptions.ConditionalCheckFailedException:
            return False
        return True

    def get(self, key: str) -> dict[str, Any] | None:
        return self._table.get_item(Key={self._key: key}, ConsistentRead=True).get("Item")

    def transition(self, key: str, expected: str, updates: dict[str, Any]) -> bool:
        names = {"#status": "status", "#expires": "expires_at"}
        values: dict[str, Any] = {":expected": expected, ":now": int(time.time())}
        sets = []
        for index, (field, value) in enumerate(updates.items()):
            names[f"#f{index}"] = field
            values[f":v{index}"] = value
            sets.append(f"#f{index} = :v{index}")
        try:
            self._table.update_item(
                Key={self._key: key},
                UpdateExpression="SET " + ", ".join(sets),
                ConditionExpression="#status = :expected AND #expires > :now",
                ExpressionAttributeNames=names,
                ExpressionAttributeValues=values,
            )
        except self._table.meta.client.exceptions.ConditionalCheckFailedException:
            return False
        return True

    def delete(self, key: str) -> None:
        self._table.delete_item(Key={self._key: key})
