"""Index definitions for the animals collection.

The baseline had no indexes, so every dashboard query was a full collection scan.
Each index below exists to serve one specific query the dashboard actually runs,
and each one is paid for on every write. The justification and the cost are
recorded next to the definition so the trade-off is visible in the code and not
just in the write-up.

Field order in the compound index follows the equality-sort-range rule: fields
compared for equality first, then any sort key, then range comparisons last. A
range field placed early stops the index from narrowing anything after it.
"""

from pymongo import ASCENDING, GEOSPHERE, TEXT
from pymongo.errors import OperationFailure, PyMongoError

from .errors import RepositoryError

# Name of the GeoJSON field the 2dsphere index covers. It is derived from
# location_lat / location_long at load time; the raw pair cannot be indexed
# geospatially because 2dsphere needs a GeoJSON object or a coordinate array.
GEO_FIELD = "location"


class IndexSpec:
    """One index, with the query it serves and what it costs."""

    def __init__(self, name, keys, serves, justification, cost, **options):
        self.name = name
        self.keys = keys
        self.serves = serves
        self.justification = justification
        self.cost = cost
        self.options = options

    def create(self, collection):
        return collection.create_index(self.keys, name=self.name, **self.options)


RESCUE_FILTER_INDEX = IndexSpec(
    name="rescue_filter_idx",
    keys=[
        ("animal_type", ASCENDING),
        ("sex_upon_outcome", ASCENDING),
        ("breed", ASCENDING),
        ("age_upon_outcome_in_weeks", ASCENDING),
    ],
    serves="The three rescue-category filters and every breed chart built on them.",
    justification=(
        "All three categories match on animal_type and sex_upon_outcome by equality, "
        "an $in list of breeds, and a range on age. Ordering the keys equality-first "
        "and putting the age range last lets the planner seek straight to the matching "
        "range instead of scanning. The $in on breed is a bounded set of at most five "
        "values, so it still produces tight index bounds. This one index serves all "
        "three categories rather than needing one index each."
    ),
    cost=(
        "Four keys per document, so it is the largest of the four on disk and adds the "
        "most per-insert work. Justified because it is the only index the dashboard's "
        "primary interaction path uses, and reads vastly outnumber writes here - the "
        "shelter data is loaded in bulk and then queried repeatedly."
    ),
)

GEO_INDEX = IndexSpec(
    name="location_2dsphere_idx",
    keys=[(GEO_FIELD, GEOSPHERE)],
    serves="Map queries: animals within the visible viewport or near a point.",
    justification=(
        "A 2dsphere index is the only way to answer $geoWithin and $near without "
        "scanning. Without it, panning the map would re-scan the whole collection "
        "for every viewport change."
    ),
    cost=(
        "Geospatial index entries are more expensive to compute and update than plain "
        "scalar keys, and the GeoJSON field duplicates data already held in "
        "location_lat / location_long, so it costs storage twice. Accepted because the "
        "map is one of the three required dashboard components and the duplication is "
        "a fixed, small per-document overhead."
    ),
)

NAME_TEXT_INDEX = IndexSpec(
    name="name_text_idx",
    keys=[("name", TEXT)],
    serves="The name search box.",
    justification=(
        "A text index is the only index type $text can use. A plain ascending index "
        "on name would only help an anchored prefix match, not a word search."
    ),
    cost=(
        "Every name is tokenised on write, which is the highest per-document write cost "
        "of the four. MongoDB also allows only one text index per collection, so this "
        "spends that single slot on name - the field the dashboard actually searches. "
        "If outcome_subtype ever needed searching too it would have to join this index "
        "rather than get its own."
    ),
)

ANIMAL_ID_INDEX = IndexSpec(
    name="animal_id_unique_idx",
    keys=[("animal_id", ASCENDING)],
    serves="Single-record lookups, and uniqueness of the record identifier.",
    justification=(
        "animal_id is the natural key. A unique index makes duplicate inserts fail at "
        "the database rather than silently creating a second copy, which the baseline "
        "would have done."
    ),
    cost=(
        "One key per document plus a uniqueness check on every insert. The cheapest of "
        "the four, and the constraint is worth more than the write cost."
    ),
    unique=True,
)

ALL_INDEXES = [
    RESCUE_FILTER_INDEX,
    GEO_INDEX,
    NAME_TEXT_INDEX,
    ANIMAL_ID_INDEX,
]


def ensure_indexes(collection, verbose=False):
    """Create every index. Safe to run repeatedly - MongoDB ignores duplicates."""
    created = []
    for spec in ALL_INDEXES:
        try:
            name = spec.create(collection)
            created.append(name)
            if verbose:
                print("  ensured %s" % name)
        except OperationFailure as exc:
            if getattr(exc, "code", None) == 13:
                raise RepositoryError(
                    "not authorised to create index %r. Index creation needs the "
                    "admin user, not the read-only dashboard user." % spec.name,
                    cause=exc,
                ) from exc
            raise RepositoryError(
                "could not create index %r: %s" % (spec.name, exc), cause=exc
            ) from exc
        except PyMongoError as exc:
            raise RepositoryError(
                "could not create index %r: %s" % (spec.name, exc), cause=exc
            ) from exc
    return created


def drop_managed_indexes(collection):
    """Drop only the indexes defined here, leaving _id_ alone.

    Used by the benchmark to measure the unindexed baseline.
    """
    dropped = []
    existing = set(collection.index_information())
    for spec in ALL_INDEXES:
        if spec.name in existing:
            collection.drop_index(spec.name)
            dropped.append(spec.name)
    return dropped


def describe_indexes():
    """The justification table, used by the README and the benchmark output."""
    return [
        {
            "name": spec.name,
            "keys": spec.keys,
            "serves": spec.serves,
            "justification": spec.justification,
            "cost": spec.cost,
        }
        for spec in ALL_INDEXES
    ]
