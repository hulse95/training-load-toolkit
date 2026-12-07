"""One process at a time in the data store.

An ingest writes several files (the extract, the master files, the manifest). Each write is atomic, but together
they are not, so two `tl` processes (say, an agent's background refresh and one you start) must not interleave, and
a reader must not see the master half-way through an ingest. held() takes an OS file lock on
`01_Raw fitness files/.lock`; the OS releases it if the process dies, so a crash never leaves a stale lock.
It is re-entrant within a process: ingest holds it, and the master.load() inside ingest doesn't wait on itself.
"""
import contextlib, os, time

from trainingload.platform.errors import DataError

try:
    import fcntl
except ImportError:          # Windows
    fcntl = None
    import msvcrt

WAIT_S = 60          # how long to wait for another process before giving up
_depth = {}          # lock path -> nesting depth held by this process


def _try(f):
    try:
        if fcntl:
            fcntl.flock(f.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        else:
            f.seek(0)
            msvcrt.locking(f.fileno(), msvcrt.LK_NBLCK, 1)
        return True
    except OSError:
        return False


def _release(f):
    try:
        if fcntl:
            fcntl.flock(f.fileno(), fcntl.LOCK_UN)
        else:
            f.seek(0)
            msvcrt.locking(f.fileno(), msvcrt.LK_UNLCK, 1)
    except OSError:
        pass


@contextlib.contextmanager
def held(paths, wait=WAIT_S, create=True):
    """Hold the store lock for the block. create=False (readers): if the data folder doesn't exist yet there is
    nothing to protect, so don't create it."""
    path = os.path.join(paths.raw, '.lock')
    if _depth.get(path):
        _depth[path] += 1
        try:
            yield
        finally:
            _depth[path] -= 1
        return
    if not os.path.isdir(paths.raw):
        if not create:
            yield
            return
        os.makedirs(paths.raw, exist_ok=True)
    f = open(path, 'a+')
    try:
        deadline = time.monotonic() + wait
        while not _try(f):
            if time.monotonic() >= deadline:
                f.seek(0)
                who = f.read().strip() or 'another process'
                raise DataError(f'The data folder is busy ({who}). Another tl command is ingesting or rebuilding; '
                                'wait for it to finish and try again.')
            time.sleep(0.2)
        f.seek(0); f.truncate(); f.write(f'pid {os.getpid()}'); f.flush()
        _depth[path] = 1
        try:
            yield
        finally:
            _depth.pop(path, None)
            _release(f)
    finally:
        f.close()
