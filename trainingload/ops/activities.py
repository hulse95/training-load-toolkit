"""Correct an activity, or add one the watch never recorded (ADR 0036).

Corrections go to activity_corrections.csv (athlete/activity_corrections.py) and the analysis applies them; the
extracts and the master stay as the sources said. A session added by hand is a one-activity bundle from the source
`manual`, ingested as an extract like any other, so `remove` (tl data forget) takes it out again.
"""
import os, re, shutil, tempfile
from datetime import date, datetime, timedelta
from typing import Any

from trainingload.analysis import compute, effect, runs
from trainingload.domain import load, schema
from trainingload.ingestion import lifecycle, service
from trainingload.ops import changes, dates, result
from trainingload.ops.queries import zones_of
from trainingload.athlete import activity_corrections as fixes
from trainingload.platform import clock, files
from trainingload.platform.errors import DataError

SPORTS = tuple(schema.SPORTS)
UID_RE = fixes.UID_RE
REF_RE = re.compile(r'^(?P<day>[^#]+?)(?:#(?P<n>\d+))?$')
TIME_RE = re.compile(r'^([01]?\d|2[0-3]):([0-5]\d)$')
MANUAL = 'manual'


def _today(paths, today):
    return today or clock.today(paths)


def _run_rows(paths):
    """The latest run's activities.csv rows ([] with no run), keyed by every uid each answers to."""
    try:
        run = runs.latest(paths)
    except DataError:
        return [], {}
    rows = run.rows('activities')
    by = {}
    for r in rows:
        for u in (r.get('source_ids') or r['uid']).split():
            by[u] = r
    return rows, by


def _resolve(paths, ref, today, acts):
    """A uid ("garmin:123") or a day and its nth session ("2026-12-14", "yesterday#2"): the uid, from the master."""
    ref = str(ref or '').strip()
    if ref in acts:
        return ref
    if UID_RE.match(ref):
        raise DataError(f'No activity {ref!r} in the data (tl activities lists them).', code='not_found')
    m = REF_RE.match(ref)
    if not m:
        raise DataError(f'{ref!r}: give an activity id (garmin:123) or a date, with #2 for its second session.')
    day = dates.parse(m['day'], today)
    rows, _ = _run_rows(paths)
    on = [r['uid'] for r in sorted(rows, key=lambda r: r['start']) if r['start'][:10] == str(day)]
    if not on:   # not analysed yet: the master's records that day
        on = [u for u, a in sorted(acts.items(), key=lambda kv: kv[1]['start_local']) if a['start_local'][:10] == str(day)]
    if not on:
        raise DataError(f'No activity on {day} (tl activities lists them).', code='not_found')
    n = int(m['n'] or 1)
    if len(on) > 1 and not m['n']:
        raise DataError(f"{day} has {len(on)} activities ({', '.join(on)}): say which, e.g. {day}#2 or its id.")
    if not 1 <= n <= len(on):
        raise DataError(f'{day} has {len(on)} activit{"y" if len(on) == 1 else "ies"}; #{n} is not one of them.')
    return on[n - 1]


def recordings(paths, ref, today=None):
    """[{uid, source, id, start, device, sport, name}]: the recordings an activity is made of, the one counted first.
    One, or each device's of a session recorded on several and counted once (ADR 0041). Reads only."""
    acts, _ = service.activities(paths)
    uid = _resolve(paths, ref, _today(paths, today), acts)
    _, by = _run_rows(paths)
    row = by.get(uid) or {}
    ids = row.get('source_ids', '').split() or [uid]
    out = []
    for u in dict.fromkeys([row.get('uid') or uid, *ids]):   # the one the analysis counted first
        a = acts.get(u)
        if a:
            source, _, sid = u.partition(':')
            out.append(dict(uid=u, source=source, id=sid, start=a['start_local'][:16], device=a.get('device') or '',
                            sport=a['sport'], name=a.get('name') or ''))
    return out


def _describe(a):
    return f"{a['start_local'][:16]} {a.get('name') or a['sport']} ({a['uid']})"


def list_(paths, days=30, today=None):
    """The last `days` days of analysed sessions, newest first, with each one's correction (if any)."""
    today = _today(paths, today)
    rows, _ = _run_rows(paths)
    have = {c['uid']: c for c in fixes.read(paths)[0]}
    since = str(today - timedelta(days=days - 1))
    in_zones = runs.latest(paths).zones() if rows else {}
    out = []
    for r in sorted(rows, key=lambda r: r['start'], reverse=True):
        if r['start'][:10] < since:
            continue
        c = next((have[u] for u in (r.get('source_ids') or r['uid']).split() if u in have), None)
        out.append(dict(uid=r['uid'], start=r['start'], name=r['name'], sport=r['type'], group=r['sport'],
                        hours=float(r['hours'] or 0), tss=float(r['tss'] or 0), method=r['tss_method'],
                        source=r['source'], recorded=(r.get('recorded') or '').split(), device=r.get('device') or None,
                        power_meter=r.get('power_meter') or None,
                        rated_effort=float(r['rated_effort']) if r.get('rated_effort') else None,
                        rated_feel=int(float(r['rated_feel'])) if r.get('rated_feel') else None,
                        rated_source=r.get('rated_source') or None,
                        corrected=(r.get('corrected') or '').split(),
                        correction=_shown(c) if c else None, **zones_of(in_zones, r['uid'])))
    return dict(activities=out, days=days, since=since)


def _shown(c):
    """A correction as fields people read: {sport, tss ('45' or 'rpe:7'), race, name, note}, set fields only."""
    if not c:
        return {}
    out = dict(sport=c.get('sport'), tss=fixes.tss_text(c) or None, race=c.get('race'), name=c.get('name'),
               timezone=c.get('timezone'), note=c.get('note') or None)
    return {k: v for k, v in out.items() if v is not None}


def _parse(fields):
    """fields from a front-end -> correction values; '' or None clears a field (the source's value then stands)."""
    out: dict[str, Any] = {}
    problems: list[str] = []
    for k, v in fields.items():
        if k not in fixes.FIELDS:
            problems.append(f'{k}: not something a correction changes (one of {", ".join(fixes.FIELDS)})')
            continue
        clear = v is None or (isinstance(v, str) and v.strip().lower() in ('', 'none', 'clear'))
        if k == 'tss':
            if clear:
                out.update(manual_tss=None, rpe=None, rescore=None)
                continue
            try:
                out.update(manual_tss=None, rpe=None, rescore=None)
                out.update(fixes.parse_tss(v))
            except ValueError as e:
                problems.append(f'tss {v!r}: {e} (a number, rpe:<0-10>, or ftp: from its power and your FTP)')
        elif clear:
            out[k] = None
        elif k == 'sport':
            s = str(v).strip().lower()
            if s not in schema.SPORTS:
                problems.append(f"sport {v!r}: not a sport; one of {', '.join(SPORTS)}")
            out[k] = s
        elif k == 'timezone':
            if not clock.zone_ok(v):
                problems.append(f'timezone {v!r}: not a time zone name such as America/New_York')
            out[k] = v
        elif k == 'race':
            try:
                out[k] = v if isinstance(v, bool) else fixes.parse_race(v)
            except ValueError as e:
                problems.append(str(e))
        else:
            out[k] = schema.clean_text(str(v)).strip()
    if problems:
        raise DataError(f'The correction has {len(problems)} problem(s):', problems)
    return out


GROUP_NAMES = {'bike': 'cycling', 'run': 'running', 'swim': 'swimming', 'low': 'light activity', 'other': 'other sport'}


def _warnings(paths, a, before, after, by_run):
    out = []
    g0 = schema.sport_group(a['sport'])
    name = GROUP_NAMES.get
    if after.get('sport') and schema.sport_group(after['sport']) != schema.sport_group(before.get('sport') or a['sport']):
        out.append(f"It moves from {name(schema.sport_group(before.get('sport') or a['sport']))} to "
                   f"{name(schema.sport_group(after['sport']))}: scored, counted and matched to the plan as that.")
    elif after.get('sport') is None and before.get('sport') and schema.sport_group(before['sport']) != g0:
        out.append(f'It goes back to {name(g0)}, as the source says.')
    try:
        run = runs.latest(paths)
        links = [x['event_id'] for x in run.rows('event_links') if x['uid'] == (by_run.get(a['uid']) or {}).get('uid')]
    except DataError:
        links = []
    if links:
        out.append(f"It is part of event {', '.join(sorted(set(links)))}: the event's totals change with it.")
    if after.get('timezone') and after['timezone'] != before.get('timezone'):
        start = compute.start_in(a, after['timezone'])
        out.append(f"It then starts at {start[:16].replace('T', ' ')}, not {a['start_local'][:16].replace('T', ' ')}"
                   + (': another day, so it counts and is matched to the plan there.' if start[:10] != a['start_local'][:10] else '.'))
    if a.get('vendor_tss') and (after.get('manual_tss') is not None or after.get('rpe') is not None or after.get('rescore')):
        out.append(f"The source scored it {a['vendor_tss']:.0f} TSS from power; this replaces that.")
    return out


@changes
def correct(paths, ref, fields, note=None, apply=False, today=None):
    """Correct an activity's sport, load (tss: a number or rpe:<0-10>), race flag or name. A field given as '' or
    None goes back to the source's value; fields not given keep any earlier correction."""
    today = _today(paths, today)
    acts, _ = service.activities(paths)
    uid = _resolve(paths, ref, today, acts)
    a = acts[uid]
    values = _parse(fields)
    if values.get('rescore') and not (a.get('np_w') and schema.sport_group(a['sport']) == 'bike'):
        raise DataError(f'{_describe(a)} is not a ride with power, so it cannot be scored on your FTP.')
    if not values and note is None:
        raise DataError('Nothing to correct: give --sport, --tss, --rpe, --race, --name or --timezone.')
    have = next((c for c in fixes.require(paths) if c['uid'] == uid), None)
    if values.get('timezone') and not a.get('start_utc'):
        raise DataError(f'{_describe(a)} has no UTC start from its source, so its time zone cannot be corrected.')
    base = dict(uid=uid, sport=None, manual_tss=None, rpe=None, rescore=None, race=None, name=None, timezone=None, note='', at='')
    before = dict(have or base)
    after = dict(before, **values, at=clock.now().isoformat(timespec='seconds'))
    if note is not None:
        after['note'] = note
    if note is not None and not have and not fixes.corrected_fields(after):
        raise DataError('Nothing to correct: a note goes with a correction to its sport, load, race flag or name.')
    _, by_run = _run_rows(paths)
    diff = {k: dict(before=_shown(before).get(k), after=_shown(after).get(k), source=_source_value(a, k))
            for k in fixes.FIELDS if _shown(before).get(k) != _shown(after).get(k)}
    if not diff and after.get('note') == before.get('note'):
        return result('activities.correct', f'Nothing to change: {_describe(a)} already has that correction.',
                      activity=_public(a), correction=_shown(before))
    if apply:
        fixes.put(paths, after)
    what = ', '.join(f"{k} {_val(v['before'], v['source'])} -> {_val(v['after'], v['source'])}" for k, v in diff.items()) \
        or 'note'
    return result('activities.correct', f"{'Corrected' if apply else 'Correct'} {_describe(a)}: {what}.",
                  changes=[dict(before=_shown(before) or None, after=_shown(after) or None, uid=uid, fields=diff)],
                  warnings=_warnings(paths, a, before, after, by_run), applied=apply,
                  written=[fixes.file_path(paths)] if apply else [], follow_up=['analyse'],
                  activity=_public(a), correction=_shown(after), **_effect(paths, uid, after if 'tss' in diff else None))


def _effect(paths, uid, after):
    """{effect}: what a corrected load does to fitness, where the new load is known before the analysis; else {}."""
    row = _run_rows(paths)[1].get(uid) if after else None
    tss = None
    if row and after.get('manual_tss') is not None:
        tss = after['manual_tss']
    elif row and after.get('rpe') is not None:
        tss = load.rpe_tss(float(row['moving_hours'] or row['hours'] or 0) * 3600, after['rpe'])[0]
    elif row and after.get('rescore'):
        tss = effect.own_tss(runs.latest(paths), row)
    return dict(effect=effect.effect(runs.latest(paths), {uid: (row, tss)})) if row and tss is not None else {}


def _source_value(a, k):
    if k == 'tss':
        return f"{a['manual_tss']:g}" if a.get('manual_tss') is not None else \
            f"rpe:{a['rpe']:g}" if a.get('rpe') is not None else None
    return a.get(k)


def _val(v, source):
    if v is None:
        return f'(as the source: {source})' if source not in (None, '') else '(as the source)'
    return 'yes' if v is True else 'no' if v is False else str(v)


def _public(a):
    keep = ('uid', 'start_local', 'sport', 'sport_raw', 'name', 'duration_s', 'moving_s', 'distance_m', 'avg_hr',
            'vendor_tss', 'race', 'rpe', 'manual_tss')
    return {k: a[k] for k in keep if a.get(k) not in (None, '')}


@changes
def uncorrect(paths, ref, fields=None, apply=False, today=None):
    """Take back a correction: some fields (sport, tss, race, name, timezone) or all of it."""
    today = _today(paths, today)
    acts, gone = service.activities(paths)
    have = {c['uid']: c for c in fixes.require(paths)}
    ref = str(ref or '').strip()
    uid = ref if ref in have else _resolve(paths, ref, today, acts)
    if uid not in have:
        raise DataError(f'{uid} has no correction (tl activities shows the corrected ones).', code='not_found')
    bad = [f for f in fields or () if f not in fixes.FIELDS]
    if bad:
        raise DataError(f"{', '.join(bad)}: not a corrected field (one of {', '.join(fixes.FIELDS)})")
    if fields and uid in acts:
        r = correct.__wrapped__(paths, uid, {f: None for f in fields}, apply=apply, today=today)
        said, now = ('Corrected ', 'Took back part of the correction to ') if apply else ('Correct ', 'Take back part of the correction to ')
        return dict(r, op='activities.uncorrect', summary=now + r['summary'][len(said):] if r['changes'] else r['summary'])
    before = have[uid]
    left = dict(before, **_parse({f: None for f in fields or fixes.FIELDS}))   # what stays corrected
    back = [f for f in fixes.corrected_fields(before) if f not in fixes.corrected_fields(left)]
    if fields and not back:
        return result('activities.uncorrect', f"Nothing to change: {uid} has no correction to its {', '.join(fields)}.")
    a = acts.get(uid)
    label = _describe(a) if a else uid + (' (forgotten)' if uid in gone else ' (not in the data)')
    stays = bool(fixes.corrected_fields(left))
    if apply:
        if stays:
            fixes.put(paths, left)
        else:
            fixes.remove(paths, uid)
    return result('activities.uncorrect', f"{'Removed' if apply else 'Remove'} the correction to {label}: "
                  f"{', '.join(back) or 'note'} as the source says.",
                  changes=[dict(before=_shown(before), after=_shown(left) if stays else None, uid=uid)], applied=apply,
                  written=[fixes.file_path(paths)] if apply else [], follow_up=['analyse'])


def _manual_bundle(uid_id, start, sport, minutes, name, rpe, tss, note):
    a = dict(uid=f'{MANUAL}:{uid_id}', source=MANUAL, source_id=uid_id, start_local=start, sport=sport,
             sport_raw='manual', duration_s=float(minutes * 60), moving_s=float(minutes * 60))
    if name:
        a['name'] = name
    if rpe is not None:
        a['rpe'] = float(rpe)
    if tss is not None:
        a['manual_tss'] = float(tss)
    return dict(schema=2, meta=dict(source=MANUAL, pulled_at=clock.now().isoformat(timespec='seconds'),
                                    notes=note or 'added by hand (tl activities add)'), activities=[a])


@changes
def add(paths, day, sport, minutes, rpe=None, tss=None, name='', time='12:00', note='', apply=False, today=None):
    """Add a session no device recorded, as a manual extract. Its load: tss if given, else from its RPE over its
    minutes, else the sport's flat rate."""
    today = _today(paths, today)
    d = dates.parse(day, today) if not isinstance(day, date) else day
    problems = []
    if d > today:
        problems.append(f'{d} is in the future: add a session once it is done (a planned one goes in the plan).')
    s = str(sport or '').strip().lower()
    if s not in schema.SPORTS:
        problems.append(f"sport {sport!r}: one of {', '.join(SPORTS)}")
    try:
        mins = float(minutes)
        if not 1 <= mins <= 24 * 60:
            raise ValueError
    except (TypeError, ValueError):
        problems.append(f'minutes {minutes!r}: a number from 1 to 1440')
        mins = 0
    if rpe is not None and tss is not None:
        problems.append('give an RPE or a TSS, not both')
    for label, v, hi in (('rpe', rpe, 10), ('tss', tss, 1000)):
        if v is not None and not (isinstance(v, (int, float)) and 0 <= v <= hi):
            problems.append(f'{label} {v!r}: a number from 0 to {hi}')
    t = TIME_RE.match(str(time or '12:00').strip())
    if not t:
        problems.append(f'time {time!r}: HH:MM')
    if problems or t is None:
        raise DataError(f'The session has {len(problems)} problem(s):', problems)
    start = f'{d} {int(t[1]):02d}:{t[2]}:00'
    acts, gone = service.activities(paths)
    base = f"{d}-{int(t[1]):02d}{t[2]}"
    n, uid_id = 1, base
    while f'{MANUAL}:{uid_id}' in acts or f'{MANUAL}:{uid_id}' in gone:
        n += 1
        uid_id = f'{base}-{n}'
    name = schema.clean_text(name or '').strip()
    bundle = _manual_bundle(uid_id, start, s, mins, name, rpe, tss, note)
    errors, _ = schema.validate(bundle)
    if errors:
        raise DataError(f'The session has {len(errors)} problem(s):', errors)
    warnings = []
    t0 = datetime.fromisoformat(start)
    t1 = t0 + timedelta(minutes=mins)
    for a in acts.values():
        if a['start_local'][:10] != str(d):
            continue
        b0 = datetime.fromisoformat(a['start_local'])
        b1 = b0 + timedelta(seconds=a.get('duration_s') or 0)
        if min(t1, b1) > max(t0, b0):
            warnings.append(f"{_describe(a)} was recorded at that time: if they overlap enough the analysis counts them "
                            'as one session (the recorded one, unless config.json source_priority puts manual first).')
    load = f'{tss:g} TSS' if tss is not None else f'RPE {rpe:g}' if rpe is not None else 'a flat rate for the sport'
    what = f"{s} {mins:g} min on {d} at {start[11:16]}" + (f' ({name})' if name else '') + f", scored from {load}"
    written = []
    if apply:
        work = tempfile.mkdtemp(prefix='tl-manual-')
        try:
            src = os.path.join(work, f'manual_{uid_id}.json')
            files.write_json(src, bundle)
            r = service.ingest(paths, src, keep=False)
            written = [r['extract_id']]
        finally:
            shutil.rmtree(work, ignore_errors=True)
    return result('activities.add', f"{'Added' if apply else 'Add'} a session by hand: {what}.",
                  changes=[dict(before=None, after=_public(bundle['activities'][0]))], warnings=warnings,
                  applied=apply, written=written, follow_up=['analyse'], uid=f'{MANUAL}:{uid_id}',
                  reverse=_reverse(False, {f'{MANUAL}:{uid_id}': what}, 'added by hand, then undone'))


@changes
def remove(paths, uid, apply=False):
    """Take out a session added by hand (tl data forget, so tl data unforget brings it back). Recorded sessions are
    corrected, or forgotten with tl data forget, not removed here."""
    uid = str(uid or '').strip()
    if not uid.startswith(f'{MANUAL}:'):
        raise DataError(f'{uid!r} was not added by hand: only manual:… sessions are removed here. A recorded one is '
                        'corrected (tl activities correct) or left out with tl data forget.')
    acts, gone = service.activities(paths)
    if uid in gone:
        return result('activities.remove', f'{uid} is already left out (tl data unforget {uid} brings it back).')
    if uid not in acts:
        raise DataError(f'No session {uid} in the data (tl activities lists them).', code='not_found')
    a = acts[uid]
    warnings = [f'Its correction in activity_corrections.csv stays, unused, until removed (tl activities uncorrect {uid}).'] \
        if any(c['uid'] == uid for c in fixes.read(paths)[0]) else []
    why = 'removed by hand (tl activities remove)'
    if apply:
        lifecycle.forget(paths, [uid], reason=why, record=False)
    return result('activities.remove', f"{'Removed' if apply else 'Remove'} {_describe(a)}; tl undo brings it back.",
                  changes=[dict(before=_public(a), after=None)], warnings=warnings, applied=apply,
                  written=[lifecycle.manifest_name(paths)] if apply else [], follow_up=['analyse'],
                  reverse=_reverse(True, {uid: _named(a)}, why))


# ---------------------------------------------------------------- left out altogether (tl data forget; ADR 0008, 0077)
def left_out(paths):
    """[{uids, at, reason}]: the activities left out, newest first; those left out together are one."""
    out: dict = {}
    for f in lifecycle.forgotten(paths):
        out.setdefault((f['at'], f['reason']), []).append(f['uid'])
    return [dict(uids=u, at=at, reason=why) for (at, why), u in sorted(out.items(), reverse=True)]


def _named(a):
    return f"{a['start_local'][:16]} {a.get('name') or a['sport']}"


def _reverse(count, names, why):
    """What undoing a change to which activities count does (ops/undo.py). names: {uid: what to call it}."""
    return dict(count=count, activities={u: dict(name=n, reason=why) for u, n in names.items()})


@changes
def forget(paths, uids, reason='', apply=False):
    """Leave activities out by their ids, whichever source they came from (tl data forget), so that tl undo can undo it."""
    acts, gone = service.activities(paths)
    r = lifecycle.forget(paths, uids, reason, record=False) if apply else {}
    new = r['forgotten'] if apply else [u for u in uids if u not in gone]
    return result('data.forget', f"{'Left' if apply else 'Leave'} {', '.join(new) or 'nothing'} out of the analysis" + (f': {reason}.' if reason else '.'),
                  changes=[dict(before=u, after=None) for u in new], applied=bool(apply and new),
                  written=[lifecycle.manifest_name(paths)] if new and apply else [], follow_up=['analyse'], done=r,
                  reverse=_reverse(True, {u: _named(acts[u]) for u in new if u in acts}, reason))


@changes
def leave_out(paths, ref, note='', apply=False, today=None):
    """Leave a session out of everything, with each of its recordings (or the other source's would count in its place).
    The import is kept, and bring_back undoes it."""
    acts, gone = service.activities(paths)
    uid = str(ref or '').strip()
    if uid in gone:
        raise DataError(f'{uid} is left out already.')
    uid = _resolve(paths, uid, _today(paths, today), acts)
    row = _run_rows(paths)[1].get(uid) or {}
    uids = [u for u in dict.fromkeys([uid, *(row.get('source_ids') or '').split()]) if u in acts]
    a = acts[uid]
    why = _describe(a) + (f': {note}' if note else '')
    warnings = [f'It is {len(uids)} recordings of one session: all are left out.'] if len(uids) > 1 else []
    if any(c['uid'] in uids for c in fixes.read(paths)[0]):
        warnings.append('Its correction stays in activity_corrections.csv, unused.')
    if apply:
        lifecycle.forget(paths, uids, reason=why, record=False)
    out = effect.effect(runs.latest(paths), {uid: (row, 0.0)}) if row else None
    return result('activities.leave_out', f"{'Left' if apply else 'Leave'} {_describe(a)} out of the analysis. The import is kept: "
                  'Data & tools on the dashboard brings it back.', changes=[dict(before=_public(a), after=None, uids=uids)], warnings=warnings,
                  applied=apply, written=[lifecycle.manifest_name(paths)] if apply else [], follow_up=['analyse'], effect=out,
                  reverse=_reverse(True, {u: _named(acts[u]) for u in uids}, why))


@changes
def bring_back(paths, uids, apply=False):
    """Count activities left out again."""
    have = {f['uid']: f for f in lifecycle.forgotten(paths)}
    unknown = [u for u in uids if u not in have]
    if unknown or not uids:
        raise DataError(f"Not left out: {', '.join(unknown) or '(none given)'}.", code='not_found')
    if apply:
        lifecycle.unforget(paths, uids, record=False)
    names = list(dict.fromkeys(have[u]['reason'] or u for u in uids))
    return result('activities.bring_back', f"{'Brought' if apply else 'Bring'} {', '.join(names)} back into the analysis.",
                  changes=[dict(before=have[u], after=None) for u in uids], applied=apply,
                  written=[lifecycle.manifest_name(paths)] if apply else [], follow_up=['analyse'],
                  reverse=dict(count=False, activities={u: dict(name=have[u]['reason'] or u, reason=have[u]['reason']) for u in uids}))
