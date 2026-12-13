"""One process at a time in the data store.

An ingest writes several files (the extract, the master files, the manifest). Each write is atomic, but together
they are not, so two `tl` processes (say, an agent's background refresh and one you start) must not interleave, and
a reader must not see the master half-way through an ingest. held() takes an OS file lock (platform/lock.py) on
`01_Raw fitness files/.lock`; the OS releases it if the process dies, so a crash never leaves a stale lock.
It is re-entrant within a process: ingest holds it, and the master.load() inside ingest doesn't wait on itself.
"""
import contextlib, os

from trainingload.platform import lock as os_lock
from trainingload.store import layout

WAIT_S = os_lock.WAIT_S
BUSY = ('The data folder is busy ({who}). Another tl command is ingesting or rebuilding; wait for it to finish and '
        'try again.')


@contextlib.contextmanager
def held(paths, wait=WAIT_S, create=True):
    """Hold the store lock for the block, in a data folder whose layout this code reads (store/layout.py).
    create=False (readers): if the data folder doesn't exist yet there is nothing to protect, so don't create it."""
    if not os.path.isdir(paths.raw):
        if not create:
            yield
            return
        os.makedirs(paths.raw, exist_ok=True)
    with os_lock.held(os.path.join(paths.raw, '.lock'), wait, BUSY):
        layout.check(paths, writing=create)
        yield


def held_for_migration(paths):
    """The store lock without the layout check, for tl data migrate."""
    return os_lock.held(os.path.join(paths.raw, '.lock'), WAIT_S, BUSY)
