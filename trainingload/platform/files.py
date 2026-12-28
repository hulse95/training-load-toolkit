"""Small file helpers shared by every layer that does I/O: atomic writes, hashing, CSV.

Every file the toolkit writes goes through atomic_write or append_line (tools/check_architecture.py rule 13): a write
is never left half-done (a crash or a full disk leaves the old file), and the file is readable by its owner only (it
is the athlete's health data). make_private() takes group and other access off what is already there.
"""
import contextlib, csv, filecmp, hashlib, io, json, os, shutil, stat, tempfile, time, zipfile

from trainingload.platform import windows
from trainingload.platform.errors import ConfigError, DataError

PRIVATE_FILE = 0o600
BUSY_S = 5   # Windows: how long to wait for a program that has the file open


def _replace(tmp, path):
    """os.replace. Windows refuses while another program (a virus scanner, the dashboard) has path open, which lasts a moment."""
    until = time.monotonic() + BUSY_S
    while True:
        try:
            return os.replace(tmp, path)
        except PermissionError:
            if not windows.here or time.monotonic() > until:
                raise
            time.sleep(0.05)


@contextlib.contextmanager
def atomic_write(path, mode='w', **kw):
    """Open a new file to write in place of path: it replaces path only when the block finishes without an error, and
    only its owner can read it. mode: 'w' (text, kw as for open) or 'wb'."""
    if 'w' not in mode or '+' in mode:
        raise ValueError(f'atomic_write writes a whole new file (mode w or wb), not {mode!r}')
    if 'b' not in mode:
        kw['encoding'] = kw.get('encoding') or 'utf-8'   # not the system's own, which on Windows lacks most letters
        kw.setdefault('newline', '\n')   # the same bytes on every system
    folder = os.path.dirname(os.path.abspath(path))
    fd, tmp = tempfile.mkstemp(dir=folder, prefix='.' + os.path.basename(path) + '.', suffix='.tmp')   # 0o600
    try:
        with os.fdopen(fd, mode, **kw) as f:
            yield f
            f.flush()
            os.fsync(f.fileno())
        _replace(tmp, path)
    except BaseException:
        with contextlib.suppress(OSError):
            os.unlink(tmp)
        raise


def copy(src, dest):
    """Copy a file's bytes over dest (or to a new file), all or nothing: a copy cut short leaves dest as it was."""
    with open(src, 'rb') as f, atomic_write(dest, 'wb') as out:
        shutil.copyfileobj(f, out)


def receive(path, stream, size, chunk=1 << 20):
    """Write exactly size bytes read from stream to path, all or nothing; a stream that ends early is an OSError."""
    with atomic_write(path, 'wb') as out:
        left = size
        while left:
            data = stream.read(min(chunk, left))
            if not data:
                raise OSError(f'the file stopped {left} bytes early')
            out.write(data)
            left -= len(data)


def write_new(path, data):
    """Write bytes to a new file at path, owner-only, all or nothing; refused if anything is there already (a
    file the athlete has is never overwritten). The bytes go to a temporary file first, which is then linked
    into place: the link fails if path exists, even if it appeared a moment ago."""
    folder = os.path.dirname(os.path.abspath(path))
    fd, tmp = tempfile.mkstemp(dir=folder, prefix='.' + os.path.basename(path) + '.', suffix='.tmp')   # 0o600
    try:
        with os.fdopen(fd, 'wb') as f:
            f.write(data)
            f.flush()
            os.fsync(f.fileno())
        try:
            os.link(tmp, path)
        except FileExistsError:
            raise
        except OSError:   # no hard links here (a watch or USB stick as a drive): create it exclusively instead
            out = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, PRIVATE_FILE)
            try:
                with os.fdopen(out, 'wb') as f:
                    f.write(data)
                    f.flush()
                    os.fsync(f.fileno())
            except BaseException:
                with contextlib.suppress(OSError):
                    os.unlink(path)
                raise
    except FileExistsError:
        raise DataError(f'{path} already exists: give another name with -o.') from None
    finally:
        with contextlib.suppress(OSError):
            os.unlink(tmp)


def share(path, twin):
    """Make path another name for twin, a file with the same bytes, so the disk holds them once. True if it did; False,
    with nothing changed, if they differ or this disk can't. Safe with atomic_write, which replaces a name and never
    writes into a file that is there."""
    tmp = os.path.join(os.path.dirname(os.path.abspath(path)), f'.{os.path.basename(path)}.{os.getpid()}.tmp')
    try:
        if os.path.samefile(path, twin) or not filecmp.cmp(path, twin, shallow=False):
            return False
        os.link(twin, tmp)
        os.replace(tmp, path)
        return True
    except OSError:
        with contextlib.suppress(OSError):
            os.unlink(tmp)
        return False


def append_line(path, line):
    """Add one line to a log, creating it owner-only."""
    fd = os.open(path, os.O_WRONLY | os.O_APPEND | os.O_CREAT, PRIVATE_FILE)
    with os.fdopen(fd, 'a', encoding='utf-8', newline='\n') as f:
        f.write(line.rstrip('\n') + '\n')


@contextlib.contextmanager
def private_zip(path):
    """A zip file to write, readable by its owner only from the moment it exists. It is checked after writing and only
    then takes its name; a failed write leaves nothing behind."""
    tmp = path + '.part'
    old_umask = os.umask(0o077)
    try:
        try:
            with zipfile.ZipFile(tmp, 'w', zipfile.ZIP_DEFLATED) as z:
                yield z
        finally:
            os.umask(old_umask)
        with zipfile.ZipFile(tmp) as z:
            bad = z.testzip()
        if bad:
            raise DataError(f'The zip was damaged while it was written ({bad}); nothing kept. Try again or another folder.')
    except BaseException:
        if os.path.exists(tmp):
            os.remove(tmp)
        raise
    _replace(tmp, path)
    os.chmod(path, 0o600)


def open_log(path):
    """A log to add to, owner-only, for a program with nowhere else to say anything (cli/scheduled.py)."""
    return os.fdopen(os.open(path, os.O_WRONLY | os.O_APPEND | os.O_CREAT, PRIVATE_FILE), 'a', encoding='utf-8', buffering=1)


def open_lock(path):
    """A lock file opened for platform/lock.py to hold (created owner-only; its content is who holds it)."""
    return os.fdopen(os.open(path, os.O_RDWR | os.O_CREAT | os.O_APPEND, PRIVATE_FILE), 'a+', encoding='utf-8')


def write_text(path, text, encoding='utf-8'):
    with atomic_write(path, 'w', encoding=encoding) as f:
        f.write(text)


def exposed(path):
    """Whether group or others can reach path (a folder or file). On Windows, whether other accounts can."""
    try:
        if windows.here:
            return windows.exposed(path)
        return bool(os.stat(path).st_mode & 0o077)
    except OSError:
        return False


def make_private(root):
    """Take group and other access off root and everything in it, keeping the owner's own (read-only extracts stay
    read-only, scripts stay runnable). Symbolic links are left alone. Returns how many paths changed (on
    Windows the folder's own access list, which what is in it follows: 1)."""
    if windows.here:
        was = windows.exposed(root)
        windows.make_private(root)
        return int(was)
    changed = 0
    for dirpath, dirs, names in os.walk(root):
        for p in [dirpath] + [os.path.join(dirpath, n) for n in names]:
            st = os.lstat(p)
            if stat.S_ISLNK(st.st_mode) or not st.st_mode & 0o077:
                continue
            os.chmod(p, stat.S_IMODE(st.st_mode) & ~0o077)
            changed += 1
        dirs[:] = [d for d in dirs if not os.path.islink(os.path.join(dirpath, d))]
    return changed


def inside(top, name):
    """The path of `name` (a relative path from someone else: a model, a page) in the folder top, or None where it
    leads out of top, through a link, to a hidden file or folder, or is no name at all."""
    top = os.path.realpath(top)
    if not isinstance(name, str) or not name or '\0' in name or os.path.isabs(name):
        return None
    parts = name.replace('\\', '/').split('/')
    p = os.path.join(top, *parts)
    if any(not x or x.startswith('.') for x in parts) or os.path.realpath(p) != os.path.normpath(p) \
            or not os.path.normpath(p).startswith(top + os.sep):
        return None
    return p


def sha256(path):
    h = hashlib.sha256()
    with open(path, 'rb') as f:
        for chunk in iter(lambda: f.read(1 << 20), b''):
            h.update(chunk)
    return h.hexdigest()


def read_json(path, default=None):
    if not os.path.exists(path):
        return default
    with open(path, encoding='utf-8') as f:
        return json.load(f)


def write_json(path, obj, indent=1):
    with atomic_write(path) as f:
        json.dump(obj, f, indent=indent, sort_keys=False, default=str)


def _not_utf8(path):
    return ConfigError(f'{os.path.basename(path)} is not saved as UTF-8: in the spreadsheet, save it again as '
                       '"CSV UTF-8 (Comma delimited)"')


def read_csv(path):
    if not os.path.exists(path):
        return []
    try:
        with open(path, newline='', encoding='utf-8-sig') as f:   # a spreadsheet may have added a byte-order mark
            return list(csv.DictReader(f))
    except UnicodeDecodeError:
        raise _not_utf8(path) from None


def read_csv_header(path):
    """The column names of a CSV file ([] if it is empty)."""
    with open(path, newline='', encoding='utf-8-sig') as f:
        return next(csv.reader(f), [])


def write_csv(path, header, rows, encoding=None):
    with atomic_write(path, newline='', encoding=encoding) as f:
        w = csv.writer(f)
        w.writerow(header)
        w.writerows(rows)


def write_dict_csv(path, columns, rows):
    """A DictWriter: rows are dicts; missing keys are written as ''."""
    with atomic_write(path, newline='') as f:
        w = csv.DictWriter(f, fieldnames=columns)
        w.writeheader()
        for r in rows:
            w.writerow({c: r.get(c, '') for c in columns})


def read_bytes(path):
    with open(path, 'rb') as f:
        return f.read()


def read_user_text(path):
    """A CSV the athlete may have edited in a spreadsheet: UTF-8, with or without the byte-order mark one adds. Raises
    ConfigError when it was saved in another encoding."""
    try:
        return read_bytes(path).decode('utf-8-sig')
    except UnicodeDecodeError:
        raise _not_utf8(path) from None


def read_user_csv(path):
    """(column names, rows, the line each row starts on) of a CSV the athlete may have edited. The csv module leaves
    out blank lines, so counting the rows would name the wrong line in a message."""
    rd = csv.DictReader(io.StringIO(read_user_text(path), newline=''))
    rows, lines = [], []
    for r in rd:
        cells = [c for v in r.values() for c in (v if isinstance(v, list) else [v]) if c]
        rows.append(r)
        lines.append(rd.line_num - sum(len(c.splitlines()) - 1 for c in cells if '\n' in c or '\r' in c))
    return list(rd.fieldnames or []), rows, lines


def read_text(path, default=None):
    if default is not None and not os.path.exists(path):
        return default
    with open(path, encoding='utf-8') as f:
        return f.read()
