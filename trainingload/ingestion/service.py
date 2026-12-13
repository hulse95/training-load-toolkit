"""Ingestion use cases: ingest a file, rebuild the master, report status and pull windows.

Each function returns data and raises ToolkitError on a problem the user can fix; printing is the CLI's job.
"""
import json, os, shutil, zipfile, zlib
from datetime import datetime, timedelta

from trainingload import sources
from trainingload.domain import combine, schema
from trainingload.platform import changelog, clock, config, files, parallel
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
DAILY_FIRST_PULL_DAYS = {'hrv': 365, 'rhr': 3650, 'sleep': 730}   # history requested when a dataset is new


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
    tz = config.timezone(paths)
    if not tz or 'tz' in (options or {}):
        return options
    if not (os.path.isdir(src) or src.lower().endswith(tuple(e for m in sources.FILE_ADAPTERS.values() for e in m.EXTENSIONS))):
        return options
    return {**(options or {}), 'tz': tz}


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
        raise DataError(f'{os.path.basename(src)} is a folder, and not an unzipped Strava or WHOOP export (no '
                        'activities.csv or physiological_cycles.csv at its top). Ingest the files in it one by one, '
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
            dup = extracts.find_by_hash(man, source_sha)   # the very file again: known without trimming it
            if dup:
                raise AlreadyIngested(dup)
            stored = os.path.join(work, trim_mod.stored_name(src) if hasattr(trim_mod, 'stored_name') else 'source.zip')
            trimmed = trim_mod.trim(src, stored)
        except ValueError as e:
            raise DataError(f'Rejected {os.path.basename(src)}; nothing written.', [str(e)])
        dup = same_contents(paths, man, trim_mod, trimmed['content_sha256'])   # whatever compressed it
        if dup:
            raise AlreadyIngested(dup)
    src_hash = files.sha256(stored)
    dup = extracts.find_by_hash(man, src_hash, source_sha)   # before reading it: a repeat costs a hash, not a parse
    if dup:
        raise AlreadyIngested(dup)
    bundle, key, warns, options = load_bundle(stored, adapter, options, progress=progress)
    if trim_mod and trimmed['unreadable']:
        u = trimmed['unreadable']
        warns.append(f"{len(u)} activity file(s) in the export are damaged and were left out; their summaries from "
                     f"activities.csv are used ({', '.join(u[:3])}{', ...' if len(u) > 3 else ''})")
    # cache the conversion under the options as resolved (what the manifest records), so rebuild reuses it
    cache.put(paths, cache.key(src_hash, key, options, sources.code_version(key)), (bundle, key, warns, options))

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
    ingested_at = clock.now().isoformat(timespec='seconds')
    eid, dest = extracts.store(paths, stored, extracts.stamp(meta.get('pulled_at'), ingested_at),
                               name_for(meta['source'], key, meta.get('mode')))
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
        return _rebuild(paths, progress)


def _convert(job):
    """In a worker: one extract -> load_bundle's result (path, adapter, options, label)."""
    return load_bundle(*job)


def _rebuild(paths, progress=None):
    man = extracts.load_manifest(paths)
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
    # 3. merge in manifest order
    for e in active:
        bundle = results[e['id']][0]
        used.add(keys[e['id']])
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
            except Exception:   # noqa: BLE001 - any failure here means the master needs rebuilding
                try:
                    _rebuild(paths)
                except Exception:   # noqa: BLE001 - the original error is the one to report; tl data rebuild fixes the master
                    pass
            raise
        return dict(result, activities=len(m.activities), extracts_active=n)


def _now():
    return clock.now().isoformat(timespec='seconds')


def _record(paths, op, what, reason=''):
    changelog.record(paths, op, what + (f': {reason}' if reason else '') + '.', ['01_Raw fitness files/manifest.json'])


def retire(paths, extract_id, reason=''):
    """Leave an extract out of the master (a bad file, or one a later pull supersedes). The file stays in extracts/,
    read-only; restore() brings it back."""
    def change(man):
        e = extracts.find(man, extract_id)
        if e is None:
            raise DataError(f'No extract {extract_id!r}. `tl data status` lists them.', code='not_found')
        if e.get('retired'):
            raise DataError(f'Extract {extract_id} is already retired.')
        e['retired'] = {'at': _now(), 'reason': reason}
        return {'extract': extract_id, 'source': source_of(e)}
    r = _change_manifest(paths, change)
    _record(paths, 'data.retire', f"Retired extract {extract_id} ({r['source']})", reason)
    return r


def restore(paths, extract_id):
    def change(man):
        e = extracts.find(man, extract_id)
        if e is None or not e.get('retired'):
            raise DataError(f'Extract {extract_id!r} is not retired.')
        del e['retired']
        return {'extract': extract_id, 'source': source_of(e)}
    r = _change_manifest(paths, change)
    _record(paths, 'data.restore', f"Restored extract {extract_id} ({r['source']})")
    return r


def superseded_exports(man):
    """Active Strava exports that a newer active one makes redundant: each export holds the account's whole
    history, so the newest has everything the older ones do, except activities since deleted on Strava (which
    retiring the older one then leaves out too, as it should). [{id, mb, by}]."""
    files_read = lambda e: str((e.get('adapter_options') or {}).get('files', 'yes')).lower() not in ('no', 'false', '0')
    out = []
    for adapter in ('strava_export', 'whoop_export'):
        ex = [e for e in extracts.active(man) if e.get('adapter') == adapter and e.get('mode') == 'full']
        if len(ex) < 2:
            continue
        newest = max(ex, key=lambda e: (e.get('pulled_at') or '', e['id']))
        # an older export read with its activity files isn't made redundant by a newer one read without them (files=no)
        out += [dict(id=e['id'], mb=(e.get('bytes') or 0) / 1e6, by=newest['id']) for e in ex
                if e is not newest and (files_read(newest) or not files_read(e))]
    return out


def trim(paths, extract_id):
    """Cut an extract stored whole (before ADR 0016) down to what its adapter reads, as ingest now does. The trimmed
    copy must convert to exactly the same activities, or nothing changes. The manifest keeps the original's hash
    and size (source_sha256, source_bytes), so the original file is still recognised if ingested again.
    Returns {extract, bytes_before, bytes_after, files_left_out}."""
    with lock.held(paths):
        man = extracts.load_manifest(paths)
        e = extracts.find(man, extract_id)
        if e is None:
            raise DataError(f'No extract {extract_id!r}. `tl data status` lists them.', code='not_found')
        if e.get('trimmed'):
            raise DataError(f"Extract {extract_id} is already trimmed ({e['trimmed']}).")
        p = extracts.path_of(paths, e)
        mod = sources.trimmer(p, e.get('adapter'))
        if mod is None:
            raise DataError(f"Extract {extract_id} ({e.get('adapter')}) is stored as received; only Strava and WHOOP "
                            'exports and Garmin pulls are trimmed.')
        whole = getattr(mod, 'TRIM_CHECKS_BUNDLE', False)   # Garmin: locations out, everything else the same
        if whole and e.get('location_free'):
            raise DataError(f'Extract {extract_id} holds no locations already.')
        if files.sha256(p) != e['sha256']:
            raise DataError(f'Extract {extract_id} hash mismatch; refusing to change it.')
        work = extracts.scratch(paths, '.trim-')   # same disk as the extract: the swap is a rename
        try:
            new = os.path.join(work, os.path.basename(p))
            try:
                info = mod.trim(p, new)
            except (ValueError, zipfile.BadZipFile, zlib.error, OSError) as x:
                raise DataError(f'Extract {extract_id} could not be trimmed; left as it is.', [str(x)])
            if info['unreadable']:
                raise DataError(f"Extract {extract_id} has {len(info['unreadable'])} damaged activity file(s); left as it "
                                'is (trimming would drop them).', info['unreadable'][:5])
            if whole and not info['removed']:   # nothing to take out: say so once, change nothing
                e['location_free'] = True
                extracts.save_manifest(paths, man)
                return dict(extract=extract_id, bytes_before=e.get('bytes'), bytes_after=e.get('bytes'),
                            files_left_out=0, removed=[], unchanged=True)
            (before, _, _, _), _ = load_cached(paths, p, e['sha256'], e.get('adapter'), e.get('adapter_options'))
            after, key, warns, opts = load_bundle(new, e.get('adapter'), e.get('adapter_options'))
            if (before != after) if whole else (before['activities'] != after['activities']):
                raise DataError(f"Trimming extract {extract_id} would change its "
                                f"{'data' if whole else 'activities'}; left as it is.")
            new_sha = files.sha256(new)
            cache.put(paths, cache.key(new_sha, key, opts, sources.code_version(key)), (after, key, warns, opts))
            old, before_entry = dict(sha256=e['sha256'], bytes=e.get('bytes')), dict(e)
            orig = os.path.join(work, 'untrimmed')
            os.chmod(p, extracts.WRITABLE)
            os.replace(p, orig)   # same disk: renames, so the original is kept until the manifest says otherwise
            try:
                os.replace(new, p)
                os.chmod(p, extracts.READ_ONLY)
                e.update(sha256=new_sha, bytes=os.path.getsize(p), trimmed=mod.TRIM_NOTE, trimmed_at=_now(),
                         source_sha256=old['sha256'], source_bytes=old['bytes'], source_files_left_out=info['left_out'],
                         content_sha256=info['content_sha256'])
                if whole:
                    e.update(location_free=True, trimmed_keys=info['removed'])
                extracts.save_manifest(paths, man)
            except BaseException:   # Ctrl-C, a full disk: put the original back, so file and manifest still agree
                os.replace(orig, p)
                os.chmod(p, extracts.READ_ONLY)
                e.clear()
                e.update(before_entry)
                raise
        finally:
            shutil.rmtree(work, ignore_errors=True)
        return dict(extract=extract_id, bytes_before=old['bytes'], bytes_after=e['bytes'], files_left_out=info['left_out'],
                    removed=info.get('removed', []), unchanged=False)


GARMIN_ADAPTERS = ('garmin', 'garmin_api')


def is_garmin(e):
    """A Garmin pull: by its adapter, or (stored before the manifest recorded one) by its source."""
    return e.get('adapter') in GARMIN_ADAPTERS or (not e.get('adapter') and source_of(e) == 'garmin')


def with_locations(man):
    """Garmin extracts that may still hold activity locations (ADR 0030): neither trimmed nor known to be free of
    them. From the manifest alone, so tl status stays quick."""
    return [e for e in man['extracts'] if is_garmin(e) and not e.get('trimmed') and not e.get('location_free')]


def trim_garmin(paths, progress=None):
    """tl data trim --garmin: take the locations out of every Garmin extract that may hold them, one at a time
    (each as trim() does it). Returns [trim()'s result per extract]."""
    out = []
    for e in with_locations(extracts.load_manifest(paths)):
        if progress:
            progress(e['id'])
        out.append(trim(paths, e['id']))
    return out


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
            raise DataError(f'Not in the master: {", ".join(unknown[:5])}. Activity ids look like garmin:12345.', code='not_found')
        added = [u for u in uids if u not in ts]
        for u in added:
            ts[u] = {'at': _now(), 'reason': reason}
        return {'forgotten': added, 'already': [u for u in uids if u not in added]}
    r = _change_manifest(paths, change)
    if r['forgotten']:
        _record(paths, 'data.forget', f"Left {', '.join(r['forgotten'])} out of the analysis", reason)
    return r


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
    r = _change_manifest(paths, change)
    _record(paths, 'data.unforget', f"Brought {', '.join(uids)} back into the analysis")
    return r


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
    today = today or clock.today(paths)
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
            _rebuild(paths)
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
