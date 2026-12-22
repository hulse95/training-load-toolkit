"""The operations layer (ADR 0028): every change to the athlete's files, for any front-end (the CLI now; a local web
app and an MCP server later).

Each operation takes plain values and returns a plain dict, never prints or prompts, and is proposed before it is
applied: called without apply=True it validates and says what it would do, writing nothing. Its result:

  op         the operation, e.g. "events.add"
  summary    one line saying what it does (or did)
  changes    what changes: before and after, per item (objects)
  warnings   things to know before applying (a key session next to another, a session in a trip's limits)
  applied    falsy until written; once written true, or what was written to (plan.adapt: the revision folder)
  written    the files written (a plan revision folder among them)
  follow_up  what the front-end runs next: "analyse" (the analysis reads events and thresholds) or "dashboard"
and anything particular to the operation beside them. Result (a TypedDict) types it, RESULT_SCHEMA publishes it as
JSON Schema (an assistant's output schema), and problems(r) checks a result against it: commands.call checks every
result it returns, so an operation that breaks the contract fails in its tests, not in a front-end (ADR 0034).

Problems that stop an operation raise DataError or ConfigError with every problem listed (platform/errors).

An operation that writes (@changes, apply=True) holds a lock on the project folder from reading the files to writing
them, so changes from tl, tl serve and tl mcp at the same moment take turns instead of overwriting each other. Once
written, it is recorded in change_log.jsonl (platform/changelog.py; tl changes shows it), and the files it changed are kept
as they were (history.py), so tl undo can put them back (undo.py).
"""
import contextvars
import functools
import inspect
from typing import Any, TypedDict, cast

from trainingload.ops import history
from trainingload.platform import changelog, lock
from trainingload.platform.errors import ToolkitError

BUSY = 'Another change is being written ({who}); try again when it has finished.'


_writing = contextvars.ContextVar('trainingload_writing', default=False)


def _logged(paths, r, cid=None):
    if isinstance(r, dict) and r.get('applied'):
        changelog.record(paths, r['op'], r['summary'], r.get('written') or (), history=cid)
    return r


def changes(fn):
    """Hold the change lock while fn runs with apply true (however apply is passed)."""
    sig = inspect.signature(fn)

    @functools.wraps(fn)
    def run(paths, *args, **kwargs):
        if not sig.bind(paths, *args, **kwargs).arguments.get('apply'):
            return fn(paths, *args, **kwargs)
        with lock.held(paths.changes_lock, wait=lock.WAIT_S, busy=BUSY):
            if _writing.get():   # one operation calling another: the outer one keeps what both change
                return _logged(paths, fn(paths, *args, **kwargs))
            before, token = history.snapshot(paths), _writing.set(True)
            try:
                r = fn(paths, *args, **kwargs)
            finally:
                _writing.reset(token)
            cid = None
            if isinstance(r, dict) and r.get('applied'):
                try:
                    cid = history.keep(paths, before, r)
                except OSError as e:   # the change itself is written: say so rather than fail it
                    r['warnings'].append(f"The change is saved, but the version before it couldn't be kept, so tl undo can't undo it ({e}).")
            return _logged(paths, r, cid)
    return run



class Result(TypedDict):
    op: str
    summary: str
    changes: list[dict[str, Any]]
    warnings: list[str]
    applied: Any            # bool, or what was written to
    written: list[str]
    follow_up: list[str]


FOLLOW_UPS = ('analyse', 'dashboard')
RESULT_SCHEMA: dict[str, Any] = {
    'type': 'object',
    'properties': {
        'op': {'type': 'string'},
        'summary': {'type': 'string'},
        'changes': {'type': 'array', 'items': {'type': 'object'}},
        'warnings': {'type': 'array', 'items': {'type': 'string'}},
        'applied': {'type': ['boolean', 'string', 'null']},
        'written': {'type': 'array', 'items': {'type': 'string'}},
        'follow_up': {'type': 'array', 'items': {'type': 'string', 'enum': list(FOLLOW_UPS)}},
    },
    'required': list(Result.__annotations__),
}
_TYPES = {'string': str, 'boolean': bool, 'null': type(None), 'array': list, 'object': dict}


def problems(r):
    """What in r breaks the result contract ([] if nothing)."""
    if not isinstance(r, dict):
        return ['not an object']
    out = [f'{k}: missing' for k in RESULT_SCHEMA['required'] if k not in r]
    for k, spec in RESULT_SCHEMA['properties'].items():
        if k not in r:
            continue
        types = spec['type'] if isinstance(spec['type'], list) else [spec['type']]
        if not any(isinstance(r[k], _TYPES[t]) for t in types):
            out.append(f'{k}: expected {" or ".join(types)}, got {type(r[k]).__name__}')
            continue
        item = spec.get('items')
        if item:
            bad = [x for x in r[k] if not isinstance(x, _TYPES[item['type']]) or x not in item.get('enum', [x])]
            if bad:
                out.append(f'{k}: unexpected items {bad[:3]!r}')
    if not r.get('applied') and r.get('follow_up'):
        out.append('follow_up: only once applied')
    return out


def follow_up(r, run):
    """Run what an applied change needs next: run(r). If that fails the change is still written, so the result says
    both (follow_up_error, and first among the warnings): reported as a failure, it would be made again."""
    if not (r.get('applied') and r['follow_up']):
        return r
    try:
        run(r)
    except Exception as e:   # noqa: BLE001 - whatever went wrong, the athlete must hear that the change is saved
        why = str(e) if isinstance(e, ToolkitError) else f'{type(e).__name__}: {e}'
        said = (f'The change is saved; don\'t make it again. What runs after it ({", ".join(r["follow_up"])}) failed: '
                f'{why} Run tl analyse to try that part again.')
        return dict(r, follow_up_error=why, warnings=[said, *r['warnings']])
    return r


def result(op, summary, changes=(), warnings=(), applied=False, written=(), follow_up=(), **extra) -> Result:
    return cast(Result, dict(op=op, summary=summary, changes=list(changes), warnings=list(warnings), applied=applied,
                             written=[str(w) for w in written], follow_up=list(follow_up) if applied else [], **extra))
