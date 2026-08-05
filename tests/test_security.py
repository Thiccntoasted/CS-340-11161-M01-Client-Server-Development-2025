"""Least-privilege tests.

These need the authenticated instance from tools/secure_mongod.py, so they skip
when the credentials are not in the environment:

    python -m tools.secure_mongod --start
    set GRAZIOSO_APP_PASSWORD=...
    set GRAZIOSO_ADMIN_PASSWORD=...
    python -m tools.provision_db_user --uri mongodb://localhost:27018/
    python -m tools.secure_mongod --stop
    python -m tools.secure_mongod --start-auth
    python -m pytest tests/test_security.py
"""

import os

import pytest

from grazioso.animal_shelter import AnimalShelter
from grazioso.config import MongoSettings
from grazioso.db import build_client
from grazioso.errors import RepositoryError
from grazioso.indexes import ensure_indexes

APP_PASSWORD = os.environ.get("GRAZIOSO_APP_PASSWORD")
ADMIN_PASSWORD = os.environ.get("GRAZIOSO_ADMIN_PASSWORD")
SECURE_PORT = int(os.environ.get("GRAZIOSO_SECURE_PORT", "27018"))

pytestmark = pytest.mark.skipif(
    not (APP_PASSWORD and ADMIN_PASSWORD),
    reason="set GRAZIOSO_APP_PASSWORD and GRAZIOSO_ADMIN_PASSWORD and run the "
           "authenticated instance to exercise these",
)

BASE = dict(host="localhost", port=SECURE_PORT, database="AAC",
            collection="animals", auth_source="AAC",
            server_selection_timeout_ms=4000)


def _shelter(username, password):
    settings = MongoSettings(username=username, password=password, **BASE)
    client = build_client(settings)
    try:
        client.admin.command("ping")
    except Exception as exc:
        pytest.skip("authenticated instance not reachable on port %d: %s"
                    % (SECURE_PORT, exc))
    return AnimalShelter(settings=settings, client=client, verify=False)


@pytest.fixture(scope="module")
def app_shelter():
    return _shelter("grazioso_app", APP_PASSWORD)


@pytest.fixture(scope="module")
def admin_shelter():
    return _shelter("grazioso_admin", ADMIN_PASSWORD)


SAMPLE = {
    "animal_id": "A950001", "animal_type": "Dog", "breed": "Privilege Test",
    "name": "ShouldNotExist", "sex_upon_outcome": "Intact Male",
    "age_upon_outcome_in_weeks": 40.0, "outcome_type": "Adoption",
    "location_lat": 30.3, "location_long": -97.7,
    "location": {"type": "Point", "coordinates": [-97.7, 30.3]},
}


class TestAuthenticationIsRequired:
    def test_connecting_without_credentials_is_refused(self):
        settings = MongoSettings(**BASE)
        shelter = AnimalShelter(settings=settings, client=build_client(settings),
                                verify=False)
        with pytest.raises(RepositoryError):
            shelter.count()

    def test_a_wrong_password_is_refused(self):
        settings = MongoSettings(username="grazioso_app",
                                 password="definitely-not-the-password", **BASE)
        shelter = AnimalShelter(settings=settings, client=build_client(settings),
                                verify=False)
        with pytest.raises(RepositoryError):
            shelter.count()


class TestDashboardUserCanRead:
    def test_count(self, app_shelter):
        assert app_shelter.count() > 0

    def test_rescue_filters(self, app_shelter):
        assert len(app_shelter.find_rescue_candidates("water")) == 9

    def test_aggregation_analytics(self, app_shelter):
        assert app_shelter.summary("reset")["total_animals"] > 0

    def test_map_points(self, app_shelter):
        assert app_shelter.map_points("water")


class TestDashboardUserCannotWrite:
    """The read-only role is the real control; validation is defence in depth."""

    def test_create_is_refused(self, app_shelter):
        with pytest.raises(RepositoryError, match="not authorised"):
            app_shelter.create(SAMPLE)

    def test_update_is_refused(self, app_shelter):
        with pytest.raises(RepositoryError, match="not authorised"):
            app_shelter.update({"animal_id": "A700001"}, {"outcome_type": "Changed"})

    def test_delete_is_refused(self, app_shelter):
        with pytest.raises(RepositoryError, match="not authorised"):
            app_shelter.delete({"animal_id": "A700001"})

    def test_index_creation_is_refused(self, app_shelter):
        with pytest.raises(RepositoryError, match="not authorised"):
            ensure_indexes(app_shelter.collection)

    def test_dropping_the_collection_is_refused(self, app_shelter):
        with pytest.raises(Exception, match="not authorized"):
            app_shelter.collection.drop()

    def test_the_data_survived_all_of_that(self, app_shelter):
        assert app_shelter.count() == 48
        assert app_shelter.read_one({"animal_id": "A950001"}) is None


class TestAdminUserCanWrite:
    def test_full_lifecycle(self, admin_shelter):
        admin_shelter.delete({"animal_id": "A950002"})
        doc = dict(SAMPLE, animal_id="A950002")
        assert admin_shelter.create(doc) == "A950002"
        assert admin_shelter.update({"animal_id": "A950002"},
                                    {"outcome_type": "Transfer"}) == 1
        assert admin_shelter.delete({"animal_id": "A950002"}) == 1

    def test_admin_can_build_indexes(self, admin_shelter):
        assert ensure_indexes(admin_shelter.collection)
