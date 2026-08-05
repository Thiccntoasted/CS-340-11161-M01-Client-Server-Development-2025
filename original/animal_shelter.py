"""CRUD module for the Grazioso Salvare animal shelter database."""

from pymongo import MongoClient


# Connection settings for the shelter database.
HOST = "localhost"
PORT = 27017
DB = "AAC"
COL = "animals"


class AnimalShelter(object):
    """Handles create, read, update and delete for the animals collection."""

    def __init__(self):
        self.client = MongoClient("mongodb://%s:%d/" % (HOST, PORT))
        self.database = self.client[DB]
        self.collection = self.database[COL]

    def create(self, data):
        """Insert one document. Returns True if it worked."""
        if data is not None:
            self.collection.insert_one(data)
            return True
        else:
            print("Nothing to save, data parameter is empty")
            return False

    def read(self, query):
        """Return a list of documents matching the query."""
        if query is not None:
            results = self.collection.find(query, {"_id": False})
            return list(results)
        else:
            print("Nothing to find, query parameter is empty")
            return []

    def update(self, query, new_values):
        """Update every document matching the query. Returns how many changed."""
        if query is not None and new_values is not None:
            result = self.collection.update_many(query, {"$set": new_values})
            return result.modified_count
        else:
            print("Nothing to update")
            return 0

    def delete(self, query):
        """Delete every document matching the query. Returns how many were removed."""
        if query is not None:
            result = self.collection.delete_many(query)
            return result.deleted_count
        else:
            print("Nothing to delete")
            return 0
