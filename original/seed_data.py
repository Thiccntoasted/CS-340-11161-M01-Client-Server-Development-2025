"""Load sample animal records so the dashboard runs without the real dataset.

The records below are made up. They follow the same field layout as the Austin
Animal Center Outcomes data used in the course.

Run:  python seed_data.py
"""

import datetime

from animal_shelter import AnimalShelter


# Fixed reference date so the generated dates are the same on every run.
REFERENCE_DATE = datetime.datetime(2024, 6, 1, 9, 0, 0)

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
    # These sit outside 26-156 weeks so they are distinct from the mountain set.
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


def build_document(rec_num, row):
    """Turn one sample row into a document shaped like the outcomes data."""
    name, animal_type, breed, color, sex, age_weeks, outcome, subtype, lat, lon = row

    outcome_date = REFERENCE_DATE
    birth_date = outcome_date - datetime.timedelta(weeks=age_weeks)

    years = age_weeks // 52
    if years >= 1:
        age_text = "%d year%s" % (years, "" if years == 1 else "s")
    else:
        months = max(1, age_weeks // 4)
        age_text = "%d month%s" % (months, "" if months == 1 else "s")

    return {
        "rec_num": rec_num,
        "age_upon_outcome": age_text,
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
        "age_upon_outcome_in_weeks": float(age_weeks),
    }


def main():
    shelter = AnimalShelter()

    # Start clean so re-running does not pile up duplicates.
    removed = shelter.delete({})
    print("Removed %d old records" % removed)

    count = 0
    for row in SAMPLE_ANIMALS:
        count = count + 1
        shelter.create(build_document(count, row))

    print("Inserted %d records into AAC.animals" % count)


if __name__ == "__main__":
    main()
