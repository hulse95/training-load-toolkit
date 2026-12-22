"""The sample store (ADR 0072): each activity's second-by-second recording in a small file of its own, read only when
something needs it, and an index with what is asked of every activity at once.

  raw/master/streams/<source>/<source_id>.json.gz   {channel: values}, equal lengths: time_s, power_w, hr_bpm, speed_mps, ...
  raw/master/streams/index.json.gz                  which imports it was made from, and per activity its spread (domain/zones.py)

Derived like the rest of the master: deleting the folder loses nothing, and ingestion/samples.py makes it again from the
extracts. The index is written last, so files from a sync that stopped part-way are simply made again.
"""
import gzip, hashlib, json, os, re, shutil

from trainingload.platform import files, unpack

INDEX = 'index.json.gz'
STAGING = '.new'                     # what a sync in progress has read; moved into place once chosen
_NAME = re.compile(r'[A-Za-z0-9_][A-Za-z0-9_.-]{0,99}')


def root(paths):
    return os.path.join(paths.master, 'streams')


def relpath(uid):
    """Where an activity's file is, in the store. An id that can't be a file name is replaced by its hash."""
    parts = [p if _NAME.fullmatch(p) else 'x' + hashlib.sha256(p.encode()).hexdigest()[:24] for p in uid.split(':', 1)]
    return os.path.join(*parts) + '.json.gz'


def _write(path, obj):
    os.makedirs(os.path.dirname(path), mode=0o700, exist_ok=True)
    data = json.dumps(obj, separators=(',', ':')).encode()
    with files.atomic_write(path, 'wb') as f:
        f.write(gzip.compress(data, 6, mtime=0))


def _read(path):
    return json.loads(unpack.gunzip_file(path, os.path.basename(path)))


def read(paths, uid):
    """{channel: values} of one activity, or None if none are stored."""
    path = os.path.join(root(paths), relpath(uid))
    return _read(path) if os.path.exists(path) else None


def index(paths):
    """The index, or {} when there is none or it can't be read (the store is then made again)."""
    try:
        out = _read(os.path.join(root(paths), INDEX))
    except (OSError, ValueError, EOFError):
        return {}
    return out if isinstance(out, dict) else {}


def save_index(paths, obj):
    _write(os.path.join(root(paths), INDEX), obj)


def staging(paths, name):
    """A folder for one import's activities while a sync reads it."""
    return os.path.join(root(paths), STAGING, name)


def stage(folder, uid, channels):
    _write(os.path.join(folder, relpath(uid)), channels)


def take(paths, folder, uid):
    """Move a staged activity into the store, in place of the one there."""
    dest = os.path.join(root(paths), relpath(uid))
    os.makedirs(os.path.dirname(dest), mode=0o700, exist_ok=True)
    os.replace(os.path.join(folder, relpath(uid)), dest)


def clear_staging(paths):
    shutil.rmtree(os.path.join(root(paths), STAGING), ignore_errors=True)


def sweep(paths, uids):
    """Remove the files of every activity not in uids (retired, forgotten). Returns how many."""
    top, keep, n = root(paths), {relpath(u) for u in uids} | {INDEX}, 0
    for folder, _, names in os.walk(top):
        for name in names:
            path = os.path.join(folder, name)
            if os.path.relpath(path, top) not in keep:
                os.remove(path)
                n += 1
    return n
