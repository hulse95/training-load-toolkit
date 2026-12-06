"""The derived master dataset: canonical activities, daily rows per (date, source), threshold snapshots.

merge() is pure: it takes a Master and a canonical bundle and returns a new Master plus counts, so rebuild and
ingest share exactly one definition of how data accumulates. load()/save() are the only file access.
"""
import os
from dataclasses import dataclass, field
from datetime import datetime

from trainingload.domain import schema
from trainingload.platform import files
from trainingload.platform.errors import DataError

COLS = {k: v + schema.DAILY_PROVENANCE for k, v in schema.DAILY.items()}
STALE_FILES = ('profile_history.json',)   # master files from schema 1, removed by rebuild


@dataclass(frozen=True)
class Master:
    activities: dict = field(default_factory=dict)                       # uid -> activity
    daily: dict = field(default_factory=lambda: {k: {} for k in COLS})   # dataset -> {(date, source): row}
    thresholds: tuple = ()                                               # snapshots in ingest order


def schema_version(paths):
    meta = files.read_json(os.path.join(paths.master, 'master_meta.json'))
    if meta is not None:
        return meta.get('schema')
    return 1 if os.path.exists(os.path.join(paths.master, 'activities.json')) else None


def require_current(paths):
    s = schema_version(paths)
    if s not in (None, schema.MASTER_SCHEMA):
        raise DataError(f'master/ is schema {s}; this toolkit reads schema {schema.MASTER_SCHEMA}. '
                        'Run: python3 scripts/ingest.py rebuild  (re-derives it from your extracts; nothing is lost)')


def load(paths):
    require_current(paths)
    acts = {a['uid']: a for a in files.read_json(os.path.join(paths.master, 'activities.json'), [])}
    daily = {k: {(r['date'], r['source']): r for r in files.read_csv(os.path.join(paths.master, f'{k}.csv'))}
             for k in COLS}
    return Master(acts, daily, tuple(files.read_json(os.path.join(paths.master, 'thresholds.json'), [])))


def save(paths, m):
    os.makedirs(paths.master, exist_ok=True)
    files.write_json(os.path.join(paths.master, 'activities.json'),
                     sorted(m.activities.values(), key=lambda a: (a['start_local'], a['uid'])))
    for k, cols in COLS.items():
        if m.daily[k]:
            files.write_dict_csv(os.path.join(paths.master, f'{k}.csv'), cols, [m.daily[k][key] for key in sorted(m.daily[k])])
    files.write_json(os.path.join(paths.master, 'thresholds.json'), list(m.thresholds))
    files.write_json(os.path.join(paths.master, 'master_meta.json'),
                     {'schema': schema.MASTER_SCHEMA, 'written_at': datetime.now().isoformat(timespec='seconds')})


def remove_stale(paths):
    """Delete master files an older schema wrote (they are derived, never source data). Returns the names removed."""
    gone = []
    for f in STALE_FILES:
        p = os.path.join(paths.master, f)
        if os.path.exists(p):
            os.remove(p)
            gone.append(f)
    return gone


def _empty(v):
    return v in (None, '', {})


def _row(r, cols):
    """A daily row exactly as save() + load() would give it back: every column, values as text, blanks as ''.
    So a Master behaves the same whether it was just merged or read from disk."""
    return {c: '' if r.get(c) is None else str(r[c]) for c in cols}


def merge(m, bundle, extract_id):
    """Returns (new Master, counts). The input Master is not modified.
    Activities: keyed by uid; a later pull updates values but never drops a field it lacks (e.g. a power curve
    derived from an earlier file export, absent from an API summary). Unchanged records keep their stored form
    and provenance. Daily rows: keyed by (date, source). Threshold snapshots: appended when they hold a value."""
    acts = dict(m.activities)
    daily = {k: dict(v) for k, v in m.daily.items()}
    new = upd = same = 0
    src = bundle['meta']['source']
    for a in bundle['activities']:
        a = dict(a, _extract_id=extract_id)
        old = acts.get(a['uid'])
        if old is None:
            a['_first_seen'] = extract_id
            new += 1
        else:
            a['_first_seen'] = old.get('_first_seen', old.get('_extract_id'))
            for k, v in old.items():
                if k in schema.ACTIVITY_FIELDS and _empty(a.get(k)) and not _empty(v):
                    a[k] = v
            public = lambda x: {k: v for k, v in x.items() if not k.startswith('_')}
            if public(old) == public(a):
                same += 1
                continue
            upd += 1
        acts[a['uid']] = a
    counts = {}
    for k, cols in schema.DAILY.items():
        n = 0
        for r in bundle.get(k) or []:
            if not r.get('date'):
                continue
            old = daily[k].get((r['date'], src))
            if old is not None and all(str(old.get(c, '')) == str(r.get(c) if r.get(c) is not None else '')
                                       for c in cols if c != 'date'):
                continue
            daily[k][(r['date'], src)] = _row(dict(r, source=src, extract_id=extract_id), COLS[k])
            n += 1
        counts[f'{k}_rows_written'] = n
    th = list(m.thresholds)
    t = bundle.get('thresholds') or {}
    if any(t.get(f) for f in ('ftp_w', 'lthr', 'resting_hr')):
        th.append(dict(t, source=src, extract_id=extract_id, pulled_at=bundle['meta'].get('pulled_at')))
    return Master(acts, daily, tuple(th)), dict(activities_new=new, activities_updated=upd, activities_unchanged=same, **counts)


def activities_sha256(paths):
    return files.sha256(os.path.join(paths.master, 'activities.json'))


def coverage(acts):
    if not acts:
        return None
    ds = sorted(a['start_local'][:10] for a in acts)
    return {'first': ds[0], 'last': ds[-1]}
