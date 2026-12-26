"""Source adapters. Each turns one source's raw export into a canonical bundle (see schema.py, docs/SCHEMA.md).

Two kinds of adapter module:
  JSON adapters (raw export is a JSON document)
    KEY, detect(raw) -> bool, validate_raw(raw) -> (errors, warnings), to_canonical(raw, options) -> bundle
  File adapters (raw export is a zip, FIT, TCX, GPX, ...)
    KEY, EXTENSIONS, read(path, options, progress=None) -> (bundle, errors, warnings)
    optional: claims(path) -> bool, for a file whose extension another adapter shares (a WHOOP zip vs a Strava zip);
    trim(src, dest) and is_export_folder(path), to store a cut-down copy and to accept the unzipped folder (ADR 0016).
    progress, if given, is called as progress(done, total) while a long read goes on (the CLI shows it).

A file that is already a canonical bundle (schema 2, e.g. written by an agent from an MCP connector) needs
no adapter: it is ingested as-is and validated against the canonical schema.

options: adapter settings given at ingest (e.g. {"tz": "Europe/London"}). They are recorded in the manifest so
`rebuild` re-runs the adapter exactly as at ingest.
"""
import ast, hashlib, json, os

from trainingload.domain import metrics, ratings, schema
from trainingload.platform import unpack
from trainingload.sources import (activity_files, apple_health, garmin, garmin_api, garmin_export, strava_api, strava_export,
                                  trainingpeaks_export, whoop_export)

JSON_ADAPTERS = {m.KEY: m for m in (garmin_api, garmin, strava_api)}   # garmin_api first: garmin would match it too
FILE_ADAPTERS = {m.KEY: m for m in (apple_health, whoop_export, garmin_export, trainingpeaks_export, strava_export, activity_files)}
ADAPTERS = {**JSON_ADAPTERS, **FILE_ADAPTERS}


_CODE_VERSIONS: dict[str | None, str] = {}
_PKG = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))   # trainingload/


def _module_file(name):
    """trainingload.x.y -> its .py file (a package -> its __init__.py), or None if it isn't one of ours."""
    if not name.startswith('trainingload.'):
        return None
    base = os.path.join(_PKG, *name.split('.')[1:])
    for f in (base + '.py', os.path.join(base, '__init__.py')):
        if os.path.isfile(f):
            return f
    return None


def _imports(path):
    """The toolkit modules a file imports (a name imported from a package counts as its module if it is one)."""
    with open(path, 'rb') as f:
        tree = ast.parse(f.read(), path)
    out = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            out.update(_module_file(a.name) for a in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module and node.level == 0:
            for a in node.names:
                out.add(_module_file(f'{node.module}.{a.name}') or _module_file(node.module))
    return out - {None}


def _closure(files_):
    """files_ plus every toolkit module they import, directly or not. This registry's own imports are not followed
    (it imports every adapter); its file is hashed as part of every version instead."""
    seen, todo = set(), list(files_)
    while todo:
        f = todo.pop()
        if f in seen:
            continue
        seen.add(f)
        if f != __file__:
            todo.extend(_imports(f))
    return seen


def code_version(adapter=None):
    """A hash of the code that turns a raw file into a canonical bundle with this adapter: the adapter module, every
    toolkit module it imports (directly or not), this registry, and what _finish runs (the schema, the stream
    metrics). Cached conversions are only reused while it is unchanged, so changing one adapter re-reads only that
    adapter's extracts. An unknown adapter or None (an old extract whose adapter was detected when read) covers every
    adapter."""
    key = adapter if adapter in ADAPTERS or adapter == 'canonical' else None
    if key not in _CODE_VERSIONS:
        mods = [ADAPTERS[key]] if key in ADAPTERS else [] if key == 'canonical' else list(ADAPTERS.values())
        parts = sorted(_closure([__file__, schema.__file__, metrics.__file__, ratings.__file__] + [m.__file__ for m in mods]))
        h = hashlib.sha256()
        for p in parts:
            h.update(os.path.relpath(p, _PKG).encode() + b'\0')
            with open(p, 'rb') as f:
                h.update(f.read())
        _CODE_VERSIONS[key] = h.hexdigest()[:16]
    return _CODE_VERSIONS[key]


def reads_in_parallel(adapter):
    """True if this adapter reads one input with worker processes itself (READS_IN_PARALLEL), so a caller running
    several conversions in workers runs this one in its own process instead."""
    return bool(getattr(ADAPTERS.get(adapter or ''), 'READS_IN_PARALLEL', False))


def trimmer(path, adapter=None):
    """The adapter module that stores a cut-down copy of this input (trim(src, dest)), or None to store it as is.
    An unzipped export folder (Garmin, Strava, WHOOP, Apple Health) counts as that export; a JSON bundle, the adapter that reads it (Garmin:
    locations removed, ADR 0030)."""
    key = adapter or folder_adapter(path) or _file_adapter_for(path) or _json_adapter_for(path)
    m = ADAPTERS.get(key)
    return m if m is not None and hasattr(m, 'trim') else None


def _json_adapter_for(path):
    """The JSON adapter whose bundle this file is (read to tell), or None."""
    if not (os.path.isfile(path) and path.lower().endswith(('.json', '.json.gz'))):
        return None
    try:
        if path.lower().endswith('.gz'):
            raw = json.loads(unpack.gunzip_file(path, os.path.basename(path)).decode('utf-8'))
        else:
            with open(path, encoding='utf-8') as f:
                raw = json.load(f)
    except (UnicodeDecodeError, ValueError, OSError, EOFError, RecursionError):
        return None
    raw = {'activities': raw} if isinstance(raw, list) else raw
    key = detect(raw) if isinstance(raw, dict) else None
    return key if key in JSON_ADAPTERS else None


def folder_adapter(path):
    """The adapter whose unzipped export this folder is, or None."""
    return next((m.KEY for m in FILE_ADAPTERS.values() if hasattr(m, 'is_export_folder') and m.is_export_folder(path)), None)


def _file_adapter_for(path):
    p = path.lower()
    fits = [m for m in FILE_ADAPTERS.values() if p.endswith(m.EXTENSIONS)]
    claimed = next((m for m in fits if hasattr(m, 'claims') and m.claims(path)), None)
    if claimed:
        return claimed.KEY
    return next((m.KEY for m in fits if not hasattr(m, 'claims')), None)


PULLS = ('browser', 'api', 'mcp')   # methods that fetch a window of data, so the name says full or incremental


def method(adapter):
    """How data reached the toolkit, from the adapter that read it: browser, api, export, file or bundle."""
    m = ADAPTERS.get(adapter or '')
    return getattr(m, 'METHOD', None) or 'bundle'


def detect(raw):
    if raw.get('schema') == schema.CANONICAL_SCHEMA:
        return 'canonical'
    for key, m in JSON_ADAPTERS.items():
        try:
            if m.detect(raw):
                return key
        except (AttributeError, TypeError):   # e.g. a meta that isn't an object: not that adapter's file
            continue
    return None


def _not_json(name):
    raise ValueError(f'{name} is not a JSON number')


def load(path, adapter=None, options=None, progress=None):
    """Raw file -> canonical bundle. Returns (bundle, adapter_key, errors, warnings, options).
    The bundle is None when errors are found. options comes back with any defaults the adapter resolved."""
    options = dict(options or {})
    key = adapter or _file_adapter_for(path)
    if key in FILE_ADAPTERS:
        try:
            bundle, errs, warns = FILE_ADAPTERS[key].read(path, options, progress=progress)
        except (AttributeError, KeyError, TypeError, ValueError, IndexError) as e:   # parts of the wrong shape
            return None, key, [f'{os.path.basename(path)} is malformed ({type(e).__name__}: {e})'], [], options
        if errs:
            return None, key, errs, warns, options
        return _finish(bundle, key, errs, warns, options)
    try:
        if path.lower().endswith('.json.gz'):   # a connector's bundle with per-second samples, stored compressed
            raw = json.loads(unpack.gunzip_file(path, os.path.basename(path)).decode('utf-8'), parse_constant=_not_json)
        else:
            with open(path, encoding='utf-8') as f:
                raw = json.load(f, parse_constant=_not_json)
    except (ValueError, OSError, EOFError, RecursionError) as e:   # ValueError: bad JSON, bad UTF-8
        return None, key, [f'not JSON and no file adapter for this extension ({os.path.basename(path)}): {e}'], [], options
    if isinstance(raw, list):   # a bare list of activities (e.g. a connector's raw response)
        raw = {'activities': raw}
    if not isinstance(raw, dict):
        return None, key, [f'{os.path.basename(path)} holds {type(raw).__name__}, not an activity bundle'], [], options
    try:
        return _convert(raw, key, options)
    except (AttributeError, KeyError, TypeError, ValueError, IndexError) as e:   # parts of the wrong shape
        return None, key, [f'{os.path.basename(path)} is malformed ({type(e).__name__}: {e})'], [], options


def _convert(raw, key, options):
    key = key or detect(raw)
    if key is None:
        return None, None, ['unrecognised file: not a canonical bundle (schema 2) and no adapter matched '
                            f'({", ".join(ADAPTERS)})'], [], options
    errs, warns = [], []
    if key == 'canonical':
        bundle = raw
        bundle.setdefault('meta', {}).setdefault('adapter', 'canonical')
    else:
        if key not in JSON_ADAPTERS:
            return None, key, [f'no adapter "{key}" (have: {", ".join(ADAPTERS)})'], [], options
        errs, warns = JSON_ADAPTERS[key].validate_raw(raw)
        if errs:
            return None, key, errs, warns, options
        bundle = JSON_ADAPTERS[key].to_canonical(raw, options)
    return _finish(bundle, key, errs, warns, options)


def _finish(bundle, key, errs, warns, options):
    e2, w2 = schema.validate(bundle)
    if e2:
        return None, key, errs + e2, warns + w2, options
    bundle = schema.clean_bundle(bundle)
    for a in bundle['activities']:
        if ratings.rated(a):
            a.setdefault('rated_source', a['source'])
    # reduce any streams to summary fields; the master never stores samples (the extract keeps them)
    bundle['activities'] = [metrics.derive_activity(a) for a in bundle['activities']]
    return bundle, key, errs, warns + w2, options
