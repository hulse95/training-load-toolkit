"""What a change to past sessions' load does to fitness, worked out from a run's own files before anything is written
(ADR 0077). An estimate for a preview and for the Data & tools page: the analysis after the change is what counts."""
from datetime import date

from trainingload.analysis import compute
from trainingload.domain import load


def own_tss(run, row):
    """A ride's TSS from its power and the FTP in force that day (a row of the run's activities), or None."""
    history = ((run.metrics.get('thresholds') or {}).get('history') or {}).get('ftp_w')
    ftp, np = load.ftp_on(history, row['start'][:10]), float(row['np'] or 0)
    return load.power_tss(np, ftp, float(row['moving_hours'] or row['hours'] or 0) * 3600)[0] if ftp and np else None


def effect(run, new):
    """new: {uid: (its row in the run, its TSS then)}. See domain.load.effect."""
    moved: dict = {}
    for row, tss in new.values():
        day = date.fromisoformat(row['start'][:10])
        moved[day] = moved.get(day, 0.0) + tss - float(row['tss'] or 0)
    return load.effect({date.fromisoformat(r['date']): float(r['tss'] or 0) for r in run.rows('daily')}, moved)


def rescored(master, cfg, new_cfg, as_of, samples, start, fields):
    """What new thresholds (new_cfg's, recording `fields` from `start`, a date) do to the sessions already done, each
    scored both ways as the analysis would (ADR 0093). dict(sessions, by_sport, first, last: days, tss_before,
    tss_after; earlier: how many are from before `start`; held: {field: (value, first day)} for the fields those
    earlier ones borrow, having none recorded for their own day) and effect(), or None if no score changes."""
    (was, th), (now, _) = (compute.scored(master, c, as_of, samples) for c in (cfg, new_cfg))
    after = {r['a']['uid']: r['tss'] for r in now}
    moved = [(r, after[r['a']['uid']]) for r in was if round(after[r['a']['uid']], 1) != round(r['tss'], 1)]
    if not moved:
        return None, None
    days, daily, sports, held = [r['date'] for r, _ in moved], {}, {}, {}
    for r in was:
        daily[r['date']] = daily.get(r['date'], 0.0) + r['tss']
    daily.setdefault(as_of, 0.0)   # so that "now" is today, not the last session's day
    change: dict = {}
    for r, tss in moved:
        change[r['date']] = change.get(r['date'], 0.0) + tss - r['tss']
        sports[r['group']] = sports.get(r['group'], 0) + 1
    earlier = [r for r, _ in moved if r['date'] < start]
    for f in fields:
        borrowed = [r['date'] for r in earlier if th.series[f].on(r['date'])[1] == 'backfill']
        if borrowed:
            held[f] = (th.series[f].on(min(borrowed))[0], str(min(borrowed)))
    return (dict(sessions=len(moved), by_sport=sports, first=str(min(days)), last=str(max(days)), earlier=len(earlier),
                 tss_before=round(sum(r['tss'] for r, _ in moved)), tss_after=round(sum(t for _, t in moved)), held=held),
            load.effect(daily, change))
