"""Rescue category definitions and the aggregation pipelines built from them.

In the baseline these breed lists lived in dashboard.py and the filtering was a
Python loop over every record in the collection. That meant the whole collection
crossed the wire on every radio button click, and the work scaled with the size
of the data rather than the size of the answer.

Here each category is a frozen specification that compiles to a $match stage, so
MongoDB does the filtering and returns only the matching documents. The category
lists are module-level constants and are never taken from caller input, which is
also why the $in values are safe: the caller picks a category key, not a breed.
"""

from types import MappingProxyType

from .errors import ValidationError
from .validation import (
    build_name_search,
    validate_filter,
    validate_limit,
    validate_sort,
    validate_text_search,
)

# Only these fields go back to the dashboard. Projecting in the database instead
# of trimming in Python keeps the payload small and leaves _id out, which is not
# JSON-serialisable for the Dash DataTable anyway.
PUBLIC_PROJECTION = MappingProxyType({
    "_id": 0,
    "animal_id": 1,
    "name": 1,
    "animal_type": 1,
    "breed": 1,
    "color": 1,
    "sex_upon_outcome": 1,
    "age_upon_outcome": 1,
    "age_upon_outcome_in_weeks": 1,
    "outcome_type": 1,
    "outcome_subtype": 1,
    "location_lat": 1,
    "location_long": 1,
})


class RescueCategory:
    """One rescue training profile from the Grazioso Salvare requirements."""

    def __init__(self, key, label, breeds, sex, min_age_weeks, max_age_weeks):
        self.key = key
        self.label = label
        self.breeds = tuple(breeds)
        self.sex = sex
        self.min_age_weeks = float(min_age_weeks)
        self.max_age_weeks = float(max_age_weeks)

    def match_stage(self):
        """The $match document that selects this category, evaluated by MongoDB.

        Field order matters here only for readability; the query planner picks
        the index. The shape, though, is chosen to match the compound index:
        equality on animal_type and sex_upon_outcome, an $in on breed, and the
        range on age last.
        """
        return {
            "animal_type": "Dog",
            "breed": {"$in": list(self.breeds)},
            "sex_upon_outcome": self.sex,
            "age_upon_outcome_in_weeks": {
                "$gte": self.min_age_weeks,
                "$lte": self.max_age_weeks,
            },
        }


WATER_RESCUE = RescueCategory(
    key="water",
    label="Water Rescue",
    breeds=["Labrador Retriever Mix", "Chesapeake Bay Retriever", "Newfoundland"],
    sex="Intact Female",
    min_age_weeks=26,
    max_age_weeks=156,
)

MOUNTAIN_RESCUE = RescueCategory(
    key="mountain",
    label="Mountain or Wilderness Rescue",
    breeds=["German Shepherd", "Alaskan Malamute", "Old English Sheepdog",
            "Siberian Husky", "Rottweiler"],
    sex="Intact Male",
    min_age_weeks=26,
    max_age_weeks=156,
)

DISASTER_RESCUE = RescueCategory(
    key="disaster",
    label="Disaster or Individual Tracking",
    breeds=["Doberman Pinscher", "German Shepherd", "Golden Retriever",
            "Bloodhound", "Rottweiler"],
    sex="Intact Male",
    min_age_weeks=20,
    max_age_weeks=300,
)

RESCUE_CATEGORIES = MappingProxyType({
    WATER_RESCUE.key: WATER_RESCUE,
    MOUNTAIN_RESCUE.key: MOUNTAIN_RESCUE,
    DISASTER_RESCUE.key: DISASTER_RESCUE,
})

RESET_KEY = "reset"


def rescue_match_stage(category_key):
    """Look up a category by key and return its $match document.

    The key is checked against the allowlist rather than used to build a query,
    so an unexpected value from the UI fails here instead of reaching MongoDB.
    """
    if category_key in (None, "", RESET_KEY):
        return {}
    if not isinstance(category_key, str):
        raise ValidationError(
            "rescue category must be a string, got %s" % type(category_key).__name__
        )
    category = RESCUE_CATEGORIES.get(category_key)
    if category is None:
        raise ValidationError(
            "%r is not a rescue category. Allowed: %s, %s"
            % (category_key, ", ".join(sorted(RESCUE_CATEGORIES)), RESET_KEY)
        )
    return category.match_stage()


# Two ways to search a name, with different costs:
#
#   TEXT   - "$text" against name_text_idx. Index-served, but MongoDB text search
#            matches whole words, so "Mar" does not find "Marina".
#   PREFIX - an anchored, escaped regex on name. Handles partial input, but there
#            is no plain ascending index on name, so it is a collection scan.
#            Acceptable only because it is capped by $limit and used as a
#            fallback, not as the primary path.
SEARCH_TEXT = "text"
SEARCH_PREFIX = "prefix"
SEARCH_MODES = (SEARCH_TEXT, SEARCH_PREFIX)


def build_match(category_key=None, extra_filter=None, search=None,
                search_mode=SEARCH_TEXT):
    """Combine a rescue category, an extra field filter, and a name search.

    The category comes from a trusted allowlist; extra_filter and search come
    from the user and go through validation first.
    """
    match = dict(rescue_match_stage(category_key))

    if extra_filter:
        for field, value in validate_filter(extra_filter).items():
            match[field] = value

    if search:
        if search_mode not in SEARCH_MODES:
            raise ValidationError(
                "search_mode must be one of %s, got %r" % (", ".join(SEARCH_MODES),
                                                           search_mode)
            )
        if search_mode == SEARCH_TEXT:
            match["$text"] = {"$search": validate_text_search(search)}
        else:
            match["name"] = build_name_search(search)

    return match


def records_pipeline(category_key=None, extra_filter=None, search=None,
                     search_mode=SEARCH_TEXT, sort=None, limit=None):
    """Pipeline for the data table: filter, sort and trim, all server-side."""
    pipeline = []

    match = build_match(category_key, extra_filter, search, search_mode)
    if match:
        pipeline.append({"$match": match})

    clean_sort = validate_sort(sort)
    if clean_sort:
        pipeline.append({"$sort": {field: direction for field, direction in clean_sort}})

    pipeline.append({"$limit": validate_limit(limit)})
    pipeline.append({"$project": dict(PUBLIC_PROJECTION)})
    return pipeline


def breed_counts_pipeline(category_key=None, extra_filter=None, search=None,
                          search_mode=SEARCH_TEXT, top=None):
    """Counts by breed, computed by MongoDB.

    The baseline pulled every matching document back and ran
    DataFrame.value_counts() on it. This returns one small document per breed
    regardless of how many animals are in the collection.
    """
    pipeline = []
    match = build_match(category_key, extra_filter, search, search_mode)
    if match:
        pipeline.append({"$match": match})

    pipeline.extend([
        {"$group": {"_id": "$breed", "count": {"$sum": 1}}},
        {"$sort": {"count": -1, "_id": 1}},
        {"$limit": validate_limit(top, default=25)},
        {"$project": {"_id": 0, "breed": "$_id", "count": 1}},
    ])
    return pipeline


def outcome_counts_pipeline(category_key=None, extra_filter=None, search=None,
                            search_mode=SEARCH_TEXT):
    """Counts by outcome type, with the share of the total worked out in the database."""
    pipeline = []
    match = build_match(category_key, extra_filter, search, search_mode)
    if match:
        pipeline.append({"$match": match})

    pipeline.extend([
        {"$group": {"_id": "$outcome_type", "count": {"$sum": 1}}},
        {"$sort": {"count": -1, "_id": 1}},
        {"$group": {
            "_id": None,
            "total": {"$sum": "$count"},
            "rows": {"$push": {"outcome_type": "$_id", "count": "$count"}},
        }},
        {"$unwind": "$rows"},
        {"$project": {
            "_id": 0,
            "outcome_type": {"$ifNull": ["$rows.outcome_type", "Unknown"]},
            "count": "$rows.count",
            "percent": {
                "$round": [
                    {"$multiply": [
                        {"$divide": ["$rows.count", {"$max": ["$total", 1]}]}, 100
                    ]}, 1
                ]
            },
        }},
        {"$sort": {"count": -1, "outcome_type": 1}},
    ])
    return pipeline


def summary_pipeline(category_key=None, extra_filter=None, search=None,
                     search_mode=SEARCH_TEXT):
    """One pass over the data producing several independent summaries.

    $facet runs each sub-pipeline against the same matched set, so the analytics
    view costs one round trip instead of four.
    """
    pipeline = []
    match = build_match(category_key, extra_filter, search, search_mode)
    if match:
        pipeline.append({"$match": match})

    pipeline.append({"$facet": {
        "totals": [
            {"$group": {
                "_id": None,
                "total_animals": {"$sum": 1},
                "average_age_weeks": {"$avg": "$age_upon_outcome_in_weeks"},
                "youngest_weeks": {"$min": "$age_upon_outcome_in_weeks"},
                "oldest_weeks": {"$max": "$age_upon_outcome_in_weeks"},
            }},
            {"$project": {
                "_id": 0,
                "total_animals": 1,
                "average_age_weeks": {"$round": ["$average_age_weeks", 1]},
                "youngest_weeks": 1,
                "oldest_weeks": 1,
            }},
        ],
        "distinct_breeds": [
            {"$group": {"_id": "$breed"}},
            {"$count": "count"},
        ],
        "by_animal_type": [
            {"$group": {"_id": "$animal_type", "count": {"$sum": 1}}},
            {"$sort": {"count": -1, "_id": 1}},
            {"$project": {"_id": 0, "animal_type": "$_id", "count": 1}},
        ],
        "top_breeds": [
            {"$group": {"_id": "$breed", "count": {"$sum": 1}}},
            {"$sort": {"count": -1, "_id": 1}},
            {"$limit": 5},
            {"$project": {"_id": 0, "breed": "$_id", "count": 1}},
        ],
    }})

    pipeline.append({"$project": {
        "total_animals": {"$ifNull": [
            {"$arrayElemAt": ["$totals.total_animals", 0]}, 0]},
        "average_age_weeks": {"$ifNull": [
            {"$arrayElemAt": ["$totals.average_age_weeks", 0]}, 0]},
        "youngest_weeks": {"$ifNull": [
            {"$arrayElemAt": ["$totals.youngest_weeks", 0]}, 0]},
        "oldest_weeks": {"$ifNull": [
            {"$arrayElemAt": ["$totals.oldest_weeks", 0]}, 0]},
        "distinct_breeds": {"$ifNull": [
            {"$arrayElemAt": ["$distinct_breeds.count", 0]}, 0]},
        "by_animal_type": 1,
        "top_breeds": 1,
    }})
    return pipeline


def geo_pipeline(category_key=None, extra_filter=None, search=None,
                 search_mode=SEARCH_TEXT, limit=None):
    """Map points only, so the map does not pull whole documents it will not use."""
    pipeline = []
    match = build_match(category_key, extra_filter, search, search_mode)
    match["location_lat"] = match.get("location_lat", {"$ne": None})
    match["location_long"] = match.get("location_long", {"$ne": None})
    pipeline.append({"$match": match})

    pipeline.extend([
        {"$limit": validate_limit(limit)},
        {"$project": {
            "_id": 0,
            "animal_id": 1,
            "name": {"$ifNull": ["$name", "Unnamed"]},
            "breed": 1,
            "outcome_type": 1,
            "location_lat": 1,
            "location_long": 1,
        }},
    ])
    return pipeline
