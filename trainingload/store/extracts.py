"""Immutable extracts and the manifest that lists them.

An extract is the raw file exactly as received, stored read-only under extracts/<id>/ and hashed in the
manifest. rebuild re-runs each extract's adapter, so the master can always be re-derived from these.
"""
import os, re, shutil
from datetime import datetime

from trainingload.platform import files

COMPOUND_EXT = ('.fit.gz', '.tcx.gz', '.gpx.gz')


def load_manifest(paths):
    return files.read_json(paths.manifest) or {
        'schema': 1, 'description': 'Fitness data extracts. Extracts are immutable; master/ is derived.', 'extracts': []}


def save_manifest(paths, man):
    files.write_json(paths.manifest, man)


def find_by_hash(man, sha):
    return next((e for e in man['extracts'] if e['sha256'] == sha), None)


def relpath(paths, stored):
    """A stored extract's path as the manifest records it (relative to the raw-data folder)."""
    return os.path.relpath(stored, paths.raw)


def path_of(paths, entry):
    return os.path.join(paths.raw, entry['path'])


def store(paths, src, pulled_at):
    """Copy src into a new extracts/<YYYY_MM_DD>[_n]/ folder, read-only. Returns (extract_id, stored path)."""
    day = (pulled_at or '')[:10]
    if not re.fullmatch(r'\d{4}-\d{2}-\d{2}', day):   # validated upstream; never let a name leave extracts/
        day = datetime.now().strftime('%Y-%m-%d')
    pulled = day.replace('-', '_')
    eid, n = pulled, 2
    while os.path.exists(os.path.join(paths.extracts, eid)):
        eid = f'{pulled}_{n}'; n += 1
    dest_dir = os.path.join(paths.extracts, eid)
    os.makedirs(dest_dir)
    low = src.lower()
    ext = next((e for e in COMPOUND_EXT if low.endswith(e)), os.path.splitext(low)[1])
    dest = os.path.join(dest_dir, 'bundle.json' if ext == '.json' else f'source{ext}')
    shutil.copy2(src, dest)   # the raw file as received; rebuild re-runs the adapter on it
    os.chmod(dest, 0o444)     # read-only: extracts are immutable
    return eid, dest


def discard(paths, extract_id):
    """Remove an extract that never made it into the manifest (an ingest that failed part-way)."""
    d = os.path.join(paths.extracts, extract_id)
    if os.path.isdir(d):
        for f in os.listdir(d):
            os.chmod(os.path.join(d, f), 0o644)
        shutil.rmtree(d)


def verify(paths):
    """[(extract id, hash ok)] for every manifest entry."""
    return [(e['id'], os.path.exists(path_of(paths, e)) and files.sha256(path_of(paths, e)) == e['sha256'])
            for e in load_manifest(paths)['extracts']]
