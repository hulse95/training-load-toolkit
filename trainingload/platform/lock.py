"""An OS file lock: one process at a time, and one thread at a time within it; re-entrant within a thread.

The OS releases the lock if the process dies, so a crash never leaves a stale lock (deleting the file is never
needed). store/lock.py holds one on the data store; ops holds one on the athlete's own files while a change is
written (events.csv, config.json, a plan), so a change from tl, tl serve and tl mcp at once can't overwrite another.
"""
import contextlib, os, threading, time

from trainingload.platform import files
from trainingload.platform.errors import DataError

try:
    import fcntl
except ImportError:          # Windows
    fcntl = None  # type: ignore[assignment]  # None marks Windows, which has no fcntl
    import msvcrt

AT = 1 << 30         # Windows: the byte locked, far past the text saying who has it, which others could not read otherwise
WAIT_S = 60          # how long to wait for another process before giving up
_depth: dict[str, int] = {}   # lock path -> nesting depth held by this process
_threads: dict[str, threading.RLock] = {}   # lock path -> which thread of this process has it


def _try(f):
    try:
        if fcntl:
            fcntl.flock(f.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        else:
            os.lseek(f.fileno(), AT, os.SEEK_SET)
            msvcrt.locking(f.fileno(), msvcrt.LK_NBLCK, 1)
        return True
    except OSError:
        return False


def _release(f):
    try:
        if fcntl:
            fcntl.flock(f.fileno(), fcntl.LOCK_UN)
        else:
            os.lseek(f.fileno(), AT, os.SEEK_SET)
            msvcrt.locking(f.fileno(), msvcrt.LK_UNLCK, 1)
    except OSError:
        pass


@contextlib.contextmanager
def held(path, wait=WAIT_S, busy='The data folder is busy ({who}); wait for it to finish and try again.'):
    """Hold the lock on `path` (created if missing; its folder must exist) for the block. `busy` is the message when
    another process or thread keeps it past `wait` seconds; {who} is filled in."""
    deadline = time.monotonic() + wait
    turn = _threads.setdefault(path, threading.RLock())
    if not turn.acquire(timeout=max(wait, 0)):
        raise DataError(busy.format(who=f'pid {os.getpid()}'), code='busy')
    try:
        with _held_by_process(path, deadline, busy):
            yield
    finally:
        turn.release()


@contextlib.contextmanager
def _held_by_process(path, deadline, busy):
    if _depth.get(path):
        _depth[path] += 1
        try:
            yield
        finally:
            _depth[path] -= 1
        return
    f = files.open_lock(path)   # held open while the lock is held; closed in the finally below
    try:
        while not _try(f):
            if time.monotonic() >= deadline:
                try:
                    f.seek(0)
                    who = f.read().strip()
                except OSError:
                    who = ''
                raise DataError(busy.format(who=who or 'another process'), code='busy')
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
