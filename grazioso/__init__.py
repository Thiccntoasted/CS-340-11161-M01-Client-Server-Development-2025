"""Data access layer for the Grazioso Salvare rescue dog dashboard.

Nothing in this package imports Dash. The dashboard talks to the database only
through this layer, so the two sides can change independently.
"""

from .config import MongoSettings, load_settings
from .errors import (
    ConfigurationError,
    GraziosoError,
    RepositoryError,
    ValidationError,
)

__all__ = [
    "MongoSettings",
    "load_settings",
    "GraziosoError",
    "ConfigurationError",
    "ValidationError",
    "RepositoryError",
]
