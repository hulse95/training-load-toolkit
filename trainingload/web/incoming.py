"""Files the athlete picks on the dashboard to bring in (ADR 0105). Each arrives on its own as raw bytes, straight to disk, as an
export can be gigabytes; then the page asks for them to be read. They wait in a private folder that goes when tl serve stops.

  POST /api/import/file   the bytes, with X-TL-File (the name, percent-encoded) and X-TL-Modified (ms): {"id": ...}
  POST /api/import        {"files": [id, ...]}: reads them in the background, as a refresh does; /api/refresh/state follows it
"""
import os
import re
import secrets
import shutil
import threading
import time
import urllib.parse

from trainingload.platform import files
from trainingload.platform.errors import DataError

MAX_FILE = 16 << 30
SPARE = 1 << 30         # disk space to leave free
MAX_WAITING = 500       # files sent and not yet asked for
KINDS = ('.zip', '.csv', '.fit', '.tcx', '.gpx', '.gz', '.json')


def clean_name(given):
    """A file name safe to write, from whatever the page says it is."""
    name = urllib.parse.unquote(given or '').replace('\\', '/').rsplit('/', 1)[-1]
    name = re.sub(r'[\x00-\x1f\x7f:*?"<>|]', '', name).lstrip('. ')
    end = re.search(r'(\.(fit|tcx|gpx|json))?\.[A-Za-z0-9]{1,8}$', name, re.I)
    ext = end.group(0) if end else ''
    return (name[:len(name) - len(ext)][:40] or 'file') + ext   # short: a name may be 255 bytes at most


class Incoming:
    """The files sent and not yet read. make_folder() gives a new private folder on the data's own disk."""
    def __init__(self, make_folder):
        self._make, self._folder, self._lock = make_folder, None, threading.Lock()
        self._have: dict[str, str] = {}

    def check(self, name, size):
        """Raises DataError for a file that won't be taken, before any of it is read."""
        if not name.lower().endswith(KINDS):
            raise DataError(f"{name}: not a file tl reads ({', '.join(KINDS)}).", code='invalid_data')
        if size <= 0:
            raise DataError(f'{name} is empty.', code='invalid_data')
        if size > MAX_FILE:
            raise DataError(f'{name} is over {MAX_FILE >> 30} GB. Bring it in with tl ingest in a terminal.')
        with self._lock:
            if len(self._have) >= MAX_WAITING:
                raise DataError(f'At most {MAX_WAITING} files at once.')
            self._folder = self._folder or self._make()
        if shutil.disk_usage(self._folder).free < size + SPARE:
            raise DataError(f'Not enough free disk space for {name}.')

    def take(self, name, size, stream, modified=None):
        """Write size bytes of stream to a file of that name; returns its id."""
        key = secrets.token_urlsafe(9)
        path = os.path.join(self._folder, key, name)
        os.makedirs(os.path.dirname(path), mode=0o700)
        try:
            files.receive(path, stream, size)
        except BaseException:
            shutil.rmtree(os.path.dirname(path), ignore_errors=True)
            raise
        if modified and 0 < modified <= time.time():   # an export is as old as its file: a newer one's values win
            os.utime(path, (modified, modified))
        with self._lock:
            self._have[key] = path
        return key

    def claim(self, ids):
        """The paths of these files, which the caller now removes when it is done (drop)."""
        with self._lock:
            if not isinstance(ids, list) or not ids or any(not isinstance(i, str) or i not in self._have for i in ids):
                raise DataError('Choose the files again: tl serve no longer has them.', code='not_found')
            return [self._have.pop(i) for i in dict.fromkeys(ids)]

    def give_back(self, paths):
        with self._lock:
            self._have.update({os.path.basename(os.path.dirname(p)): p for p in paths})

    @staticmethod
    def drop(paths):
        for p in paths:
            shutil.rmtree(os.path.dirname(p), ignore_errors=True)

    def close(self):
        """Remove whatever is left."""
        with self._lock:
            if self._folder:
                shutil.rmtree(self._folder, ignore_errors=True)
            self._folder, self._have = None, {}
