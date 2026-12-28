"""Immutable extracts and the manifest that lists them.

An extract is the raw file exactly as received, or, for an adapter with trim() (a Strava export), the part of it
the toolkit reads (ADR 0016), stored read-only under extracts/<id>/ and hashed in the manifest. rebuild re-runs each extract's adapter, so the master can always be re-derived from these.

Lifecycle (ADR 0008): an extract is never edited or deleted, but it can be *retired* (manifest entry gets
"retired": {at, reason}), which leaves it out of the master until restored. An activity can be *forgotten*
(manifest "tombstones": {uid: {at, reason}}), which leaves it out of the master whichever extracts hold it, until
unforgotten. Both are recorded in the manifest, so rebuild applies them and both can be undone.

The manifest is the only list of what is held, so each entry is kept twice (ADR 0070): there and as extract.json in the
extract's folder. recovered() puts a lost or damaged manifest back together.
"""
import json, os, re, shutil, tempfile
from datetime import datetime

from trainingload.platform import clock, files
from trainingload.platform.errors import DataError

COMPOUND_EXT = ('.fit.gz', '.tcx.gz', '.gpx.gz', '.json.gz')   # .json.gz: a JSON bundle with per-second samples


def holds(paths, path):
    """Whether path is inside the raw data (extracts, the master, the inbox), where nothing but ingest writes: an
    edited FIT file must not land there (ADR 0051)."""
    raw = os.path.realpath(paths.raw)
    return os.path.realpath(os.path.abspath(path)).startswith(raw + os.sep)


ABOUT = 'extract.json'            # in each extract's folder: its manifest entry again (ADR 0070)
PREVIOUS = 'manifest.prev.json'   # the manifest before its last change
FORGOTTEN = 'forgotten.json'      # the manifest's tombstones again: no extract's own entry has them
NEW_MANIFEST = {'schema': 1, 'description': 'Fitness data extracts. Extracts are immutable; master/ is derived.'}
RECOVER = 'Run: tl data recover  (shows what it can put back from the extracts themselves; --apply writes it)'


def _manifest_at(path):
    """The manifest in this file, or None if there is none. Raises ValueError if the file is damaged."""
    man = files.read_json(path)
    if man is None and not os.path.exists(path):
        return None
    if not isinstance(man, dict) or not isinstance(man.get('extracts'), list) \
            or not all(isinstance(e, dict) and e.get('id') and e.get('path') and e.get('sha256') for e in man['extracts']):
        raise ValueError('not a manifest')
    return man


def folders(paths):
    """The names of the folders in extracts/ that hold something."""
    top = paths.extracts
    return sorted(n for n in (os.listdir(top) if os.path.isdir(top) else [])
                  if not n.startswith('.') and os.path.isdir(os.path.join(top, n)) and os.listdir(os.path.join(top, n)))


def load_manifest(paths):
    """The manifest; a new one for a folder with no extracts. One that is damaged, or gone while extracts are there, is
    refused: read as empty, a rebuild would leave the athlete with no activities and call it done (ADR 0070)."""
    try:
        man = _manifest_at(paths.manifest)
    except ValueError:
        raise DataError(f"{os.path.basename(paths.manifest)}, the list of your extracts, is damaged. Your data is still in "
                        f"extracts/. {RECOVER}") from None
    if man is None:
        n = len(folders(paths))
        if n:
            raise DataError(f"{os.path.basename(paths.manifest)}, the list of your extracts, is missing, though extracts/ "
                            f"holds {n}. {RECOVER}")
        return dict(NEW_MANIFEST, extracts=[])
    return man


def save_manifest(paths, man):
    """Write the manifest, after each extract's own copy of its entry, and keep the one before. The copies go first: a
    stop in between leaves an extract that recover() can add, not one nothing describes."""
    describe(paths, man)
    try:
        old = _manifest_at(paths.manifest)
    except ValueError:
        old = None   # damaged: the previous good one stays
    if old is not None and old != json.loads(json.dumps(man, default=str)):
        files.write_json(os.path.join(paths.raw, PREVIOUS), old)
    files.write_json(paths.manifest, man)


def _about(folder):
    """An extract folder's own copy of its entry, or None (none yet, or unreadable)."""
    try:
        e = files.read_json(os.path.join(folder, ABOUT))
    except (OSError, ValueError):
        return None
    return e if isinstance(e, dict) and e.get('id') and e.get('sha256') and e.get('path') else None


def _forgotten(paths):
    """The tombstones kept beside the manifest, or None (none kept yet, or unreadable)."""
    try:
        t = files.read_json(os.path.join(paths.raw, FORGOTTEN))
    except (OSError, ValueError):
        return None
    return t if isinstance(t, dict) else None


def describe(paths, man):
    """Keep each extract's entry in its own folder too, and the tombstones in a file of their own, where they differ from
    what is there."""
    if _forgotten(paths) != tombstones(man) and (man['extracts'] or tombstones(man)):
        files.write_json(os.path.join(paths.raw, FORGOTTEN), tombstones(man))
    for e in man['extracts']:
        folder = os.path.dirname(path_of(paths, e))
        if os.path.isdir(folder) and _about(folder) != json.loads(json.dumps(e, default=str)):
            files.write_json(os.path.join(folder, ABOUT), e)


def unlisted(paths, man):
    """The entries of extracts that say what they are but aren't in the manifest: it has lost them."""
    known = {i for e in man['extracts'] for i in [e['id'], *former_ids(e)]}
    found = (_about(os.path.join(paths.extracts, n)) for n in folders(paths))
    return [e for e in found if e and e['id'] not in known]


def recovered(paths):
    """The manifest put back together, writing nothing: (manifest, report). From the manifest if it can be read, else the
    one before it, else from nothing; then each extract's own copy of its entry, if its file still has the hash it
    gives. The report: base ('manifest', 'previous' or None), added (ids), damaged (folders whose file doesn't match),
    unknown (folders that say nothing about themselves and that no manifest lists), missing (ids listed without a
    file), forgotten_known (whether what was forgotten could be read)."""
    man, base = None, None
    for name, path in (('manifest', paths.manifest), ('previous', os.path.join(paths.raw, PREVIOUS))):
        try:
            man = _manifest_at(path)
        except ValueError:
            man = None
        if man is not None:
            base = name
            break
    man = man or dict(NEW_MANIFEST, extracts=[])
    entries, added, damaged, unknown = list(man['extracts']), [], [], []
    for name in folders(paths):
        e = _about(os.path.join(paths.extracts, name))
        at = next((i for i, x in enumerate(entries) if e and x['id'] in [e['id'], *former_ids(e)]
                   or os.path.dirname(x['path']) == relpath(paths, os.path.join(paths.extracts, name))), None)
        if at is not None and (base == 'manifest' or e is None):
            continue
        if e is None:
            unknown.append(name)
            continue
        e = dict(e, path=relpath(paths, os.path.join(paths.extracts, name, os.path.basename(e['path']))))
        p = path_of(paths, e)
        if not os.path.isfile(p) or files.sha256(p) != e['sha256']:
            if at is None:
                damaged.append(name)
        elif at is None:
            entries.append(e)
            added.append(e['id'])
        else:
            entries[at] = e   # its own copy is at least as new as the previous manifest's
    entries.sort(key=lambda e: str(e.get('ingested_at') or ''))
    gone = _forgotten(paths)
    if base != 'manifest' and gone is not None:   # as of the last change, which the previous manifest isn't
        man = dict(man, tombstones=gone)
    return dict(man, extracts=entries), dict(
        base=base, forgotten_known=base is not None or gone is not None, added=added, damaged=damaged, unknown=unknown,
        missing=[e['id'] for e in entries if not os.path.isfile(path_of(paths, e))])


def disown(paths, names):
    """Extract folders whose file isn't what was stored: their entry is kept under another name, so they no longer count
    as extracts the manifest has lost. The file stays."""
    for n in names:
        os.replace(os.path.join(paths.extracts, n, ABOUT), os.path.join(paths.extracts, n, 'extract.damaged.json'))


def set_aside(paths):
    """Keep a damaged manifest beside the new one, in case it is wanted. Returns its name, or None if it isn't damaged."""
    try:
        _manifest_at(paths.manifest)
        return None
    except ValueError:
        name = f'manifest.damaged-{clock.now():%Y-%m-%d_%H%M%S}.json'
        with files.atomic_write(os.path.join(paths.raw, name), 'wb') as f:
            f.write(files.read_bytes(paths.manifest))
        return name


def active(man):
    """The manifest entries the master is built from: every extract that isn't retired, in manifest order."""
    return [e for e in man['extracts'] if not e.get('retired')]


def tombstones(man):
    """{uid: {at, reason}}: activities left out of the master."""
    return man.get('tombstones') or {}


def former_ids(entry):
    """Every id an extract had before tl data relabel renamed it, oldest first."""
    v = entry.get('renamed_from')
    return [v] if isinstance(v, str) else list(v or [])


def find(man, extract_id):
    """The entry with this id, or the one renamed from it (tl data relabel keeps former ids in renamed_from)."""
    return next((e for e in man['extracts'] if e['id'] == extract_id), None) \
        or next((e for e in man['extracts'] if extract_id in former_ids(e)), None)


STAMP = '%Y-%m-%d-%H-%M'   # an id starts with when the data was retrieved, local time, to the minute
CURRENT_ID = re.compile(r'\d{4}-\d{2}-\d{2}-\d{2}-\d{2}_[a-z0-9_-]+')   # YYYY-MM-DD-HH-MM_<source>_<method>[_mode][_n]


def stamp(pulled_at, ingested_at=None):
    """YYYY-MM-DD-HH-MM, local time: when the source says the data was pulled, if it gives a time of day (a UTC time
    is converted), else when it was ingested, else now."""
    for v in (pulled_at, ingested_at):
        if isinstance(v, str) and len(v) >= 16:
            try:
                t = datetime.fromisoformat(v.replace('Z', '+00:00'))
            except ValueError:
                continue
            return (t.astimezone() if t.tzinfo else t).strftime(STAMP)
    return clock.now().strftime(STAMP)


def label(source, method, mode=None, pull=False):
    """The part of an extract's name after the date: 'garmin_browser_full', 'strava_export', 'wahoo_file'."""
    parts = [source, method] + ([mode] if pull and mode in ('full', 'incremental') else [])
    return '_'.join(re.sub(r'[^a-z0-9]+', '-', str(p).lower()).strip('-') for p in parts if p)


def free_id(paths, base, taken=()):
    eid, n = base, 2
    while os.path.exists(os.path.join(paths.extracts, eid)) or eid in taken:
        eid = f'{base}_{n}'; n += 1
    return eid


def find_by_hash(man, *shas):
    """The extract stored with one of these hashes, cut down from a file with one (source_sha256), or whose trimmed
    contents have one (content_sha256)."""
    shas = {s for s in shas if s}
    return next((e for e in man['extracts'] if e['sha256'] in shas or e.get('source_sha256') in shas
                 or e.get('content_sha256') in shas), None)


def relpath(paths, stored):
    """A stored extract's path as the manifest records it (relative to the raw-data folder)."""
    return os.path.relpath(stored, paths.raw).replace(os.sep, '/')   # the same on every system: a data folder can move


def path_of(paths, entry):
    return os.path.join(paths.raw, entry['path'])


READ_ONLY = 0o400   # a stored extract
WRITABLE = 0o600    # for the moment it is replaced (tl data trim) or removed


def store(paths, src, when, name=''):
    """Copy src into a new extracts/<YYYY-MM-DD-HH-MM>_<name>[_n]/ folder, read-only; when is stamp()'s, name is
    label()'s. Returns (extract_id, stored path)."""
    if not re.fullmatch(r'\d{4}-\d{2}-\d{2}-\d{2}-\d{2}', when or ''):   # never let a name leave extracts/
        when = clock.now().strftime(STAMP)
    name = re.sub(r'[^a-z0-9_-]+', '-', name.lower()).strip('-_')
    eid = free_id(paths, when + (f'_{name}' if name else ''))
    dest_dir = os.path.join(paths.extracts, eid)
    os.makedirs(dest_dir, mode=0o700)
    low = src.lower()
    ext = next((e for e in COMPOUND_EXT if low.endswith(e)), os.path.splitext(low)[1])
    dest = os.path.join(dest_dir, 'bundle.json' if ext == '.json' else f'source{ext}')
    try:
        tmp = os.path.join(dest_dir, '.copy')
        files.copy(src, tmp)   # the raw file as received; rebuild re-runs the adapter on it
        shutil.copystat(src, tmp)
        os.chmod(tmp, READ_ONLY)
        os.replace(tmp, dest)   # extracts are immutable, and hold health data: read-only, for their owner only
    except BaseException:   # a full disk: no half-copied folder stays behind
        discard(paths, eid)
        raise
    return eid, dest


def rename(paths, entry, new_id):
    """Move an extract's folder to extracts/<new_id>/ and update its entry (not saved): every former id is kept in
    renamed_from. The file itself, and so its hash, is unchanged."""
    old_dir = os.path.dirname(path_of(paths, entry))
    new_dir = os.path.join(paths.extracts, new_id)
    os.rename(old_dir, new_dir)
    entry.update(renamed_from=former_ids(entry) + [entry['id']], id=new_id,
                 path=relpath(paths, os.path.join(new_dir, os.path.basename(entry['path']))))
    return old_dir, new_dir


def scratch(paths, prefix):
    """A new hidden temporary folder in the raw-data folder (same disk as extracts/); the caller removes it."""
    os.makedirs(paths.raw, mode=0o700, exist_ok=True)
    return tempfile.mkdtemp(prefix=prefix, dir=paths.raw)


IMPORTS = '.import-'   # scratch folders of files sent to tl serve and not read yet (ADR 0105)


def sweep_imports(paths, older_s=86400):
    """Remove such folders a killed tl serve left behind: those untouched for a day, as another may be running."""
    for name in os.listdir(paths.raw) if os.path.isdir(paths.raw) else ():
        p = os.path.join(paths.raw, name)
        if name.startswith(IMPORTS) and os.path.isdir(p) and clock.now().timestamp() - os.path.getmtime(p) > older_s:
            shutil.rmtree(p, ignore_errors=True)


TRIM_FOR = 'extract.txt'   # in a .trim- folder: the extract being swapped (its path in the manifest)


def recover_trims(paths):
    """Put back an extract a trim was swapping when tl was killed (ADR 0016): its original is in raw/.trim-*/untrimmed.
    If the manifest still has the original's hash it goes back in place; if it has the trimmed one's, the trim had
    finished and the folder is only removed. Returns the extract paths put back."""
    back = []
    if not os.path.isdir(paths.raw):
        return back
    man = None
    for name in os.listdir(paths.raw):
        work = os.path.join(paths.raw, name)
        orig, note = os.path.join(work, 'untrimmed'), os.path.join(work, TRIM_FOR)
        if not (name.startswith('.trim-') and os.path.isfile(orig) and os.path.isfile(note)):
            continue
        man = man or load_manifest(paths)
        rel = files.read_text(note).strip()
        e = next((x for x in man.get('extracts', []) if x.get('path') == rel), None)
        if e and files.sha256(orig) == e.get('sha256'):
            p = os.path.join(paths.raw, rel)
            if os.path.exists(p):
                os.chmod(p, WRITABLE)
            os.replace(orig, p)
            os.chmod(p, READ_ONLY)
            back.append(p)
        shutil.rmtree(work, ignore_errors=True)
    return back


def discard(paths, extract_id):
    """Remove an extract that never made it into the manifest (an ingest that failed part-way)."""
    d = os.path.join(paths.extracts, extract_id)
    if os.path.isdir(d):
        for f in os.listdir(d):
            os.chmod(os.path.join(d, f), WRITABLE)
        shutil.rmtree(d)


def verify(paths):
    """[(extract id, hash ok)] for every manifest entry."""
    return [(e['id'], os.path.exists(path_of(paths, e)) and files.sha256(path_of(paths, e)) == e['sha256'])
            for e in load_manifest(paths)['extracts']]


BACKUP_DIRS = ('extracts', 'connectors', 'inbox')   # under the raw folder; master/ and cache/ are derived
BACKUP_FILES = ('manifest.json', PREVIOUS, FORGOTTEN, 'layout.json')


def backup_members(paths):
    """[(absolute path, path relative to the raw folder)] of everything in the raw folder that can't be re-derived:
    the extracts and manifest, connector state, and files waiting in the inbox. Not master/ or cache/ (rebuild
    regenerates them) or the lock file."""
    out = []
    for name in BACKUP_FILES:
        p = os.path.join(paths.raw, name)
        if os.path.isfile(p):
            out.append((p, name))
    for d in BACKUP_DIRS:
        top = os.path.join(paths.raw, d)
        for dirpath, dirs, names in os.walk(top):
            dirs.sort()
            for n in sorted(names):
                if n.startswith('.') or n.endswith('.tmp'):
                    continue
                p = os.path.join(dirpath, n)
                out.append((p, os.path.relpath(p, paths.raw).replace(os.sep, '/')))
    return out


def raw_folder_name(paths):
    return os.path.basename(paths.raw)
