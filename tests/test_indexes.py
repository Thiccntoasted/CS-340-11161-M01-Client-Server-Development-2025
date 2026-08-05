"""Index tests: the indexes exist, are idempotent, and are actually used."""

import pytest

from grazioso import queries
from grazioso.indexes import (
    ALL_INDEXES,
    GEO_FIELD,
    describe_indexes,
    drop_managed_indexes,
    ensure_indexes,
)

# MongoDB 8 can answer a simple equality on a unique index with an "express"
# plan, which uses the index but reports a different stage name than IXSCAN.
INDEXED_STAGES = {"IXSCAN", "EXPRESS_IXSCAN", "TEXT_MATCH", "TEXT",
                  "GEO_NEAR_2DSPHERE", "COUNT_SCAN", "DISTINCT_SCAN"}


def find_stage(node, names):
    if isinstance(node, dict):
        if node.get("stage") in names:
            return node
        for value in node.values():
            found = find_stage(value, names)
            if found:
                return found
    elif isinstance(node, list):
        for item in node:
            found = find_stage(item, names)
            if found:
                return found
    return None


def winning_plan(explain):
    planner = explain.get("queryPlanner")
    if planner is None:
        planner = find_key(explain, "queryPlanner") or {}
    return planner.get("winningPlan", {})


def find_key(node, key):
    if isinstance(node, dict):
        if key in node:
            return node[key]
        for value in node.values():
            found = find_key(value, key)
            if found is not None:
                return found
    elif isinstance(node, list):
        for item in node:
            found = find_key(item, key)
            if found is not None:
                return found
    return None


class TestIndexesExist:
    def test_all_indexes_are_created(self, seeded_collection):
        existing = set(seeded_collection.index_information())
        for spec in ALL_INDEXES:
            assert spec.name in existing, spec.name

    def test_ensure_indexes_is_idempotent(self, seeded_collection):
        first = ensure_indexes(seeded_collection)
        second = ensure_indexes(seeded_collection)
        assert first == second
        assert len(set(seeded_collection.index_information())) == len(ALL_INDEXES) + 1

    def test_compound_index_has_the_expected_key_order(self, seeded_collection):
        info = seeded_collection.index_information()["rescue_filter_idx"]
        assert [field for field, _ in info["key"]] == [
            "animal_type", "sex_upon_outcome", "breed", "age_upon_outcome_in_weeks",
        ]

    def test_geo_index_is_2dsphere(self, seeded_collection):
        info = seeded_collection.index_information()["location_2dsphere_idx"]
        assert info["key"] == [(GEO_FIELD, "2dsphere")]

    def test_name_index_is_a_text_index(self, seeded_collection):
        info = seeded_collection.index_information()["name_text_idx"]
        assert info.get("weights", {}).get("name") == 1

    def test_animal_id_index_is_unique(self, seeded_collection):
        assert seeded_collection.index_information()["animal_id_unique_idx"]["unique"]


class TestIndexesAreUsed:
    @pytest.mark.parametrize("category", ["water", "mountain", "disaster"])
    def test_rescue_filters_use_the_compound_index(self, shelter, category):
        explain = shelter.explain_pipeline(queries.records_pipeline(category))
        scan = find_stage(winning_plan(explain), INDEXED_STAGES)
        assert scan is not None, "expected an index scan, got a collection scan"
        assert scan.get("indexName") == "rescue_filter_idx"

    def test_breed_counts_use_the_compound_index(self, shelter):
        explain = shelter.explain_pipeline(queries.breed_counts_pipeline("water"))
        scan = find_stage(winning_plan(explain), INDEXED_STAGES)
        assert scan is not None
        assert scan.get("indexName") == "rescue_filter_idx"

    def test_animal_id_lookup_uses_its_index(self, shelter):
        explain = shelter.explain_find({"animal_id": "A700001"})
        scan = find_stage(winning_plan(explain), INDEXED_STAGES)
        assert scan is not None
        assert scan.get("indexName") == "animal_id_unique_idx"

    def test_geo_query_uses_the_2dsphere_index(self, shelter):
        box = {"type": "Polygon", "coordinates": [[
            [-97.95, 30.15], [-97.60, 30.15], [-97.60, 30.70],
            [-97.95, 30.70], [-97.95, 30.15]]]}
        explain = shelter.explain_find(
            {GEO_FIELD: {"$geoWithin": {"$geometry": box}}})
        scan = find_stage(winning_plan(explain), INDEXED_STAGES)
        assert scan is not None
        assert scan.get("indexName") == "location_2dsphere_idx"

    def test_text_search_uses_the_text_index(self, shelter):
        explain = shelter.explain_pipeline(queries.records_pipeline(search="Marina"))
        scan = find_stage(winning_plan(explain), INDEXED_STAGES)
        assert scan is not None
        assert scan.get("indexName") == "name_text_idx"

    def test_the_filters_examine_far_fewer_documents_than_the_collection(self, shelter):
        explain = shelter.explain_pipeline(queries.records_pipeline("water"))
        stats = find_key(explain, "executionStats") or {}
        assert stats.get("totalDocsExamined", 999) < shelter.count()


class TestWithoutIndexes:
    """Drop the indexes and confirm the same query falls back to a scan.

    This runs on its own collection so it cannot disturb the other tests.
    """

    def test_query_becomes_a_collection_scan(self, client, settings, shelter):
        collection = client[settings.database]["index_drop_check"]
        collection.drop()
        collection.insert_many(
            [{"animal_type": "Dog", "sex_upon_outcome": "Intact Female",
              "breed": "Newfoundland", "age_upon_outcome_in_weeks": 50.0}
             for _ in range(200)]
        )
        try:
            plan = collection.find(
                {"animal_type": "Dog", "sex_upon_outcome": "Intact Female"}
            ).explain()
            assert find_stage(winning_plan(plan), {"COLLSCAN"}) is not None

            collection.create_index(
                [("animal_type", 1), ("sex_upon_outcome", 1)], name="tmp_idx")
            plan = collection.find(
                {"animal_type": "Dog", "sex_upon_outcome": "Intact Female"}
            ).explain()
            assert find_stage(winning_plan(plan), INDEXED_STAGES) is not None
        finally:
            collection.drop()

    def test_drop_managed_indexes_leaves_the_id_index(self, client, settings):
        collection = client[settings.database]["drop_managed_check"]
        collection.drop()
        collection.insert_one({"animal_id": "A1", "name": "x",
                               GEO_FIELD: {"type": "Point", "coordinates": [0, 0]}})
        try:
            ensure_indexes(collection)
            dropped = drop_managed_indexes(collection)
            assert sorted(dropped) == sorted(spec.name for spec in ALL_INDEXES)
            assert list(collection.index_information()) == ["_id_"]
        finally:
            collection.drop()


class TestJustifications:
    """Every index has to explain itself; this keeps the docs honest."""

    def test_every_index_documents_what_it_serves_and_costs(self):
        for spec in describe_indexes():
            assert spec["serves"].strip()
            assert len(spec["justification"]) > 60, spec["name"]
            assert len(spec["cost"]) > 60, spec["name"]

    def test_the_documented_set_matches_the_created_set(self, seeded_collection):
        documented = {spec["name"] for spec in describe_indexes()}
        created = set(seeded_collection.index_information()) - {"_id_"}
        assert documented == created
