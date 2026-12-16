"""What an export takes from the data store (ADR 0045): every source's records, the second-by-second samples, and the
stored originals. Reads only; ops/export.py decides the layout and writes the zip."""
import json, os, zipfile

from trainingload.domain import schema
from trainingload.ingestion import service
from trainingload.platform import files, unpack
from trainingload.store import extracts, lock, master

# samples as sources name them -> the export's columns. A channel that isn't here keeps its own name
CHANNELS = {'time': 'time_s', 'watts': 'power_w', 'heartrate': 'hr_bpm', 'cadence': 'cadence_rpm', 'velocity_smooth': 'speed_mps',
            'distance': 'distance_m', 'altitude': 'altitude_m', 'temp': 'temp_c', 'grade_smooth': 'grade_pct'}
POSITION = ('latlng',)   # never in a table; a stored Strava file keeps its track, in originals/
PROVENANCE = {'_extract_id': 'extract_id', '_observed': 'observed_at'}   # other keys starting with _ are bookkeeping


def held(paths):
    """The store lock: one consistent state for the whole export."""
    return lock.held(paths, create=False)


def _columns(declared, rows, skip=()):
    """The declared columns, then any other the rows hold, so a field added later is exported without a change here."""
    extra = sorted({k for r in rows for k in r} - set(declared) - set(skip))
    return list(declared) + [k for k in extra if not k.startswith('_')]


def tables(paths):
    """{table: (columns, rows as dicts)}: each source's records as the master holds them."""
    m = master.load(paths)
    acts = sorted(m.activities.values(), key=lambda a: (a['start_local'], a['uid']))
    cols = _columns([f for f in schema.ACTIVITY_FIELDS if f not in ('streams', 'mean_max_power')], acts, skip=('streams', 'mean_max_power'))
    out = {'source_activities': (cols + list(PROVENANCE.values()), [{**a, **{new: a.get(old) for old, new in PROVENANCE.items()}} for a in acts]),
           'source_power_curves': (['uid', 'seconds', 'watts'], [dict(uid=a['uid'], seconds=int(s), watts=w) for a in acts for s, w in
                                   sorted((a.get('mean_max_power') or {}).items(), key=lambda x: int(x[0]))])}
    for name, rows in m.daily.items():
        mine = [rows[k] for k in sorted(rows)]
        out[f'source_{name}'] = (_columns(schema.DAILY[name] + schema.DAILY_PROVENANCE, mine, skip=('filled',)), mine)
    out['thresholds'] = (_columns(('source', 'observed_at', *schema.THRESHOLD_FIELDS), m.thresholds), list(m.thresholds))
    return out


def _channels(st, estimated):
    """{column: values} of one activity's samples, in any of the forms a source stores them."""
    if isinstance(st, list):
        st = {s.get('type'): s for s in st}
    out = {}
    for k, v in st.items():
        v = v.get('data') if isinstance(v, dict) else v
        if isinstance(v, list) and v and k not in POSITION:
            out['power_estimated_w' if k == 'watts' and estimated else CHANNELS.get(k, k)] = v
    return out


def _in_extract(path, source):
    """(uid, channels) for each activity of a stored JSON bundle that has samples."""
    raw = json.loads(unpack.gunzip_file(path, os.path.basename(path)) if path.endswith('.gz') else files.read_bytes(path))
    if not isinstance(raw, dict):
        return
    streams = raw.get('streams') if isinstance(raw.get('streams'), dict) else {}
    for a in raw.get('activities') or []:
        aid = str(a.get('activityId') or a.get('id') or a.get('source_id') or '')
        st = streams.get(aid) or a.get('streams')
        if aid and st:
            yield f'{source}:{aid}', _channels(st, a.get('device_watts') is False)


def samples(paths, progress=None):
    """(uid, {column: values}) for every activity with stored samples, once each: the most recently fetched. Forgotten
    activities are left out. One extract is in memory at a time."""
    man = extracts.load_manifest(paths)
    seen = set(extracts.tombstones(man))
    todo = [e for e in extracts.active(man) if e['path'].endswith(('.json', '.json.gz'))]
    todo.sort(key=lambda e: schema.observed_at(e.get('pulled_at'), e.get('ingested_at')))
    todo.reverse()   # not reverse=True: of two from the same moment the later import wins, as in the master
    for i, e in enumerate(todo):
        if progress:
            progress(i, len(todo), 'second-by-second samples')
        for uid, channels in _in_extract(extracts.path_of(paths, e), service.source_of(e)):
            if uid not in seen and channels:
                seen.add(uid)
                yield uid, channels


def originals(paths):
    """(name, read()) for every file you imported, as stored. An export you imported as a zip is laid out as its files,
    so the FIT and GPX files in it can go straight to another platform."""
    for e in extracts.load_manifest(paths)['extracts']:
        p = extracts.path_of(paths, e)
        if p.endswith('.zip'):
            with zipfile.ZipFile(p) as z:
                for name in z.namelist():
                    parts = name.replace('\\', '/').split('/')
                    if name.endswith('/') or '..' in parts or parts[0] in ('', '.') or ':' in parts[0]:   # never a path that leaves the folder
                        continue
                    yield f"{e['id']}/{'/'.join(parts)}", lambda z=z, name=name: unpack.member(z, name)
        else:
            yield f"{e['id']}/{os.path.basename(p)}", lambda p=p: files.read_bytes(p)

