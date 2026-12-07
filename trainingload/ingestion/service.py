"""Ingestion use cases: ingest a file, rebuild the master, report status and pull windows.

Each function returns data and raises ToolkitError on a problem the user can fix; printing is the CLI's job.
"""
import json, os
from datetime import date, datetime, timedelta

from trainingload import sources
from trainingload.domain import combine, schema
from trainingload.platform import files
from trainingload.platform.errors import DataError, ToolkitError
from trainingload.store import cache, extracts, lock, master

LOOKBACK_DAYS = 14   # re-pull overlap: catches late syncs and edits to recent activities
DAILY_REPULL_DAYS = 7   # overnight values can finalise late
DAILY_FIRST_PULL_DAYS = {'hrv': 365, 'rhr': 3650, 'sleep': 730}   # history requested when a dataset is new


def parse_options(pairs):
    out = {}
    for p in pairs or []:
        if '=' not in p:
            raise ToolkitError(f'--option {p}: expected key=value')
        k, v = p.split('=', 1)
        out[k.strip()] = v.strip()
    return out


def load_bundle(path, adapter=None, options=None, label=''):
    """Raw file -> canonical bundle via its adapter. Returns (bundle, adapter_key, warnings, options)."""
    bundle, key, errs, warns, options = sources.load(path, adapter, options)
    if errs:
        raise DataError(f'Bundle rejected{" " + label if label else ""}; nothing written.', errs)
    return bundle, key, warns, options


def load_cached(paths, path, sha, adapter, options, label=''):
    """load_bundle, reusing the cached conversion of this exact file, adapter, options and code when there is one.
    Returns (result, cache key)."""
    k = cache.key(sha, adapter, options, sources.code_version())
    hit = cache.get(paths, k)
    if hit is not None:
        return hit, k
    res = load_bundle(path, adapter, options, label)
    cache.put(paths, k, res)
    return res, k


REMOVE_BY_DEFAULT = ('garmin',)   # adapters whose input is a throwaway download (garmin_pull.js); others are kept


def ingest(paths, src, adapter=None, options=None, keep=None):
    """Validate src, file it as an immutable extract, merge it into the master. Returns a result dict.
    keep: True keeps src, False removes it, None (default) removes it only for REMOVE_BY_DEFAULT adapters, so a
    user's own FIT file or export zip is never deleted unless asked. A read-only copy is kept in extracts/ either way.
    If anything fails after the extract is stored, the extract is removed again and nothing is half-written.
    Holds the store lock throughout, so concurrent tl processes take turns."""
    src = os.path.abspath(src)
    if not os.path.isfile(src):
        raise DataError(f'No such file: {src}')
    with lock.held(paths):
        return _ingest(paths, src, adapter, options, keep)


def _ingest(paths, src, adapter, options, keep):
    master.require_current(paths)
    bundle, key, warns, options = load_bundle(src, adapter, options)
    man = extracts.load_manifest(paths)
    src_hash = files.sha256(src)
    dup = extracts.find_by_hash(man, src_hash)
    if dup and dup.get('retired'):
        raise DataError(f"Already ingested as extract {dup['id']}, which is retired ({dup['retired'].get('reason') or 'no reason'}); "
                        f"nothing written. To use it again: tl data restore {dup['id']}")
    if dup:
        raise DataError(f"Already ingested as extract {dup['id']}; nothing written.")
    # cache the conversion under the options as resolved (what the manifest records), so rebuild reuses it
    cache.put(paths, cache.key(src_hash, key, options, sources.code_version()), (bundle, key, warns, options))

    meta = bundle['meta']
    m0 = master.load(paths)
    missing = []
    if meta.get('mode') == 'full' and m0.activities:
        # full reconcile: activities from this source that it no longer returns (deleted/merged at the source)
        ids = {a['uid'] for a in bundle['activities']}
        missing = sorted(u for u, a in m0.activities.items() if a['source'] == meta['source'] and u not in ids)
        # (activities already forgotten aren't in m0, so they are never reported again)
        if missing:
            warns.append(f'{len(missing)} master activities absent from this full pull (kept; listed in manifest)')
    before = master.built_from(man)
    eid, dest = extracts.store(paths, src, meta.get('pulled_at'))
    ingested_at = datetime.now().isoformat(timespec='seconds')
    try:
        m1, res = master.merge(m0, bundle, eid, schema.observed_at(meta.get('pulled_at'), ingested_at))
        m1, res['activities_forgotten'] = master.without(m1, extracts.tombstones(man))
        if res['activities_forgotten']:
            warns.append(f"{res['activities_forgotten']} activities in this file are forgotten (tl data forget) and stay out of the master")
        res['missing_from_source'] = missing
        master.save(paths, m1, master.built_from(dict(man, extracts=man['extracts'] + [{'id': eid}])))
        entry = {
            'id': eid, 'path': extracts.relpath(paths, dest), 'sha256': src_hash, 'bytes': os.path.getsize(dest),
            'source': meta['source'], 'adapter': key, 'adapter_options': options, 'source_detail': meta.get('source_detail'),
            'pulled_at': meta.get('pulled_at'), 'ingested_at': ingested_at,
            'mode': meta.get('mode'), 'since': meta.get('since'),
            'hrv_since': meta.get('hrv_since'), 'rhr_since': meta.get('rhr_since'), 'sleep_since': meta.get('sleep_since'),
            'n_activities': len(bundle['activities']), 'n_hrv': len(bundle.get('hrv') or []),
            'n_rhr': len(bundle.get('rhr') or []), 'n_sleep': len(bundle.get('sleep') or []),
            'activity_coverage': master.coverage(bundle['activities']), 'merge': res,
            'master_after': {'activities': len(m1.activities), 'sha256': master.activities_sha256(paths)},
            'failed_windows': meta.get('failed_windows', []), 'partial': bool(meta.get('partial')),
            'warnings': warns, 'notes': meta.get('notes', ''),
        }
        man['extracts'].append(entry)
        extracts.save_manifest(paths, man)
    except BaseException:
        extracts.discard(paths, eid)
        try:
            master.save(paths, m0, before)   # back to the state before this ingest
        except OSError:
            pass                      # the original error is the one to report; rebuild re-derives the master
        raise
    removed = (key in REMOVE_BY_DEFAULT) if keep is None else not keep
    if removed:
        os.remove(src)
    return dict(source=meta['source'], extract_id=eid, adapter=key, merge=res, warnings=warns,
                before=len(m0.activities), after=len(m1.activities), removed_input=removed)


def rebuild(paths):
    """Re-derive the master from every extract. Returns (Master, n_extracts, stale files removed).
    The result doesn't depend on manifest order (records are ordered by when they were observed), except between
    records observed at the same moment, where the later extract wins."""
    with lock.held(paths):
        return _rebuild(paths)


def _rebuild(paths):
    man = extracts.load_manifest(paths)
    m, used = master.Master(), set()
    for e in extracts.active(man):
        p = extracts.path_of(paths, e)
        if files.sha256(p) != e['sha256']:
            raise DataError(f"Extract {e['id']} hash mismatch; refusing to rebuild.")
        (bundle, _, _, _), k = load_cached(paths, p, e['sha256'], e.get('adapter'), e.get('adapter_options'),
                                           label=f"[{e['id']}]")
        used.add(k)
        m, _ = master.merge(m, bundle, e['id'], schema.observed_at(bundle['meta'].get('pulled_at'), e.get('ingested_at')))
    m, _ = master.without(m, extracts.tombstones(man))
    master.save(paths, m, master.built_from(man))
    cache.prune(paths, used)
    return m, len(extracts.active(man)), master.remove_stale(paths)


# ---------------------------------------------------------------- lifecycle: retire / restore, forget / unforget
def _change_manifest(paths, change):
    """Apply change(manifest) (raises ToolkitError if it doesn't apply), save the manifest, rebuild the master.
    If the rebuild fails the manifest change is undone, so the two never disagree."""
    with lock.held(paths):
        man = extracts.load_manifest(paths)
        before = json.loads(json.dumps(man))
        result = change(man)
        extracts.save_manifest(paths, man)
        try:
            m, n, _ = _rebuild(paths)
        except BaseException:
            extracts.save_manifest(paths, before)
            try:   # a rebuild that failed after saving the master left it stamped with the undone change
                master.require_in_step(paths)
            except Exception:
                try:
                    _rebuild(paths)
                except Exception:
                    pass   # the original error is the one to report; tl data rebuild fixes the master
            raise
        return dict(result, activities=len(m.activities), extracts_active=n)


def _now():
    return datetime.now().isoformat(timespec='seconds')


def retire(paths, extract_id, reason=''):
    """Leave an extract out of the master (a bad file, or one a later pull supersedes). The file stays in extracts/,
    read-only; restore() brings it back."""
    def change(man):
        e = extracts.find(man, extract_id)
        if e is None:
            raise DataError(f'No extract {extract_id!r}. `tl data status` lists them.')
        if e.get('retired'):
            raise DataError(f'Extract {extract_id} is already retired.')
        e['retired'] = {'at': _now(), 'reason': reason}
        return {'extract': extract_id, 'source': source_of(e)}
    return _change_manifest(paths, change)


def restore(paths, extract_id):
    def change(man):
        e = extracts.find(man, extract_id)
        if e is None or not e.get('retired'):
            raise DataError(f'Extract {extract_id!r} is not retired.')
        del e['retired']
        return {'extract': extract_id, 'source': source_of(e)}
    return _change_manifest(paths, change)


def forget(paths, uids, reason=''):
    """Leave activities out of the master, whichever extracts hold them (deleted at the source, or a bad
    recording). Recorded as tombstones in the manifest; unforget() undoes it."""
    uids = list(dict.fromkeys(uids))
    if not uids:
        raise DataError('No activities given.')
    known = set(master.load(paths).activities)

    def change(man):
        ts = man.setdefault('tombstones', {})
        unknown = [u for u in uids if u not in known and u not in ts]
        if unknown:
            raise DataError(f'Not in the master: {", ".join(unknown[:5])}. Activity ids look like garmin:12345.')
        added = [u for u in uids if u not in ts]
        for u in added:
            ts[u] = {'at': _now(), 'reason': reason}
        return {'forgotten': added, 'already': [u for u in uids if u not in added]}
    return _change_manifest(paths, change)


def unforget(paths, uids):
    uids = list(dict.fromkeys(uids))   # a repeated uid would otherwise be deleted twice (KeyError)

    def change(man):
        ts = man.get('tombstones') or {}
        missing = [u for u in uids if u not in ts]
        if missing:
            raise DataError(f'Not forgotten: {", ".join(missing[:5])}.')
        for u in uids:
            del ts[u]
        return {'restored': list(uids)}
    return _change_manifest(paths, change)


def deleted_at_source(paths):
    """Activities the latest active full pull of their source no longer returned, still in the master: probably
    deleted (or merged) at the source. [{uid, start_local, name, source, reported_by}], oldest first."""
    man = extracts.load_manifest(paths)
    m = master.load(paths)
    latest = {}
    for e in extracts.active(man):
        if e.get('mode') == 'full':
            latest[source_of(e)] = e
    out = []
    for src, e in latest.items():
        for u in (e.get('merge') or {}).get('missing_from_source') or []:
            a = m.activities.get(u)
            if a:
                out.append(dict(uid=u, start_local=a['start_local'], name=a.get('name', ''), source=src, reported_by=e['id']))
    return sorted(out, key=lambda r: r['start_local'])


def window(paths, source, today=None, full=False):
    """The since-dates a puller should request for source: incremental with an overlap, or a full backfill.
    full=True asks for everything again (activity history, and the first-pull span of each daily dataset), e.g. to
    pick up old edits or deletions at the source."""
    today = today or date.today()
    m = master.load(paths)
    mine = [] if full else [a for a in m.activities.values() if a['source'] == source]
    out = {'source': source, 'mode': 'full', 'since': None}
    if mine:
        last = max(a['start_local'][:10] for a in mine)
        out = {'source': source, 'mode': 'incremental', 'last_activity_in_master': last,
               'since': str(datetime.strptime(last, '%Y-%m-%d').date() - timedelta(days=LOOKBACK_DAYS))}
    for k, rows in m.daily.items():
        v = [] if full else [d for d, s in rows if s == source]
        if v:
            out[f'{k}_since'] = str(datetime.strptime(max(v), '%Y-%m-%d').date() - timedelta(days=DAILY_REPULL_DAYS))
            out[f'last_{k}_in_master'] = max(v)
        else:
            out[f'{k}_since'] = str(today - timedelta(days=DAILY_FIRST_PULL_DAYS[k]))
            out[f'last_{k}_in_master'] = None
    return out


def source_of(entry):
    """The source key of a manifest entry. Entries written before canonical schema 2 recorded Garmin's raw
    description ("Garmin Connect web API via ...") instead of a key; every one of those was a Garmin pull."""
    s = entry.get('source') or ''
    return s if schema.SOURCE_KEY.match(s) else (entry.get('adapter') or 'garmin')


def last_pulls(paths):
    """{source key: date of its most recent ingest still in use (YYYY-MM-DD); retired extracts don't count}."""
    out = {}
    for e in extracts.active(extracts.load_manifest(paths)):
        k, d = source_of(e), (e.get('ingested_at') or '')[:10]
        if d and d > out.get(k, ''):
            out[k] = d
    return out


def status(paths, cfg):
    """Manifest entries, master coverage per source, and the cross-source duplicate count under cfg."""
    m = master.load(paths)
    by_src = {}
    for a in m.activities.values():
        by_src.setdefault(a['source'], []).append(a)
    daily = {k: {s: sorted(d for d, s2 in v if s2 == s) for s in sorted({s for _, s in v})} for k, v in m.daily.items()}
    cross = None
    if len(by_src) > 1:
        kept, merges = combine.dedupe(list(m.activities.values()), cfg)
        cross = dict(merges=len(merges), kept=len(kept), priority=cfg.get('source_priority') or 'alphabetical')
    man = extracts.load_manifest(paths)
    return dict(extracts=man['extracts'], forgotten=len(extracts.tombstones(man)), n_activities=len(m.activities),
                coverage=master.coverage(list(m.activities.values())),
                by_source={s: (len(v), master.coverage(v)) for s, v in sorted(by_src.items())},
                daily=daily, cross_source=cross, thresholds=m.thresholds[-1] if m.thresholds else None)
