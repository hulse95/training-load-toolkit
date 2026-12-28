"""Ingestion's lifecycle use cases (ADR 0017, 0018): retire and restore an extract, forget and unforget activities,
trim a stored export to its activities, and list what is no longer at its source. Each changes the manifest and
rebuilds the master under the store lock, and records itself in the change log.

Split from service.py (ADR 0034); it calls service's rebuild and loaders through the module, so a test that
patches service.rebuild_held patches it here too.
"""
import json, os, shutil, zipfile, zlib

from trainingload import sources
from trainingload.domain import schema
from trainingload.ingestion import service
from trainingload.platform import changelog, clock, files
from trainingload.platform.errors import DataError
from trainingload.store import cache, extracts, lock, master


def _change_manifest(paths, change):
    """Apply change(manifest) (raises ToolkitError if it doesn't apply), save the manifest, rebuild the master.
    If the rebuild fails the manifest change is undone, so the two never disagree."""
    with lock.held(paths):
        man = extracts.load_manifest(paths)
        before = json.loads(json.dumps(man))
        result = change(man)
        extracts.save_manifest(paths, man)
        try:
            m, n, _ = service.rebuild_held(paths)
        except BaseException:
            extracts.save_manifest(paths, before)
            try:   # a rebuild that failed after saving the master left it stamped with the undone change
                master.require_in_step(paths)
            except Exception:   # noqa: BLE001 - any failure here means the master needs rebuilding
                try:
                    service.rebuild_held(paths)
                except Exception:   # noqa: BLE001 - the original error is the one to report; tl data rebuild fixes the master
                    pass
            raise
        return dict(result, activities=len(m.activities), extracts_active=n)


def _now():
    return clock.now().isoformat(timespec='seconds')


def manifest_name(paths):
    """The manifest, as the change log names files: from the data folder."""
    return f'{extracts.raw_folder_name(paths)}/manifest.json'


def _record(paths, op, what, reason=''):
    changelog.record(paths, op, what + (f': {reason}' if reason else '') + '.', [manifest_name(paths)])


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
        return {'extract': extract_id, 'source': service.source_of(e)}
    r = _change_manifest(paths, change)
    _record(paths, 'data.retire', f"Retired extract {extract_id} ({r['source']})", reason)
    return r


def restore(paths, extract_id):
    def change(man):
        e = extracts.find(man, extract_id)
        if e is None or not e.get('retired'):
            raise DataError(f'Extract {extract_id!r} is not retired.')
        del e['retired']
        return {'extract': extract_id, 'source': service.source_of(e)}
    r = _change_manifest(paths, change)
    _record(paths, 'data.restore', f"Restored extract {extract_id} ({r['source']})")
    return r


def recover(paths, apply=False):
    """Put a lost or damaged manifest back together (store/extracts.recovered, ADR 0070) and rebuild the master.
    Returns its report, with extracts (how many it lists), forgotten, needed (whether anything changes) and, once
    applied, activities."""
    with lock.held(paths):
        man, r = extracts.recovered(paths)
        r = dict(r, extracts=len(man['extracts']), forgotten=len(extracts.tombstones(man)),
                 needed=r['base'] != 'manifest' or bool(r['added']), applied=False)
        if not apply or not r['needed']:
            return r
        aside = extracts.set_aside(paths)
        extracts.disown(paths, r['damaged'])   # or every rebuild would stop at them
        extracts.save_manifest(paths, man)
        m, _, _ = service.rebuild_held(paths)
        _record(paths, 'data.recover', f"Put the list of extracts back together: {len(man['extracts'])} extract(s)")
        return dict(r, applied=True, aside=aside, activities=len(m.activities))


def superseded_exports(man):
    """Active Strava exports that a newer active one makes redundant: each export holds the account's whole
    history, so the newest has everything the older ones do, except activities since deleted on Strava (which
    retiring the older one then leaves out too, as it should). [{id, mb, by}]."""
    files_read = lambda e: str((e.get('adapter_options') or {}).get('files', 'yes')).lower() not in ('no', 'false', '0')
    out = []
    for adapter in ('strava_export', 'whoop_export', 'apple_health_export'):
        ex = [e for e in extracts.active(man) if e.get('adapter') == adapter and e.get('mode') == 'full']
        if len(ex) < 2:
            continue
        newest = max(ex, key=lambda e: (e.get('pulled_at') or '', e['id']))
        # an older export read with its activity files isn't made redundant by a newer one read without them (files=no)
        out += [dict(id=e['id'], mb=(e.get('bytes') or 0) / 1e6, by=newest['id']) for e in ex
                if e is not newest and (files_read(newest) or not files_read(e))]
    return out


def trim(paths, extract_id):
    """_trim(), recorded in the change log if it changed the file."""
    r = _trim(paths, extract_id)
    if not r['unchanged']:
        _record(paths, 'data.trim', f"Trimmed extract {extract_id} from {(r['bytes_before'] or 0) / 1e6:.1f} to "
                f"{r['bytes_after'] / 1e6:.1f} MB (same activities)")
    return r


def _trim(paths, extract_id):
    """Cut an extract stored whole (before ADR 0016) down to what its adapter reads, as ingest now does. The trimmed
    copy must convert to exactly the same activities, or nothing changes. The manifest keeps the original's hash
    and size (source_sha256, source_bytes), so the original file is still recognised if ingested again.
    Returns {extract, bytes_before, bytes_after, files_left_out}."""
    with lock.held(paths):
        man = extracts.load_manifest(paths)
        extracts.recover_trims(paths)   # a trim killed part-way: its original goes back first
        e = extracts.find(man, extract_id)
        if e is None:
            raise DataError(f'No extract {extract_id!r}. `tl data status` lists them.', code='not_found')
        if e.get('trimmed'):
            raise DataError(f"Extract {extract_id} is already trimmed ({e['trimmed']}).")
        p = extracts.path_of(paths, e)
        mod = sources.trimmer(p, e.get('adapter'))
        if mod is None:
            raise DataError(f"Extract {extract_id} ({e.get('adapter')}) is stored as received; only account "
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
            (before, _, _, _), _ = service.load_cached(paths, p, e['sha256'], e.get('adapter'), e.get('adapter_options'))
            after, key, warns, opts = service.load_bundle(new, e.get('adapter'), e.get('adapter_options'))
            if (before != after) if whole else (before['activities'] != after['activities']):
                raise DataError(f"Trimming extract {extract_id} would change its "
                                f"{'data' if whole else 'activities'}; left as it is.")
            new_sha = files.sha256(new)
            cache.put(paths, cache.key(new_sha, key, opts, sources.code_version(key)), (after, key, warns, opts))
            old, before_entry = dict(sha256=e['sha256'], bytes=e.get('bytes')), dict(e)
            orig = os.path.join(work, 'untrimmed')
            files.write_text(os.path.join(work, extracts.TRIM_FOR), e['path'])   # for recover_trims after a kill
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
                if os.path.exists(p):   # Windows replaces no read-only file
                    os.chmod(p, extracts.WRITABLE)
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
    return e.get('adapter') in GARMIN_ADAPTERS or (not e.get('adapter') and service.source_of(e) == 'garmin')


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


def forget(paths, uids, reason='', record=True):
    """Leave activities out of the master, whichever extracts hold them (deleted at the source, or a bad
    recording). Recorded as tombstones in the manifest; unforget() undoes it. record=False: the caller records the
    change itself (ops.activities.remove)."""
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
    if r['forgotten'] and record:
        _record(paths, 'data.forget', f"Left {', '.join(r['forgotten'])} out of the analysis", reason)
    return r


def forgotten(paths):
    """[{uid, at, reason}]: the activities left out."""
    return [dict(uid=u, at=str(t.get('at') or ''), reason=str(t.get('reason') or ''))
            for u, t in extracts.tombstones(extracts.load_manifest(paths)).items()]


def unforget(paths, uids, record=True):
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
    if record:
        _record(paths, 'data.unforget', f"Brought {', '.join(uids)} back into the analysis")
    return r


def deleted_at_source(paths):
    """Activities the latest active full pull of their source no longer returned, still in the master: probably
    deleted (or merged) at the source. [{uid, start_local, name, source, reported_by}], oldest first."""
    man = extracts.load_manifest(paths)
    m = master.load(paths)
    latest = {}
    for e in extracts.active(man):
        if e.get('mode') == 'full' and not e.get('partial'):   # a partial pull says nothing about what it didn't reach
            k, seen = service.source_of(e), schema.observed_at(e.get('pulled_at'), e.get('ingested_at'))
            if k not in latest or seen >= latest[k][1]:   # the newest pull, not the one ingested last
                latest[k] = (e, seen)
    out = []
    for src, (e, seen) in latest.items():
        for u in (e.get('merge') or {}).get('missing_from_source') or []:
            a = m.activities.get(u)
            if a and a.get('_observed', '') <= seen:   # seen at the source since: it's still there
                out.append(dict(uid=u, start_local=a['start_local'], name=a.get('name', ''), source=src, reported_by=e['id']))
    return sorted(out, key=lambda r: r['start_local'])
