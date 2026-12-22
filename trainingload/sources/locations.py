"""Where an activity happened, taken out of a stored JSON bundle (ADR 0030). Used by the Garmin adapters' trim().

Garmin's activity summaries carry start and end coordinates, bounds, a place name and a map-track flag. The toolkit
never reads them, and a run from home is a home address, so the extract doesn't keep them. KEY matches the keys the
Garmin connectors drop at the source (connectors/garmin_api.LOCATION, garmin_pull.js; a test keeps them equal).

trim() is deterministic (0016): JSON in the source's key order, one fixed layout, and gzip with no name and no
time in its header, so one input always gives the same bytes. content_sha256 is the hash of the JSON written,
before compression, so a different zlib build can't change it.
"""
import gzip, hashlib, json, os, re, shutil

from trainingload.platform import unpack

KEY = re.compile(r'latitude|longitude|polyline|^locationname$', re.I)
NOTE = 'activity locations removed (coordinates, place name, map track; ADR 0030)'


def _read(path):
    if path.lower().endswith('.gz'):
        return unpack.gunzip_file(path, os.path.basename(path))
    with open(path, 'rb') as f:
        return f.read()


def _drop(x, gone):
    """Remove location keys from a dict and every dict inside it; the names removed go into `gone`."""
    if isinstance(x, dict):
        for k in [k for k in x if isinstance(k, str) and KEY.search(k)]:
            del x[k]
            gone.add(k)
        for v in x.values():
            _drop(v, gone)
    elif isinstance(x, list):
        for v in x:
            _drop(v, gone)


def activities(raw):
    """The activity summaries of a bundle: its 'activities' list (or a bare list)."""
    acts = raw.get('activities') if isinstance(raw, dict) else raw
    return acts if isinstance(acts, list) else []


def _activity_locations(raw, gone):
    _drop(activities(raw), gone)


def has_locations(path, clean=_activity_locations):
    gone: set = set()
    clean(json.loads(_read(path)), gone)
    return bool(gone)


def trim(src, dest, clean=_activity_locations):
    """Write src without location keys in its activities to dest (gzipped if dest ends .gz). An input with none is
    copied byte for byte. clean(raw, gone): what to take out (another adapter's own keys), naming them in gone.
    Returns dict(content_sha256, removed: key names, unreadable: [], left_out: [])."""
    text = _read(src)
    raw = json.loads(text)
    gone: set = set()
    clean(raw, gone)
    if not gone:
        shutil.copyfile(src, dest)
        return dict(content_sha256=hashlib.sha256(text).hexdigest(), removed=[], unreadable=[], left_out=[])
    data = json.dumps(raw, separators=(',', ':'), ensure_ascii=False).encode('utf-8')
    if dest.lower().endswith('.gz'):
        with open(dest, 'wb') as f, gzip.GzipFile(filename='', fileobj=f, mode='wb', compresslevel=9, mtime=0) as gz:
            gz.write(data)
    else:
        with open(dest, 'wb') as f:
            f.write(data)
    return dict(content_sha256=hashlib.sha256(data).hexdigest(), removed=sorted(gone), unreadable=[], left_out=[])


def stored_digest(path):
    """content_sha256 of a stored extract: the hash of its JSON, uncompressed."""
    return hashlib.sha256(_read(path)).hexdigest()


def stored_name(src):
    """The name a trimmed copy is written under: the input's extension decides how the extract is stored."""
    low = os.path.basename(src).lower()
    return 'source.json.gz' if low.endswith('.json.gz') else 'bundle.json'
