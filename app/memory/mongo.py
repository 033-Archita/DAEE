"""MongoDB Atlas-backed state store: small key/value, hash, list and set primitives.

Every key is one document in the ``application_state`` collection:
``{"_id": key, "value": ..., "kind": "value|hash|list|set", "expires_at": iso-string?}``.
Expiry is evaluated lazily on read.
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Any
from urllib.parse import urlparse

from pymongo import MongoClient
from pymongo.errors import ConfigurationError as PyMongoConfigurationError
from pymongo.errors import DuplicateKeyError, PyMongoError


class MongoConnectionError(ConnectionError):
    """Raised when MongoDB Atlas cannot be reached."""


def _expiry(seconds: int) -> str:
    return (datetime.now(timezone.utc) + timedelta(seconds=seconds)).isoformat()


class MongoRepository:
    def __init__(self, mongo_uri: str, database: str | None = None) -> None:
        self._mongo_uri = mongo_uri
        self._database_name = database or (urlparse(mongo_uri).path.lstrip("/") or "daily_curiosity")
        self._client: MongoClient | None = None
        self._collection = None

    @property
    def safe_location(self) -> str:
        parsed = urlparse(self._mongo_uri)
        return f"{parsed.hostname}:{parsed.port or 27017}"

    def connect(self) -> None:
        try:
            self._client = MongoClient(self._mongo_uri, serverSelectionTimeoutMS=5000)
            self._collection = self._client[self._database_name]["application_state"]
            self._client.admin.command("ping")
        except PyMongoError as error:
            if isinstance(error, PyMongoConfigurationError) and "DNS query name does not exist" in str(error):
                message = "The MongoDB Atlas SRV hostname in MONGO_URI could not be resolved. Copy the current connection string from Atlas > Connect > Drivers."
            else:
                message = f"Could not connect to MongoDB Atlas at {self.safe_location} ({type(error).__name__}). Check the Atlas network access list and database credentials."
            raise MongoConnectionError(message) from error

    # ---- internals -------------------------------------------------------------------

    def _require_collection(self):
        if self._collection is None:
            raise RuntimeError("MongoDB is not connected. Call connect() first.")
        return self._collection

    def _read(self, key: str) -> dict[str, Any] | None:
        collection = self._require_collection()
        document = collection.find_one({"_id": key})
        if not document:
            return None
        expires_at = document.get("expires_at")
        if expires_at and datetime.fromisoformat(expires_at) < datetime.now(timezone.utc):
            collection.delete_one({"_id": key})
            return None
        return document

    def _save(self, key: str, value: Any, kind: str) -> None:
        self._require_collection().update_one({"_id": key}, {"$set": {"value": value, "kind": kind}}, upsert=True)

    # ---- plain values ----------------------------------------------------------------

    def get(self, key: str) -> str | None:
        document = self._read(key)
        value = document.get("value") if document else None
        return None if value is None else str(value)

    def set(self, key: str, value: str, *, nx: bool = False, ex: int | None = None) -> bool:
        """Store a value. With ``nx`` it only succeeds if the key does not exist (used for locks)."""
        payload: dict[str, Any] = {"_id": key, "value": value, "kind": "value"}
        if ex is not None:
            payload["expires_at"] = _expiry(ex)
        if nx:
            if self._read(key) is not None:
                return False
            try:
                self._require_collection().insert_one(payload)
            except DuplicateKeyError:
                return False
            return True
        self._require_collection().update_one({"_id": key}, {"$set": payload}, upsert=True)
        return True

    def delete(self, key: str) -> int:
        return int(self._require_collection().delete_one({"_id": key}).deleted_count)

    def expire(self, key: str, seconds: int) -> bool:
        if self._read(key) is None:
            return False
        self._require_collection().update_one({"_id": key}, {"$set": {"expires_at": _expiry(seconds)}})
        return True

    # ---- hashes ----------------------------------------------------------------------

    def hgetall(self, key: str) -> dict[str, str]:
        document = self._read(key)
        value = document.get("value", {}) if document else {}
        return {str(k): str(v) for k, v in value.items()} if isinstance(value, dict) else {}

    def hset(self, key: str, mapping: dict[str, Any]) -> int:
        current = self.hgetall(key)
        added = sum(str(field) not in current for field in mapping)
        current.update({str(field): str(item) for field, item in mapping.items()})
        self._save(key, current, "hash")
        return added

    def hincrby(self, key: str, field: str, amount: int = 1) -> int:
        current = self.hgetall(key)
        current[str(field)] = str(int(current.get(str(field), 0)) + int(amount))
        self._save(key, current, "hash")
        return int(current[str(field)])

    # ---- lists -----------------------------------------------------------------------

    def _list(self, key: str) -> list[str]:
        document = self._read(key)
        value = document.get("value", []) if document else []
        return [str(item) for item in value] if isinstance(value, list) else []

    def llen(self, key: str) -> int:
        return len(self._list(key))

    def lrange(self, key: str, start: int, end: int) -> list[str]:
        items = self._list(key)
        return items[start:] if end == -1 else items[start : end + 1]

    def rpush(self, key: str, *values: str) -> int:
        items = self._list(key) + [str(v) for v in values]
        self._save(key, items, "list")
        return len(items)

    def lpush(self, key: str, *values: str) -> int:
        items = [str(v) for v in values] + self._list(key)
        self._save(key, items, "list")
        return len(items)

    def lpop(self, key: str, count: int | None = None) -> str | list[str] | None:
        items = self._list(key)
        if not items:
            return None
        if count is None:
            self._save(key, items[1:], "list")
            return items[0]
        self._save(key, items[count:], "list")
        return items[:count]

    # ---- sets ------------------------------------------------------------------------

    def smembers(self, key: str) -> set[str]:
        document = self._read(key)
        value = document.get("value", []) if document else []
        return {str(item) for item in value} if isinstance(value, (list, set, tuple)) else set()

    def sadd(self, key: str, *values: str) -> int:
        current = self.smembers(key)
        before = len(current)
        current.update(str(v) for v in values)
        self._save(key, sorted(current), "set")
        return len(current) - before
