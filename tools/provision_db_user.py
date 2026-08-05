"""Create the least-privilege database users.

The baseline connected to an open database with no user at all, so anything that
could reach MongoDB could read, write or drop the collection. This script sets up
two accounts with the smallest set of privileges each one actually needs:

    grazioso_app    find only, on one collection in one database.
                    This is what the dashboard runs as. It physically cannot
                    insert, update, delete, or drop anything.

    grazioso_admin  readWrite plus dbAdmin on that one database, so it can load
                    data and build indexes. Used by the seed script and the
                    benchmark, never by the dashboard.

Neither account has any privilege outside the single application database, so a
compromised dashboard cannot reach the admin database or any other application's
data on the same server.

Passwords are read from the environment, never generated into a file and never
printed. Nothing here writes a credential to disk.

Usage:
    set GRAZIOSO_ADMIN_PASSWORD=...
    set GRAZIOSO_APP_PASSWORD=...
    python -m tools.provision_db_user --uri mongodb://localhost:27018/
"""

import argparse
import os
import sys

from pymongo import MongoClient
from pymongo.errors import OperationFailure, PyMongoError

APP_USER = "grazioso_app"
ADMIN_USER = "grazioso_admin"
APP_ROLE = "graziosoDashboardRead"


def role_definition(database, collection):
    """The custom role: find, and nothing else, on exactly one collection.

    A built-in "read" role would also allow listing every collection in the
    database and reading them. This is narrower on purpose.
    """
    return {
        "createRole": APP_ROLE,
        "privileges": [
            {
                "resource": {"db": database, "collection": collection},
                "actions": ["find"],
            }
        ],
        "roles": [],
    }


def ensure_role(db, database, collection, replace=False):
    try:
        db.command(role_definition(database, collection))
        return "created"
    except OperationFailure as exc:
        if "already exists" not in str(exc):
            raise
        if not replace:
            return "already present"
        db.command("dropRole", APP_ROLE)
        db.command(role_definition(database, collection))
        return "replaced"


def ensure_user(db, username, password, roles, replace=False):
    try:
        db.command("createUser", username, pwd=password, roles=roles)
        return "created"
    except OperationFailure as exc:
        if "already exists" not in str(exc):
            raise
        if not replace:
            return "already present"
        db.command("updateUser", username, pwd=password, roles=roles)
        return "updated"


def main(argv=None):
    parser = argparse.ArgumentParser(
        description="Create the least-privilege users for the Grazioso database."
    )
    parser.add_argument("--uri", default="mongodb://localhost:27018/",
                        help="connection URI of the server to provision")
    parser.add_argument("--database", default="AAC")
    parser.add_argument("--collection", default="animals")
    parser.add_argument("--replace", action="store_true",
                        help="overwrite the role and users if they already exist")
    args = parser.parse_args(argv)

    app_password = os.environ.get("GRAZIOSO_APP_PASSWORD")
    admin_password = os.environ.get("GRAZIOSO_ADMIN_PASSWORD")
    missing = [name for name, value in
               [("GRAZIOSO_APP_PASSWORD", app_password),
                ("GRAZIOSO_ADMIN_PASSWORD", admin_password)] if not value]
    if missing:
        print("Set these environment variables first: %s" % ", ".join(missing),
              file=sys.stderr)
        print("They are read from the environment on purpose so no password is "
              "written to a file or baked into this script.", file=sys.stderr)
        return 2

    client = MongoClient(args.uri, serverSelectionTimeoutMS=5000)
    db = client[args.database]

    try:
        client.admin.command("ping")

        status = ensure_role(db, args.database, args.collection, replace=args.replace)
        print("role   %-24s %s" % (APP_ROLE, status))

        status = ensure_user(db, ADMIN_USER, admin_password,
                             roles=["readWrite", "dbAdmin"], replace=args.replace)
        print("user   %-24s %s  (readWrite + dbAdmin on %s)"
              % (ADMIN_USER, status, args.database))

        status = ensure_user(db, APP_USER, app_password,
                             roles=[APP_ROLE], replace=args.replace)
        print("user   %-24s %s  (%s: find only on %s.%s)"
              % (APP_USER, status, APP_ROLE, args.database, args.collection))

        print()
        print("Point the dashboard at the read-only account:")
        print("  MONGO_USERNAME=%s" % APP_USER)
        print("  MONGO_PASSWORD=<the value of GRAZIOSO_APP_PASSWORD>")
        print("  MONGO_AUTH_SOURCE=%s" % args.database)
    except OperationFailure as exc:
        print("Provisioning failed: %s" % exc, file=sys.stderr)
        print("If the server has auth enabled you must connect as an existing "
              "user with userAdmin rights.", file=sys.stderr)
        return 1
    except PyMongoError as exc:
        print("Could not reach %s: %s" % (args.uri, exc), file=sys.stderr)
        return 1
    finally:
        client.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
