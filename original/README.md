# Original (baseline) version — frozen

This folder is the "before" state of the Grazioso Salvare project, kept unchanged so
the CS 499 enhancement can be compared against it. Nothing in here is modified after
this point. The enhanced version lives at the root of the repository.

## Running it

The baseline expects a MongoDB server on `localhost:27017` with no authentication.

```
python seed_data.py
python dashboard.py
```

Then open http://127.0.0.1:8050/.

## Known weaknesses (these are the point)

These are the specific things the enhancement addresses:

- **Connection details are hardcoded** in `animal_shelter.py` as module constants —
  host, port, database and collection. Nothing comes from the environment.
- **No authentication at all.** The baseline connects to an open database, so there is
  no database user and no concept of least privilege.
- **Filtering happens in Python, not in MongoDB.** `dashboard.py` calls `read({})`,
  pulls every record over the wire, and then applies the rescue-category rules with
  `for` loops.
- **The breed chart is computed in pandas** with `value_counts()` on the already
  fetched rows, instead of being summarized by the database.
- **No indexes exist**, so every query is a full collection scan.
- **Query documents are unvalidated.** Whatever dict a caller passes is handed straight
  to pymongo, which allows operator injection.
- **Error handling is minimal** — `print()` and a `False`/`0` return value instead of
  real exceptions, so failures pass silently.
- **The data layer and the UI are mixed.** `dashboard.py` holds the rescue-category
  breed lists and the filtering logic that belong in the data layer.
