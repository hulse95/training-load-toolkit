"""Keeps the sample store (store/streams.py, ADR 0072) in step with the extracts. The analysis calls sync() first, so
the store is made the first time it is needed and afterwards only new imports are read.

Read: JSON pulls (Garmin, Strava's API), single FIT, TCX and GPX files, and from a Strava export only the activities no
other source has samples of (an export can hold thousands of files, nearly all of rides Garmin sent too). An activity in
several imports has the samples fetched last. Position is never stored, nor power a source only estimated.
"""
import csv, io, zipfile, zlib

from trainingload.domain import combine, durability, graded, heart, schema, threshold_hints, zones
from trainingload.ingestion import service, takeout
from trainingload.platform import parallel, unpack
from trainingload.sources import activity_files, strava_export
from trainingload.store import extracts, lock, master, streams

VERSION = 2            # of what is stored and of the spread: another one makes the store again
KEEP = ('time_s', 'power_w', 'hr_bpm', 'speed_mps', 'cadence_rpm', 'distance_m', 'altitude_m', 'temp_c')
DECIMALS = {'speed_mps': 3, 'distance_m': 1, 'altitude_m': 1}
PARALLEL_MIN = 8       # fewer imports than this are read here: starting worker processes would cost more
MEASURE_MIN = 64       # and fewer recordings to measure
DAMAGED = (OSError, ValueError, KeyError, TypeError, AttributeError, EOFError, zipfile.BadZipFile, zlib.error)


def _tidy(channels):
    """The channels stored, numbers only and equal lengths, or None without time or anything to time."""
    out = {}
    for k in KEEP:
        v = channels.get(k)
        if v and all(x is None or type(x) in (int, float) for x in v):
            out[k] = [None if x is None else round(x, DECIMALS[k]) for x in v] if k in DECIMALS else v
    time = out.get('time_s')
    if not time or None in time:
        return None
    out = {k: v for k, v in out.items() if len(v) == len(time)}
    return out if len(out) > 1 else None


def _from_file(path, options, source):
    """(uid, channels) of a FIT, TCX or GPX file."""
    bundle, errs, _ = activity_files.read(path, dict(options or {}))
    for a in [] if errs else bundle['activities']:
        yield a['uid'], _named(a.get('streams'))


def _named(st):
    return {takeout.CHANNELS[k]: v for k, v in (st or {}).items()}


def _from_strava_export(path, options, wanted):
    """(uid, channels) of the wanted activities in a stored Strava export; a damaged file is left out."""
    with zipfile.ZipFile(path) as z:
        names = {n.lower(): n for n in z.namelist()}
        table = next((n for low, n in names.items() if low.rsplit('/', 1)[-1] == 'activities.csv'), None)
        if table is None:
            return
        top = table[:-len('activities.csv')]
        for r in csv.DictReader(io.StringIO(unpack.member(z, table).decode('utf-8-sig'))):
            uid = f"{strava_export.SOURCE}:{(r.get('Activity ID') or '').strip()}"
            name = names.get((top + (r.get('Filename') or '')).lower())
            if uid not in wanted or not r.get('Filename') or not name:
                continue
            try:
                acts = activity_files.parse(name, unpack.member(z, name), options, [])
            except Exception:   # noqa: BLE001 # nosec B112 - as at ingest: a malformed file of any kind fails alone
                continue
            if acts:
                yield uid, _named(acts[0].get('streams'))


def _read(job):
    """In a worker: one extract's activities into its staging folder. Returns {uid: spread}, or None if it is damaged."""
    path, adapter, options, source, folder, wanted = job
    try:
        rows = (_from_strava_export(path, options, wanted) if adapter == strava_export.KEY
                else _from_file(path, options, source) if adapter == activity_files.KEY else takeout.in_extract(path, source))
        out = {}
        for uid, channels in rows:
            kept = _tidy(channels)
            found = zones.spread(kept) if kept else None
            if found:
                streams.stage(folder, uid, kept)
                out[uid] = found
        return out
    except DAMAGED:   # tl data verify says which; the other extracts still count
        return None


MEASURES = {'late': durability, 'graded': graded, 'hard': threshold_hints, 'heart': heart}   # what the index keeps of a recording beside its spread


def _measure(job):
    """In a worker: {measure: what it finds in one stored recording, or None}."""
    paths, uid, names = job
    try:
        ch = streams.read(paths, uid) or {}
        return {k: MEASURES[k].measure(ch) for k in names}
    except DAMAGED:
        return dict.fromkeys(names)


def _measured(paths, ix):
    """Measure the recordings not measured yet, from the store: no import is read again for it. True if there were any."""
    acts = ix['activities']
    jobs = [(paths, u, names) for u, a in acts.items()
            for names in [[k for k, m in MEASURES.items() if a.get(k, {}).get('v') != m.VERSION]] if names]
    for (_, uid, _), got in zip(jobs, parallel.map_ordered(_measure, jobs, min_items=MEASURE_MIN, chunksize=16)):
        for k, found in got.items():
            acts[uid][k] = dict(v=MEASURES[k].VERSION, **(found or {}))
    return bool(jobs)


def _unsampled(paths, sampled):
    """The Strava activities of sessions no source has samples of."""
    kept, _ = combine.dedupe(list(master.load(paths).activities.values()))
    out = set()
    for a in kept:
        uids = [a['uid'], *a.get('merged_from', [])]
        if not sampled & set(uids):
            out |= {u for u in uids if u.startswith(strava_export.SOURCE + ':')}
    return out


def sync(paths, progress=None):
    """Bring the store in step with the extracts in use. progress(done, total): imports read. Returns {uid: spread, with
    'late' (domain/durability.py), 'graded' (domain/graded.py), 'hard' (domain/threshold_hints.py) and 'heart' (domain/heart.py) for the recordings that have them}."""
    with lock.held(paths):
        man = extracts.load_manifest(paths)
        active = [e for e in extracts.active(man) if e.get('adapter') in (activity_files.KEY, strava_export.KEY)
                  or e['path'].endswith(('.json', '.json.gz'))]
        gone = set(extracts.tombstones(man))
        ix = streams.index(paths)
        shas = {e['sha256'] for e in active}
        # an import retired, or an activity no longer forgotten: what it had replaced has to be read again
        if ix.get('version') != VERSION or not set(ix['read']) <= shas or not set(ix['forgotten']) <= gone:
            ix = dict(version=VERSION, read={}, activities={}, forgotten=[])
        acts = ix['activities']
        changed = _drop(acts, gone) or sorted(gone) != ix['forgotten']
        ix['forgotten'] = sorted(gone)
        exports = [e for e in active if e.get('adapter') == strava_export.KEY]
        todo = [e for e in active if e not in exports and e['sha256'] not in ix['read']]
        streams.clear_staging(paths)
        try:
            _take(paths, ix, [(e, []) for e in todo], gone, progress)
            asked = []
            if exports and (todo or changed or any(e['sha256'] not in ix['read'] for e in exports)):
                wanted = _unsampled(paths, set(acts))
                asked = [(e, sorted(wanted - set(ix['read'].get(e['sha256']) or []))) for e in exports]
                asked = [(e, w) for e, w in asked if w or e['sha256'] not in ix['read']]
                _take(paths, ix, asked, gone, progress)
        finally:
            streams.clear_staging(paths)
        measured = _measured(paths, ix)
        if todo or asked or changed or measured:
            streams.save_index(paths, ix)
        if todo or asked or changed:
            streams.sweep(paths, acts)
        return {uid: dict(a['spread'], **{k: a[k] for k in MEASURES if len(a[k]) > 1}) for uid, a in acts.items()}


def held(paths):
    """What the last sync() gave, from the store as it stands: for a preview, which writes nothing."""
    return {uid: dict(a['spread'], **{k: a[k] for k in MEASURES if len(a.get(k) or {}) > 1})
            for uid, a in (streams.index(paths).get('activities') or {}).items()}


def recorded(paths):
    """(the master, held()): the sessions as they are, for the operations that score them for a preview (ADR 0093)."""
    master.require_current(paths)
    return master.load(paths), held(paths)


def _drop(acts, gone):
    """Take the forgotten activities out. True if there were any."""
    had = gone & set(acts)
    for uid in had:
        del acts[uid]
    return bool(had)


def _take(paths, ix, todo, gone, progress):
    """Read these extracts ([(entry, uids wanted of an export)]) and keep, of each activity, the samples observed last (of two from the same
    moment, the later import's, as in the master)."""
    jobs = [(extracts.path_of(paths, e), e.get('adapter'), e.get('adapter_options'), service.source_of(e),
             streams.staging(paths, e['sha256'][:16]), wanted) for e, wanted in todo]
    acts = ix['activities']
    for i, ((e, wanted), job, got) in enumerate(zip(todo, jobs, parallel.map_ordered(_read, jobs, min_items=PARALLEL_MIN)), start=1):
        seen = schema.observed_at(e.get('pulled_at'), e.get('ingested_at'))
        for uid, found in (got or {}).items():
            if uid not in gone and (uid not in acts or acts[uid]['seen'] <= seen):
                streams.take(paths, job[4], uid)
                acts[uid] = dict(seen=seen, spread=found)
        ix['read'][e['sha256']] = sorted(set(ix['read'].get(e['sha256']) or []) | set(wanted))
        if progress:
            progress(i, len(todo))


def channels(paths, uids):
    """The second-by-second channels of the first of these recordings of one session that has any, or None."""
    return next((ch for u in uids if (ch := streams.read(paths, u))), None)
