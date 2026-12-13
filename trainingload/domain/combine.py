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
from datetime import datetime, timedelta
from typing import Any

from trainingload.domain import schema

DEFAULT_FALLBACK = ('whoop',)
MIN_OVERLAP = 0.8   # two activities are the same session if they overlap by >= 80% of the shorter one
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
    (s1, e1), (s2, e2) = _span(a, use_utc), _span(b, use_utc)
    return (min(e1, e2) - max(s1, s2)).total_seconds()


def drop_fallback(acts, cfg):
    """Split off fallback-source records that overlap another source's activity at all. Returns
    (acts kept, {uid of the activity it overlaps most: [dropped fallback uids]})."""
    fb = fallback_sources(cfg)
    weak = [a for a in acts if a['source'] in fb]
    if not weak:
        return acts, {}
    by_day: dict[Any, Any] = {}
    for a in acts:
        if a['source'] not in fb:
            by_day.setdefault(a['start_local'][:10], []).append(a)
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
    return [a for a in acts if a['source'] not in fb] + keep, onto


def richness(a):
    return sum(1 for k in schema.ACTIVITY_FIELDS if a.get(k) not in (None, '', {}))


def _t(s):
    return datetime.strptime(s[:19], '%Y-%m-%d %H:%M:%S') if len(s) >= 19 else datetime.strptime(s[:10], '%Y-%m-%d')


def _span(a, use_utc):
    start = _t(a['start_utc'] if use_utc else a['start_local'])
    return start, start + timedelta(seconds=a.get('duration_s') or 0)


def same_session(a, b, group):
    """Different sources whose time spans overlap by >= MIN_OVERLAP of the shorter. In different sport groups
    (one source says hike, the other ride: an activity re-typed in one app) they must also start within
    CROSS_SPORT_START_S, since one person can't record two sessions that start together and overlap."""
    if a['source'] == b['source']:
        return False
    use_utc = bool(a.get('start_utc') and b.get('start_utc'))
    (s1, e1), (s2, e2) = _span(a, use_utc), _span(b, use_utc)
    if group(a['sport']) != group(b['sport']) and abs((s1 - s2).total_seconds()) > CROSS_SPORT_START_S:
        return False
    shorter = min(e1 - s1, e2 - s2).total_seconds()
    if shorter <= 0:
        return abs((s1 - s2).total_seconds()) <= 120
    overlap = (min(e1, e2) - max(s1, s2)).total_seconds()
    return overlap / shorter >= MIN_OVERLAP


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
    The first kept record gains 'merged_from' (the dropped uids) and, when fields were filled, 'filled'."""
    group = group or schema.sport_group
    rank = priority(cfg, 'activities')
    acts, onto = drop_fallback(acts, cfg)
    acts = sorted(acts, key=lambda a: a['start_local'])
    parent = list(range(len(acts)))

    def find(i):
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i

    # candidates: anything starting within a day (local times can differ from UTC by up to ~14 h)
    for i, a in enumerate(acts):
        lim = _t(a['start_local']) + timedelta(seconds=(a.get('duration_s') or 0)) + timedelta(hours=14)
        for j in range(i + 1, len(acts)):
            if _t(acts[j]['start_local']) > lim:
                break
            if same_session(a, acts[j], group):
                parent[find(j)] = find(i)
    clusters: dict[Any, Any] = {}
    for i in range(len(acts)):
        clusters.setdefault(find(i), []).append(acts[i])
    kept, merges = [], []
    for c in clusters.values():
        if len(c) == 1:
            kept.append(c[0])
            continue
        c.sort(key=lambda a: (rank(a['source']), -richness(a), -(a.get('duration_s') or 0), a['uid']))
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
                for k, v in other.items():
                    if not k.startswith('_') and k in schema.ACTIVITY_FIELDS and best.get(k) in (None, '', {}) \
                            and v not in (None, '', {}):
                        best[k] = v
                        filled.append(k)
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
