"""CRUD tests against a throwaway database."""

import pytest

from grazioso.errors import RepositoryError, ValidationError


def make_document(animal_id="A800001", **overrides):
    doc = {
        "animal_id": animal_id,
        "animal_type": "Dog",
        "breed": "Newfoundland",
        "name": "Testdog",
        "color": "Black",
        "sex_upon_outcome": "Intact Female",
        "age_upon_outcome": "1 year",
        "age_upon_outcome_in_weeks": 60.0,
        "outcome_type": "Adoption",
        "location_lat": 30.3,
        "location_long": -97.7,
        "location": {"type": "Point", "coordinates": [-97.7, 30.3]},
    }
    doc.update(overrides)
    return doc


class TestRoundTrip:
    def test_create_read_update_delete(self, scratch_shelter):
        animal_id = scratch_shelter.create(make_document())
        assert animal_id == "A800001"

        found = scratch_shelter.read_one({"animal_id": "A800001"})
        assert found["name"] == "Testdog"
        assert found["breed"] == "Newfoundland"

        modified = scratch_shelter.update({"animal_id": "A800001"},
                                          {"outcome_type": "Transfer"})
        assert modified == 1
        assert scratch_shelter.read_one({"animal_id": "A800001"})["outcome_type"] == "Transfer"

        deleted = scratch_shelter.delete({"animal_id": "A800001"})
        assert deleted == 1
        assert scratch_shelter.read_one({"animal_id": "A800001"}) is None

    def test_create_many(self, scratch_shelter):
        docs = [make_document("A80010%d" % i, name="Bulk%d" % i) for i in range(5)]
        assert scratch_shelter.create_many(docs) == 5
        assert scratch_shelter.count({"name": "Bulk0"}) == 1
        for doc in docs:
            scratch_shelter.delete({"animal_id": doc["animal_id"]})

    def test_read_never_returns_internal_id(self, shelter):
        rows = shelter.read({"animal_type": "Dog"}, limit=5)
        assert rows
        assert all("_id" not in row for row in rows)

    def test_read_respects_limit(self, shelter):
        assert len(shelter.read({"animal_type": "Dog"}, limit=3)) == 3

    def test_read_respects_sort(self, shelter):
        rows = shelter.read({"animal_type": "Dog"}, sort=[("name", 1)], limit=5)
        names = [row["name"] for row in rows]
        assert names == sorted(names)


class TestGuardRails:
    """The baseline would happily wipe the collection; this one refuses."""

    def test_update_without_a_filter_is_refused(self, shelter):
        with pytest.raises(ValidationError, match="refusing to update every document"):
            shelter.update({}, {"outcome_type": "Adoption"})

    def test_delete_without_a_filter_is_refused(self, shelter):
        with pytest.raises(ValidationError, match="refusing to delete every document"):
            shelter.delete({})

    def test_delete_with_none_is_refused(self, shelter):
        with pytest.raises(ValidationError):
            shelter.delete(None)

    def test_injected_filter_is_refused(self, shelter):
        with pytest.raises(ValidationError):
            shelter.read({"name": {"$ne": None}})

    def test_injected_delete_is_refused(self, shelter):
        before = shelter.count()
        with pytest.raises(ValidationError):
            shelter.delete({"animal_id": {"$ne": "nothing"}})
        assert shelter.count() == before

    def test_create_rejects_unknown_field(self, shelter):
        with pytest.raises(ValidationError, match="not a writable field"):
            shelter.create(make_document(role="admin"))

    def test_create_many_rejects_a_non_list(self, shelter):
        with pytest.raises(ValidationError, match="list of documents"):
            shelter.create_many({"animal_id": "A1"})


class TestUniqueness:
    def test_duplicate_animal_id_is_refused(self, scratch_shelter):
        scratch_shelter.create(make_document("A800900"))
        with pytest.raises(RepositoryError, match="already exists"):
            scratch_shelter.create(make_document("A800900", name="Impostor"))


class TestCounting:
    def test_count_matches_the_sample_data(self, shelter):
        assert shelter.count() == 48
        assert shelter.count({"animal_type": "Dog"}) == 42
        assert shelter.count({"animal_type": "Cat"}) == 6
