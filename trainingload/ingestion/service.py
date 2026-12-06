"""Ingestion use cases: ingest a file, rebuild the master, report status and pull windows.

Each function returns data and raises ToolkitError on a problem the user can fix; printing is the CLI's job.
"""
import os
from datetime import date, datetime, timedelta

from trainingload import sources
from trainingload.domain import combine
from trainingload.platform import files
from trainingload.platform.errors import DataError, ToolkitError
from trainingload.store import cache, extracts, master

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
    If anything fails after the extract is stored, the extract is removed again and nothing is half-written."""
    master.require_current(paths)
    src = os.path.abspath(src)
    if not os.path.isfile(src):
        raise DataError(f'No such file: {src}')
    bundle, key, warns, options = load_bundle(src, adapter, options)
    man = extracts.load_manifest(paths)
    src_hash = files.sha256(src)
    dup = extracts.find_by_hash(man, src_hash)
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
        if missing:
            warns.append(f'{len(missing)} master activities absent from this full pull (kept; listed in manifest)')
    eid, dest = extracts.store(paths, src, meta.get('pulled_at'))
    try:
        m1, res = master.merge(m0, bundle, eid)
        res['missing_from_source'] = missing
        master.save(paths, m1)
        entry = {
            'id': eid, 'path': extracts.relpath(paths, dest), 'sha256': src_hash, 'bytes': os.path.getsize(dest),
            'source': meta['source'], 'adapter': key, 'adapter_options': options, 'source_detail': meta.get('source_detail'),
            'pulled_at': meta.get('pulled_at'), 'ingested_at': datetime.now().isoformat(timespec='seconds'),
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
            master.save(paths, m0)   # back to the state before this ingest
        except OSError:
            pass                      # the original error is the one to report; rebuild re-derives the master
        raise
    removed = (key in REMOVE_BY_DEFAULT) if keep is None else not keep
    if removed:
        os.remove(src)
    return dict(source=meta['source'], extract_id=eid, adapter=key, merge=res, warnings=warns,
                before=len(m0.activities), after=len(m1.activities), removed_input=removed)


def rebuild(paths):
    """Re-derive the master from every extract in manifest order. Returns (Master, n_extracts, stale files removed)."""
    man = extracts.load_manifest(paths)
    m, used = master.Master(), set()
    for e in man['extracts']:
        p = extracts.path_of(paths, e)
        if files.sha256(p) != e['sha256']:
            raise DataError(f"Extract {e['id']} hash mismatch; refusing to rebuild.")
        (bundle, _, _, _), k = load_cached(paths, p, e['sha256'], e.get('adapter'), e.get('adapter_options'),
                                           label=f"[{e['id']}]")
        used.add(k)
        m, _ = master.merge(m, bundle, e['id'])
    master.save(paths, m)
    cache.prune(paths, used)
    return m, len(man['extracts']), master.remove_stale(paths)


def window(paths, source, today=None):
    """The since-dates a puller should request for source: incremental with an overlap, or a full backfill."""
    today = today or date.today()
    m = master.load(paths)
    mine = [a for a in m.activities.values() if a['source'] == source]
    out = {'source': source, 'mode': 'full', 'since': None}
    if mine:
        last = max(a['start_local'][:10] for a in mine)
        out = {'source': source, 'mode': 'incremental', 'last_activity_in_master': last,
               'since': str(datetime.strptime(last, '%Y-%m-%d').date() - timedelta(days=LOOKBACK_DAYS))}
    for k, rows in m.daily.items():
        v = [d for d, s in rows if s == source]
        if v:
            out[f'{k}_since'] = str(datetime.strptime(max(v), '%Y-%m-%d').date() - timedelta(days=DAILY_REPULL_DAYS))
            out[f'last_{k}_in_master'] = max(v)
        else:
            out[f'{k}_since'] = str(today - timedelta(days=DAILY_FIRST_PULL_DAYS[k]))
            out[f'last_{k}_in_master'] = None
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
    return dict(extracts=extracts.load_manifest(paths)['extracts'], n_activities=len(m.activities),
                coverage=master.coverage(list(m.activities.values())),
                by_source={s: (len(v), master.coverage(v)) for s, v in sorted(by_src.items())},
                daily=daily, cross_source=cross, thresholds=m.thresholds[-1] if m.thresholds else None)
