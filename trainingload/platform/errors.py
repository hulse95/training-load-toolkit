"""The toolkit's one way to signal a failure the user can act on.

Library code raises these; only the CLI layer turns them into a message and an exit status. Anything else that
escapes is a bug and keeps its traceback.
"""


class ToolkitError(Exception):
    """A problem the user can fix (bad input, missing setup). str(e) is the message shown to them."""

    def __init__(self, message, details=None):
        super().__init__(message)
        self.details = list(details or [])   # extra lines (e.g. every validation problem found)

    def __reduce__(self):   # keep the details when raised in a worker process (platform/parallel.py)
        return self.__class__, (str(self), self.details)


class ConfigError(ToolkitError):
    """config.json is missing or invalid."""


class DataError(ToolkitError):
    """Input data was rejected (a bundle that fails validation, a corrupt extract, no data yet)."""
