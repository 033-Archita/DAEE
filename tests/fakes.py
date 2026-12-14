"""In-memory stand-in for a pymongo collection, so tests run the real MongoRepository code."""

from types import SimpleNamespace

from pymongo.errors import DuplicateKeyError

from app.memory.mongo import MongoRepository


class FakeCollection:
    def __init__(self):
        self.documents = {}

    def find_one(self, query):
        document = self.documents.get(query["_id"])
        return dict(document) if document else None

    def insert_one(self, payload):
        if payload["_id"] in self.documents:
            raise DuplicateKeyError("duplicate key")
        self.documents[payload["_id"]] = dict(payload)

    def update_one(self, query, update, upsert=False):
        key = query["_id"]
        if key not in self.documents:
            if not upsert:
                return
            self.documents[key] = {"_id": key}
        self.documents[key].update(update["$set"])

    def delete_one(self, query):
        existed = self.documents.pop(query["_id"], None) is not None
        return SimpleNamespace(deleted_count=int(existed))


def make_store() -> MongoRepository:
    store = MongoRepository("mongodb://localhost:27017", "test")
    store._collection = FakeCollection()
    return store
