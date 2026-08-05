"""CRUD and analytics against the animals collection.

Differences from the baseline version, all of which are the point of the
enhancement:

  * connection settings come from the environment, not module constants,
  * one pooled client is shared instead of one per instance,
  * every caller-supplied value is validated before it becomes part of a query,
  * the rescue category filters run as MongoDB aggregation pipelines rather
    than Python loops over the whole collection,
  * failures raise typed exceptions instead of printing and returning 0.
"""

import logging

from pymongo.errors import (
    DuplicateKeyError,
    ExecutionTimeout,
    OperationFailure,
    PyMongoError,
)

from . import queries
from .config import load_settings
from .db import get_client, verify_connection
from .errors import RepositoryError, ValidationError
from .validation import (
    build_name_search,
    validate_document,
    validate_filter,
    validate_limit,
    validate_sort,
    validate_update,
)

log = logging.getLogger(__name__)

# Stop a runaway query rather than letting it hold a connection open forever.
DEFAULT_MAX_TIME_MS = 10000


class AnimalShelter(object):
    """Data access for the Grazioso Salvare animals collection."""

    def __init__(self, settings=None, client=None, verify=True):
        self.settings = settings or load_settings()
        self.client = client or get_client(self.settings)
        if verify:
            verify_connection(self.client, self.settings)
        self.database = self.client[self.settings.database]
        self.collection = self.database[self.settings.collection]

    # ------------------------------------------------------------------
    # internals
    # ------------------------------------------------------------------

    def _run(self, description, operation):
        """Run a database call, turning pymongo errors into RepositoryError."""
        try:
            return operation()
        except ExecutionTimeout as exc:
            raise RepositoryError(
                "%s exceeded the %dms time limit" % (description, DEFAULT_MAX_TIME_MS),
                cause=exc,
            ) from exc
        except OperationFailure as exc:
            # Code 13 is Unauthorized. Surfacing it plainly matters because the
            # dashboard runs as a read-only user by design.
            if getattr(exc, "code", None) == 13:
                raise RepositoryError(
                    "%s was refused: the database user '%s' is not authorised for "
                    "this operation" % (description, self.settings.username or "(none)"),
                    cause=exc,
                ) from exc
            raise RepositoryError("%s failed: %s" % (description, exc), cause=exc) from exc
        except PyMongoError as exc:
            raise RepositoryError("%s failed: %s" % (description, exc), cause=exc) from exc

    def _aggregate(self, pipeline, description):
        return self._run(
            description,
            lambda: list(self.collection.aggregate(pipeline, maxTimeMS=DEFAULT_MAX_TIME_MS)),
        )

    # ------------------------------------------------------------------
    # create / read / update / delete
    # ------------------------------------------------------------------

    def create(self, data):
        """Insert one validated document. Returns the inserted animal_id."""
        document = validate_document(data)

        def op():
            return self.collection.insert_one(document)

        try:
            self._run("create", op)
        except RepositoryError as exc:
            if isinstance(exc.cause, DuplicateKeyError):
                raise RepositoryError(
                    "an animal with animal_id %r already exists" % document["animal_id"],
                    cause=exc.cause,
                ) from exc
            raise
        return document["animal_id"]

    def create_many(self, documents):
        """Insert several validated documents in one round trip."""
        if not isinstance(documents, (list, tuple)):
            raise ValidationError("create_many expects a list of documents")
        if not documents:
            return 0
        validated = [validate_document(d) for d in documents]
        result = self._run(
            "create_many",
            lambda: self.collection.insert_many(validated, ordered=False),
        )
        return len(result.inserted_ids)

    def read(self, query=None, sort=None, limit=None):
        """Return documents matching a validated equality filter."""
        clean = validate_filter(query)
        clean_sort = validate_sort(sort)
        clean_limit = validate_limit(limit)

        def op():
            cursor = self.collection.find(
                clean, dict(queries.PUBLIC_PROJECTION), max_time_ms=DEFAULT_MAX_TIME_MS
            )
            if clean_sort:
                cursor = cursor.sort(clean_sort)
            return list(cursor.limit(clean_limit))

        return self._run("read", op)

    def read_one(self, query):
        """Return a single document, or None."""
        results = self.read(query, limit=1)
        return results[0] if results else None

    def update(self, query, new_values):
        """Update every document matching the filter. Returns modified count."""
        clean_query = validate_filter(query)
        if not clean_query:
            raise ValidationError(
                "update requires a filter; refusing to update every document"
            )
        clean_values = validate_update(new_values)
        result = self._run(
            "update",
            lambda: self.collection.update_many(clean_query, {"$set": clean_values}),
        )
        return result.modified_count

    def delete(self, query):
        """Delete every document matching the filter. Returns deleted count."""
        clean_query = validate_filter(query)
        if not clean_query:
            raise ValidationError(
                "delete requires a filter; refusing to delete every document"
            )
        result = self._run("delete", lambda: self.collection.delete_many(clean_query))
        return result.deleted_count

    def count(self, query=None):
        clean = validate_filter(query)
        return self._run("count", lambda: self.collection.count_documents(clean))

    # ------------------------------------------------------------------
    # aggregation: the work the baseline did in Python
    # ------------------------------------------------------------------

    def find_rescue_candidates(self, category_key=None, extra_filter=None,
                               search=None, search_mode=queries.SEARCH_TEXT,
                               sort=None, limit=None):
        """Records for a rescue category, filtered and projected by MongoDB."""
        pipeline = queries.records_pipeline(
            category_key=category_key, extra_filter=extra_filter,
            search=search, search_mode=search_mode, sort=sort, limit=limit,
        )
        return self._aggregate(pipeline, "find_rescue_candidates")

    def breed_counts(self, category_key=None, extra_filter=None, search=None,
                     search_mode=queries.SEARCH_TEXT, top=None):
        """Counts by breed, grouped in the database."""
        pipeline = queries.breed_counts_pipeline(
            category_key=category_key, extra_filter=extra_filter,
            search=search, search_mode=search_mode, top=top,
        )
        return self._aggregate(pipeline, "breed_counts")

    def outcome_counts(self, category_key=None, extra_filter=None, search=None,
                       search_mode=queries.SEARCH_TEXT):
        """Counts and percentages by outcome type."""
        pipeline = queries.outcome_counts_pipeline(
            category_key=category_key, extra_filter=extra_filter,
            search=search, search_mode=search_mode,
        )
        return self._aggregate(pipeline, "outcome_counts")

    def summary(self, category_key=None, extra_filter=None, search=None,
                search_mode=queries.SEARCH_TEXT):
        """The analytics view: totals, distinct breeds, top breeds, type split."""
        pipeline = queries.summary_pipeline(
            category_key=category_key, extra_filter=extra_filter,
            search=search, search_mode=search_mode,
        )
        rows = self._aggregate(pipeline, "summary")
        if not rows:
            return {
                "total_animals": 0, "average_age_weeks": 0.0,
                "youngest_weeks": 0.0, "oldest_weeks": 0.0,
                "distinct_breeds": 0, "by_animal_type": [], "top_breeds": [],
            }
        return rows[0]

    def map_points(self, category_key=None, extra_filter=None, search=None,
                   search_mode=queries.SEARCH_TEXT, limit=None):
        """Just the coordinates and labels the map needs."""
        pipeline = queries.geo_pipeline(
            category_key=category_key, extra_filter=extra_filter,
            search=search, search_mode=search_mode, limit=limit,
        )
        return self._aggregate(pipeline, "map_points")

    def search_by_name(self, term, limit=None):
        """Prefix search on name using an escaped, anchored regex."""
        clean_limit = validate_limit(limit, default=50)
        query = {"name": build_name_search(term)}

        def op():
            cursor = self.collection.find(
                query, dict(queries.PUBLIC_PROJECTION), max_time_ms=DEFAULT_MAX_TIME_MS
            )
            return list(cursor.limit(clean_limit))

        return self._run("search_by_name", op)

    def text_search(self, term, limit=None):
        """Full-text search on name using the text index."""
        pipeline = queries.records_pipeline(search=term, limit=limit)
        return self._aggregate(pipeline, "text_search")

    def resolve_search_mode(self, category_key=None, search=None):
        """Decide which name-search strategy to use for this term.

        The text index only matches whole words, so "Mar" finds nothing even
        though "Marina" exists. Rather than make the search box look broken, try
        the indexed text search first and fall back to an anchored prefix regex
        only when it returns nothing.

        The cost is one cheap probe query per selection change, and the fallback
        path is a collection scan. That is an accepted trade: the common case
        (a whole name) stays index-served, and the scan is bounded by $limit.
        """
        if not search:
            return queries.SEARCH_TEXT
        probe = self._aggregate(
            [
                {"$match": queries.build_match(category_key, None, search,
                                               queries.SEARCH_TEXT)},
                {"$limit": 1},
                {"$project": {"_id": 1}},
            ],
            "resolve_search_mode",
        )
        return queries.SEARCH_TEXT if probe else queries.SEARCH_PREFIX

    def validate_selection(self, category_key=None, search=None):
        """Check a UI selection without running the real query.

        Lets the dashboard reject a bad category or search term once, up front,
        instead of having every chart callback discover the same problem. The
        rules stay in this layer; the dashboard only reports the outcome.
        """
        search = (search or "").strip() or None
        # Raises ValidationError for a bad category or an unusable search term.
        queries.build_match(category_key, None, search, queries.SEARCH_TEXT)
        mode = self.resolve_search_mode(category_key, search)
        return {"category": category_key, "search": search, "mode": mode}

    # ------------------------------------------------------------------
    # diagnostics
    # ------------------------------------------------------------------

    def explain_pipeline(self, pipeline):
        """Return the execution plan for an aggregation, used by the benchmark."""
        return self._run(
            "explain_pipeline",
            lambda: self.database.command(
                "explain",
                {"aggregate": self.collection.name, "pipeline": pipeline, "cursor": {}},
                verbosity="executionStats",
            ),
        )

    def explain_find(self, query):
        """Return the execution plan for a find, used by the benchmark."""
        return self._run(
            "explain_find",
            lambda: self.collection.find(query).explain(),
        )
