from unittest.mock import patch

import pytest
from pymongo.errors import ConfigurationError

from app.memory.mongo import MongoConnectionError, MongoRepository
from tests.fakes import make_store


def test_missing_atlas_srv_record_has_actionable_safe_error() -> None:
    repository = MongoRepository("mongodb+srv://user:secret@missing.example.net", "daily_curiosity")
    with patch("app.memory.mongo.MongoClient", side_effect=ConfigurationError("The DNS query name does not exist: _mongodb._tcp.missing.example.net")):
        with pytest.raises(MongoConnectionError) as error:
            repository.connect()

    assert "Atlas > Connect > Drivers" in str(error.value)
    assert "secret" not in str(error.value)


def test_using_store_before_connect_fails_clearly() -> None:
    with pytest.raises(RuntimeError, match="not connected"):
        MongoRepository("mongodb://localhost:27017").llen("topics:pool")


def test_set_nx_is_a_lock_and_expiry_is_recorded() -> None:
    store = make_store()
    assert store.set("daily:lock", "1", nx=True, ex=120)
    assert store._collection.documents["daily:lock"]["expires_at"]
    assert not store.set("daily:lock", "1", nx=True, ex=120)


def test_expired_keys_disappear_and_free_the_lock() -> None:
    store = make_store()
    store.set("daily:lock", "1", nx=True, ex=120)
    store._collection.documents["daily:lock"]["expires_at"] = "2000-01-01T00:00:00+00:00"
    assert store.get("daily:lock") is None
    assert store.set("daily:lock", "1", nx=True, ex=120)


def test_hash_list_and_set_primitives() -> None:
    store = make_store()
    assert store.hset("h", {"a": 1, "b": 2}) == 2
    assert store.hset("h", {"b": 3, "c": 4}) == 1
    assert store.hgetall("h") == {"a": "1", "b": "3", "c": "4"}
    assert store.hincrby("h", "n") == 1 and store.hincrby("h", "n", 4) == 5

    assert store.rpush("l", "1", "2") == 2
    assert store.lpush("l", "0") == 3
    assert store.lrange("l", 0, -1) == ["0", "1", "2"]
    assert store.lpop("l") == "0" and store.lpop("l", 5) == ["1", "2"] and store.lpop("l") is None

    assert store.delete("h") == 1 and store.hgetall("h") == {}
    assert store.delete("h") == 0
