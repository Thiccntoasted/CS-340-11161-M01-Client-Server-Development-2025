"""Exception types for the data access layer.

The baseline printed a message and returned False or 0, so a failed write looked
the same as a write that legitimately matched nothing. These give callers
something they can actually catch and tell apart.
"""


class GraziosoError(Exception):
    """Base class for everything this package raises."""


class ConfigurationError(GraziosoError):
    """Required configuration is missing or unusable."""


class ValidationError(GraziosoError):
    """Caller-supplied input failed validation and was not sent to MongoDB."""


class RepositoryError(GraziosoError):
    """A database operation failed.

    Wraps the underlying pymongo exception so callers do not have to import
    pymongo to handle errors.
    """

    def __init__(self, message, cause=None):
        super().__init__(message)
        self.cause = cause
