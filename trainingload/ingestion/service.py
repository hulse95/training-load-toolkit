"""Ingestion use cases: ingest a file, rebuild the master, report status and pull windows.

Each function returns data and raises ToolkitError on a problem the user can fix; printing is the CLI's job.
"""
import os, shutil, zipfile, zlib
from datetime import datetime, timedelta

from trainingload import sources
from trainingload.domain import combine, measures, schema
from trainingload.platform import clock, files, parallel
from trainingload.platform.errors import DataError, ToolkitError
from trainingload.store import cache, extracts, lock, master

class AlreadyIngested(DataError):
    """The input is an extract already held (the same bytes, or the same export cut down the same way)."""
    def __init__(self, entry):
        self.extract_id, self.retired = entry['id'], bool(entry.get('retired'))
        why = f", which is retired ({entry['retired'].get('reason') or 'no reason'}); to use it again: tl data restore {entry['id']}" \
            if entry.get('retired') else ''
        super().__init__(f"Already ingested as extract {entry['id']}{why}; nothing written.")


LOOKBACK_DAYS = 14   # re-pull overlap: catches late syncs and edits to recent activities
DAILY_REPULL_DAYS = 7   # overnight values can finalise late


def parse_options(pairs):
    out = {}
    for p in pairs or []:
        if '=' not in p:
            raise ToolkitError(f'--option {p}: expected key=value')
        k, v = p.split('=', 1)
        out[k.strip()] = v.strip()
    return out


def load_bundle(path, adapter=None, options=None, label='', progress=None):
    """Raw file -> canonical bundle via its adapter. Returns (bundle, adapter_key, warnings, options).
    progress(done, total): called during a long read (a Strava export's files)."""
    bundle, key, errs, warns, options = sources.load(path, adapter, options, progress)
    if errs:
        raise DataError(f'Bundle rejected{" " + label if label else ""}; nothing written.', errs)
    return bundle, key, warns, options


def load_cached(paths, path, sha, adapter, options, label='', progress=None):
    """load_bundle, reusing the cached conversion of this exact file, adapter, options and code when there is one.
    Returns (result, cache key)."""
    k = cache.key(sha, adapter, options, sources.code_version(adapter))
    hit = cache.get(paths, k)
    if hit is not None:
        return hit, k
    res = load_bundle(path, adapter, options, label, progress)
    cache.put(paths, k, res)
    return res, k


REMOVE_BY_DEFAULT = ('garmin',)   # adapters whose input is a throwaway download (garmin_pull.js); others are kept


def with_timezone(paths, src, options):
    """options with "tz" set to config.json -> timezone, for a file or export whose times are local without a zone
    (FIT, TCX, GPX, a Strava export), unless the caller gave one. Recorded in the manifest, so a rebuild reads the file
    the same way wherever it runs. Without the setting, the adapter uses this computer's zone, as before."""
    tz = clock.zone_text(paths)   # with the trips' zones: a ride on a trip is dated where it was
    if not tz or 'tz' in (options or {}):
        return options
    if not (os.path.isdir(src) or src.lower().endswith(tuple(e for m in sources.FILE_ADAPTERS.values() for e in m.EXTENSIONS))):
        return options
    return {**(options or {}), 'tz': tz}


def _odd_times(paths, acts):
    """A word about recordings whose clock was wrong: they are stored, and the analysis leaves them out."""
    late = str(clock.today(paths) + timedelta(days=1))
    odd = [(a, combine.wrong_clock(a) or (f"it is dated {a['start_local'][:10]}, which is still to come" if a['start_local'][:10] > late else None))
           for a in acts]
    return [f"{a['start_local'][:16]} {a.get('name') or a['sport']}: {why}. It is stored but doesn't count; correct the file's "
            'times (tl fit shift or cut) and bring it in again' for a, why in odd if why][:10]


def ingest(paths, src, adapter=None, options=None, keep=None, progress=None):
    """Validate src, file it as an immutable extract, merge it into the master. Returns a result dict.
    keep: True keeps src, False removes it, None (default) removes it only for REMOVE_BY_DEFAULT adapters, so a
    user's own FIT file or export zip is never deleted unless asked. A read-only copy is kept in extracts/ either way.
    If anything fails after the extract is stored, the extract is removed again and nothing is half-written.
    Holds the store lock throughout, so concurrent tl processes take turns."""
    src = os.path.abspath(src)
    if not os.path.exists(src):
        raise DataError(f'No such file: {src}', code='not_found')
    options = with_timezone(paths, src, options)
    trim_mod = sources.trimmer(src, adapter)
    if os.path.isdir(src) and not trim_mod:
        raise DataError(f'{os.path.basename(src)} is a folder, and not an unzipped Garmin, Strava, WHOOP or Apple Health export '
                        '(no DI_CONNECT folder, activities.csv, physiological_cycles.csv or export.xml at its top). Ingest the files in it one by one, '
                        'or zip the export again.')
    with lock.held(paths):
        work = extracts.scratch(paths, '.ingest-') if trim_mod else None
        try:
            return _ingest(paths, src, adapter, options, keep, trim_mod, work, progress)
        finally:
            if work:
                shutil.rmtree(work, ignore_errors=True)


def _ingest(paths, src, adapter, options, keep, trim_mod=None, work=None, progress=None):
    master.require_current(paths)
    man = extracts.load_manifest(paths)
    source_sha = files.sha256(src) if os.path.isfile(src) else None
    stored = src
    if trim_mod:   # store only what the analysis reads (ADR 0016); the same export always trims to the same bytes
        try:
            dup = held_already(man, options, source_sha)   # the very file again: known without trimming it
            if dup:
                raise AlreadyIngested(dup)
            stored = os.path.join(work, trim_mod.stored_name(src) if hasattr(trim_mod, 'stored_name') else 'source.zip')
            trimmed = trim_mod.trim(src, stored)
        except ValueError as e:
            raise DataError(f'Rejected {os.path.basename(src)}; nothing written.', [str(e)])
        dup = same_contents(paths, man, trim_mod, trimmed['content_sha256'])   # whatever compressed it
        if dup and not reads_more(options, dup):
            raise AlreadyIngested(dup)
    src_hash = files.sha256(stored)
    dup = held_already(man, options, src_hash, source_sha)   # before reading it: a repeat costs a hash, not a parse
    if dup:
        raise AlreadyIngested(dup)
    bundle, key, warns, options = load_bundle(stored, adapter, options, progress=progress)
    if trim_mod and trimmed['unreadable']:
        u = trimmed['unreadable']
        warns.append(f"{len(u)} activity file(s) in the export are damaged and were left out; their summaries from "
                     f"activities.csv are used ({', '.join(u[:3])}{', ...' if len(u) > 3 else ''})")
    warns += _odd_times(paths, bundle['activities'])
    # cache the conversion under the options as resolved (what the manifest records), so rebuild reuses it
    cache.put(paths, cache.key(src_hash, key, options, sources.code_version(key)), (bundle, key, warns, options))

    meta = bundle['meta']
    m0 = master.load(paths)
    missing = []
    if meta.get('mode') == 'full' and not meta.get('partial') and m0.activities:   # a partial one says nothing about the rest
        # full reconcile: activities from this source that it no longer returns (deleted/merged at the source)
        ids = {a['uid'] for a in bundle['activities']}
        # (one seen since this pull was made is newer than it, not deleted: an older export ingested late)
        seen = schema.observed_at(meta.get('pulled_at'), clock.now().isoformat(timespec='seconds'))
        missing = sorted(u for u, a in m0.activities.items() if a['source'] == meta['source'] and u not in ids
                         and a.get('_observed', '') <= seen)
        # (activities already forgotten aren't in m0, so they are never reported again)
        if missing:
            warns.append(f'{len(missing)} master activities absent from this full pull (kept; listed in manifest)')
    before = master.built_from(man)
    ingested_at = clock.now().isoformat(timespec='seconds')
    eid, dest = extracts.store(paths, stored, extracts.stamp(meta.get('pulled_at'), ingested_at),
                               name_for(meta['source'], key, meta.get('mode')))
    try:
        m1, res = master.merge(m0, bundle, eid, schema.bundle_observed(meta, ingested_at))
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
            **{f'{k}_since': meta.get(f'{k}_since') for k in schema.DAILY},
            'n_activities': len(bundle['activities']), **{f'n_{k}': len(bundle.get(k) or []) for k in schema.DAILY},
            'activity_coverage': master.coverage(bundle['activities']), 'merge': res,
            'master_after': {'activities': len(m1.activities), 'sha256': master.activities_sha256(paths)},
            'failed_windows': meta.get('failed_windows', []), 'partial': bool(meta.get('partial')),
            'activities_partial': bool(meta.get('activities_partial')), 'backfill': bool(meta.get('backfill')),
            'warnings': warns, 'notes': meta.get('notes', ''),
        }
        if trim_mod and getattr(trim_mod, 'TRIM_CHECKS_BUNDLE', False):   # a Garmin bundle (ADR 0030)
            entry['location_free'] = True
            if trimmed['removed']:
                entry.update(trimmed=trim_mod.TRIM_NOTE, trimmed_keys=trimmed['removed'], source_sha256=source_sha,
                             source_bytes=os.path.getsize(src), content_sha256=trimmed['content_sha256'])
        elif trim_mod:
            entry.update(trimmed=trim_mod.TRIM_NOTE, source_sha256=source_sha, content_sha256=trimmed['content_sha256'],
                         source_bytes=os.path.getsize(src) if source_sha else None,
                         source_files_left_out=trimmed['left_out'], source_files_unreadable=trimmed['unreadable'])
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
        remove_input(src)
    return dict(source=meta['source'], extract_id=eid, adapter=key, merge=res, warnings=warns,
                before=len(m0.activities), after=len(m1.activities), removed_input=removed)


def reads_more(options, entry):
    """True when this ingest reads an export's activity files and the extract held was read without them (files=no)."""
    without = lambda o: str((o or {}).get('files', 'yes')).lower() in ('no', 'false', '0')
    return entry.get('adapter') == 'strava_export' and without(entry.get('adapter_options')) and not without(options)


def held_already(man, options, *shas):
    """The extract already holding this input, unless every one that does was read with less of it (reads_more)."""
    shas = {s for s in shas if s}
    return next((e for e in man['extracts'] if not reads_more(options, e)
                 and shas & {e['sha256'], e.get('source_sha256'), e.get('content_sha256')}), None)


def same_contents(paths, man, trim_mod, digest):
    """The trimmed extract with these contents (content_sha256), if any. One trimmed before content_sha256 was
    recorded is fingerprinted from its stored file, so it too is recognised."""
    dup = extracts.find_by_hash(man, digest)
    if dup:
        return dup
    for e in man['extracts']:
        if e.get('trimmed') and not e.get('content_sha256') and e.get('adapter') == trim_mod.KEY:
            try:
                if trim_mod.stored_digest(extracts.path_of(paths, e)) == digest:
                    return e
            except (OSError, zipfile.BadZipFile, zlib.error):
                continue   # verify reports a damaged extract; this check only looks for a match
    return None


def remove_input(src):
    """Remove an ingested input: a file, or an unzipped export folder."""
    if os.path.isdir(src):
        shutil.rmtree(src)
    else:
        os.remove(src)


def rebuild(paths, progress=None):
    """Re-derive the master from every extract. progress(done, total, label): per extract, and within one that has to
    be read again (a Strava export after an adapter change). Returns (Master, n_extracts, stale files removed).
    The result doesn't depend on manifest order (records are ordered by when they were observed), except between
    records observed at the same moment, where the later extract wins."""
    with lock.held(paths):
        return rebuild_held(paths, progress)


def _convert(job):
    """In a worker: one extract -> load_bundle's result (path, adapter, options, label)."""
    return load_bundle(*job)


def as_pulled(bundle, entry):
    """A bundle dated as the manifest recorded at ingest. A file adapter takes the date from the file, which copying
    the data folder can change: an old export would then pass for the newest."""
    if not entry.get('pulled_at') or bundle['meta'].get('pulled_at') == entry['pulled_at']:
        return bundle
    return dict(bundle, meta=dict(bundle['meta'], pulled_at=entry['pulled_at']))


def rebuild_held(paths, progress=None):
    extracts.recover_trims(paths)   # a trim killed part-way: its original goes back first
    man = extracts.load_manifest(paths)
    lost = extracts.unlisted(paths, man)
    if lost:
        raise DataError(f"{len(lost)} extract(s) in extracts/ are not in the manifest (e.g. {lost[0]['id']}), so a rebuild would "
                        f"leave out what they hold; nothing changed. {extracts.RECOVER}")
    extracts.describe(paths, man)   # extracts from before each kept its own entry
    m, used = master.Master(), set()
    active = extracts.active(man)
    # 1. check every extract and find its cached conversion
    keys, results = {}, {}   # by extract id
    for i, e in enumerate(active):
        if progress:
            progress(i, len(active), f"extract {e['id']}")
        p = extracts.path_of(paths, e)
        if files.sha256(p) != e['sha256']:
            raise DataError(f"Extract {e['id']} hash mismatch; refusing to rebuild.")
        k = cache.key(e['sha256'], e.get('adapter'), e.get('adapter_options'), sources.code_version(e.get('adapter')))
        keys[e['id']] = k
        hit = cache.get(paths, k)
        if hit is not None:
            results[e['id']] = hit
    # 2. convert the rest: several at once in worker processes, except an adapter that reads in parallel itself
    #    (a pool can't start another); the order of the merge below doesn't depend on this
    todo = [e for e in active if e['id'] not in results]
    pooled = [e for e in todo if not sources.reads_in_parallel(e.get('adapter'))]
    jobs = [(extracts.path_of(paths, e), e.get('adapter'), e.get('adapter_options'), f"[{e['id']}]") for e in pooled]
    for n, (e, res) in enumerate(zip(pooled, parallel.map_ordered(_convert, jobs)), start=1):
        if progress:
            progress(n, len(todo), f'converting {len(pooled)} extracts')
        results[e['id']] = res
    for j, e in enumerate([x for x in todo if x['id'] not in results]):
        inner = (lambda d, t, e=e, j=j: progress(d, t, f"reading {e['id']} ({len(pooled) + j + 1}/{len(todo)})")) \
            if progress else None
        results[e['id']] = load_bundle(extracts.path_of(paths, e), e.get('adapter'), e.get('adapter_options'),
                                       f"[{e['id']}]", inner)
    for e in todo:
        cache.put(paths, keys[e['id']], results[e['id']])
    _name_readers(paths, man, active, keys, results)
    # 3. merge in manifest order
    for e in active:
        bundle = as_pulled(results[e['id']][0], e)
        used.add(keys[e['id']])
        m, _ = master.merge(m, bundle, e['id'], schema.bundle_observed(bundle['meta'], e.get('ingested_at')))
    m, _ = master.without(m, extracts.tombstones(man))
    master.save(paths, m, master.built_from(man))
    cache.prune(paths, used)
    return m, len(extracts.active(man)), master.remove_stale(paths)


def _name_readers(paths, man, active, keys, results):
    """An extract from before the manifest recorded which adapter read it gets the one that did, so it is no longer
    detected at every rebuild, and read again whenever any adapter changes."""
    unnamed = [e for e in active if not e.get('adapter')]
    for e in unnamed:
        e['adapter'] = results[e['id']][1]
        k = cache.key(e['sha256'], e['adapter'], e.get('adapter_options'), sources.code_version(e['adapter']))
        cache.put(paths, k, results[e['id']])
        keys[e['id']] = k
    if unnamed:
        extracts.save_manifest(paths, man)


def activities(paths):
    """The master's activities (uid -> activity) and the uids forgotten: for the operations that correct activities
    or add one by hand (ADR 0036), which read the store only through here."""
    master.require_current(paths)
    return dict(master.load(paths).activities), set(extracts.tombstones(extracts.load_manifest(paths)))


GAP_TRIES = 3   # a window that failed is asked for again in this many pulls, then left to tl pull <source> --full


def gaps(man, source):
    """What earlier pulls of source failed to get and no later pull has: {dataset: {since, tries}}, where dataset is
    'activities' or a daily one, since is the first date missing ('' for all history) and tries counts the pulls that
    asked again and failed. From the manifest, so retiring an extract takes its gaps with it."""
    out = {}
    mine = [e for e in extracts.active(man) if source_of(e) == source]
    for e in sorted(mine, key=lambda e: schema.observed_at(e.get('pulled_at'), e.get('ingested_at'))):
        if e.get('activities_partial'):
            since = e.get('since') or ''
            out['activities'] = dict(since=min(since, out.get('activities', {}).get('since', since)), tries=0)
        elif 'activities' in out and e.get('mode') in ('full', 'incremental') and (e.get('since') or '') <= out['activities']['since']:
            del out['activities']
        failed = {}
        for f in e.get('failed_windows') or []:
            k, since = f.get('dataset'), f.get('since')
            if k in schema.DAILY and since:
                failed[k] = min(since, failed.get(k, since))
        for k in schema.DAILY:
            old, asked = out.get(k), e.get(f'{k}_since')
            again = bool(old and asked and asked <= old['since'] and not e.get('partial') and not e.get('backfill'))
            if k in failed:
                if again:
                    out[k] = dict(since=failed[k], tries=old['tries'] + 1 if failed[k] == old['since'] else 0)
                elif not old or failed[k] < old['since']:
                    out[k] = dict(since=failed[k], tries=0)
            elif again:
                del out[k]
    return out


def window(paths, source, today=None, full=False):
    """The since-dates a puller should request for source: incremental with an overlap, or a full backfill. Starts
    earlier where a pull failed and the data is still missing (gaps). A record dated in the future (a watch with the
    wrong date) doesn't count as the latest held, nor does what only an export gave (observed ''): the first pull fetches it all.
    full=True asks for everything again (activity history, and the first-pull span of each daily dataset), e.g. to
    pick up old edits or deletions at the source."""
    today = today or clock.today(paths)
    m = master.load(paths)
    limit = str(today + timedelta(days=1))   # it may be tomorrow already where the activity was
    missing = {} if full else {k: g['since'] for k, g in gaps(extracts.load_manifest(paths), source).items() if g['tries'] < GAP_TRIES}
    mine = [] if full or missing.get('activities') == '' else \
        [a for a in m.activities.values() if a['source'] == source and a['start_local'][:10] <= limit and a.get('_observed', limit)]
    out = {'source': source, 'mode': 'full', 'since': None}
    if mine:
        last = max(a['start_local'][:10] for a in mine)
        out = {'source': source, 'mode': 'incremental', 'last_activity_in_master': last,
               'since': str(datetime.strptime(last, '%Y-%m-%d').date() - timedelta(days=LOOKBACK_DAYS))}
        out['since'] = min(out['since'], missing.get('activities', out['since']))
    for k, rows in m.daily.items():
        v = [] if full else [d for (d, s), r in rows.items() if s == source and d <= limit and r.get('observed_at', limit)]
        if v:
            since = str(datetime.strptime(max(v), '%Y-%m-%d').date() - timedelta(days=DAILY_REPULL_DAYS))
            out[f'{k}_since'] = min(since, missing.get(k, since))
            out[f'last_{k}_in_master'] = max(v)
        else:
            out[f'{k}_since'] = str(today - timedelta(days=measures.DAILY[k].first_pull_days))
            out[f'last_{k}_in_master'] = None
    return out


def name_for(source, adapter, mode):
    """What follows the date in an extract's folder name: where the data came from and how."""
    m = sources.method(adapter)
    return extracts.label(source, m, mode, pull=m in sources.PULLS)


def relabel(paths):
    """Rename extracts not yet named YYYY-MM-DD-HH-MM_<source>_<method>[_mode] (date alone, or <date>_<source>_...)
    to that, then rebuild the master, which records extract ids. The time is when the data was pulled (or ingested).
    Each keeps its former ids in renamed_from, which every tl data command still accepts. Nothing in a file changes.
    Returns [(old id, new id)]."""
    with lock.held(paths):
        man = extracts.load_manifest(paths)
        done, taken = [], set()
        try:
            for e in man['extracts']:
                if extracts.CURRENT_ID.fullmatch(e['id']):
                    continue
                base = (extracts.stamp(e.get('pulled_at'), e.get('ingested_at')) + '_'
                        + name_for(source_of(e), e.get('adapter') or 'garmin', e.get('mode')))
                new = extracts.free_id(paths, base, taken)
                taken.add(new)
                old_id = e['id']
                old_dir, new_dir = extracts.rename(paths, e, new)
                done.append((old_id, new, old_dir, new_dir))
            if done:
                extracts.save_manifest(paths, man)
        except BaseException:   # put every folder back: the manifest on disk still names them
            for _, _, old_dir, new_dir in reversed(done):
                if os.path.isdir(new_dir) and not os.path.exists(old_dir):
                    os.rename(new_dir, old_dir)
            raise
        if done:
            rebuild_held(paths)
        return [(o, n) for o, n, _, _ in done]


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
