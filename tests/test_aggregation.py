"""Aggregation tests, including parity with the baseline's Python filtering.

The parity tests are the important ones: they prove the enhancement moved the
work into MongoDB without changing the answer.
"""

import pytest

from grazioso import queries
from grazioso.errors import ValidationError
from tools.seed_data import sample_documents

# The baseline's rescue rules, restated here as plain Python so the aggregation
# can be checked against an independent implementation rather than against
# itself. These are copied from original/dashboard.py.
BASELINE_RULES = {
    "water": (
        ["Labrador Retriever Mix", "Chesapeake Bay Retriever", "Newfoundland"],
        "Intact Female", 26.0, 156.0,
    ),
    "mountain": (
        ["German Shepherd", "Alaskan Malamute", "Old English Sheepdog",
         "Siberian Husky", "Rottweiler"],
        "Intact Male", 26.0, 156.0,
    ),
    "disaster": (
        ["Doberman Pinscher", "German Shepherd", "Golden Retriever",
         "Bloodhound", "Rottweiler"],
        "Intact Male", 20.0, 300.0,
    ),
}


def baseline_filter(category):
    """The baseline implementation: pull everything, loop in Python."""
    records = sample_documents()
    if category in (None, "reset"):
        return records
    breeds, sex, low, high = BASELINE_RULES[category]
    results = []
    for record in records:
        if (record["animal_type"] == "Dog"
                and record["breed"] in breeds
                and record["sex_upon_outcome"] == sex
                and low <= record["age_upon_outcome_in_weeks"] <= high):
            results.append(record)
    return results


class TestParityWithBaseline:
    @pytest.mark.parametrize("category", ["reset", "water", "mountain", "disaster"])
    def test_same_animals_as_the_python_version(self, shelter, category):
        expected = sorted(r["animal_id"] for r in baseline_filter(category))
        actual = sorted(r["animal_id"]
                        for r in shelter.find_rescue_candidates(category))
        assert actual == expected

    @pytest.mark.parametrize("category", ["reset", "water", "mountain", "disaster"])
    def test_same_breed_counts_as_the_python_version(self, shelter, category):
        expected = {}
        for record in baseline_filter(category):
            expected[record["breed"]] = expected.get(record["breed"], 0) + 1
        actual = {row["breed"]: row["count"] for row in shelter.breed_counts(category)}
        assert actual == expected

    def test_every_category_returns_something(self, shelter):
        for category in ["water", "mountain", "disaster"]:
            assert shelter.find_rescue_candidates(category), category


class TestRescueCategories:
    def test_water_rescue_matches_the_specification(self, shelter):
        rows = shelter.find_rescue_candidates("water")
        assert len(rows) == 9
        for row in rows:
            assert row["animal_type"] == "Dog"
            assert row["sex_upon_outcome"] == "Intact Female"
            assert 26.0 <= row["age_upon_outcome_in_weeks"] <= 156.0
            assert row["breed"] in BASELINE_RULES["water"][0]

    def test_mountain_rescue_matches_the_specification(self, shelter):
        rows = shelter.find_rescue_candidates("mountain")
        assert len(rows) == 9
        for row in rows:
            assert row["sex_upon_outcome"] == "Intact Male"
            assert 26.0 <= row["age_upon_outcome_in_weeks"] <= 156.0

    def test_disaster_rescue_uses_the_wider_age_window(self, shelter):
        rows = shelter.find_rescue_candidates("disaster")
        assert len(rows) == 12
        ages = [row["age_upon_outcome_in_weeks"] for row in rows]
        # The wider 20-300 window must pick up animals the 26-156 one misses.
        assert any(age < 26.0 or age > 156.0 for age in ages)

    def test_reset_returns_everything(self, shelter):
        assert len(shelter.find_rescue_candidates("reset")) == 48

    def test_none_is_treated_as_reset(self, shelter):
        assert len(shelter.find_rescue_candidates(None)) == 48

    def test_unknown_category_is_rejected(self, shelter):
        with pytest.raises(ValidationError, match="not a rescue category"):
            shelter.find_rescue_candidates("'; drop database")

    def test_category_cannot_be_a_dict(self, shelter):
        with pytest.raises(ValidationError):
            shelter.find_rescue_candidates({"$ne": None})


class TestFilteringHappensInTheDatabase:
    def test_match_stage_is_present_in_the_pipeline(self):
        pipeline = queries.records_pipeline("water")
        assert pipeline[0].keys() == {"$match"}
        match = pipeline[0]["$match"]
        assert match["animal_type"] == "Dog"
        assert "$in" in match["breed"]
        assert match["age_upon_outcome_in_weeks"] == {"$gte": 26.0, "$lte": 156.0}

    def test_projection_and_limit_are_server_side(self):
        pipeline = queries.records_pipeline("water", limit=10)
        stages = [list(stage)[0] for stage in pipeline]
        assert "$limit" in stages
        assert "$project" in stages

    def test_breed_counts_uses_group_not_python(self):
        stages = [list(s)[0] for s in queries.breed_counts_pipeline("water")]
        assert "$group" in stages
        assert "$sort" in stages

    def test_limit_is_capped_in_the_pipeline(self):
        pipeline = queries.records_pipeline("reset", limit=10 ** 9)
        limits = [s["$limit"] for s in pipeline if "$limit" in s]
        assert limits == [1000]


class TestAnalytics:
    def test_summary_totals(self, shelter):
        summary = shelter.summary("reset")
        assert summary["total_animals"] == 48
        assert summary["distinct_breeds"] == 25
        assert summary["youngest_weeks"] == 12.0
        assert summary["oldest_weeks"] == 299.0
        assert 0 < summary["average_age_weeks"] < 300

    def test_summary_animal_type_split(self, shelter):
        counts = {row["animal_type"]: row["count"]
                  for row in shelter.summary("reset")["by_animal_type"]}
        assert counts == {"Dog": 42, "Cat": 6}

    def test_summary_top_breeds_is_sorted_descending(self, shelter):
        counts = [row["count"] for row in shelter.summary("reset")["top_breeds"]]
        assert counts == sorted(counts, reverse=True)

    def test_summary_for_a_category(self, shelter):
        summary = shelter.summary("water")
        assert summary["total_animals"] == 9
        assert summary["distinct_breeds"] == 3

    def test_outcome_counts_add_up(self, shelter):
        rows = shelter.outcome_counts("reset")
        assert sum(row["count"] for row in rows) == 48
        assert abs(sum(row["percent"] for row in rows) - 100.0) < 1.0

    def test_outcome_counts_are_sorted(self, shelter):
        counts = [row["count"] for row in shelter.outcome_counts("reset")]
        assert counts == sorted(counts, reverse=True)

    def test_empty_result_gives_a_zero_summary(self, shelter):
        summary = shelter.summary("water", extra_filter={"breed": "Chihuahua Shorthair"})
        assert summary["total_animals"] == 0


class TestMapPoints:
    def test_map_points_only_returns_what_the_map_needs(self, shelter):
        points = shelter.map_points("water")
        assert len(points) == 9
        assert set(points[0]) == {"animal_id", "name", "breed", "outcome_type",
                                  "location_lat", "location_long"}

    def test_map_points_respects_the_limit(self, shelter):
        assert len(shelter.map_points("reset", limit=5)) == 5


class TestSearch:
    def test_text_search_finds_a_whole_name(self, shelter):
        rows = shelter.find_rescue_candidates(search="Marina")
        assert [row["name"] for row in rows] == ["Marina"]

    def test_text_search_is_case_insensitive(self, shelter):
        assert shelter.find_rescue_candidates(search="marina")

    def test_prefix_mode_finds_partial_input(self, shelter):
        rows = shelter.find_rescue_candidates(search="Mar",
                                              search_mode=queries.SEARCH_PREFIX)
        assert [row["name"] for row in rows] == ["Marina"]

    def test_resolve_search_mode_prefers_the_text_index(self, shelter):
        assert shelter.resolve_search_mode(None, "Marina") == queries.SEARCH_TEXT

    def test_resolve_search_mode_falls_back_for_partials(self, shelter):
        assert shelter.resolve_search_mode(None, "Mar") == queries.SEARCH_PREFIX

    def test_regex_metacharacters_match_nothing(self, shelter):
        assert shelter.search_by_name(".*") == []

    def test_search_combines_with_a_category(self, shelter):
        rows = shelter.find_rescue_candidates("water", search="Marina")
        assert len(rows) == 1
        rows = shelter.find_rescue_candidates("mountain", search="Marina")
        assert rows == []

    def test_invalid_search_mode_is_rejected(self, shelter):
        with pytest.raises(ValidationError, match="search_mode"):
            shelter.find_rescue_candidates(search="Marina", search_mode="sneaky")


class TestSelectionValidation:
    def test_valid_selection(self, shelter):
        result = shelter.validate_selection("water", "Marina")
        assert result == {"category": "water", "search": "Marina", "mode": "text"}

    def test_blank_search_becomes_none(self, shelter):
        assert shelter.validate_selection("water", "   ")["search"] is None

    def test_bad_category_is_rejected(self, shelter):
        with pytest.raises(ValidationError):
            shelter.validate_selection("nonsense", None)
