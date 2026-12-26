"""Combine sources into one view: source priority, cross-source activity de-duplication, one daily row per date.

The master keeps every source's records side by side (nothing is thrown away at ingest). This module decides,
at analysis time, which record represents each real-world session or night, so the choice follows config.json
and can be changed without re-ingesting.

config.json
  "source_priority": ["garmin", "strava"]                       one order for everything, or per dataset:
  "source_priority": {"default": ["garmin", "strava"], "hrv": ["oura", "garmin"]}
Unlisted sources rank after listed ones. Between equally ranked records, the one with more data wins
(more canonical fields filled, then the longer recording), then the source name alphabetically.

  "fallback_sources": ["whoop"]     (the default)
A fallback source's workouts count only where no other source recorded anything at the time. One that overlaps
another source's activity at all is dropped, and lends it nothing: wrist heart rate is worse than a strap's.
"""
import itertools
from datetime import datetime, timedelta
from typing import Any

from trainingload.domain import ratings, schema

DEFAULT_FALLBACK = ('whoop',)
MIN_OVERLAP = 0.8   # two activities are the same session if they overlap by >= 80% of the shorter one
SAME_SOURCE_OVERLAP = 0.5      # two recordings from one source this much over each other: two devices, one session (ADR 0041)
DOUBTFUL_OVERLAP = 0.2         # ...and this much but less than that: both count, and are listed
SIMILAR_LENGTH = 0.7           # recordings this close in length compete on data; otherwise the longer one is kept
SAME_LENGTH = 0.97             # ...and this close, two sessions of a day are one even where their sources call it different sports
PARTS_LENGTH, MAX_PARTS = 0.9, 6   # sessions of a day whose lengths add up to one this closely are its parts
SAME_FILE_S = 2   # records from two sources that start this close are one file, synced from one to the other
# a speed sensor that records on its own (ADR 0043): speed and distance, nothing else, and a clock that drifts
SENSOR_ONLY = {'speed', 'distance'}
SENSOR_CLOCK_S = 1800          # its clock can be this far off
SENSOR_LONGER = 1.1            # it isn't more than this much longer, in time and distance, than the ride it copies
SENSOR_SAME_M = 0.05           # with no overlap at all, its distance must be this close to the ride's
LEFT_ON_S, LEFT_ON_SHARE = 72 * 3600, 0.25   # one that ran for over three days isn't the same session as one under a quarter of it
MAX_RECORDED_S = 14 * 86400    # longer than this, a clock was wrong when it began or ended
CLOCKS_FROM = datetime(1990, 1, 2)   # a file dated before this began before its device had the time (its clock's zero)
CROSS_SPORT_START_S = 600   # ...and, when each source calls it a different sport, also start within 10 minutes


def priority(cfg, dataset):
    """Returns a sort key for a source name: lower = preferred."""
    sp = (cfg or {}).get('source_priority') or []
    order = sp if isinstance(sp, list) else (sp.get(dataset) or sp.get('default') or [])
    return lambda src: order.index(src) if src in order else len(order)


def fallback_sources(cfg):
    fb = (cfg or {}).get('fallback_sources')
    return set(DEFAULT_FALLBACK if fb is None else fb)


def _overlap_s(a, b):
    use_utc = bool(a.get('start_utc') and b.get('start_utc'))
    (s1, e1), (s2, e2) = _recorded(a, use_utc), _recorded(b, use_utc)
    return (min(e1, e2) - max(s1, s2)).total_seconds()


def wrong_clock(a):
    """Why a recording's times can't be right, or None: it would swallow the sessions of every day it seems to cover."""
    if a['source'] == 'manual':   # typed in: an old diary may go back further than any device
        return None
    start = _t(a['start_local'])
    if start < CLOCKS_FROM:
        return f'it starts in {start.year}, before its device had the time'
    longest = max(a.get('elapsed_s') or 0, a.get('duration_s') or 0)
    return f'it lasts {longest / 86400:,.0f} days' if longest > MAX_RECORDED_S else None


def _left_on(s1, e1, s2, e2):
    """One recording ran for over three days and the other is a small part of it: left on, not the same session."""
    short, long = sorted(((e1 - s1).total_seconds(), (e2 - s2).total_seconds()))
    return long > LEFT_ON_S and short < LEFT_ON_SHARE * long


def drop_fallback(acts, cfg):
    """Split off fallback-source records that overlap another source's activity at all. Returns
    (acts kept, {uid of the activity it overlaps most: [dropped fallback uids]})."""
    fb = fallback_sources(cfg)
    is_weak = lambda a: a['source'] in fb and not a.get('day_only')   # without a time it overlaps nothing
    weak = [a for a in acts if is_weak(a)]
    timed = [a for a in acts if a['source'] not in fb and not a.get('day_only')]
    if not weak:
        return acts, {}
    by_day: dict[Any, Any] = {}   # under every day it covers: an ultra runs over several
    for a in timed:
        start, end = _recorded(a, False)
        for k in range((end.date() - start.date()).days + 1):
            by_day.setdefault(str(start.date() + timedelta(days=k)), []).append(a)
    keep: list[Any] = []
    onto: dict[Any, Any] = {}
    for w in weak:
        d = _t(w['start_local'])
        near = [b for k in (-1, 0, 1) for b in by_day.get((d + timedelta(days=k)).strftime('%Y-%m-%d'), [])]
        best = max(near, key=lambda b: (_overlap_s(w, b), b['uid']), default=None)
        if best is not None and _overlap_s(w, best) > 0:
            onto.setdefault(best['uid'], []).append(w['uid'])
        else:
            keep.append(w)
    return [a for a in acts if not is_weak(a)] + keep, onto


TIMES = (('duration_s',), ('moving_s', 'duration_s'), ('elapsed_s', 'duration_s'))   # a source may give the time moving or the time out


def _length_share(some, others):
    """How alike two sessions are in length, 0 to 1, each given as its recordings: the shorter over the longer, by whichever of
    their times agree best."""
    total = lambda recs, keys: sum(next((r[k] for k in keys if r.get(k)), 0) for r in recs)
    pairs = [(total(some, a), total(others, b)) for a in TIMES for b in TIMES]
    return max((min(s, t) / max(s, t) for s, t in pairs if s and t), default=0.0)


def match_day_only(acts, group, session=lambda a: a['uid']):
    """[(uid of a session whose source gives only its day, uid of one with a time that it is)] (ADR 0105). The most alike in
    length are paired first, each once: of one sport group from SIMILAR_LENGTH, of two from SAME_LENGTH. Then what is left is tried
    as a session one source has whole and the other in parts (_in_parts).
    session(a): which session a record with a time is of, as several sources may hold it: one source has it once."""
    timed: dict[str, dict[Any, Any]] = {}   # day -> session -> its records
    whole: dict[Any, list[Any]] = {}        # (source, day) -> its sessions without a time
    for a in acts:
        day = a['start_local'][:10]
        if a.get('day_only'):
            whole.setdefault((a['source'], day), []).append(a)
        else:
            timed.setdefault(day, {}).setdefault(session(a), []).append(a)
    out: list[tuple[str, str]] = []
    for (_, day), mine in sorted(whole.items()):
        theirs = timed.get(day, {})
        pairs = []
        for a in mine:
            for which, recs in theirs.items():
                for b in recs:
                    alike, same = _length_share([a], [b]), group(a['sport']) == group(b['sport'])
                    if alike >= (SIMILAR_LENGTH if same else SAME_LENGTH):
                        pairs.append((not same, -alike, a['uid'], b['uid'], which))
        got: dict[Any, list[str]] = {}   # session with a time -> ours that are it
        used = set()
        for _, _, uid, onto, which in sorted(pairs, key=lambda x: x[:4]):
            if uid not in used and which not in got:
                got[which] = [uid]
                used.add(uid)
                out.append((uid, onto))
        out += _in_parts([a for a in mine if a['uid'] not in used], mine, theirs, got, group)
    return out


def _in_parts(left, mine, theirs, got, group):
    """match_day_only's second round, for the sessions of a day it left: one that is several of the other source's together (a ride
    a watch saved as two files), or several that together are one of theirs. Their lengths must add up, from PARTS_LENGTH."""
    out, by_uid = [], {a['uid']: a for a in mine}
    for a in sorted(left, key=lambda a: (-(a.get('duration_s') or 0), a['uid'])):
        g = group(a['sport'])
        free = [recs[0] for which, recs in theirs.items() if which not in got and group(recs[0]['sport']) == g][:MAX_PARTS]
        best: tuple[float, list[str]] = max(((_length_share([a], some), [b['uid'] for b in some]) for n in range(2, len(free) + 1)
                    for some in itertools.combinations(free, n)), default=(0, []))
        if best[0] >= PARTS_LENGTH:
            for which, recs in theirs.items():
                if recs[0]['uid'] in best[1]:
                    got[which] = [a['uid']]
                    out.append((a['uid'], recs[0]['uid']))
            left = [x for x in left if x is not a]
    for which, recs in theirs.items():
        b, had = recs[0], [by_uid[u] for u in got.get(which, [])]
        parts = [a for a in left if group(a['sport']) == group(b['sport'])][:MAX_PARTS]
        now = _length_share(had, [b]) if had else 0
        best = max(((_length_share(had + list(some), [b]), [a['uid'] for a in some]) for n in range(1 if had else 2, len(parts) + 1)
                    for some in itertools.combinations(parts, n)), default=(0, []))
        if best[0] >= PARTS_LENGTH and best[0] > now:
            out += [(u, b['uid']) for u in best[1]]
            left = [a for a in left if a['uid'] not in best[1]]
    return out


def richness(a):
    return sum(1 for k in schema.ACTIVITY_FIELDS if k not in schema.ABOUT_RECORDING and a.get(k) not in (None, '', {}) and a[k] is not False)


def _t(s):
    return datetime.fromisoformat(s[:19] if len(s) >= 19 else s[:10])   # strptime took most of a status's time


def _span(a, use_utc):
    start = _t(a['start_utc'] if use_utc else a['start_local'])
    return start, start + timedelta(seconds=a.get('duration_s') or 0)


def same_session(a, b, group):
    """Different sources whose time spans overlap by >= MIN_OVERLAP of the shorter. In different sport groups
    (one source says hike, the other ride: an activity re-typed in one app) they must also start within
    CROSS_SPORT_START_S, since one person can't record two sessions that start together and overlap."""
    if a['source'] == b['source'] or a.get('day_only') or b.get('day_only'):   # no time to compare: match_day_only
        return False
    use_utc = bool(a.get('start_utc') and b.get('start_utc'))
    (s1, e1), (s2, e2) = _span(a, use_utc), _span(b, use_utc)
    if group(a['sport']) != group(b['sport']) and abs((s1 - s2).total_seconds()) > CROSS_SPORT_START_S:
        return False
    if _left_on(s1, e1, s2, e2):
        return False
    shorter = min(e1 - s1, e2 - s2).total_seconds()
    if shorter <= 0:
        return abs((s1 - s2).total_seconds()) <= 120
    overlap = (min(e1, e2) - max(s1, s2)).total_seconds()
    return overlap / shorter >= MIN_OVERLAP


def _same_file(a, b):
    """Two sources' records of one upload: their clocks agree to the second or so, which two devices' don't."""
    return bool(a.get('start_utc') and b.get('start_utc')) and abs((_t(a['start_utc']) - _t(b['start_utc'])).total_seconds()) <= SAME_FILE_S


def _lend(best, other):
    """Fill the fields best lacks from other, another record of the session. Returns the names filled. The athlete's
    score is one thing in two fields: a record with either keeps its own, and takes neither. A race tag on one
    record stands against another source that has none."""
    powered = any(best.get(k) for k in ('avg_power_w', 'np_w'))
    if _same_file(best, other):
        for k in ('recorded', 'device', 'power_meter', 'power_meter_id', 'avg_temp_c', 'max_temp_c'):   # about the file, so not listed as a field filled from another record
            if not best.get(k) and other.get(k):
                best[k] = other[k]
    scored = any(best.get(k) is not None for k in ('rpe', 'manual_tss'))
    answered = ratings.rated(best)   # one platform's answer, never effort from one and feel from another (ADR 0101)
    out = []
    for k, v in other.items():
        if (answered and k in ratings.FIELDS) or k.startswith('_') or k not in schema.ACTIVITY_FIELDS or k in schema.ABOUT_RECORDING or v in (None, '', {}) or v is False or (scored and k in ('rpe', 'manual_tss')):
            continue
        if best.get(k) in (None, '', {}) or (k == 'race' and v and not best[k] and 'race' not in (best.get('_corrected') or ())):
            best[k] = v
            out.append(k)
    if not powered and {'avg_power_w', 'np_w'} & set(out) and other.get('device'):
        best['_power_device'] = other['device']   # whose power it is: a calibration of that device applies (ADR 0054)
    if not powered and {'avg_power_w', 'np_w'} & set(out) and not best.get('power_meter'):
        meter = other.get('power_meter') or other.get('device')   # another device's power: say whose (ADR 0056)
        if meter:
            best['power_meter'] = meter
            if other.get('power_meter_id'):
                best['power_meter_id'] = other['power_meter_id']
    return out


# how far apart two sources' local times of one session can be: one in the zone it was recorded in, the other in the
# athlete's home zone (offsets run from -12 h to +14 h), and an hour to spare
LOCAL_SPREAD = timedelta(hours=27)


def dedupe(acts, cfg=None, group=None):
    """acts: canonical activities from any sources. Returns (kept, merges).
    Activities overlapping across sources form a cluster (transitively). Each cluster is represented by one
    source, chosen by its best record (priority, then most data, then longest, then uid):
    - one record per source (the usual case): that record is kept, with fields it lacks filled from the others
      (e.g. NP from a Strava stream when the Garmin summary has none), but only from records of the same sport
      group: a ride's power and TSS say nothing about the hike another source made of the session;
    - a source with several records in the cluster (e.g. a ride the watch saved as two files, which another
      source holds as one): those records are different activities, so all of the chosen source's records are
      kept and nothing is filled. Keeping only one of them would silently lose the rest.
    Recordings whose times can't be right (wrong_clock) are left out first: neither kept nor merged.
    The first kept record gains 'merged_from' (the dropped uids) and, when fields were filled, 'filled'."""
    group = group or schema.sport_group
    rank = priority(cfg, 'activities')
    acts, onto = drop_fallback([a for a in acts if not wrong_clock(a)], cfg)
    acts = sorted(acts, key=lambda a: a['start_local'])
    parent = list(range(len(acts)))

    def find(i):
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i

    # candidates: anything starting within LOCAL_SPREAD (sources may give one ride's local time in different zones)
    for i, a in enumerate(acts):
        lim = _t(a['start_local']) + timedelta(seconds=(a.get('duration_s') or 0)) + LOCAL_SPREAD
        for j in range(i + 1, len(acts)):
            if _t(acts[j]['start_local']) > lim:
                break
            if same_session(a, acts[j], group):
                parent[find(j)] = find(i)
    at = {a['uid']: i for i, a in enumerate(acts)}
    for uid, other in match_day_only(acts, group, lambda a: find(at[a['uid']])):
        parent[find(at[uid])] = find(at[other])
    clusters: dict[Any, Any] = {}
    for i in range(len(acts)):
        clusters.setdefault(find(i), []).append(acts[i])
    kept, merges = [], []
    for c in clusters.values():
        if len(c) == 1:
            kept.append(c[0])
            continue
        c.sort(key=lambda a: (bool(a.get('day_only')), rank(a['source']), -richness(a), -(a.get('duration_s') or 0), a['uid']))
        src = c[0]['source']
        mine = [dict(a) for a in c if a['source'] == src]
        dropped = [a for a in c if a['source'] != src]
        one_each = len({a['source'] for a in c}) == len(c)
        filled = []
        if one_each:
            best = mine[0]
            for other in dropped:
                if group(other['sport']) != group(best['sport']):
                    continue
                filled += _lend(best, other)
        mine.sort(key=lambda a: (a['start_local'], a['uid']))
        mine[0]['merged_from'] = [o['uid'] for o in dropped]
        if filled:
            mine[0]['filled'] = sorted(set(filled))
        kept += mine
        merges.append(dict(kept=mine[0]['uid'] if len(mine) == 1 else [a['uid'] for a in mine],
                           dropped=mine[0]['merged_from'], filled=mine[0].get('filled', [])))
    if onto:   # dropped fallback records: listed against the session they overlap (its links), nothing filled
        for i, a in enumerate(kept):
            dropped = [u for x in [a['uid']] + list(a.get('merged_from') or []) for u in onto.get(x, [])]
            if dropped:
                kept[i] = a = dict(a, merged_from=list(a.get('merged_from') or []) + dropped)
                m = next((m for m in merges if m['kept'] == a['uid']), None)
                if m:
                    m['dropped'] = a['merged_from']
                else:
                    merges.append(dict(kept=a['uid'], dropped=dropped, filled=[]))
    kept.sort(key=lambda a: (a['start_local'], a['uid']))
    return kept, merges


def pick_daily(rows, cfg, dataset):
    """rows: master CSV rows (several sources may hold the same date). Returns one row per date, sorted:
    the preferred source's row among those with at least one value."""
    cols = schema.DAILY[dataset][1:]
    rank = priority(cfg, dataset)
    key = lambda x: (rank(x.get('source', '')), x.get('source', ''))
    best: dict[Any, Any] = {}
    for r in rows:
        if all(r.get(c) in (None, '') for c in cols):
            continue
        cur = best.get(r['date'])
        if cur is None or key(r) < key(cur):
            best[r['date']] = r
    return [best[d] for d in sorted(best)]


def _recorded(a, use_utc):
    """(start, end) of a recording with its stops (elapsed_s), as duration_s can leave them out."""
    start = _t(a['start_utc'] if use_utc else a['start_local'])
    return start, start + timedelta(seconds=max(a.get('elapsed_s') or 0, a.get('duration_s') or 0))


def _share(a, b, group):
    """How much of the shorter of two recordings from one source lies within the other, 0 to 1; 0 when they can't be
    one session. Compared in UTC where both have it: a device without a time zone writes the wrong local time."""
    if a['source'] != b['source'] or a['source'] == 'manual' or a.get('day_only') or b.get('day_only') or any('multi' in (x.get('sport_raw') or '') for x in (a, b)):
        return 0.0   # sessions added by hand have rough times; a multisport recording holds its legs
    use_utc = bool(a.get('start_utc') and b.get('start_utc'))
    (s1, e1), (s2, e2) = _recorded(a, use_utc), _recorded(b, use_utc)
    if group(a['sport']) != group(b['sport']) and abs((s1 - s2).total_seconds()) > CROSS_SPORT_START_S:
        return 0.0
    if _left_on(s1, e1, s2, e2):
        return 0.0
    shorter = min(e1 - s1, e2 - s2).total_seconds()
    return max(0.0, (min(e1, e2) - max(s1, s2)).total_seconds() / shorter) if shorter > 0 else 0.0


def _sensor_only(a):
    """A ride that holds speed and distance and nothing else, as a speed sensor saves on its own. Not an indoor one (a
    trainer gives just that), nor one the athlete corrected."""
    return (bool(a.get('recorded')) and set(a['recorded']) <= SENSOR_ONLY and not a.get('avg_hr') and not a.get('np_w')
            and a['sport'] not in schema.INDOOR_RIDES and not a.get('_corrected'))


def sensor_copies(acts, group, copied=()):
    """{uid of a speed sensor's own recording: uid of the ride it copies} (ADR 0043). The ride is from the same source,
    holds more, and contains the copy give or take SENSOR_CLOCK_S. Where they don't overlap at all, only one copy of
    (nearly) the same distance is taken as the ride's: otherwise it may be a ride nothing else recorded.
    copied: uids of rides whose copy was already found by its times."""
    rides = [a for a in acts if group(a['sport']) == 'bike' and a['source'] != 'manual']
    full = [a for a in rides if set(a.get('recorded') or ()) - SENSOR_ONLY]
    by_day: dict[str, list[Any]] = {}
    for f in full:
        by_day.setdefault(f['start_local'][:10], []).append(f)
    slack = timedelta(seconds=SENSOR_CLOCK_S)
    out: dict[str, str] = {}
    apart: list[Any] = []
    for c in (a for a in rides if _sensor_only(a)):
        near = []
        day = _t(c['start_local'])
        # rides that began up to four days before (an ultra), or the day after (the sensor has no time zone)
        for f in (f for k in range(-4, 2) for f in by_day.get((day + timedelta(days=k)).strftime('%Y-%m-%d'), [])):
            if f['source'] != c['source']:
                continue
            use_utc = bool(f.get('start_utc') and c.get('start_utc'))
            (s1, e1), (s2, e2) = _recorded(f, use_utc), _recorded(c, use_utc)
            km, mine = f.get('distance_m') or 0, c.get('distance_m') or 0
            if s2 >= s1 - slack and e2 <= e1 + slack and e2 - s2 <= (e1 - s1) * SENSOR_LONGER and mine <= km * SENSOR_LONGER:
                near.append(((min(e1, e2) - max(s1, s2)).total_seconds(), f['uid'], abs(mine - km) <= SENSOR_SAME_M * km))
        if near and max(near)[0] > 0:
            out[c['uid']] = max(near)[1]
        elif near:
            apart.append((c['uid'], near))
    for uid, near in apart:
        match = [(s, f) for s, f, same in near if same and f not in copied and f not in out.values()]
        if match:
            out[uid] = max(match)[1]
    return out


def _preferred(a, prefer):
    """Where a recording's device stands in config.json -> power_preference (ADR 0054): lower first; one without power,
    or a device not listed, after every listed one."""
    if not prefer or not (a.get('np_w') or a.get('avg_power_w')):
        return len(prefer or ())
    dev = (a.get('device') or '').lower()
    return next((i for i, name in enumerate(prefer) if name and str(name).lower() in dev), len(prefer))


def one_recording(acts, group=None, prefer=()):
    """One record per session where one source holds several recordings of it: a watch and a bike computer on the same
    ride (ADR 0041). Nobody does two sessions at once, so recordings that overlap by SAME_SOURCE_OVERLAP of the shorter
    are one; parts of a split recording follow each other and all stay. Kept: the longest, or among those of
    SIMILAR_LENGTH the one with power, then heart rate, then most data. Recordings of similar length lend it the fields
    it lacks; a race tag always carries over. Returns (kept, dropped, doubtful): dropped [{kept, dropped, share}]
    (why: 'speed sensor' for those only sensor_copies recognised), doubtful [{uids, share}].
    prefer: device names (power_preference): among recordings of similar length, the one whose power counts (ADR 0054)."""
    group = group or schema.sport_group
    acts = sorted(acts, key=lambda a: (a['start_local'], a['uid']))
    near: dict[str, dict[str, float]] = {}
    for i, a in enumerate(acts):
        lim = _t(a['start_local']) + timedelta(seconds=max(a.get('elapsed_s') or 0, a.get('duration_s') or 0)) + LOCAL_SPREAD
        for b in acts[i + 1:]:
            if _t(b['start_local']) > lim:
                break
            share = _share(a, b, group)
            if share >= DOUBTFUL_OVERLAP:
                near.setdefault(a['uid'], {})[b['uid']] = near.setdefault(b['uid'], {})[a['uid']] = share
    by = {a['uid']: a for a in acts}
    length = lambda a: a.get('duration_s') or 0
    left, out, dropped = set(near), {}, []
    while left:
        top = max((by[u] for u in left), key=lambda a: (length(a), a['uid']))
        rivals = [top] + [by[u] for u, s in near[top['uid']].items()
                          if u in left and s >= SAME_SOURCE_OVERLAP and length(by[u]) >= SIMILAR_LENGTH * length(top)]
        pick = max(rivals, key=lambda a: (-_preferred(a, prefer), bool(a.get('np_w')), bool(a.get('avg_hr')), richness(a),
                                          length(a), a['uid']))
        best: dict[str, Any] = dict(pick)
        left.discard(best['uid'])
        for u, share in sorted(near[best['uid']].items(), key=lambda x: (-length(by[x[0]]), x[0])):
            if u not in left or share < SAME_SOURCE_OVERLAP:
                continue
            other = by[u]
            left.discard(u)
            best['merged_from'] = list(best.get('merged_from') or []) + [u] + list(other.get('merged_from') or [])
            dropped.append(dict(kept=best['uid'], dropped=u, share=round(share, 2)))
            if other.get('race') and group(other['sport']) == group(best['sport']) and 'race' not in (best.get('_corrected') or ()):
                best['race'] = True   # tagged on one device only, or on a part: still the race
            if length(other) >= SIMILAR_LENGTH * length(best) and group(other['sport']) == group(best['sport']):
                _lend(best, other)
        out[best['uid']] = best
    now = [out.get(a['uid'], a) for a in acts if a['uid'] not in {x['dropped'] for x in dropped}]
    copied = {x['kept'] for x in dropped if _sensor_only(by[x['dropped']])}
    for u, f in sorted(sensor_copies(now, group, copied).items()):
        best = out[f] = dict(out.get(f) or by[f])
        best['merged_from'] = list(best.get('merged_from') or []) + [u] + list((out.get(u) or by[u]).get('merged_from') or [])
        dropped.append(dict(kept=f, dropped=u, share=round(_share(by[f], by[u], group), 2), why='speed sensor'))
    gone = {x['dropped'] for x in dropped}
    doubtful = [dict(uids=[u, v], share=round(s, 2)) for u, vs in near.items() for v, s in vs.items()
                if u < v and s < SAME_SOURCE_OVERLAP and not {u, v} & gone]
    return [out.get(a['uid'], a) for a in acts if a['uid'] not in gone], dropped, doubtful
