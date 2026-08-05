"""MongoClient construction and reuse.

The baseline created a MongoClient with no options inside AnimalShelter.__init__,
so every instance opened its own connection pool with driver defaults and no
timeouts. A dashboard callback that ran while MongoDB was down would hang for
30 seconds before failing.

Here the client is built once with explicit pool and timeout settings and shared,
because MongoClient is already thread-safe and manages its own pool.
"""

import threading

from pymongo import MongoClient
from pymongo.errors import ConnectionFailure, PyMongoError, ServerSelectionTimeoutError

from .config import load_settings
from .errors import RepositoryError

_client_lock = threading.Lock()
_clients = {}


def build_client(settings):
    """Create a MongoClient with explicit pooling and timeouts."""
    return MongoClient(
        settings.build_uri(),
        maxPoolSize=settings.max_pool_size,
        minPoolSize=settings.min_pool_size,
        serverSelectionTimeoutMS=settings.server_selection_timeout_ms,
        connectTimeoutMS=settings.connect_timeout_ms,
        socketTimeoutMS=settings.socket_timeout_ms,
        maxIdleTimeMS=settings.max_idle_time_ms,
        retryWrites=True,
        retryReads=True,
        appname="grazioso-dashboard",
    )


def get_client(settings=None):
    """Return a shared client for these settings, creating it on first use."""
    if settings is None:
        settings = load_settings()

    key = (settings.build_uri(), settings.max_pool_size, settings.min_pool_size)
    with _client_lock:
        client = _clients.get(key)
        if client is None:
            client = build_client(settings)
            _clients[key] = client
        return client


def verify_connection(client, settings):
    """Ping the server so a bad host or bad credentials fails now, not mid-callback."""
    try:
        client.admin.command("ping")
    except ServerSelectionTimeoutError as exc:
        raise RepositoryError(
            "Could not reach MongoDB at %s within %dms. Is the server running?"
            % (settings.safe_uri(), settings.server_selection_timeout_ms),
            cause=exc,
        ) from exc
    except ConnectionFailure as exc:
        raise RepositoryError(
            "Connection to %s failed. Check the credentials in your .env."
            % settings.safe_uri(),
            cause=exc,
        ) from exc
    except PyMongoError as exc:
        raise RepositoryError(
            "Unexpected error connecting to %s" % settings.safe_uri(), cause=exc
        ) from exc


def close_all():
    """Close every pooled client. Used by tests and at shutdown."""
    with _client_lock:
        for client in _clients.values():
            client.close()
        _clients.clear()
