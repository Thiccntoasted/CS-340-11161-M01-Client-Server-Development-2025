"""Validation tests: the NoSQL injection defences.

Every case here is something the baseline would have passed straight to pymongo.
"""

import pytest

from grazioso import validation as v
from grazioso.errors import ValidationError


class TestOperatorInjection:
    """A dict reaching a query is what makes NoSQL injection possible."""

    @pytest.mark.parametrize("payload, description", [
        ({"name": {"$ne": None}}, "$ne matches every document"),
        ({"name": {"$gt": ""}}, "$gt on a string matches nearly everything"),
        ({"$where": "1 == 1"}, "server-side JavaScript"),
        ({"$or": [{"name": "a"}, {"name": "b"}]}, "top-level operator"),
        ({"breed": {"$regex": "(a+)+$"}}, "catastrophic backtracking regex"),
        ({"breed": {"$in": ["a", "b"]}}, "caller-supplied $in"),
        ({"name": {"$exists": True}}, "$exists probing"),
        ({"rec_num": {"$expr": {"$gt": [1, 0]}}}, "$expr"),
    ])
    def test_operator_documents_are_rejected(self, payload, description):
        with pytest.raises(ValidationError):
            v.validate_filter(payload)

    def test_operator_nested_inside_a_subdocument(self):
        with pytest.raises(ValidationError, match=r"\$gt"):
            v.validate_filter({"breed": {"a": {"b": {"$gt": ""}}}})

    def test_operator_nested_inside_a_list(self):
        with pytest.raises(ValidationError, match=r"\$ne"):
            v.validate_filter({"breed": [{"$ne": 1}]})

    def test_dotted_keys_are_rejected(self):
        with pytest.raises(ValidationError, match="dotted"):
            v.validate_filter({"location.coordinates": 1})

    def test_non_string_keys_are_rejected(self):
        with pytest.raises(ValidationError, match="keys must be strings"):
            v.reject_operators({1: "x"})

    def test_oversized_list_is_rejected(self):
        with pytest.raises(ValidationError, match="exceeds the maximum"):
            v.reject_operators(["x"] * (v.MAX_LIST_LENGTH + 1))


class TestFieldAllowlist:
    def test_unknown_field_is_rejected(self):
        with pytest.raises(ValidationError, match="not a filterable field"):
            v.validate_filter({"password": "x"})

    def test_internal_field_is_rejected(self):
        with pytest.raises(ValidationError):
            v.validate_filter({"_id": "abc"})

    def test_allowed_fields_pass(self):
        result = v.validate_filter({"breed": "Newfoundland", "animal_type": "Dog"})
        assert result == {"breed": "Newfoundland", "animal_type": "Dog"}

    def test_none_filter_is_an_empty_match(self):
        assert v.validate_filter(None) == {}

    def test_non_dict_filter_is_rejected(self):
        with pytest.raises(ValidationError, match="must be a dict"):
            v.validate_filter(["$ne"])


class TestTypeCoercion:
    def test_numeric_string_becomes_a_float(self):
        result = v.validate_filter({"age_upon_outcome_in_weeks": "52"})
        assert result["age_upon_outcome_in_weeks"] == 52.0
        assert isinstance(result["age_upon_outcome_in_weeks"], float)

    def test_non_numeric_string_is_rejected(self):
        with pytest.raises(ValidationError, match="not a number"):
            v.validate_filter({"age_upon_outcome_in_weeks": "abc"})

    def test_booleans_are_not_accepted_as_numbers(self):
        # bool is a subclass of int in Python; True would otherwise match 1.
        with pytest.raises(ValidationError, match="boolean"):
            v.validate_filter({"rec_num": True})

    def test_infinity_is_rejected(self):
        with pytest.raises(ValidationError, match="finite"):
            v.validate_filter({"age_upon_outcome_in_weeks": float("inf")})

    def test_nan_is_rejected(self):
        with pytest.raises(ValidationError, match="finite"):
            v.validate_filter({"age_upon_outcome_in_weeks": float("nan")})

    def test_empty_string_is_rejected(self):
        with pytest.raises(ValidationError, match="cannot be empty"):
            v.validate_filter({"name": "   "})

    def test_null_byte_is_rejected(self):
        with pytest.raises(ValidationError, match="null byte"):
            v.validate_filter({"name": "a\x00b"})

    def test_overlong_string_is_rejected(self):
        with pytest.raises(ValidationError, match="maximum"):
            v.validate_filter({"breed": "x" * (v.MAX_STRING_LENGTH + 1)})

    def test_whitespace_is_stripped(self):
        assert v.validate_filter({"name": "  Marina  "}) == {"name": "Marina"}


class TestRegexSafety:
    def test_metacharacters_are_escaped(self):
        result = v.build_name_search(".*")
        assert result["$regex"] == r"^\.\*"

    def test_search_is_anchored(self):
        assert v.build_name_search("Mar")["$regex"].startswith("^")

    def test_backtracking_bomb_is_neutralised(self):
        result = v.build_name_search("(a+)+$")
        # Every metacharacter is now a literal, so there is nothing to backtrack.
        assert "(" not in result["$regex"].replace(r"\(", "")
        assert result["$regex"] == "^" + r"\(a\+\)\+\$"

    def test_overlong_search_is_rejected(self):
        with pytest.raises(ValidationError, match="maximum"):
            v.build_name_search("x" * (v.MAX_SEARCH_LENGTH + 1))


class TestTextSearch:
    def test_quotes_are_stripped(self):
        assert '"' not in v.validate_text_search('Rex" OR "1')

    def test_backslashes_are_stripped(self):
        assert "\\" not in v.validate_text_search(r"Rex\x")

    def test_term_with_nothing_usable_is_rejected(self):
        with pytest.raises(ValidationError, match="no usable characters"):
            v.validate_text_search('""')


class TestLimitsAndSort:
    def test_limit_is_capped(self):
        assert v.validate_limit(10 ** 9) == v.MAX_LIMIT

    def test_limit_below_one_is_rejected(self):
        with pytest.raises(ValidationError, match="at least 1"):
            v.validate_limit(0)

    def test_limit_defaults_when_missing(self):
        assert v.validate_limit(None) == v.DEFAULT_LIMIT

    def test_sort_field_must_be_allowlisted(self):
        with pytest.raises(ValidationError, match="not a sortable field"):
            v.validate_sort([("password", 1)])

    def test_sort_direction_must_be_valid(self):
        with pytest.raises(ValidationError, match="direction"):
            v.validate_sort([("breed", 99)])

    def test_sort_accepts_a_bare_field_name(self):
        assert v.validate_sort("breed") == [("breed", 1)]

    def test_sort_accepts_a_dict(self):
        assert v.validate_sort({"breed": -1}) == [("breed", -1)]


class TestDocumentValidation:
    def _document(self, **overrides):
        doc = {"animal_id": "A123456", "animal_type": "Dog", "breed": "Newfoundland",
               "name": "Test", "age_upon_outcome_in_weeks": 50.0}
        doc.update(overrides)
        return doc

    def test_valid_document_passes(self):
        assert v.validate_document(self._document())["animal_id"] == "A123456"

    def test_required_fields_are_enforced(self):
        with pytest.raises(ValidationError, match="missing required field"):
            v.validate_document({"name": "Test"})

    def test_unknown_field_is_rejected(self):
        with pytest.raises(ValidationError, match="not a writable field"):
            v.validate_document(self._document(is_admin=True))

    def test_empty_document_is_rejected(self):
        with pytest.raises(ValidationError, match="cannot be empty"):
            v.validate_document({})

    def test_update_cannot_change_the_identifier(self):
        with pytest.raises(ValidationError, match="cannot be updated"):
            v.validate_update({"animal_id": "A999"})

    def test_update_needs_at_least_one_field(self):
        with pytest.raises(ValidationError, match="at least one field"):
            v.validate_update({})


class TestGeoJsonValidation:
    def test_valid_point_passes(self):
        result = v.validate_point({"type": "Point", "coordinates": [-97.7, 30.3]})
        assert result == {"type": "Point", "coordinates": [-97.7, 30.3]}

    def test_wrong_geometry_type_is_rejected(self):
        with pytest.raises(ValidationError, match="only Point"):
            v.validate_point({"type": "Polygon", "coordinates": [-97.7, 30.3]})

    def test_extra_keys_are_rejected(self):
        with pytest.raises(ValidationError, match="exactly the keys"):
            v.validate_point({"type": "Point", "coordinates": [0, 0], "x": 1})

    def test_swapped_coordinates_are_caught(self):
        # Austin is [-97.7, 30.3]. Writing it latitude-first as [30.3, -97.7]
        # puts -97.7 into the latitude slot, which is outside [-90, 90].
        with pytest.raises(ValidationError, match="latitude"):
            v.validate_point({"type": "Point", "coordinates": [30.3, -97.7]})

    def test_out_of_range_longitude_explains_the_expected_order(self):
        with pytest.raises(ValidationError, match=r"longitude, latitude"):
            v.validate_point({"type": "Point", "coordinates": [-197.7, 30.3]})

    def test_out_of_range_latitude_is_rejected(self):
        with pytest.raises(ValidationError, match="latitude"):
            v.validate_point({"type": "Point", "coordinates": [-97.7, 99.0]})

    def test_wrong_coordinate_count_is_rejected(self):
        with pytest.raises(ValidationError, match="pair"):
            v.validate_point({"type": "Point", "coordinates": [1, 2, 3]})
