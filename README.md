# Grazioso Salvare Rescue Dog Dashboard

CS 340 Client/Server Development, enhanced for the CS 499 Capstone ePortfolio
(Category Three: Databases).

A Dash dashboard over a MongoDB collection of animal shelter records. Staff pick a
rescue training category and see the matching dogs in a table, a breed breakdown,
an outcome breakdown, and a map.

`original/` holds the untouched baseline. Everything else is the enhanced version.

---

## What the baseline was

A working project that did the simplest thing that could work:

- An `AnimalShelter` class with `create`, `read`, `update`, `delete`.
- Connection details as module constants — host, port, database, collection.
- No authentication. It connected to an open database, so there was no database
  user and no concept of privilege.
- The dashboard called `read({})`, pulled **every** record over the wire, and
  applied the rescue rules with Python `for` loops.
- The breed chart was `DataFrame.value_counts()` over those already-fetched rows.
- No indexes, so every query was a full collection scan.
- Query documents were whatever dict the caller passed, handed straight to pymongo.
- Error handling was `print()` and a `False`/`0` return.
- The rescue rules and breed lists lived in the dashboard file, not the data layer.

It worked. It just did all the work in the wrong place.

---

## What changed, and why

### 1. The database does the filtering now

The baseline's cost scaled with the size of the collection instead of the size of
the answer. Every radio button click pulled all 48 records — and would have pulled
all 50,000 on real data — to hand back nine of them.

Each rescue category is now a frozen specification that compiles to a `$match`
stage, and `$match → $group → $sort → $limit → $project` runs server-side.

```python
# before — original/dashboard.py
records = shelter.read({})
for r in records:
    if (r["animal_type"] == "Dog"
            and r["breed"] in WATER_BREEDS
            and r["sex_upon_outcome"] == "Intact Female"
            and 26.0 <= r["age_upon_outcome_in_weeks"] <= 156.0):
        results.append(r)

# after — grazioso/queries.py
{"$match": {
    "animal_type": "Dog",
    "breed": {"$in": [...]},
    "sex_upon_outcome": "Intact Female",
    "age_upon_outcome_in_weeks": {"$gte": 26.0, "$lte": 156.0},
}}
```

The answers are identical. `tests/test_aggregation.py` re-implements the baseline's
Python rules independently and asserts the aggregation returns the same animal IDs
and the same breed counts for all four filter settings — same result, computed in
the right place.

This also made a real analytics view cheap. `summary()` uses `$facet` to compute
totals, distinct breed count, age range, the animal-type split, and the top five
breeds against one matched set in a single round trip instead of four.

### 2. Indexes, and what each one is for

Four indexes. Each exists to serve one query the dashboard actually runs.

**`{animal_type, sex_upon_outcome, breed, age_upon_outcome_in_weeks}`** — the three
rescue filters. Key order follows equality-sort-range: equality fields first, the
bounded `$in` on breed next, the age range last. A range field placed earlier would
stop the index narrowing anything after it. One index covers all three categories
rather than needing three.
*Cost:* four keys per document — the largest on disk and the most per-insert work.
Worth it because this is the primary interaction path and the data is bulk-loaded
once, then queried on every click.

**2dsphere on `location`** — map viewport and proximity queries. It is the only way
to answer `$geoWithin` without scanning. This required adding a GeoJSON `location`
field derived from `location_lat`/`location_long`, since 2dsphere cannot index a
loose pair of numbers.
*Cost:* geospatial entries are more expensive to maintain than scalar keys, and the
GeoJSON field duplicates data already stored, so it costs storage twice.

**Text index on `name`** — the search box. A text index is the only index type
`$text` can use.
*Cost:* the highest per-document write cost of the four, since every name is
tokenised on write. MongoDB permits only **one** text index per collection, so this
spends that single slot on `name`. Another searchable field would have to join this
index rather than get its own.

**Unique on `animal_id`** — single-record lookups, and identity. The baseline would
silently insert a duplicate; the database now refuses it.
*Cost:* the cheapest of the four, and the constraint is worth more than the write cost.

#### Measured, at 50,048 documents

| Query | Before | After | Docs examined |
|---|---|---|---|
| Water rescue filter | COLLSCAN 36.9 ms | IXSCAN 2.25 ms | 50,048 → 328 |
| Mountain filter | COLLSCAN 36.1 ms | IXSCAN 3.45 ms | 50,048 → 577 |
| Disaster filter | COLLSCAN 31.6 ms | IXSCAN 5.03 ms | 41,836 → 1,000 |
| Breed counts (`$group`) | COLLSCAN 25.1 ms | IXSCAN 1.06 ms | 50,048 → **0** |
| Map viewport (`$geoWithin`) | COLLSCAN 66.1 ms | IXSCAN 10.8 ms | 50,048 → 1,854 |
| Name search (`$text`) | *impossible* | TEXT_MATCH 10.8 ms | — → 2,088 |
| Lookup by `animal_id` | COLLSCAN 21.5 ms | EXPRESS_IXSCAN 0.38 ms | 50,048 → 1 |

Breed counts examine **zero** documents: `breed` is in the index, so `$group` is
answered from index keys without touching the collection at all.

An index is a trade, so the write side was measured too rather than assumed:

| | Without indexes | With indexes |
|---|---|---|
| Bulk insert of 5,000 documents | 55.0 ms | 134.9 ms (**2.45× slower**) |
| Total index size | 0.55 MB | 3.35 MB (**+2.8 MB**) |

Reads got 10–55× faster; writes got about 2.5× slower. That is the right trade here
— the data is loaded in bulk occasionally and read on every interaction. It would be
the wrong trade for a write-heavy collection.

Full output: [docs/EXPLAIN_RESULTS.md](docs/EXPLAIN_RESULTS.md).

### 3. Security

**NoSQL injection.** The baseline passed whatever dict it was handed straight to
pymongo. If a value reaching a callback were ever a dict, MongoDB would read it as
an operator document — a `name` of `{"$ne": None}` matches every record, and a
`$where` key runs server-side JavaScript. No string quote is required; only a dict
surviving to the query.

`grazioso/validation.py` enforces an allowlist of filterable and sortable fields,
coerces values to their declared type, and rejects any key starting with `$` or
containing `.` at every nesting depth, including inside lists. Search input is regex
escaped and anchored, so `.*` looks for a literal `.*` and `(a+)+$` cannot pin the
server in a backtracking loop. String length, list length, and result limits are all
capped. `update({})` and `delete({})` are refused outright — the baseline would have
happily rewritten or emptied the collection.

**Least privilege.** Two accounts instead of none:

| Account | Privileges | Used by |
|---|---|---|
| `grazioso_app` | `find` on one collection, nothing else | the dashboard |
| `grazioso_admin` | `readWrite` + `dbAdmin` on one database | seeding, index builds |

A built-in `read` role would also permit listing and reading every collection in the
database, so the app account uses a narrower custom role. Neither account has any
privilege outside the single application database — while building this, the
benchmark script failed with `not authorized on AAC_BENCH` when run as
`grazioso_admin`, which is the boundary working as intended.

Verified, not assumed: as `grazioso_app`, every read succeeds and create, update,
delete, index creation, and dropping the collection are all refused by the server.

**Credentials.** Nothing sensitive is in the repository. All connection settings come
from environment variables; the password is excluded from `repr()`, masked in log
output, and percent-escaped when building the URI — an unescaped `@` or `/` in a
password would otherwise split the URI and could redirect the driver to a different
host. `.env` was gitignored from the first commit; `.env.example` holds placeholders.

**Connections and errors.** The baseline built a `MongoClient` with no options inside
`__init__`, so each instance opened its own pool with driver defaults and no timeouts
— a callback running while MongoDB was down would hang for 30 seconds. Now one client
is shared with explicit pool sizes, timeouts, and retries. Bare `except`/`print` was
replaced with typed exceptions so failures surface instead of returning `0` and
looking like an empty result.

### 4. Separation of concerns

`grazioso/` imports no Dash. `app/dashboard.py` imports no pymongo, builds no query
documents, and holds no breed lists — the rescue rules live entirely in the data
layer, so changing them no longer means editing the UI. `tests/test_layering.py`
parses the source and fails if that stops being true.

---

## Verification

166 tests, all passing.

| File | Tests | Covers |
|---|---|---|
| `test_validation.py` | 54 | injection payloads, type coercion, regex safety, GeoJSON |
| `test_aggregation.py` | 40 | rescue categories, analytics, search, parity with the baseline |
| `test_layering.py` | 26 | layer separation, credential handling, pooling, config |
| `test_indexes.py` | 18 | index shape, idempotency, real index usage via `explain()` |
| `test_crud.py` | 14 | round-trips, guard rails, uniqueness |
| `test_security.py` | 14 | least-privilege enforcement |

Both the baseline and the enhanced version run on the included sample data — 48 made
up animals, so nothing here needs the real Austin Animal Center dataset or any
credentials.

---

## Outcomes this maps to

**Designing and evaluating a solution while weighing trade-offs.** Every index is
justified against the specific query it serves and priced in write cost and storage,
measured rather than asserted. The search box makes the same kind of call: `$text`
matches whole words, so "Mar" would not find "Marina"; the data layer tries the
indexed search first and falls back to an unindexed prefix regex only when it returns
nothing, keeping the common case index-served and bounding the fallback with `$limit`.

**Using well-founded techniques and tools.** The aggregation framework, compound and
geospatial and text indexing, `explain()` as a measurement tool, connection pooling,
and a test suite that proves the rewrite preserved behavior.

**A security mindset.** Injection prevention by allowlist and type enforcement rather
than by escaping strings, least-privilege database accounts that are actually
enforced and tested, and credentials that never touch the repository.

---

## Original CS 340 reflection

Kept from the original submission, unchanged.

Writing programs that are maintainable, readable, and adaptable means keeping the code organized and easy to understand. In my CRUD Python module, I made sure each function had one clear purpose, used good names, and handled errors. This made it simple to connect the module to the dashboard widgets in Project Two because all the database work was in one place. The advantage of working this way was that the same module could be reused in different parts of the project, and if I needed to change something, I only had to fix it once. In the future, I could reuse this CRUD module for other dashboards, reports, or even as part of a larger application.

When I approach a problem as a computer scientist, I try to break it down into smaller steps and focus on what the client really needs. For the Grazioso Salvare project, I looked at the database and dashboard requirements, then built the data functions first so the dashboard would have something reliable to connect to. This was different from other assignments because I wasn’t just writing code to get an answer—I was thinking about how someone else would actually use it. In the future, I would use the same strategy of starting with the data and building simple, reusable parts that can grow with the project.

Computer scientists build systems that make it easier for companies to manage and use information. This matters because good tools save time, reduce mistakes, and help people make better decisions. For a company like Grazioso Salvare, the project helps them quickly find and train the right dogs for rescue work. My work gives them a way to see their data clearly and use it to do their job better.
