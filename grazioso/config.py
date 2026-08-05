"""Connection settings read from the environment.

The baseline had the host, port, database and collection sitting in the source as
module constants, which meant the connection could not change without editing code
and any credential added later would land in version control. Everything here comes
from environment variables instead, loaded from a .env file that is gitignored.
"""

import os
import urllib.parse
from dataclasses import dataclass, field

from dotenv import load_dotenv

from .errors import ConfigurationError

# Defaults that are safe to keep in source: they are not secrets, and a wrong
# value fails loudly at connect time rather than silently reading the wrong data.
DEFAULT_HOST = "localhost"
DEFAULT_PORT = 27017
DEFAULT_DATABASE = "AAC"
DEFAULT_COLLECTION = "animals"

# Connection pool and timeout defaults. The baseline built a MongoClient with no
# options at all, so it used driver defaults and opened a fresh client per import.
DEFAULT_MAX_POOL_SIZE = 20
DEFAULT_MIN_POOL_SIZE = 1
DEFAULT_SERVER_SELECTION_TIMEOUT_MS = 5000
DEFAULT_CONNECT_TIMEOUT_MS = 5000
DEFAULT_SOCKET_TIMEOUT_MS = 20000
DEFAULT_MAX_IDLE_TIME_MS = 60000


def _env_int(name, default):
    """Read an int from the environment, refusing junk instead of silently defaulting."""
    raw = os.environ.get(name)
    if raw is None or raw.strip() == "":
        return default
    try:
        value = int(raw.strip())
    except ValueError:
        raise ConfigurationError(
            "%s must be an integer, got %r" % (name, raw)
        ) from None
    if value <= 0:
        raise ConfigurationError("%s must be positive, got %d" % (name, value))
    return value


def _env_str(name, default=None, required=False):
    raw = os.environ.get(name)
    if raw is not None:
        raw = raw.strip()
    if not raw:
        if required:
            raise ConfigurationError(
                "Environment variable %s is required. Copy .env.example to .env "
                "and fill it in." % name
            )
        return default
    return raw


@dataclass(frozen=True)
class MongoSettings:
    """Everything needed to open a connection, with no secrets in source."""

    host: str = DEFAULT_HOST
    port: int = DEFAULT_PORT
    database: str = DEFAULT_DATABASE
    collection: str = DEFAULT_COLLECTION
    username: str = None
    password: str = field(default=None, repr=False)  # keep it out of logs
    auth_source: str = None
    uri_override: str = field(default=None, repr=False)

    max_pool_size: int = DEFAULT_MAX_POOL_SIZE
    min_pool_size: int = DEFAULT_MIN_POOL_SIZE
    server_selection_timeout_ms: int = DEFAULT_SERVER_SELECTION_TIMEOUT_MS
    connect_timeout_ms: int = DEFAULT_CONNECT_TIMEOUT_MS
    socket_timeout_ms: int = DEFAULT_SOCKET_TIMEOUT_MS
    max_idle_time_ms: int = DEFAULT_MAX_IDLE_TIME_MS

    def __post_init__(self):
        if self.username and self.password is None:
            raise ConfigurationError(
                "MONGO_USERNAME is set but MONGO_PASSWORD is not. Set both or neither."
            )
        if self.password and not self.username:
            raise ConfigurationError(
                "MONGO_PASSWORD is set but MONGO_USERNAME is not. Set both or neither."
            )
        if self.min_pool_size > self.max_pool_size:
            raise ConfigurationError(
                "MONGO_MIN_POOL_SIZE (%d) cannot exceed MONGO_MAX_POOL_SIZE (%d)"
                % (self.min_pool_size, self.max_pool_size)
            )

    def build_uri(self):
        """Assemble the connection URI, percent-escaping the credentials.

        Escaping matters: a password containing @ / : or ? would otherwise break
        the URI apart and could point the driver at a different host entirely.
        """
        if self.uri_override:
            return self.uri_override

        if self.username:
            credentials = "%s:%s@" % (
                urllib.parse.quote_plus(self.username),
                urllib.parse.quote_plus(self.password),
            )
        else:
            credentials = ""

        uri = "mongodb://%s%s:%d/" % (credentials, self.host, self.port)
        if self.username:
            uri += "?authSource=%s" % urllib.parse.quote_plus(
                self.auth_source or self.database
            )
        return uri

    def safe_uri(self):
        """The URI with the password masked, for logs and error messages."""
        if self.uri_override:
            return "<MONGO_URI override>"
        if not self.username:
            return "mongodb://%s:%d/" % (self.host, self.port)
        return "mongodb://%s:***@%s:%d/?authSource=%s" % (
            self.username, self.host, self.port, self.auth_source or self.database
        )

    def describe(self):
        """One line summarising the connection, safe to print."""
        return "%s -> %s.%s (pool %d-%d)" % (
            self.safe_uri(), self.database, self.collection,
            self.min_pool_size, self.max_pool_size,
        )


def load_settings(dotenv_path=None, require_credentials=False):
    """Build settings from the environment.

    Values already present in the environment win over the .env file, so a
    deployment can set real credentials without a file on disk.
    """
    load_dotenv(dotenv_path=dotenv_path, override=False)

    settings = MongoSettings(
        host=_env_str("MONGO_HOST", DEFAULT_HOST),
        port=_env_int("MONGO_PORT", DEFAULT_PORT),
        database=_env_str("MONGO_DATABASE", DEFAULT_DATABASE),
        collection=_env_str("MONGO_COLLECTION", DEFAULT_COLLECTION),
        username=_env_str("MONGO_USERNAME", required=require_credentials),
        password=_env_str("MONGO_PASSWORD", required=require_credentials),
        auth_source=_env_str("MONGO_AUTH_SOURCE"),
        uri_override=_env_str("MONGO_URI"),
        max_pool_size=_env_int("MONGO_MAX_POOL_SIZE", DEFAULT_MAX_POOL_SIZE),
        min_pool_size=_env_int("MONGO_MIN_POOL_SIZE", DEFAULT_MIN_POOL_SIZE),
        server_selection_timeout_ms=_env_int(
            "MONGO_SERVER_SELECTION_TIMEOUT_MS", DEFAULT_SERVER_SELECTION_TIMEOUT_MS
        ),
        connect_timeout_ms=_env_int("MONGO_CONNECT_TIMEOUT_MS", DEFAULT_CONNECT_TIMEOUT_MS),
        socket_timeout_ms=_env_int("MONGO_SOCKET_TIMEOUT_MS", DEFAULT_SOCKET_TIMEOUT_MS),
        max_idle_time_ms=_env_int("MONGO_MAX_IDLE_TIME_MS", DEFAULT_MAX_IDLE_TIME_MS),
    )
    return settings
