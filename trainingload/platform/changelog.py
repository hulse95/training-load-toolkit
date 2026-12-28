"""An append-only record of every change written to the athlete's files (ADR 0032): one JSON line per change in
change_log.jsonl at the project root, saying when, what, a one-line summary, which files, and through which
front-end (the CLI, tl serve, or an AI assistant's tools). Only this module writes it.

It is written after the change, inside the change lock, and only ever appended to: `tl changes` reads it back.
"""
import contextlib, contextvars, json, os

from trainingload.platform import clock, files

FRONT_ENDS = ('cli', 'web', 'assistant')
_via = contextvars.ContextVar('trainingload_front_end', default='cli')


@contextlib.contextmanager
def via(front_end):
    """Record changes made inside this block as coming from front_end (web, assistant); the CLI is the default."""
    token = _via.set(front_end if front_end in FRONT_ENDS else 'cli')
    try:
        yield
    finally:
        _via.reset(token)


def front_end():
    """The front-end acting now (cli, web, assistant)."""
    return _via.get()


def record(paths, op, summary, written=(), history=None):
    """Append one change. written: the files it wrote (shown relative to the project root); history: its id for tl undo."""
    entry = dict(at=clock.now().isoformat(timespec='seconds'), op=op, via=_via.get(), summary=summary,
                 written=[os.path.relpath(w, paths.root).replace(os.sep, '/') if os.path.isabs(w) else w for w in written])
    if history:
        entry['history'] = history
    files.append_line(paths.change_log, json.dumps(entry, ensure_ascii=False))
    return entry


def read(paths, last=None):
    """The changes recorded, oldest first (the last `last` of them); a line that can't be read is skipped."""
    if not os.path.exists(paths.change_log):
        return []
    out = []
    with open(paths.change_log, encoding='utf-8') as f:
        for line in f:
            try:
                e = json.loads(line)
            except ValueError:
                continue
            if isinstance(e, dict):
                out.append(e)
    return out[-last:] if last else out
