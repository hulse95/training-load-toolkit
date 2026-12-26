"""The derived master dataset: canonical activities, daily rows per (date, source), threshold snapshots.

merge() is pure: it takes a Master and a canonical bundle and returns a new Master plus counts, so rebuild and
ingest share exactly one definition of how data accumulates. load()/save() are the only file access.

Competing values are ordered by when they were observed at the source (the bundle's pulled_at), not by when they
were ingested: an old export ingested after a fresh pull fills gaps but never overwrites newer values. So the
master is the same whatever order the extracts arrived in.

save() stamps the master with the manifest state it reflects (extract count and last id); load() refuses a master
that is out of step with the manifest (e.g. a crash between the two writes) and asks for a rebuild.
"""
import hashlib, json, os
from dataclasses import dataclass, field

from trainingload.domain import schema
from trainingload.platform import clock, files
from trainingload.store import extracts, lock
from trainingload.platform.errors import ConfigError, DataError

# filled: the columns a row has from an older one, and when those were observed (_ages)
COLS = {k: v + schema.DAILY_PROVENANCE + ['filled'] for k, v in schema.DAILY.items()}
HOLDS = tuple(f for f in schema.THRESHOLD_NUMBERS if f not in ('max_hr', 'weight_kg'))
STALE_FILES = ('profile_history.json',)   # master files from schema 1, removed by rebuild


@dataclass(frozen=True)
class Master:
    activities: dict = field(default_factory=dict)                       # uid -> activity
    daily: dict = field(default_factory=lambda: {k: {} for k in COLS})   # dataset -> {(date, source): row}
    thresholds: tuple = ()                                               # snapshots in ingest order
    # windows a source said it checked completely (meta.complete, ADR 0037): {dataset, source, since, until,
    # observed}. A row of that source and dataset observed earlier, inside one, no longer exists at the source.
    checked: tuple = ()


def schema_version(paths):
    meta = files.read_json(os.path.join(paths.master, 'master_meta.json'))
    if meta is not None:
        return meta.get('schema')
    return 1 if os.path.exists(os.path.join(paths.master, 'activities.json')) else None


def require_current(paths):
    s = schema_version(paths)
    if s not in (None, schema.MASTER_SCHEMA):
        raise DataError(f'master/ is schema {s}; this toolkit reads schema {schema.MASTER_SCHEMA}. '
                        'Run: tl data rebuild  (python3 scripts/tl.py data rebuild; re-derives it from your extracts, nothing is lost)')


def built_from(man):
    """The manifest state a master derived from it reflects: the active extracts and the tombstones. `digest`
    pins both exactly; the counts are there to make the error message readable."""
    ids = [e['id'] for e in extracts.active(man)]
    gone = sorted(extracts.tombstones(man))
    digest = hashlib.sha256(json.dumps([ids, gone]).encode()).hexdigest()[:16]
    return {'extracts': len(ids), 'last': ids[-1] if ids else None, 'forgotten': len(gone), 'digest': digest}


def without(m, uids):
    """m with the activities in uids left out (forgotten). Returns (new Master, how many were dropped)."""
    keep = {u: a for u, a in m.activities.items() if u not in uids}
    return Master(keep, m.daily, m.thresholds, m.checked), len(m.activities) - len(keep)


def require_in_step(paths):
    """The master must reflect exactly the extracts the manifest lists."""
    man = extracts.load_manifest(paths)
    meta = files.read_json(os.path.join(paths.master, 'master_meta.json'))
    if (meta or {}).get('writing'):
        raise DataError('master/ was being written when tl stopped (a crash or a kill part-way through), so it may '
                        'mix old and new data. Run: tl data rebuild  (re-derives it from your extracts; nothing is lost)')
    have = (meta or {}).get('built_from') or built_from({'extracts': []})
    want = built_from(man)
    if have != want:
        raise DataError(f"master/ is out of step with the manifest (master reflects {have['extracts']} extract(s) up to "
                        f"{have['last']}, the manifest lists {want['extracts']} up to {want['last']}), probably after "
                        "an interrupted ingest or data command. "
                        "Run: tl data rebuild  (re-derives it from your extracts; nothing is lost)")


def load(paths):
    with lock.held(paths, create=False):   # never read half-way through another process's ingest
        require_current(paths)
        require_in_step(paths)
        try:
            return _read(paths)
        except (ValueError, KeyError, TypeError, ConfigError) as e:
            raise DataError(f'A file in {paths.master} is damaged ({e}). It is worked out from your imports, so nothing is '
                            'lost: tl data rebuild makes it again.') from None


def _read(paths):
    acts = {a['uid']: a for a in files.read_json(os.path.join(paths.master, 'activities.json'), [])}
    daily = {k: {(r['date'], r['source']): r for r in files.read_csv(os.path.join(paths.master, f'{k}.csv'))}
             for k in COLS}
    return Master(acts, daily, tuple(files.read_json(os.path.join(paths.master, 'thresholds.json'), [])),
                  tuple(files.read_json(os.path.join(paths.master, 'checked.json'), [])))


def save(paths, m, built):
    """built: built_from(manifest) for the manifest as it will stand once this master is current."""
    os.makedirs(paths.master, mode=0o700, exist_ok=True)
    meta = os.path.join(paths.master, 'master_meta.json')
    # first a marker that matches no manifest: until the last write below, a crash leaves a master load() refuses
    files.write_json(meta, dict(files.read_json(meta, {}) or {}, schema=schema.MASTER_SCHEMA, writing=True))
    files.write_json(os.path.join(paths.master, 'activities.json'),
                     sorted(m.activities.values(), key=lambda a: (a['start_local'], a['uid'])))
    for k, cols in COLS.items():   # always written: a dataset emptied by retire/forget must not keep its old rows
        files.write_dict_csv(os.path.join(paths.master, f'{k}.csv'), cols, [m.daily[k][key] for key in sorted(m.daily[k])])
    files.write_json(os.path.join(paths.master, 'thresholds.json'), list(m.thresholds))
    files.write_json(os.path.join(paths.master, 'checked.json'), list(m.checked))
    files.write_json(os.path.join(paths.master, 'master_meta.json'),
                     {'schema': schema.MASTER_SCHEMA, 'written_at': clock.now().isoformat(timespec='seconds'),
                      'built_from': built})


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


def _ages(row):
    """{column: when observed} for the values a daily row has from an older one ('filled': "rem_min@<time> ...")."""
    return dict(x.split('@', 1) for x in (row.get('filled') or '').split())


def _filled(ages):
    return ' '.join(f'{c}@{t}' for c, t in sorted(ages.items()))


def _seen(a, k):
    """When field k of a stored activity was observed: with the record, unless it came from an older one (_from)."""
    return (a.get('_from') or {}).get(k, a.get('_observed', ''))


def _backfill(held, a, observed):
    """held with what an earlier-observed record a adds: fields held lacks, and those held has from a record older
    still. Returns the record to store (held itself if nothing changed)."""
    take = {k: a[k] for k in schema.ACTIVITY_FIELDS if not _empty(a.get(k))
            and (_empty(held.get(k)) or (k in (held.get('_from') or {}) and _seen(held, k) < observed))}
    return dict(held, **take, _from={**(held.get('_from') or {}), **dict.fromkeys(take, observed)}) if take else held


def merge(m, bundle, extract_id, observed):
    """Returns (new Master, counts). The input Master is not modified.
    observed: schema.observed_at() of this bundle. The more recently observed record wins each field both hold;
    a field only one holds is kept either way (e.g. a power curve from an earlier file export, absent from an API
    summary). A record observed earlier than the one held is "superseded": it can only fill gaps.
    Activities: keyed by uid; unchanged records keep their stored form and provenance. Daily rows: keyed by
    (date, source). Threshold snapshots: appended when they hold a value."""
    acts = dict(m.activities)
    daily = {k: dict(v) for k, v in m.daily.items()}
    new = upd = same = older = older_rows = 0
    src = bundle['meta']['source']
    span = bundle['meta'].get('activity_days')   # it holds every session of these days: day_only ones it lacks are gone (ADR 0105)
    days = [dict(dataset='activities', source=src, since=span[0], until=span[1], observed=observed)] if span else []
    ours = {a['uid'] for a in bundle['activities']}
    replaced = [u for u, a in acts.items() if days and a['source'] == src and a.get('day_only') and u not in ours
                and span[0] <= a['start_local'][:10] <= span[1] and a.get('_observed', '') < observed]
    for u in replaced:
        del acts[u]
    for a in bundle['activities']:
        if a.get('day_only') and any(c['dataset'] == 'activities' and c['source'] == src and c['since'] <= a['start_local'][:10] <= c['until']
                                     and c['observed'] > observed for c in m.checked) and a['uid'] not in acts:
            older += 1
            continue
        a = dict(a, _extract_id=extract_id, _observed=observed)
        old = acts.get(a['uid'])
        if old is None:
            a['_first_seen'] = extract_id
            new += 1
        elif observed < old.get('_observed', ''):
            older += 1
            acts[a['uid']] = _backfill(old, a, observed)
            continue
        else:
            a['_first_seen'] = old.get('_first_seen', old.get('_extract_id'))
            kept_from = {}
            for k, v in old.items():
                if k in schema.ACTIVITY_FIELDS and _empty(a.get(k)) and not _empty(v):
                    a[k], kept_from[k] = v, _seen(old, k)
            kept_from = {k: t for k, t in kept_from.items() if t < observed}
            if kept_from:
                a['_from'] = kept_from   # so a record observed in between can still replace them
            public = lambda x: {k: v for k, v in x.items() if not k.startswith('_')}
            if public(old) == public(a):
                same += 1
                if observed > old.get('_observed', ''):   # confirmed later: an older pull ingested after can't win
                    acts[a['uid']] = {**{k: v for k, v in old.items() if k != '_from'}, '_observed': observed,
                                      **({'_from': kept_from} if kept_from else {})}
                continue
            upd += 1
        acts[a['uid']] = a
    counts = {}
    meta = bundle['meta']
    until = (meta.get('pulled_at') or observed)[:10]
    mine = [dict(dataset=k, source=src, since=meta[f'{k}_since'], until=until, observed=observed)
            for k in meta.get('complete') or [] if k in schema.DAILY and meta.get(f'{k}_since')]
    checked = list(m.checked) + mine + days
    gone = lambda k, day, seen: any(c['dataset'] == k and c['source'] == src and c['since'] <= day <= c['until']
                                    and c['observed'] > seen for c in checked)
    for k, cols in schema.DAILY.items():
        n = 0
        for r in bundle.get(k) or []:
            if not r.get('date'):
                continue
            if gone(k, r['date'], observed):   # a later complete check of this source no longer has it
                older_rows += 1
                continue
            old = daily[k].get((r['date'], src))
            row = _row(dict(r, source=src, extract_id=extract_id, observed_at=observed), COLS[k])
            if old is not None and observed < old.get('observed_at', ''):
                older_rows += 1
                ages = _ages(old)   # it fills blanks, and replaces what came from a row older still
                take = {c: row[c] for c in cols if not _empty(row[c]) and (_empty(old.get(c)) or ages.get(c, observed) < observed)}
                if take:
                    daily[k][(r['date'], src)] = dict(old, **take, filled=_filled({**ages, **dict.fromkeys(take, observed)}))
                continue
            if old is not None:
                ages, lent = _ages(old), [c for c in cols if _empty(row[c]) and not _empty(old.get(c))]
                seen = {c: ages.get(c, old.get('observed_at', '')) for c in lent}
                row.update({c: old[c] for c in lent}, filled=_filled({c: t for c, t in seen.items() if t and t < observed}))
                if all(old.get(c, '') == row[c] for c in cols if c != 'date'):
                    if observed > old.get('observed_at', ''):   # confirmed later: keep the newer observation time
                        daily[k][(r['date'], src)] = dict(old, observed_at=observed, filled=row['filled'])
                    continue
            daily[k][(r['date'], src)] = row
            n += 1
        counts[f'{k}_rows_written'] = n
        # this bundle checked a window completely: rows observed earlier there that it lacks were deleted at the source
        held = {r.get('date') for r in bundle.get(k) or []}
        drop = [key for key, row in daily[k].items() if key[1] == src and key[0] not in held
                and any(c['dataset'] == k and c['since'] <= key[0] <= c['until'] for c in mine)
                and row.get('observed_at', '') < observed]
        for key in drop:
            del daily[k][key]
        if drop:
            counts[f'{k}_rows_removed'] = len(drop)
    th = list(m.thresholds)
    t = bundle.get('thresholds') or {}
    if any(t.get(f) for f in HOLDS):   # weight or max HR alone is no threshold
        th.append(dict(t, source=src, extract_id=extract_id, pulled_at=bundle['meta'].get('pulled_at'), observed_at=observed))
    return Master(acts, daily, tuple(th), tuple(checked)), dict(activities_new=new, activities_updated=upd, activities_unchanged=same,
                                                activities_superseded=older, **({'activities_removed': len(replaced)} if replaced else {}), daily_rows_superseded=older_rows, **counts)


def activities_sha256(paths):
    return files.sha256(os.path.join(paths.master, 'activities.json'))


def coverage(acts):
    if not acts:
        return None
    ds = sorted(a['start_local'][:10] for a in acts)
    return {'first': ds[0], 'last': ds[-1]}
