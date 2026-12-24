"""Converted bundles, cached per extract so `rebuild` doesn't re-run slow adapters (a Strava export holds
thousands of FIT files).

Derived and disposable: "raw/cache/" can be deleted at any time. An entry is used only when the
extract's hash, the adapter, its options and the conversion code (sources.code_version()) all match, so a code
change simply misses the cache. rebuild prunes entries it didn't use.
"""
import hashlib, json, os

from trainingload.platform import files


def _dir(paths):
    return os.path.join(paths.raw, 'cache')


def key(extract_sha, adapter, options, code_version):
    raw = json.dumps([extract_sha, adapter, options or {}, code_version], sort_keys=True)
    return hashlib.sha256(raw.encode()).hexdigest()[:32]


def get(paths, k):
    """(bundle, adapter_key, warnings, options) or None."""
    try:
        hit = files.read_json(os.path.join(_dir(paths), f'{k}.json'))
    except ValueError:   # cut short or damaged: converted again
        return None
    return tuple(hit) if hit else None


def put(paths, k, value):
    os.makedirs(_dir(paths), exist_ok=True)
    files.write_json(os.path.join(_dir(paths), f'{k}.json'), list(value), indent=None)


def prune(paths, keep):
    """Delete cache entries whose key is not in keep. Returns how many were removed."""
    d, n = _dir(paths), 0
    for f in os.listdir(d) if os.path.isdir(d) else []:
        if f.endswith('.json') and f[:-5] not in keep:
            os.remove(os.path.join(d, f))
            n += 1
    return n
