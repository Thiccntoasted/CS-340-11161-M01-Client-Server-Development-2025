# Grazioso Salvare Rescue Dog Dashboard

CS 340 Client/Server Development, enhanced for the CS 499 Capstone ePortfolio
(Category Three: Databases).

A Dash dashboard over a MongoDB collection of animal shelter records. Staff pick
a rescue training category and see the matching dogs in a table, a breed
breakdown, an outcome breakdown, and a map.

| | |
| --- | --- |
| **`original/`** | the untouched baseline, kept as the "before" |
| **`grazioso/`** | the enhanced data access layer |
| **`app/`** | the Dash dashboard (presentation only) |
| **`tools/`** | seeding, benchmarking, and database user provisioning |
| **`tests/`** | 166 tests |
| **`docs/EXPLAIN_RESULTS.md`** | measured before/after `explain()` output |
| **`ENHANCEMENT_PLAN.md`** | the plan this work followed |

---

## Quick start

Requires Python 3.10+ and a MongoDB server. Everything below was run against
MongoDB 8.3 on Windows.

```bash
python -m venv .venv
.venv\Scripts\activate            # Windows
# source .venv/bin/activate       # macOS / Linux

pip install -r requirements.txt

copy .env.example .env            # then edit it
python -m tools.seed_data         # 48 sample animals + indexes
python -m app.dashboard           # http://127.0.0.1:8050/
```

The sample data is made up, so nothing here needs the real Austin Animal Center
dataset or any credentials of mine.

### Simplest possible setup (no authentication)

If you just want it running against a local MongoDB with auth off, put this in
`.env`:

```
MONGO_HOST=localhost
MONGO_PORT=27017
MONGO_DATABASE=AAC
MONGO_COLLECTION=animals
```

### Full setup with the least-privilege user

This runs a second MongoDB on port 27018 with authentication enabled, so the
main server on the machine is not touched.

```bash
# 1. Start it without auth so the users can be created
python -m tools.secure_mongod --start

# 2. Choose passwords and create the role and the two users
set GRAZIOSO_APP_PASSWORD=<pick one>
set GRAZIOSO_ADMIN_PASSWORD=<pick another>
python -m tools.provision_db_user --uri mongodb://localhost:27018/

# 3. Restart with authentication enforced
python -m tools.secure_mongod --stop
python -m tools.secure_mongod --start-auth

# 4. Load the data as the admin user
set MONGO_PORT=27018
set MONGO_USERNAME=grazioso_admin
set MONGO_PASSWORD=%GRAZIOSO_ADMIN_PASSWORD%
set MONGO_AUTH_SOURCE=AAC
python -m tools.seed_data

# 5. Point .env at the read-only user and run the dashboard
python -m app.dashboard
```

Stop it with `python -m tools.secure_mongod --stop`. Deleting `.mongo-data/`
removes every trace.

### All commands

| Command | What it does |
| --- | --- |
| `python -m tools.seed_data` | load 48 sample animals and build the indexes |
| `python -m tools.seed_data --count 50000` | add synthetic records for benchmarking |
| `python -m tools.benchmark_explain` | before/after `explain()`, writes `docs/EXPLAIN_RESULTS.md` |
| `python -m tools.provision_db_user --uri ...` | create the least-privilege role and users |
| `python -m tools.secure_mongod --start-auth` | run the isolated authenticated instance |
| `python -m app.dashboard` | run the dashboard |
| `python -m pytest` | run the tests |

To include the least-privilege tests, set `GRAZIOSO_APP_PASSWORD` and
`GRAZIOSO_ADMIN_PASSWORD` first; otherwise those 14 tests skip.

---

## Environment variables

Everything is read from the environment, loaded from `.env`. Real values already
in the environment win over the file, so a deployment can set credentials without
a file on disk. `.env` is gitignored; `.env.example` holds placeholders only.

| Variable | Default | Purpose |
| --- | --- | --- |
| `MONGO_HOST` | `localhost` | server host |
| `MONGO_PORT` | `27017` | server port |
| `MONGO_DATABASE` | `AAC` | database name |
| `MONGO_COLLECTION` | `animals` | collection name |
| `MONGO_USERNAME` | *(none)* | database user; must be set with the password |
| `MONGO_PASSWORD` | *(none)* | database password; never logged or printed |
| `MONGO_AUTH_SOURCE` | database name | where the user is defined |
| `MONGO_URI` | *(none)* | full URI; overrides all of the above (use for Atlas) |
| `MONGO_MAX_POOL_SIZE` | `20` | connection pool ceiling |
| `MONGO_MIN_POOL_SIZE` | `1` | connections kept warm |
| `MONGO_SERVER_SELECTION_TIMEOUT_MS` | `5000` | how long to wait for a reachable server |
| `MONGO_CONNECT_TIMEOUT_MS` | `5000` | TCP connect timeout |
| `MONGO_SOCKET_TIMEOUT_MS` | `20000` | socket read timeout |
| `MONGO_MAX_IDLE_TIME_MS` | `60000` | idle connection reaping |
| `DASH_HOST` | `127.0.0.1` | dashboard bind address |
| `DASH_PORT` | `8050` | dashboard port |
| `DASH_DEBUG` | `false` | Dash debug mode |

Setting `MONGO_USERNAME` without `MONGO_PASSWORD` (or the reverse) is a startup
error rather than a silent anonymous connection.

---

## What the enhancement changed

### 1. The database does the work now

The baseline called `read({})`, pulled every record over the wire, and applied
the rescue rules with Python `for` loops. The breed chart was
`DataFrame.value_counts()` over those already-fetched rows. Work scaled with the
size of the collection instead of the size of the answer.

Each rescue category is now a frozen specification in `grazioso/queries.py` that
compiles to a `$match` stage. `$match → $group → $sort → $limit → $project` runs
server-side and only matching, trimmed documents come back.

```python
# original/dashboard.py
records = shelter.read({})
for r in records:
    if (r["animal_type"] == "Dog"
            and r["breed"] in WATER_BREEDS
            and r["sex_upon_outcome"] == "Intact Female"
            and 26.0 <= r["age_upon_outcome_in_weeks"] <= 156.0):
        results.append(r)

# grazioso/queries.py
{"$match": {
    "animal_type": "Dog",
    "breed": {"$in": [...]},
    "sex_upon_outcome": "Intact Female",
    "age_upon_outcome_in_weeks": {"$gte": 26.0, "$lte": 156.0},
}}
```

The answers are identical — `tests/test_aggregation.py` re-implements the
baseline's Python rules independently and asserts the aggregation returns the
same animal IDs and the same breed counts for all four filter settings.

**New analytics view.** `summary()` uses `$facet` to compute totals, distinct
breed count, age range, the animal-type split, and the top five breeds against
the same matched set in one round trip instead of four. `outcome_counts()` works
out each outcome's share of the total with `$group`/`$divide` in the database.

### 2. Indexing

Four indexes, each serving a specific query. Full measurements are in
[docs/EXPLAIN_RESULTS.md](docs/EXPLAIN_RESULTS.md); this is the summary at 50,048
documents.

| Query | Before | After | Docs examined |
| --- | --- | --- | --- |
| Water rescue filter | COLLSCAN, 36.9 ms | IXSCAN, 2.25 ms | 50,048 → 328 |
| Mountain filter | COLLSCAN, 36.1 ms | IXSCAN, 3.45 ms | 50,048 → 577 |
| Disaster filter | COLLSCAN, 31.6 ms | IXSCAN, 5.03 ms | 41,836 → 1,000 |
| Breed counts (`$group`) | COLLSCAN, 25.1 ms | IXSCAN, 1.06 ms | 50,048 → 0 |
| Map viewport (`$geoWithin`) | COLLSCAN, 66.1 ms | IXSCAN, 10.8 ms | 50,048 → 1,854 |
| Name search (`$text`) | *impossible* | TEXT_MATCH, 10.8 ms | — → 2,088 |
| Lookup by `animal_id` | COLLSCAN, 21.5 ms | EXPRESS_IXSCAN, 0.38 ms | 50,048 → 1 |

Breed counts examine **zero** documents after indexing: `breed` is in the index,
so `$group` is answered from index keys without touching the documents at all.

#### Why each index, and what it costs

**`rescue_filter_idx` — `{animal_type, sex_upon_outcome, breed, age_upon_outcome_in_weeks}`**

Serves all three rescue filters and every chart built on them. The key order
follows the equality-sort-range rule: equality fields (`animal_type`,
`sex_upon_outcome`) first, the bounded `$in` on `breed` next, and the range on
age last. A range field placed earlier would stop the index narrowing anything
after it. One index covers all three categories rather than needing three.

*Cost:* four keys per document — the largest of the four on disk and the most
per-insert work. Justified because this is the dashboard's primary interaction
path, and shelter data is bulk-loaded once and then queried repeatedly.

**`location_2dsphere_idx` — 2dsphere on `location`**

Serves map viewport and proximity queries. A 2dsphere index is the only way to
answer `$geoWithin` and `$near` without scanning; without it, every pan of the
map re-scans the collection. This required adding a GeoJSON `location` field
derived from `location_lat`/`location_long`, since 2dsphere cannot index a loose
pair of numbers.

*Cost:* geospatial entries are more expensive to compute and maintain than scalar
keys, and the GeoJSON field duplicates data already stored, so it costs storage
twice. Accepted: the map is a required dashboard component and the duplication is
a small fixed per-document overhead.

**`name_text_idx` — text index on `name`**

Serves the search box. A text index is the only index type `$text` can use.

*Cost:* the highest per-document write cost of the four, because every name is
tokenised on write. MongoDB also permits only **one** text index per collection,
so this spends that single slot on `name`. If another field ever needed searching
it would have to join this index rather than get its own.

**`animal_id_unique_idx` — unique on `animal_id`**

Serves single-record lookups and enforces identity. The baseline would silently
insert a duplicate; now the database refuses it.

*Cost:* one key per document plus a uniqueness check per insert — the cheapest of
the four, and the constraint is worth more than the write cost.

#### The cost side, measured

Indexes are a trade, so the write side was measured too, not just asserted:

| Measure | Without indexes | With indexes |
| --- | --- | --- |
| Bulk insert of 5,000 documents | 55.0 ms | 134.9 ms (**2.45× slower**) |
| Total index size | 0.55 MB | 3.35 MB (**+2.8 MB**) |

Reads got 10–55× faster and writes got about 2.5× slower. That is the right trade
for this application: the data is loaded in bulk occasionally and queried on every
click.

### 3. Security

**NoSQL injection prevention.** The baseline passed whatever dict it was handed
straight to pymongo. If a value reaching a callback were ever a dict, MongoDB
would read it as an operator document — a `name` of `{"$ne": None}` matches every
record, and a `$where` key runs server-side JavaScript. No string quote is
required; only a dict surviving to the query.

`grazioso/validation.py` enforces:

- an **allowlist** of filterable and sortable fields — nothing else can be queried,
- **type coercion** to the declared type, so an operator document cannot be
  smuggled in as a value (`bool` is rejected for numbers, since `True` would
  otherwise match `1`),
- **rejection of any key** starting with `$` or containing `.`, at every nesting
  depth, including inside lists,
- **regex escaping and anchoring** on search input, so `.*` searches for a literal
  `.*` and `(a+)+$` cannot pin the server in a backtracking loop,
- **caps** on string length, list length, and result limit.

`update({})` and `delete({})` are refused outright — the baseline would have
happily rewritten or emptied the collection.

**Least privilege.** `tools/provision_db_user.py` creates a custom role granting
`find` and nothing else on exactly one collection, plus a separate admin account
for seeding and index builds:

| Account | Privileges | Used by |
| --- | --- | --- |
| `grazioso_app` | `find` on `AAC.animals` only | the dashboard |
| `grazioso_admin` | `readWrite` + `dbAdmin` on `AAC` only | seeding, index builds |

A built-in `read` role would also permit listing and reading every collection in
the database; the custom role is deliberately narrower. Neither account has any
privilege outside the one application database — while writing this, the
benchmark script failed with `not authorized on AAC_BENCH` when run as
`grazioso_admin`, which is the boundary working as intended.

Verified in `tests/test_security.py`: as `grazioso_app`, every read succeeds and
create, update, delete, index creation, and dropping the collection are all
refused by the server.

**Credential handling.** No credential appears anywhere in the repository. All
connection settings come from environment variables; the password field is
excluded from `repr()`, masked in `safe_uri()`, and never logged. Credentials are
percent-escaped when building the URI, because an unescaped `@` or `/` in a
password would split the URI and could redirect the driver to a different host.
`.env` is gitignored from the first commit.

**Connection pooling and real errors.** The baseline built a `MongoClient` with no
options inside `__init__`, so every instance opened its own pool with driver
defaults and no timeouts — a callback running while MongoDB was down would hang
for 30 seconds. Now one client is shared with explicit pool sizes, timeouts, and
`retryWrites`/`retryReads`. Bare `except`/`print` was replaced with typed
exceptions (`ConfigurationError`, `ValidationError`, `RepositoryError`) so
failures surface instead of returning `0` and looking like an empty result.

### 4. Separation of concerns

`grazioso/` imports no Dash. `app/dashboard.py` imports no pymongo, builds no
query documents, and holds no breed lists — the rescue rules live entirely in the
data layer. `tests/test_layering.py` parses the source and fails if that stops
being true.

---

## Testing

```bash
python -m pytest
```

```
166 passed
```

| File | Tests | Covers |
| --- | --- | --- |
| `test_validation.py` | 54 | injection payloads, type coercion, regex safety, GeoJSON validation |
| `test_aggregation.py` | 40 | rescue categories, analytics, search, parity with the baseline |
| `test_layering.py` | 26 | layer separation, credential handling, pooling, config |
| `test_indexes.py` | 18 | index shape, idempotency, actual index usage via `explain()` |
| `test_crud.py` | 14 | round-trips, guard rails, uniqueness |
| `test_security.py` | 14 | least-privilege enforcement (skipped without credentials) |

Tests run against their own database, which is dropped afterwards.

---

## Notes on the search box

MongoDB's `$text` matches whole words, so searching "Mar" would not find
"Marina". The data layer tries the indexed text search first and falls back to an
anchored, escaped prefix regex only when it returns nothing. The common case stays
index-served; the fallback is an unindexed scan bounded by `$limit`. That
trade-off is deliberate and is documented in `grazioso/queries.py`.

---

## Data shape

Austin Animal Center Outcomes fields: `rec_num`, `age_upon_outcome`, `animal_id`,
`animal_type`, `breed`, `color`, `date_of_birth`, `datetime`, `monthyear`, `name`,
`outcome_subtype`, `outcome_type`, `sex_upon_outcome`, `location_lat`,
`location_long`, `age_upon_outcome_in_weeks`, plus the added GeoJSON `location`.

Rescue training categories:

| Category | Breeds | Sex | Age (weeks) |
| --- | --- | --- | --- |
| Water Rescue | Labrador Retriever Mix, Chesapeake Bay Retriever, Newfoundland | Intact Female | 26–156 |
| Mountain / Wilderness | German Shepherd, Alaskan Malamute, Old English Sheepdog, Siberian Husky, Rottweiler | Intact Male | 26–156 |
| Disaster / Individual Tracking | Doberman Pinscher, German Shepherd, Golden Retriever, Bloodhound, Rottweiler | Intact Male | 20–300 |

German Shepherd and Rottweiler appear in two categories, so the disaster filter
legitimately overlaps the mountain one.

---

## Original CS 340 reflection

Kept from the original submission, unchanged.

Writing programs that are maintainable, readable, and adaptable means keeping the code organized and easy to understand. In my CRUD Python module, I made sure each function had one clear purpose, used good names, and handled errors. This made it simple to connect the module to the dashboard widgets in Project Two because all the database work was in one place. The advantage of working this way was that the same module could be reused in different parts of the project, and if I needed to change something, I only had to fix it once. In the future, I could reuse this CRUD module for other dashboards, reports, or even as part of a larger application.

When I approach a problem as a computer scientist, I try to break it down into smaller steps and focus on what the client really needs. For the Grazioso Salvare project, I looked at the database and dashboard requirements, then built the data functions first so the dashboard would have something reliable to connect to. This was different from other assignments because I wasn’t just writing code to get an answer—I was thinking about how someone else would actually use it. In the future, I would use the same strategy of starting with the data and building simple, reusable parts that can grow with the project.

Computer scientists build systems that make it easier for companies to manage and use information. This matters because good tools save time, reduce mistakes, and help people make better decisions. For a company like Grazioso Salvare, the project helps them quickly find and train the right dogs for rescue work. My work gives them a way to see their data clearly and use it to do their job better.
