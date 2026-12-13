"""The operations layer (ADR 0028): every change to the athlete's files, for any front-end (the CLI now; a local web
app and an MCP server later).

Each operation takes plain values and returns a plain dict, never prints or prompts, and is proposed before it is
applied: called without apply=True it validates and says what it would do, writing nothing. Its result:

  op         the operation, e.g. "events.add"
  summary    one line saying what it does (or did)
  changes    what changes: before and after, per item
  warnings   things to know before applying (a key session next to another, a session in a trip's limits)
  applied    whether it was written
  written    the files written (a plan revision folder among them)
  follow_up  what the front-end runs next: "analyse" (the analysis reads events and thresholds) or "dashboard"

Problems that stop an operation raise DataError or ConfigError with every problem listed (platform/errors).

An operation that writes (@changes, apply=True) holds a lock on the project folder from reading the files to writing
them, so changes from tl, tl serve and tl mcp at the same moment take turns instead of overwriting each other. Once
written, it is recorded in change_log.jsonl (platform/changelog.py; tl changes shows it).
"""
import functools
import inspect

from trainingload.platform import changelog, lock

BUSY = 'Another change is being written ({who}); try again when it has finished.'


def changes(fn):
    """Hold the change lock while fn runs with apply true (however apply is passed)."""
    sig = inspect.signature(fn)

    @functools.wraps(fn)
    def run(paths, *args, **kwargs):
        if not sig.bind(paths, *args, **kwargs).arguments.get('apply'):
            return fn(paths, *args, **kwargs)
        with lock.held(paths.changes_lock, wait=lock.WAIT_S, busy=BUSY):
            r = fn(paths, *args, **kwargs)
            if isinstance(r, dict) and r.get('applied'):
                changelog.record(paths, r['op'], r['summary'], r.get('written') or ())
            return r
    return run



def result(op, summary, changes=(), warnings=(), applied=False, written=(), follow_up=(), **extra):
    return dict(op=op, summary=summary, changes=list(changes), warnings=list(warnings), applied=applied,
                written=list(written), follow_up=list(follow_up) if applied else [], **extra)
