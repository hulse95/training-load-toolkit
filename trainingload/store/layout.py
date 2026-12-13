"""The data folder's format version (ADR 0033): 01_Raw fitness files/layout.json says which layout it is in.

Today there is one layout (1). When a change moves or renames what is stored, it bumps LAYOUT_VERSION and adds a
migration to MIGRATIONS that brings a folder from the version before; `tl data migrate` runs the ones a folder needs,
in order, under the store lock, and records each in the change log. Until then the toolkit refuses to work on the
older folder (so new code never misreads it), and refuses a folder from a newer toolkit outright.

A folder without the file is from before versioning, which is layout 1: the first write stamps it.
"""
import os

from trainingload.platform import changelog, files
from trainingload.platform.errors import DataError

LAYOUT_VERSION = 1
# version -> (what it changes, fn(paths)): brings a folder from version - 1 to version
MIGRATIONS: dict[int, tuple[str, object]] = {}


def _file(paths):
    return os.path.join(paths.raw, 'layout.json')


def version(paths):
    """The folder's layout version (1 for a folder from before versioning), or None if there is no data folder."""
    if not os.path.isdir(paths.raw):
        return None
    meta = files.read_json(_file(paths)) or {}
    return int(meta.get('layout', 1))


def pending(paths):
    """The migrations this folder needs, oldest first: [(version, what)]."""
    v = version(paths)
    return [] if v is None else [(n, MIGRATIONS[n][0]) for n in range(v + 1, LAYOUT_VERSION + 1)]


def check(paths, writing):
    """Called with the store lock held: refuse a folder this code can't read correctly; stamp an unstamped one."""
    v = version(paths)
    if v is None:
        return
    if v > LAYOUT_VERSION:
        raise DataError(f'This data folder is in layout {v}, from a newer version of the toolkit (this one reads '
                        f'layout {LAYOUT_VERSION}). Update the toolkit (git pull) before using it.')
    if v < LAYOUT_VERSION:
        raise DataError(f'This data folder is in layout {v}; this toolkit uses layout {LAYOUT_VERSION}. Run tl data '
                        'migrate (back it up first with tl data backup <folder>).')
    if writing and not os.path.exists(_file(paths)):
        _stamp(paths, v)


def _stamp(paths, v):
    files.write_json(_file(paths), {'layout': v})


def migrate(paths, step_lock):
    """Run the pending migrations in order (step_lock: the store lock, taken without the layout check). Returns what
    ran: [(version, what)]."""
    done = []
    with step_lock():
        for n, what in pending(paths):
            MIGRATIONS[n][1](paths)
            _stamp(paths, n)
            changelog.record(paths, 'data.migrate', f'Data folder moved to layout {n}: {what}.',
                             ['01_Raw fitness files/layout.json'])
            done.append((n, what))
    return done
