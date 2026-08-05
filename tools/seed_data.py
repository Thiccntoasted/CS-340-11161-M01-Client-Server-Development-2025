"""Load sample animal records and create the indexes.

Two differences from the baseline seed script:

  * every record gets a GeoJSON `location` field derived from location_lat and
    location_long, because a 2dsphere index cannot be built on a loose pair of
    numbers,
  * indexes are created after the load rather than before, which is the cheaper
    order: building an index once over a finished collection beats maintaining
    it across every insert.

Usage:
    python -m tools.seed_data                  # the 48 sample records
    python -m tools.seed_data --count 50000    # synthetic data for benchmarking
    python -m tools.seed_data --database BENCH --count 50000 --no-indexes
"""

import argparse
import dataclasses
import datetime
import random
import sys

from grazioso.config import load_settings
from grazioso.db import get_client, verify_connection
from grazioso.errors import GraziosoError
from grazioso.indexes import GEO_FIELD, ensure_indexes

# Fixed reference date and seed so every run produces identical data.
REFERENCE_DATE = datetime.datetime(2024, 6, 1, 9, 0, 0)
RANDOM_SEED = 340

# name, animal_type, breed, color, sex_upon_outcome, age_weeks,
# outcome_type, outcome_subtype, location_lat, location_long
SAMPLE_ANIMALS = [
    # --- Water rescue candidates (Intact Female, 26-156 weeks) ---
    ("Marina", "Dog", "Labrador Retriever Mix", "Black/White", "Intact Female", 52,
     "Adoption", "", 30.5215, -97.6899),
    ("Tide", "Dog", "Labrador Retriever Mix", "Chocolate", "Intact Female", 88,
     "Transfer", "Partner", 30.4512, -97.7431),
    ("Bay", "Dog", "Chesapeake Bay Retriever", "Brown", "Intact Female", 120,
     "Adoption", "", 30.6631, -97.6712),
    ("Coral", "Dog", "Chesapeake Bay Retriever", "Brown/White", "Intact Female", 34,
     "Return to Owner", "", 30.2672, -97.7431),
    ("Nessie", "Dog", "Newfoundland", "Black", "Intact Female", 145,
     "Adoption", "", 30.3812, -97.7219),
    ("Brook", "Dog", "Newfoundland", "Brown", "Intact Female", 66,
     "Transfer", "Partner", 30.4917, -97.8003),
    ("Delta", "Dog", "Labrador Retriever Mix", "Yellow", "Intact Female", 101,
     "Adoption", "", 30.3104, -97.6588),
    ("Reef", "Dog", "Newfoundland", "Black/Brown", "Intact Female", 27,
     "Adoption", "", 30.5502, -97.7788),
    ("Wave", "Dog", "Chesapeake Bay Retriever", "Tan", "Intact Female", 155,
     "Transfer", "SCRP", 30.2201, -97.7009),

    # --- Mountain / wilderness candidates (Intact Male, 26-156 weeks) ---
    ("Ridge", "Dog", "German Shepherd", "Black/Tan", "Intact Male", 78,
     "Adoption", "", 30.4423, -97.6301),
    ("Summit", "Dog", "Alaskan Malamute", "Gray/White", "Intact Male", 112,
     "Transfer", "Partner", 30.6015, -97.7522),
    ("Boulder", "Dog", "Old English Sheepdog", "Gray/White", "Intact Male", 49,
     "Adoption", "", 30.3388, -97.8114),
    ("Aspen", "Dog", "Siberian Husky", "White/Gray", "Intact Male", 133,
     "Return to Owner", "", 30.2895, -97.7003),
    ("Granite", "Dog", "Rottweiler", "Black/Tan", "Intact Male", 96,
     "Adoption", "", 30.5188, -97.6944),
    ("Cliff", "Dog", "Alaskan Malamute", "Sable", "Intact Male", 30,
     "Adoption", "", 30.4051, -97.7655),
    ("Timber", "Dog", "Siberian Husky", "Black/White", "Intact Male", 150,
     "Transfer", "Partner", 30.6244, -97.7188),
    ("Slate", "Dog", "Old English Sheepdog", "White", "Intact Male", 62,
     "Adoption", "", 30.2477, -97.7290),
    ("Cedar", "Dog", "German Shepherd", "Sable", "Intact Male", 41,
     "Adoption", "", 30.3699, -97.6822),

    # --- Disaster / tracking candidates (Intact Male, 20-300 weeks) ---
    ("Tracker", "Dog", "Bloodhound", "Red", "Intact Male", 210,
     "Adoption", "", 30.4788, -97.7411),
    ("Scout", "Dog", "Bloodhound", "Black/Tan", "Intact Male", 24,
     "Transfer", "Partner", 30.3011, -97.7844),
    ("Rubble", "Dog", "Doberman Pinscher", "Black/Rust", "Intact Male", 265,
     "Adoption", "", 30.5533, -97.6677),
    ("Beacon", "Dog", "Doberman Pinscher", "Red/Rust", "Intact Male", 22,
     "Adoption", "", 30.2350, -97.7501),
    ("Compass", "Dog", "Golden Retriever", "Golden", "Intact Male", 288,
     "Return to Owner", "", 30.6408, -97.7955),
    ("Sifter", "Dog", "Golden Retriever", "Cream", "Intact Male", 197,
     "Adoption", "", 30.4166, -97.7122),
    ("Rescue", "Dog", "Bloodhound", "Liver", "Intact Male", 172,
     "Transfer", "SCRP", 30.3522, -97.6455),
    ("Signal", "Dog", "Doberman Pinscher", "Blue", "Intact Male", 299,
     "Adoption", "", 30.5901, -97.8066),
    ("Locate", "Dog", "Golden Retriever", "Golden", "Intact Male", 21,
     "Adoption", "", 30.2744, -97.7377),

    # --- Dogs of the right breed but the wrong sex or age ---
    ("Splash", "Dog", "Newfoundland", "Black", "Neutered Male", 90,
     "Adoption", "", 30.4602, -97.7233),
    ("Misty", "Dog", "Labrador Retriever Mix", "Yellow", "Spayed Female", 70,
     "Adoption", "", 30.3255, -97.7690),
    ("Pebble", "Dog", "Siberian Husky", "Gray", "Intact Male", 12,
     "Transfer", "Partner", 30.5077, -97.6533),
    ("Frost", "Dog", "Alaskan Malamute", "White", "Intact Female", 84,
     "Adoption", "", 30.2988, -97.8121),
    ("Duke", "Dog", "Rottweiler", "Black/Tan", "Neutered Male", 140,
     "Return to Owner", "", 30.6122, -97.7044),
    ("Sadie", "Dog", "German Shepherd", "Black/Tan", "Spayed Female", 108,
     "Adoption", "", 30.3877, -97.7566),

    # --- Other dogs, no rescue category ---
    ("Biscuit", "Dog", "Beagle Mix", "Tricolor", "Neutered Male", 58,
     "Adoption", "", 30.2611, -97.7188),
    ("Nacho", "Dog", "Chihuahua Shorthair", "Tan", "Neutered Male", 33,
     "Adoption", "", 30.4400, -97.6900),
    ("Pixel", "Dog", "Border Collie Mix", "Black/White", "Spayed Female", 75,
     "Transfer", "Partner", 30.5344, -97.7811),
    ("Bruno", "Dog", "Boxer Mix", "Brindle", "Intact Male", 160,
     "Euthanasia", "Suffering", 30.3166, -97.6744),
    ("Waffles", "Dog", "Dachshund", "Red", "Spayed Female", 220,
     "Adoption", "", 30.4855, -97.7355),
    ("Gus", "Dog", "Pit Bull Mix", "Blue/White", "Neutered Male", 47,
     "Adoption", "", 30.2299, -97.7622),
    ("Olive", "Dog", "Australian Shepherd", "Merle", "Spayed Female", 129,
     "Return to Owner", "", 30.5688, -97.6988),
    ("Rufus", "Dog", "Basset Hound", "Tricolor", "Neutered Male", 190,
     "Adoption", "", 30.3444, -97.7900),
    ("Poppy", "Dog", "Corgi Mix", "Red/White", "Spayed Female", 86,
     "Adoption", "", 30.4633, -97.7288),

    # --- Cats, so animal_type actually filters something ---
    ("Whiskers", "Cat", "Domestic Shorthair Mix", "Orange Tabby", "Neutered Male", 64,
     "Adoption", "", 30.2755, -97.7266),
    ("Luna", "Cat", "Siamese Mix", "Seal Point", "Spayed Female", 39,
     "Adoption", "", 30.4977, -97.7477),
    ("Shadow", "Cat", "Domestic Medium Hair", "Black", "Intact Male", 105,
     "Transfer", "Partner", 30.3600, -97.6611),
    ("Mittens", "Cat", "Domestic Shorthair Mix", "Calico", "Spayed Female", 18,
     "Adoption", "", 30.5811, -97.7733),
    ("Jasper", "Cat", "Maine Coon Mix", "Brown Tabby", "Neutered Male", 152,
     "Return to Owner", "", 30.2422, -97.7055),
    ("Clover", "Cat", "Domestic Longhair", "Gray", "Intact Female", 71,
     "Adoption", "", 30.4288, -97.8022),
]

# Used only when generating synthetic records for the benchmark.
FILLER_BREEDS = [
    "Beagle Mix", "Pit Bull Mix", "Chihuahua Shorthair", "Border Collie Mix",
    "Boxer Mix", "Dachshund", "Australian Shepherd", "Basset Hound", "Corgi Mix",
    "Great Dane", "Shih Tzu", "Poodle Mix", "Terrier Mix", "Catahoula Mix",
    "Labrador Retriever Mix", "German Shepherd", "Rottweiler", "Golden Retriever",
    "Siberian Husky", "Newfoundland", "Bloodhound", "Doberman Pinscher",
    "Alaskan Malamute", "Old English Sheepdog", "Chesapeake Bay Retriever",
]
FILLER_SEXES = ["Intact Male", "Intact Female", "Neutered Male", "Spayed Female"]
FILLER_OUTCOMES = ["Adoption", "Transfer", "Return to Owner", "Euthanasia", "Died"]
FILLER_COLORS = ["Black", "White", "Brown", "Tan", "Brindle", "Tricolor", "Gray"]
FILLER_NAMES = [
    "Bailey", "Charlie", "Daisy", "Finn", "Ginger", "Hazel", "Indy", "Jax",
    "Koda", "Lucy", "Maple", "Nova", "Otis", "Piper", "Quincy", "Rosie",
    "Sunny", "Tucker", "Ubi", "Violet", "Willow", "Xena", "Yuki", "Zeus",
]


def age_text(age_weeks):
    years = int(age_weeks) // 52
    if years >= 1:
        return "%d year%s" % (years, "" if years == 1 else "s")
    months = max(1, int(age_weeks) // 4)
    return "%d month%s" % (months, "" if months == 1 else "s")


def build_document(rec_num, name, animal_type, breed, color, sex, age_weeks,
                   outcome, subtype, lat, lon):
    """Build one document, including the GeoJSON field the 2dsphere index needs."""
    outcome_date = REFERENCE_DATE
    birth_date = outcome_date - datetime.timedelta(weeks=age_weeks)

    return {
        "rec_num": rec_num,
        "age_upon_outcome": age_text(age_weeks),
        "animal_id": "A%06d" % (700000 + rec_num),
        "animal_type": animal_type,
        "breed": breed,
        "color": color,
        "date_of_birth": birth_date.strftime("%Y-%m-%d"),
        "datetime": outcome_date.strftime("%Y-%m-%d %H:%M:%S"),
        "monthyear": outcome_date.strftime("%Y-%m-%dT%H:%M:%S"),
        "name": name,
        "outcome_subtype": subtype,
        "outcome_type": outcome,
        "sex_upon_outcome": sex,
        "location_lat": lat,
        "location_long": lon,
        # GeoJSON is [longitude, latitude] -- the reverse of the usual spoken order.
        GEO_FIELD: {"type": "Point", "coordinates": [lon, lat]},
        "age_upon_outcome_in_weeks": float(age_weeks),
    }


def sample_documents():
    return [build_document(i + 1, *row) for i, row in enumerate(SAMPLE_ANIMALS)]


def synthetic_documents(count, start_rec_num):
    """Generate filler records for benchmarking. Deterministic via a fixed seed."""
    rng = random.Random(RANDOM_SEED)
    documents = []
    for i in range(count):
        rec_num = start_rec_num + i
        documents.append(build_document(
            rec_num,
            # Space-separated so the text index tokenises the name and the number
            # apart; "Bailey12345" would otherwise be one unsearchable token.
            "%s %d" % (rng.choice(FILLER_NAMES), rec_num),
            rng.choices(["Dog", "Cat"], weights=[85, 15])[0],
            rng.choice(FILLER_BREEDS),
            rng.choice(FILLER_COLORS),
            rng.choice(FILLER_SEXES),
            rng.randint(4, 520),
            rng.choice(FILLER_OUTCOMES),
            "",
            round(rng.uniform(30.15, 30.70), 4),
            round(rng.uniform(-97.95, -97.60), 4),
        ))
    return documents


def load(collection, documents, batch_size=5000):
    inserted = 0
    for start in range(0, len(documents), batch_size):
        batch = documents[start:start + batch_size]
        collection.insert_many(batch, ordered=False)
        inserted += len(batch)
    return inserted


def main(argv=None):
    parser = argparse.ArgumentParser(description="Seed the Grazioso animals collection.")
    parser.add_argument("--count", type=int, default=0,
                        help="extra synthetic records to add on top of the 48 samples")
    parser.add_argument("--database", default=None,
                        help="override MONGO_DATABASE (used for the benchmark database)")
    parser.add_argument("--no-indexes", action="store_true",
                        help="skip index creation, so the benchmark can time it separately")
    parser.add_argument("--keep", action="store_true",
                        help="append instead of clearing the collection first")
    args = parser.parse_args(argv)

    settings = load_settings()
    if args.database:
        settings = dataclasses.replace(settings, database=args.database)

    client = get_client(settings)
    verify_connection(client, settings)
    collection = client[settings.database][settings.collection]

    print("Seeding %s" % settings.describe())

    if not args.keep:
        removed = collection.delete_many({}).deleted_count
        # Indexes survive delete_many, so drop them too for a genuinely clean load.
        for name in list(collection.index_information()):
            if name != "_id_":
                collection.drop_index(name)
        print("Cleared %d existing records and their indexes" % removed)

    documents = sample_documents()
    if args.count > 0:
        documents.extend(synthetic_documents(args.count, len(documents) + 1))

    inserted = load(collection, documents)
    print("Inserted %d records" % inserted)

    if args.no_indexes:
        print("Skipped index creation (--no-indexes)")
    else:
        names = ensure_indexes(collection, verbose=True)
        print("Created %d indexes: %s" % (len(names), ", ".join(names)))

    print("Collection now holds %d documents" % collection.count_documents({}))
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except GraziosoError as exc:
        print("Seed failed: %s" % exc, file=sys.stderr)
        sys.exit(1)
