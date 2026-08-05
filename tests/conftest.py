"""Shared test fixtures.

Tests run against their own database, which is dropped afterwards, so they never
touch the dashboard's data or anything else on the server.

By default they use the plain local server on port 27017 with no credentials,
which is what a fresh checkout has. Set the MONGO_TEST_* variables to point them
somewhere else, such as the authenticated instance on 27018.
"""

import os

import pytest

from grazioso.animal_shelter import AnimalShelter
from grazioso.config import MongoSettings
from grazioso.db import build_client
from grazioso.indexes import ensure_indexes
from tools.seed_data import sample_documents

TEST_DATABASE = os.environ.get("MONGO_TEST_DATABASE", "AAC_PYTEST")
TEST_COLLECTION = "animals"


def _test_settings():
    username = os.environ.get("MONGO_TEST_USERNAME")
    password = os.environ.get("MONGO_TEST_PASSWORD")
    return MongoSettings(
        host=os.environ.get("MONGO_TEST_HOST", "localhost"),
        port=int(os.environ.get("MONGO_TEST_PORT", "27017")),
        database=TEST_DATABASE,
        collection=TEST_COLLECTION,
        username=username,
        password=password,
        auth_source=os.environ.get("MONGO_TEST_AUTH_SOURCE") if username else None,
        server_selection_timeout_ms=4000,
    )


@pytest.fixture(scope="session")
def settings():
    return _test_settings()


@pytest.fixture(scope="session")
def client(settings):
    client = build_client(settings)
    try:
        client.admin.command("ping")
    except Exception as exc:  # pragma: no cover - environment problem, not a test failure
        pytest.skip("MongoDB is not reachable at %s: %s" % (settings.safe_uri(), exc))
    yield client
    client.drop_database(settings.database)
    client.close()


@pytest.fixture(scope="session")
def seeded_collection(client, settings):
    """Load the 48 sample records and build the indexes once for the session."""
    collection = client[settings.database][settings.collection]
    collection.drop()
    collection.insert_many(sample_documents(), ordered=False)
    ensure_indexes(collection)
    return collection


@pytest.fixture
def shelter(client, settings, seeded_collection):
    return AnimalShelter(settings=settings, client=client, verify=False)


@pytest.fixture
def scratch_shelter(client, settings, seeded_collection):
    """A shelter for write tests, with anything it created cleaned up after."""
    shelter = AnimalShelter(settings=settings, client=client, verify=False)
    created = []

    class Tracking:
        def __init__(self, inner):
            self._inner = inner

        def __getattr__(self, name):
            return getattr(self._inner, name)

        def create(self, doc):
            animal_id = self._inner.create(doc)
            created.append(animal_id)
            return animal_id

    yield Tracking(shelter)

    for animal_id in created:
        shelter.collection.delete_many({"animal_id": animal_id})
