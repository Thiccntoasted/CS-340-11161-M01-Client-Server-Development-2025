"""Data access layer for the Grazioso Salvare rescue dog dashboard.

Nothing in this package imports Dash. The dashboard talks to the database only
through AnimalShelter, so the two sides can change independently.
"""

from .animal_shelter import AnimalShelter
from .config import MongoSettings, load_settings
from .errors import (
    ConfigurationError,
    GraziosoError,
    RepositoryError,
    ValidationError,
)
from .queries import RESCUE_CATEGORIES, RESET_KEY, rescue_match_stage

__all__ = [
    "AnimalShelter",
    "MongoSettings",
    "load_settings",
    "GraziosoError",
    "ConfigurationError",
    "ValidationError",
    "RepositoryError",
    "RESCUE_CATEGORIES",
    "RESET_KEY",
    "rescue_match_stage",
]
