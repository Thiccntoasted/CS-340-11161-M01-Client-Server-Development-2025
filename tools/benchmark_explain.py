"""Capture explain() output before and after the indexes exist.

Run against a separate benchmark database, not the dashboard's data, and with
enough documents that the difference is a real measurement rather than noise --
at 48 documents MongoDB scans the whole collection in well under a millisecond
either way, so a small sample would prove nothing.

The write cost is measured too. An index is a trade: faster reads paid for with
slower writes and more storage. Reporting only the read side would be dishonest.

Usage:
    python -m tools.benchmark_explain
    python -m tools.benchmark_explain --count 100000 --output docs/EXPLAIN_RESULTS.md
"""

import argparse
import dataclasses
import json
import sys
import time

from grazioso import queries
from grazioso.animal_shelter import AnimalShelter
from grazioso.config import load_settings
from grazioso.db import get_client, verify_connection
from grazioso.errors import GraziosoError
from grazioso.indexes import GEO_FIELD, describe_indexes, ensure_indexes
from tools.seed_data import sample_documents, synthetic_documents

DEFAULT_COUNT = 50000
DEFAULT_DATABASE = "AAC_BENCH"
REPEATS = 5

# A zoomed-in map viewport, not the whole city. This matters: the synthetic data
# is spread across the full Austin bounding box, so a box covering everything
# would force the index to return every document and the geospatial index would
# look useless. A real user pans and zooms into a neighbourhood, which is what
# this box represents - roughly 3% of the seeded area.
VIEWPORT_BOX = {
    "type": "Polygon",
    "coordinates": [[
        [-97.80, 30.25], [-97.72, 30.25], [-97.72, 30.32],
        [-97.80, 30.32], [-97.80, 30.25],
    ]],
}


def geo_query():
    return {GEO_FIELD: {"$geoWithin": {"$geometry": VIEWPORT_BOX}}}


def text_query():
    return {"$text": {"$search": "Bailey"}}


def build_cases():
    """The queries being measured, each tied to one of the indexes."""
    return [
        {
            "key": "water_rescue",
            "title": "Water rescue filter",
            "index": "rescue_filter_idx",
            "kind": "pipeline",
            "payload": queries.records_pipeline("water", limit=1000),
        },
        {
            "key": "mountain_rescue",
            "title": "Mountain / wilderness filter",
            "index": "rescue_filter_idx",
            "kind": "pipeline",
            "payload": queries.records_pipeline("mountain", limit=1000),
        },
        {
            "key": "disaster_rescue",
            "title": "Disaster / tracking filter",
            "index": "rescue_filter_idx",
            "kind": "pipeline",
            "payload": queries.records_pipeline("disaster", limit=1000),
        },
        {
            "key": "breed_counts",
            "title": "Breed counts for water rescue ($group)",
            "index": "rescue_filter_idx",
            "kind": "pipeline",
            "payload": queries.breed_counts_pipeline("water"),
        },
        {
            "key": "geo_within",
            "title": "Map viewport ($geoWithin)",
            "index": "location_2dsphere_idx",
            "kind": "find",
            "payload": geo_query(),
        },
        {
            "key": "name_text",
            "title": "Name search ($text)",
            "index": "name_text_idx",
            "kind": "find",
            "payload": text_query(),
        },
        {
            "key": "animal_id",
            "title": "Single record by animal_id",
            "index": "animal_id_unique_idx",
            "kind": "find",
            "payload": {"animal_id": "A700007"},
        },
    ]


# ----------------------------------------------------------------------
# explain plumbing
# ----------------------------------------------------------------------

def _first_stage(node, wanted):
    """Walk a plan tree looking for a stage name."""
    if isinstance(node, dict):
        if node.get("stage") in wanted:
            return node
        for value in node.values():
            found = _first_stage(value, wanted)
            if found:
                return found
    elif isinstance(node, list):
        for item in node:
            found = _first_stage(item, wanted)
            if found:
                return found
    return None


# MongoDB 8 added "express" plans: a fast path for simple equality on a unique
# index that skips the usual IXSCAN/FETCH pair. It still uses the index, so it
# has to be recognised or an indexed lookup looks like an unplanned query.
INDEXED_STAGES = {"IXSCAN", "EXPRESS_IXSCAN", "EXPRESS_CLUSTERED_IXSCAN",
                  "DISTINCT_SCAN", "COUNT_SCAN", "TEXT", "TEXT_MATCH",
                  "GEO_NEAR_2DSPHERE", "IDHACK"}
SCAN_STAGES = INDEXED_STAGES | {"COLLSCAN", "FETCH"}


def summarise_explain(explain):
    """Pull the numbers that matter out of an explain document."""
    stats = explain.get("executionStats")
    if stats is None and "stages" in explain:
        first = explain["stages"][0]
        stats = first.get("$cursor", {}).get("executionStats")
    if stats is None:
        # Aggregations sometimes report under a different shape.
        stats = _find_key(explain, "executionStats") or {}

    query_planner = explain.get("queryPlanner") or _find_key(explain, "queryPlanner") or {}
    winning = query_planner.get("winningPlan", {})

    scan = (_first_stage(winning, {"COLLSCAN"})
            or _first_stage(winning, INDEXED_STAGES)
            or _first_stage(winning, SCAN_STAGES)
            or {})

    index_name = scan.get("indexName")
    if index_name is None:
        nested = _first_stage(winning, INDEXED_STAGES)
        if nested:
            index_name = nested.get("indexName")

    return {
        "stage": scan.get("stage", "unknown"),
        "index_name": index_name or "(none - collection scan)",
        "n_returned": stats.get("nReturned"),
        "docs_examined": stats.get("totalDocsExamined"),
        "keys_examined": stats.get("totalKeysExamined"),
        "execution_ms": stats.get("executionTimeMillis"),
    }


def _find_key(node, key):
    if isinstance(node, dict):
        if key in node:
            return node[key]
        for value in node.values():
            found = _find_key(value, key)
            if found is not None:
                return found
    elif isinstance(node, list):
        for item in node:
            found = _find_key(item, key)
            if found is not None:
                return found
    return None


def run_case(shelter, case):
    """Explain a case and also time it, taking the best of several runs."""
    if case["kind"] == "pipeline":
        explain = shelter.explain_pipeline(case["payload"])
        run = lambda: list(shelter.collection.aggregate(case["payload"]))
    else:
        explain = shelter.explain_find(case["payload"])
        run = lambda: list(shelter.collection.find(case["payload"]))

    timings = []
    for _ in range(REPEATS):
        started = time.perf_counter()
        rows = run()
        timings.append((time.perf_counter() - started) * 1000.0)

    summary = summarise_explain(explain)
    summary["wall_ms_best"] = round(min(timings), 2)
    summary["wall_ms_median"] = round(sorted(timings)[len(timings) // 2], 2)
    summary["rows"] = len(rows)
    return summary


def measure_write_cost(collection, documents):
    """Time a bulk insert so the write-side cost of the indexes is measured."""
    started = time.perf_counter()
    collection.insert_many(documents, ordered=False)
    elapsed = (time.perf_counter() - started) * 1000.0
    ids = [d["animal_id"] for d in documents]
    collection.delete_many({"animal_id": {"$in": ids}})
    return round(elapsed, 1)


def storage_stats(database, collection_name):
    stats = database.command("collStats", collection_name)
    return {
        "documents": stats.get("count", 0),
        "data_mb": round(stats.get("size", 0) / (1024 * 1024), 2),
        "index_mb": round(stats.get("totalIndexSize", 0) / (1024 * 1024), 2),
        "index_sizes": {
            name: round(size / 1024, 1)
            for name, size in (stats.get("indexSizes") or {}).items()
        },
    }


# ----------------------------------------------------------------------
# report
# ----------------------------------------------------------------------

def ratio(before, after):
    if not after or not before:
        return "n/a"
    if after == 0:
        return "n/a"
    return "%.1fx" % (before / after)


def render_report(count, before, after, cases, write_before, write_after,
                  storage_before, storage_after):
    lines = []
    add = lines.append

    add("# Index performance: before and after")
    add("")
    add("Generated by `python -m tools.benchmark_explain`. Every number below is "
        "`explain(\"executionStats\")` output from a real run against a benchmark "
        "database of **%s documents**, not an estimate." % f"{count:,}")
    add("")
    add("The benchmark uses its own database so the dashboard's data is untouched. "
        "The sample dataset the dashboard actually ships with is only 48 documents, "
        "which MongoDB scans in under a millisecond either way - too small to show a "
        "difference, which is why the measurement is taken at scale.")
    add("")

    add("## Summary")
    add("")
    add("| Query | Index | Stage before | Stage after | Docs examined before | Docs examined after | Reduction |")
    add("|---|---|---|---|---|---|---|")
    for case in cases:
        b = before[case["key"]]
        a = after[case["key"]]
        add("| %s | `%s` | %s | %s | %s | %s | %s |" % (
            case["title"], case["index"], b["stage"], a["stage"],
            f"{b['docs_examined']:,}" if b["docs_examined"] is not None else "?",
            f"{a['docs_examined']:,}" if a["docs_examined"] is not None else "?",
            ratio(b["docs_examined"], a["docs_examined"]),
        ))
    add("")

    add("## Read timings")
    add("")
    add("| Query | Best wall time before | Best wall time after | Speedup |")
    add("|---|---|---|---|")
    for case in cases:
        b = before[case["key"]]
        a = after[case["key"]]
        add("| %s | %s ms | %s ms | %s |" % (
            case["title"], b["wall_ms_best"], a["wall_ms_best"],
            ratio(b["wall_ms_best"], a["wall_ms_best"]),
        ))
    add("")

    add("## The cost side of the trade")
    add("")
    add("| Measure | Without indexes | With indexes | Change |")
    add("|---|---|---|---|")
    add("| Bulk insert of 5,000 documents | %s ms | %s ms | %s slower |" % (
        write_before, write_after,
        "%.2fx" % (write_after / write_before) if write_before else "n/a"))
    add("| Data size | %s MB | %s MB | unchanged |" % (
        storage_before["data_mb"], storage_after["data_mb"]))
    add("| Total index size | %s MB | %s MB | +%s MB |" % (
        storage_before["index_mb"], storage_after["index_mb"],
        round(storage_after["index_mb"] - storage_before["index_mb"], 2)))
    add("")
    add("Per-index storage (KB):")
    add("")
    add("| Index | Size |")
    add("|---|---|")
    for name, size in sorted(storage_after["index_sizes"].items()):
        add("| `%s` | %s KB |" % (name, f"{size:,.1f}"))
    add("")

    add("## Why each index exists")
    add("")
    for spec in describe_indexes():
        keys = ", ".join("%s: %s" % (f, d) for f, d in spec["keys"])
        add("### `%s`" % spec["name"])
        add("")
        add("- **Keys:** `{%s}`" % keys)
        add("- **Serves:** %s" % spec["serves"])
        add("- **Why this shape:** %s" % spec["justification"])
        add("- **What it costs:** %s" % spec["cost"])
        add("")

    add("## Raw explain output")
    add("")
    for case in cases:
        add("### %s" % case["title"])
        add("")
        add("Before (no indexes):")
        add("")
        add("```json")
        add(json.dumps(before[case["key"]], indent=2))
        add("```")
        add("")
        add("After (indexes created):")
        add("")
        add("```json")
        add(json.dumps(after[case["key"]], indent=2))
        add("```")
        add("")

    return "\n".join(lines)


def main(argv=None):
    parser = argparse.ArgumentParser(description="Measure the effect of the indexes.")
    parser.add_argument("--count", type=int, default=DEFAULT_COUNT)
    parser.add_argument("--database", default=DEFAULT_DATABASE)
    parser.add_argument("--output", default="docs/EXPLAIN_RESULTS.md")
    parser.add_argument("--keep", action="store_true",
                        help="leave the benchmark database in place afterwards")
    args = parser.parse_args(argv)

    settings = dataclasses.replace(load_settings(), database=args.database)
    client = get_client(settings)
    verify_connection(client, settings)
    database = client[settings.database]
    collection = database[settings.collection]

    print("Benchmark database: %s" % settings.describe())
    print("Loading %s documents..." % f"{args.count:,}")
    collection.drop()
    documents = sample_documents() + synthetic_documents(args.count, 100000)
    for start in range(0, len(documents), 5000):
        collection.insert_many(documents[start:start + 5000], ordered=False)
    print("Loaded %s documents" % f"{collection.count_documents({}):,}")

    shelter = AnimalShelter(settings=settings, client=client, verify=False)
    cases = build_cases()

    # ---- before ----
    print()
    print("Measuring WITHOUT indexes...")
    write_sample = synthetic_documents(5000, 900000)
    write_before = measure_write_cost(collection, write_sample)
    storage_before = storage_stats(database, collection.name)

    before = {}
    for case in cases:
        if case["key"] == "name_text":
            # $text simply cannot run without a text index; MongoDB errors rather
            # than falling back to a scan. That is itself the "before" result.
            before[case["key"]] = {
                "stage": "ERROR", "index_name": "(none)",
                "n_returned": None, "docs_examined": None, "keys_examined": None,
                "execution_ms": None, "wall_ms_best": None, "wall_ms_median": None,
                "rows": None,
                "note": "$text requires a text index; the query is rejected outright "
                        "without one, so there is no unindexed plan to compare.",
            }
            print("  %-36s not possible without the index" % case["title"])
            continue
        if case["key"] == "geo_within":
            # $geoWithin does work without a 2dsphere index, as a collection scan.
            pass
        result = run_case(shelter, case)
        before[case["key"]] = result
        print("  %-36s %-9s docs=%s  %sms" % (
            case["title"], result["stage"],
            f"{result['docs_examined']:,}" if result["docs_examined"] is not None else "?",
            result["wall_ms_best"]))

    # ---- after ----
    print()
    print("Creating indexes...")
    started = time.perf_counter()
    ensure_indexes(collection, verbose=True)
    print("Index build took %.1f ms" % ((time.perf_counter() - started) * 1000.0))

    print()
    print("Measuring WITH indexes...")
    write_after = measure_write_cost(collection, write_sample)
    storage_after = storage_stats(database, collection.name)

    after = {}
    for case in cases:
        result = run_case(shelter, case)
        after[case["key"]] = result
        print("  %-36s %-9s docs=%s  %sms  index=%s" % (
            case["title"], result["stage"],
            f"{result['docs_examined']:,}" if result["docs_examined"] is not None else "?",
            result["wall_ms_best"], result["index_name"]))

    print()
    print("Write cost: %s ms without indexes -> %s ms with indexes (5,000 inserts)"
          % (write_before, write_after))
    print("Index storage: %s MB across %d indexes"
          % (storage_after["index_mb"], len(storage_after["index_sizes"])))

    report = render_report(collection.count_documents({}), before, after, cases,
                           write_before, write_after, storage_before, storage_after)

    import os
    os.makedirs(os.path.dirname(args.output) or ".", exist_ok=True)
    with open(args.output, "w", encoding="utf-8") as handle:
        handle.write(report)
    print()
    print("Wrote %s" % args.output)

    if not args.keep:
        client.drop_database(settings.database)
        print("Dropped benchmark database %s" % settings.database)
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except GraziosoError as exc:
        print("Benchmark failed: %s" % exc, file=sys.stderr)
        sys.exit(1)
