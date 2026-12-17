"""Per-connector state, and a short log of each connector's recent runs (ADR 0010).

  01_Raw fitness files/connectors/<key>.json
    {"state": {...},   what the connector itself keeps between pulls (a sync cursor, the last id it saw); it owns it
     "runs": [...]}    the CLI's log of recent runs: when, ok or not, files, notes, error (newest last)

State is saved only after everything a pull returned was ingested, so a cursor never moves past data that didn't
land. It must never hold credentials: keys that look like one are refused (tokens belong in the OS keychain).
Derived from nothing and not needed by rebuild: deleting the folder only makes the next pull start afresh.
"""
import os, re

from trainingload.platform import files
from trainingload.platform.errors import DataError
from trainingload.store import lock

MAX_RUNS = 20
SECRETISH = re.compile(r'token|secret|password|passwd|cookie|credential|api_?key|auth', re.I)


def _path(paths, key):
    return os.path.join(paths.raw, 'connectors', f'{key}.json')


def _read(paths, key):
    return files.read_json(_path(paths, key)) or {'state': {}, 'runs': []}


def load(paths, key):
    """The connector's own state (a dict; empty the first time)."""
    return dict(_read(paths, key).get('state') or {})


def runs(paths, key):
    """The connector's recent runs, newest last."""
    return list(_read(paths, key).get('runs') or [])


def _check_no_secrets(obj, where='state'):
    if isinstance(obj, dict):
        for k, v in obj.items():
            if SECRETISH.search(str(k)):
                raise DataError(f'Connector {where}.{k} looks like a credential and was not saved. Keep tokens in the '
                                'OS keychain, never in files (docs/SCHEMA.md -> Adding a connector).')
            _check_no_secrets(v, f'{where}.{k}')
    elif isinstance(obj, list):
        for i, v in enumerate(obj):
            _check_no_secrets(v, f'{where}[{i}]')


def record(paths, key, run, state=None):
    """Append a run to the log and, if state is given, replace the connector's state. One atomic write."""
    if state is not None:
        _check_no_secrets(state)
    with lock.held(paths):
        doc = _read(paths, key)
        if state is not None:
            doc['state'] = state
        doc['runs'] = (doc.get('runs') or [])[-(MAX_RUNS - 1):] + [run]
        os.makedirs(os.path.dirname(_path(paths, key)), exist_ok=True)
        files.write_json(_path(paths, key), doc)
