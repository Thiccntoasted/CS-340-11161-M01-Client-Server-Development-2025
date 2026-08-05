"""Input validation for anything that becomes part of a query.

The baseline handed whatever dict it was given straight to pymongo. If a value
reaching a callback were ever a dict, MongoDB would interpret it as an operator
document, so a "name" of {"$ne": None} matches every record and a "$where" key
runs server-side JavaScript. That is NoSQL injection, and it does not need a
string quote to happen -- it only needs a dict to survive to the query.

The rules here are deliberately strict:

  * fields must be on an allowlist, so an attacker cannot query an unindexed or
    unrelated field,
  * values must be plain scalars of the declared type, so no operator document
    can be smuggled in,
  * any key starting with "$" or containing "." is rejected at every nesting
    depth, so nothing slips through inside a list or a sub-document,
  * regex input is escaped and anchored and length-capped, so a search box
    cannot become a catastrophic-backtracking denial of service.

Callers build query documents through these helpers, never by hand.
"""

import re

from .errors import ValidationError

# Fields a caller is allowed to filter on, and the type each one must be.
# Anything not listed here cannot be queried at all.
FILTERABLE_FIELDS = {
    "animal_id": str,
    "animal_type": str,
    "breed": str,
    "color": str,
    "name": str,
    "outcome_type": str,
    "outcome_subtype": str,
    "sex_upon_outcome": str,
    "age_upon_outcome_in_weeks": float,
    "rec_num": int,
    "location_lat": float,
    "location_long": float,
}

# Fields a caller may sort by. Sorting on an arbitrary field would let a caller
# force an in-memory sort of the whole collection.
SORTABLE_FIELDS = frozenset([
    "animal_id", "name", "breed", "animal_type", "outcome_type",
    "sex_upon_outcome", "age_upon_outcome_in_weeks", "rec_num",
])

# The GeoJSON field backing the 2dsphere index. It is written but never used as
# caller-supplied query input, so it is validated structurally on writes only.
GEO_FIELD = "location"

MAX_LIMIT = 1000
DEFAULT_LIMIT = 500
MAX_STRING_LENGTH = 200
MAX_SEARCH_LENGTH = 64
MAX_LIST_LENGTH = 50

# Ages outside this range are nonsense for a shelter animal and usually indicate
# a bad cast rather than a real query.
MIN_AGE_WEEKS = 0.0
MAX_AGE_WEEKS = 3000.0


def reject_operators(value, path="filter"):
    """Walk a value and refuse any MongoDB operator key, at any depth.

    Returns the value unchanged when it is clean, so it can be used inline.
    """
    if isinstance(value, dict):
        for key, item in value.items():
            if not isinstance(key, str):
                raise ValidationError(
                    "%s: keys must be strings, got %r" % (path, type(key).__name__)
                )
            if key.startswith("$"):
                raise ValidationError(
                    "%s: operator key %r is not allowed in caller input" % (path, key)
                )
            if "." in key:
                raise ValidationError(
                    "%s: dotted key %r is not allowed in caller input" % (path, key)
                )
            reject_operators(item, "%s.%s" % (path, key))
    elif isinstance(value, (list, tuple)):
        if len(value) > MAX_LIST_LENGTH:
            raise ValidationError(
                "%s: list of %d exceeds the maximum of %d"
                % (path, len(value), MAX_LIST_LENGTH)
            )
        for i, item in enumerate(value):
            reject_operators(item, "%s[%d]" % (path, i))
    return value


def _coerce_scalar(field, value, expected):
    """Force a value to the declared type, refusing anything ambiguous."""
    if isinstance(value, (dict, list, tuple, set)):
        raise ValidationError(
            "%s: expected a single %s value, got %s -- operator documents are "
            "not accepted here" % (field, expected.__name__, type(value).__name__)
        )
    if value is None:
        raise ValidationError("%s: value cannot be None" % field)
    # bool is a subclass of int; accepting it would let True match rec_num 1.
    if isinstance(value, bool):
        raise ValidationError("%s: boolean values are not accepted" % field)

    if expected is str:
        if not isinstance(value, str):
            raise ValidationError(
                "%s: expected a string, got %s" % (field, type(value).__name__)
            )
        text = value.strip()
        if not text:
            raise ValidationError("%s: value cannot be empty" % field)
        if len(text) > MAX_STRING_LENGTH:
            raise ValidationError(
                "%s: value is %d characters, maximum is %d"
                % (field, len(text), MAX_STRING_LENGTH)
            )
        if "\x00" in text:
            raise ValidationError("%s: value contains a null byte" % field)
        return text

    if expected is int:
        if isinstance(value, int):
            return value
        if isinstance(value, str):
            try:
                return int(value.strip())
            except ValueError:
                raise ValidationError("%s: %r is not an integer" % (field, value)) from None
        raise ValidationError(
            "%s: expected an integer, got %s" % (field, type(value).__name__)
        )

    if expected is float:
        if isinstance(value, (int, float)):
            number = float(value)
        elif isinstance(value, str):
            try:
                number = float(value.strip())
            except ValueError:
                raise ValidationError("%s: %r is not a number" % (field, value)) from None
        else:
            raise ValidationError(
                "%s: expected a number, got %s" % (field, type(value).__name__)
            )
        if number != number or number in (float("inf"), float("-inf")):
            raise ValidationError("%s: value must be a finite number" % field)
        return number

    raise ValidationError("%s: unsupported field type" % field)


def validate_filter(raw):
    """Turn caller-supplied key/value pairs into a safe equality-match document."""
    if raw is None:
        return {}
    if not isinstance(raw, dict):
        raise ValidationError(
            "filter must be a dict, got %s" % type(raw).__name__
        )

    reject_operators(raw)

    clean = {}
    for field, value in raw.items():
        expected = FILTERABLE_FIELDS.get(field)
        if expected is None:
            raise ValidationError(
                "%r is not a filterable field. Allowed: %s"
                % (field, ", ".join(sorted(FILTERABLE_FIELDS)))
            )
        clean[field] = _coerce_scalar(field, value, expected)
    return clean


def validate_point(value):
    """Validate a GeoJSON Point.

    This is the one nested structure the layer accepts, so it is checked field by
    field rather than trusted: the type must be exactly "Point", the coordinates
    must be two finite numbers, and they must be in [longitude, latitude] order
    and within range. A malformed point would otherwise fail at index build time
    with an error far away from the code that wrote it.
    """
    if not isinstance(value, dict):
        raise ValidationError(
            "%s: expected a GeoJSON object, got %s" % (GEO_FIELD, type(value).__name__)
        )
    if set(value) != {"type", "coordinates"}:
        raise ValidationError(
            "%s: a GeoJSON Point has exactly the keys 'type' and 'coordinates'"
            % GEO_FIELD
        )
    if value.get("type") != "Point":
        raise ValidationError(
            "%s: only Point geometry is supported, got %r" % (GEO_FIELD, value.get("type"))
        )

    coordinates = value.get("coordinates")
    if not isinstance(coordinates, (list, tuple)) or len(coordinates) != 2:
        raise ValidationError(
            "%s: coordinates must be a [longitude, latitude] pair" % GEO_FIELD
        )

    longitude = _coerce_scalar("%s.longitude" % GEO_FIELD, coordinates[0], float)
    latitude = _coerce_scalar("%s.latitude" % GEO_FIELD, coordinates[1], float)
    if not -180.0 <= longitude <= 180.0:
        raise ValidationError(
            "%s: longitude %s is outside [-180, 180]. GeoJSON is "
            "[longitude, latitude], not [latitude, longitude]." % (GEO_FIELD, longitude)
        )
    if not -90.0 <= latitude <= 90.0:
        raise ValidationError(
            "%s: latitude %s is outside [-90, 90]" % (GEO_FIELD, latitude)
        )
    return {"type": "Point", "coordinates": [longitude, latitude]}


def validate_document(raw):
    """Validate a document being written.

    Writes are stricter than reads: every allowlisted field must be a clean
    scalar, and unknown fields are rejected rather than quietly stored, so a
    caller cannot write a field that later shadows query logic.
    """
    if not isinstance(raw, dict):
        raise ValidationError(
            "document must be a dict, got %s" % type(raw).__name__
        )
    if not raw:
        raise ValidationError("document cannot be empty")

    reject_operators(raw, "document")

    clean = {}
    for field, value in raw.items():
        if field == GEO_FIELD:
            clean[field] = validate_point(value)
            continue
        expected = FILTERABLE_FIELDS.get(field)
        if expected is None:
            # Descriptive fields that are stored but never used as query input.
            if field in ("age_upon_outcome", "date_of_birth", "datetime", "monthyear"):
                clean[field] = _coerce_scalar(field, value, str)
                continue
            raise ValidationError("%r is not a writable field" % field)
        clean[field] = _coerce_scalar(field, value, expected)

    for required in ("animal_id", "animal_type", "breed"):
        if required not in clean:
            raise ValidationError("document is missing required field %r" % required)
    return clean


def validate_update(raw):
    """Validate the $set payload of an update."""
    clean = validate_filter(raw)
    if not clean:
        raise ValidationError("update requires at least one field to set")
    if "animal_id" in clean:
        raise ValidationError("animal_id is the record identifier and cannot be updated")
    return clean


def validate_limit(value, default=DEFAULT_LIMIT):
    """Clamp a result limit so a caller cannot ask for the whole collection."""
    if value is None:
        return default
    limit = _coerce_scalar("limit", value, int)
    if limit < 1:
        raise ValidationError("limit must be at least 1, got %d" % limit)
    return min(limit, MAX_LIMIT)


def validate_sort(raw):
    """Validate a sort spec into the [(field, direction)] form pymongo wants."""
    if raw is None:
        return None
    if isinstance(raw, str):
        raw = [(raw, 1)]
    if isinstance(raw, dict):
        raw = list(raw.items())
    if not isinstance(raw, (list, tuple)):
        raise ValidationError("sort must be a field name, dict, or list of pairs")

    clean = []
    for entry in raw:
        if not isinstance(entry, (list, tuple)) or len(entry) != 2:
            raise ValidationError("each sort entry must be a (field, direction) pair")
        field, direction = entry
        if field not in SORTABLE_FIELDS:
            raise ValidationError(
                "%r is not a sortable field. Allowed: %s"
                % (field, ", ".join(sorted(SORTABLE_FIELDS)))
            )
        if direction not in (1, -1):
            raise ValidationError("sort direction must be 1 or -1, got %r" % direction)
        clean.append((field, direction))
    if not clean:
        return None
    return clean


def validate_age_range(minimum, maximum):
    """Validate an age window and return it as floats."""
    low = _coerce_scalar("min_age_weeks", minimum, float)
    high = _coerce_scalar("max_age_weeks", maximum, float)
    if low > high:
        raise ValidationError(
            "min_age_weeks (%s) cannot exceed max_age_weeks (%s)" % (low, high)
        )
    if low < MIN_AGE_WEEKS or high > MAX_AGE_WEEKS:
        raise ValidationError(
            "age range must be between %s and %s weeks" % (MIN_AGE_WEEKS, MAX_AGE_WEEKS)
        )
    return low, high


def build_name_search(term):
    """Build a safe anchored prefix regex for the name search box.

    re.escape neutralises every regex metacharacter, so a search for ".*" looks
    for a literal ".*" instead of matching everything, and "(a+)+$" cannot be
    used to pin the server in a backtracking loop.
    """
    text = _coerce_scalar("search", term, str)
    if len(text) > MAX_SEARCH_LENGTH:
        raise ValidationError(
            "search term is %d characters, maximum is %d"
            % (len(text), MAX_SEARCH_LENGTH)
        )
    return {"$regex": "^" + re.escape(text), "$options": "i"}


def validate_text_search(term):
    """Validate a term for the $text index search.

    Quotes are stripped rather than escaped: inside a $text search a double
    quote changes the term into a phrase match, which is a behaviour change
    rather than an injection, but it is still not something a caller should
    control implicitly.
    """
    text = _coerce_scalar("search", term, str)
    if len(text) > MAX_SEARCH_LENGTH:
        raise ValidationError(
            "search term is %d characters, maximum is %d"
            % (len(text), MAX_SEARCH_LENGTH)
        )
    cleaned = text.replace('"', " ").replace("\\", " ").strip()
    if not cleaned:
        raise ValidationError("search term has no usable characters")
    return cleaned
