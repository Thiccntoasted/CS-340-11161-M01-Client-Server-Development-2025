# Enhancement Plan — Grazioso Salvare (CS 499 Category Three: Databases)

Artifact: CS 340 Client/Server Development project. The repo currently holds only a
README, so this plan has two phases: rebuild a faithful, deliberately naive baseline
to serve as the "before," then enhance it on a branch.

## Environment (verified before planning)

| Thing | Status |
| --- | --- |
| Python | 3.12.0 at `C:\Users\chris\AppData\Local\Programs\Python\Python312\python.exe` |
| Packages | none of pymongo/dash/plotly/pandas installed yet — will use a project `.venv` |
| MongoDB | Server 8.3.4, running as a Windows service on `localhost:27017` |
| Mongo auth | **not enabled**; zero users defined |
| Existing DBs | `admin`, `config`, `local`, `travlr` (unrelated project — will not be touched) |
| `explain()` | confirmed working, returns `queryPlanner` + `executionStats` |
| Docker / mongosh | not installed (not needed) |

No MongoDB Atlas access is required. Everything runs against the local server.

## Two open questions (see the questions I'm asking alongside this plan)

1. **How to demonstrate the least-privilege user.** Auth is off on your local mongod,
   and turning it on would also lock your unrelated `travlr` database. Options are in
   the question prompt; my recommendation is a second, isolated `mongod` on port 27018
   with auth on and its own data directory, so nothing about your main server changes.
2. **Commit author name.** Your global `user.name` is `ToastedDevelopment` (with a
   trailing space), but both existing commits are authored `Christopher Harris`. I'll
   use whichever you pick and won't change your global config.

Nothing in the plan below is blocked on these — they only affect one script and the
commit trailer, and I'll do them in the order you pick.

---

## Phase 0 — Build the baseline ("original")

Goal: a clean, working, deliberately simple Grazioso Salvare project. It must run, and
it must contain the exact weaknesses that Phase 1 fixes, so the before/after is real.

### Files added

| File | Purpose |
| --- | --- |
| `.gitignore` | Python, venv, `.env`, secrets |
| `requirements.txt` | pymongo, dash, plotly, pandas, dash-leaflet |
| `animal_shelter.py` | `AnimalShelter` class: `create`, `read`, `update`, `delete` |
| `seed_data.py` | Inserts 48 made-up animal records; no real dataset or credentials |
| `dashboard.py` | Dash app: data table, breed pie chart, dash-leaflet map, filter radios |
| `README.md` | Baseline run instructions (rewritten fully in Phase 1) |

### Deliberate baseline weaknesses (the "before")

These are intentional and will be called out in the README:

- Connection string, database name, username and password hardcoded in
  `animal_shelter.py` — no environment variables.
- `read()` pulls records into Python; the three rescue-type filters are applied with
  in-memory list comprehensions and `pandas` filtering, not by the database.
- Breed breakdown chart is computed by counting rows in a pandas DataFrame.
- No indexes at all — every query is a collection scan.
- Query documents are built by interpolating whatever the callback hands over, with no
  validation — an injectable shape.
- Error handling is a bare `except` that prints, or nothing at all.
- The Dash callbacks talk to pymongo directly in places; data access and UI are mixed.

### Data shape (Austin Animal Center Outcomes)

`rec_num`, `age_upon_outcome`, `animal_id`, `animal_type`, `breed`, `color`,
`date_of_birth`, `datetime`, `monthyear`, `name`, `outcome_subtype`, `outcome_type`,
`sex_upon_outcome`, `location_lat`, `location_long`, `age_upon_outcome_in_weeks`.

Rescue-training categories use the standard Grazioso specification:

| Category | Breeds | Sex | Age (weeks) |
| --- | --- | --- | --- |
| Water Rescue | Labrador Retriever Mix, Chesapeake Bay Retriever, Newfoundland | Intact Female | 26–156 |
| Mountain / Wilderness | German Shepherd, Alaskan Malamute, Old English Sheepdog, Siberian Husky, Rottweiler | Intact Male | 26–156 |
| Disaster / Individual Tracking | Doberman Pinscher, German Shepherd, Golden Retriever, Bloodhound, Rottweiler | Intact Male | 20–300 |

The 48 seed records will be built so every category returns a non-empty result and
some records match none, so "Reset" is visibly different.

### Verification

- `python seed_data.py` reports 48 inserted; a direct count confirms it.
- A short throwaway script exercises create / read / update / delete and prints results.
- `python dashboard.py` starts; I'll hit the local URL and confirm HTTP 200 plus the
  presence of the table, chart, and map components in the served layout.
- Each radio option returns the expected non-zero row count.

### Commits (Phase 0, on `main`)

1. `Add gitignore and requirements`
2. `Add AnimalShelter CRUD module`
3. `Add sample data seed script`
4. `Add Grazioso dashboard`
5. `Copy baseline into original folder`  ← verbatim copy, frozen from here on

---

## Phase 1 — Enhancements (branch `enhancement-three-databases`)

The root of the repo becomes the enhanced project. `original/` is never touched again.

### Target structure

```
original/                  frozen baseline
grazioso/                  data-access package (no Dash imports anywhere)
  config.py                env-var loading + startup validation
  db.py                    MongoClient factory: pooling, timeouts, retries
  errors.py                typed exceptions
  validation.py            input sanitization / NoSQL injection prevention
  queries.py               rescue-category definitions -> pipeline stages
  animal_shelter.py        hardened CRUD + aggregation methods
  indexes.py               index specs + ensure_indexes()
app/dashboard.py           Dash UI only; calls grazioso, never pymongo
tools/seed_data.py         seed w/ --count, builds GeoJSON location field
tools/benchmark_explain.py before/after explain() capture
tools/provision_db_user.py least-privilege user creation
tests/                     pytest suite
docs/EXPLAIN_RESULTS.md    pasted before/after explain output
.env.example               no real values
```

### 1. Server-side aggregation

- Each rescue category becomes a `$match` document built from a whitelisted, immutable
  spec in `queries.py` — the database does the filtering, Python does none.
- `read()` and a new `aggregate()` replace the in-memory filtering entirely.
- Analytics view built on `$match → $group → $sort → $project`:
  - counts by breed (top N) for the breed chart,
  - counts by outcome_type,
  - a combined summary (total, distinct breeds, mean age) via `$facet`.
- The Dash breed chart is fed by the aggregation result, not by counting DataFrame rows.

**Verification:** a test asserts the aggregation result for each category equals the
baseline's in-memory result over the same seed data — same answers, computed in the DB.

### 2. Indexing and query performance

Three indexes, each tied to a specific query, each with its cost stated:

| Index | Serves | Why this shape | Cost |
| --- | --- | --- | --- |
| `{animal_type:1, breed:1, sex_upon_outcome:1, age_upon_outcome_in_weeks:1}` | the three rescue filters | ESR order: equality on type/sex, `$in` on breed, range on age last | ~4 index entries of write amplification per insert; largest of the three on disk |
| `2dsphere` on `location` | map viewport / proximity queries | GeoJSON Point added at seed from `location_lat`/`location_long` | geo indexes are comparatively expensive to build and update |
| text index on `name` | name search box | only usable index type for `$text`; one text index per collection | tokenizes every name on write; largest per-document overhead |

- `tools/benchmark_explain.py` seeds a **separate** benchmark database (default 50,000
  synthetic docs — a few dozen wouldn't show a real delta), runs each query with
  `explain("executionStats")` with indexes dropped, creates the indexes, re-runs, and
  writes both to `docs/EXPLAIN_RESULTS.md`.
- Recorded per query: winning plan stage (COLLSCAN vs IXSCAN), `totalDocsExamined`,
  `totalKeysExamined`, `nReturned`, `executionTimeMillis`.
- I'll also record the write-side cost (insert throughput with and without the indexes)
  so the trade-off is measured, not asserted.

### 3. Hardened data-access layer

- **Injection prevention** (`validation.py`): reject any dict key beginning with `$` or
  containing `.` at any nesting depth; coerce and bound user-supplied values to declared
  types; a strict allowlist of filterable fields and sort keys; escape `$regex` input;
  cap `limit`. Callback input never reaches a query document unvalidated.
- **Credentials**: `config.py` reads `MONGO_URI` / `MONGO_USER` / `MONGO_PASSWORD` /
  `MONGO_DB` / `MONGO_AUTH_SOURCE` from the environment, fails fast with a clear message
  if missing, and never logs the password. `.env.example` holds placeholders only. `.env`
  is gitignored. Nothing real is ever committed.
- **Least privilege**: `tools/provision_db_user.py` creates a custom role granting only
  `find` on the collection for the dashboard user (plus a separate seed/admin user that
  has write) — the dashboard cannot drop or modify data. Exact approach depends on your
  answer to question 1.
- **Pooling and errors**: `maxPoolSize` / `minPoolSize` / timeouts / `retryWrites` on the
  client, a single shared client (not one per call), and typed exceptions replacing the
  bare excepts so failures surface instead of printing.
- **Separation**: `grazioso/` imports no Dash; `app/dashboard.py` imports no pymongo.
  A test asserts this by inspecting module imports.

### Tests (`pytest`)

| File | Covers |
| --- | --- |
| `test_validation.py` | `$`-operator injection, dotted keys, nested payloads, type coercion, limit caps, regex escaping |
| `test_crud.py` | create/read/update/delete round-trip, error paths, bad input rejected |
| `test_aggregation.py` | each rescue category, breed counts, outcome counts, parity with the baseline's Python filtering |
| `test_indexes.py` | `ensure_indexes()` is idempotent; each target query's winning plan is an `IXSCAN` and uses the intended index |
| `test_layering.py` | no pymongo in the dashboard module, no Dash in the data layer |

Tests run against a throwaway database that is dropped afterward — never your `travlr` db.

### Commits (Phase 1, on `enhancement-three-databases`)

1. `Add env config and connection module`
2. `Add input validation for query filters`
3. `Move rescue filters into aggregation pipelines`
4. `Add breed and outcome analytics aggregations`
5. `Add index definitions and setup script`
6. `Add explain benchmark script`
7. `Rebuild dashboard on the new data layer`
8. `Add tests for CRUD, validation, and aggregation`
9. `Add env example and least-privilege user script`
10. `Add explain results`
11. `Update README with enhancement writeup`

---

## What I'll show you at the end

- Baseline running, then enhanced app running, both on the sample data.
- Full pytest output.
- Before/after `explain()` for all three indexed queries, pasted in the summary and
  saved in `docs/EXPLAIN_RESULTS.md`.
- Measured write cost of the indexes.
- A README covering every enhancement, each index and its justification, the security
  changes, the environment variables, and the exact setup/seed/test/run commands.

## Ground rules I'm holding to

- Commits use your identity only. No co-author trailer, no tool attribution, no mention
  of any AI in commit messages, code comments, or docs.
- Short, present-tense commit summaries in your voice.
- Push only to your remote; I'll ask before any force-push or delete.
- No secrets committed, ever. `.env` gitignored from the first commit.
- If anything forces a change to this plan, I stop and tell you first.
