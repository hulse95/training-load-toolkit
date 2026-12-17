"""The toolkit's one way to signal a failure the user can act on.

Library code raises these; only the CLI layer turns them into a message and an exit status. Anything else that
escapes is a bug and keeps its traceback.

Each error has a code from CODES as well as its message, so a front-end or an assistant can act on what went wrong
(wait and retry, ask the athlete to connect a service, fix config.json) without reading the English. --json output,
tl serve and the assistant tools return it as "code". The message stays the thing to show a person.
"""

CODES = {
    'error': 'something the athlete can fix; the message says what',
    'invalid_config': 'config.json, events.csv or a plan file has a problem; details lists each one',
    'invalid_data': 'input was rejected: a file that fails validation, a bad value, a request that makes no sense',
    'not_found': 'what was named (an event, extract, plan, activity, proposal, operation) does not exist',
    'busy': 'another tl process is writing; try again when it has finished',
    'needs_approval': 'only the athlete may write this: they approve it with tl changes apply, or on the tl serve dashboard',
    'needs_connect': 'a service is not connected, or refused its key or token: the athlete runs tl connect <service>',
    'needs_analysis': 'the latest analysis is from an earlier day: run tl refresh or tl analyse first',
    'rate_limited': 'a service asked to wait; try again later (the message says when)',
    'unreachable': 'a service could not be reached (network); try again later',
}


class ToolkitError(Exception):
    """A problem the user can fix (bad input, missing setup). str(e) is the message shown to them."""
    default_code = 'error'

    def __init__(self, message, details=None, code=None):
        super().__init__(message)
        self.details = list(details or [])   # extra lines (e.g. every validation problem found)
        self.code = code or self.default_code
        if self.code not in CODES:
            raise ValueError(f'unknown error code {self.code!r} (platform/errors.CODES)')

    def __reduce__(self):   # keep the details and code when raised in a worker process (platform/parallel.py)
        return self.__class__, (str(self), self.details, self.code)

    def as_dict(self):
        """What a front-end returns: {error, code, details}."""
        return dict(error=str(self), code=self.code, details=self.details)


class ConfigError(ToolkitError):
    """config.json is missing or invalid."""
    default_code = 'invalid_config'


class DataError(ToolkitError):
    """Input data was rejected (a bundle that fails validation, a corrupt extract, no data yet)."""
    default_code = 'invalid_data'
