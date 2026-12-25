"""Thresholds that a break, or a month of much less training, has put in doubt (ADR 0099). Pure.

A threshold measured before one may be too high after it: new sessions then score too little and their targets are too hard.
find() says which are in doubt since when, and which sessions were scored with them. What settles it is a test, a new value,
or a stretch held near the threshold. Until then the first sessions back give a hint: what was held for the heart
rate it took, beside comparable sessions before. That swings from day to day, so only a change beyond the athlete's own
swings counts, and only SHARE of it: after a break the heart also beats faster for reasons that pass within a week or two.
"""
from datetime import timedelta
from statistics import median

from trainingload.domain import threshold_hints as hints

BREAK_DAYS = 14                 # without the sport, as in actions.BREAK_DAYS
LESS, LESS_DAYS, USUAL_DAYS = 0.5, 28, 84   # a month at half the load of the 12 weeks before it, or under
USUAL_TSS = 50                  # a week, over those 12 weeks: less was no training to lose
LOOK_DAYS = 84                  # a break that ended longer ago is no longer brought up
AROUND_DAYS, NEAR_BPM, LEAST = 56, 8, 3     # comparable: in the 8 weeks before, at a heart rate within 8 bpm, 3 at least
FIRST, FIRST_LEAST = 3, 2       # the first sessions back that are compared, and the fewest that say anything
SWINGS_LEAST, SWING, SMALLEST = 20, 0.10, 0.05   # the athlete's own swings from 20 comparisons on, else 10%; never under 5%
SWINGS_DAYS = 730               # of the last two years
SHARE, MOST = 0.5, 0.10         # of the change, taken for the threshold's; and the most suggested
HELD = 0.97                     # of the threshold, held: it still stands


def _change(points, i, rest):
    """How much less (-) or more was held for the heart rate from session i on than in comparable ones before it, or None."""
    got, last = [], points[i - 1]['date']
    a = i
    while a and (last - points[a - 1]['date']).days <= AROUND_DAYS:
        a -= 1
    for p in points[i:i + FIRST]:
        near = [q['v'] / (q['hr'] - rest) for q in points[a:i] if abs(q['hr'] - p['hr']) <= NEAR_BPM and q['indoor'] == p['indoor']]
        if len(near) >= LEAST:
            got.append(p['v'] / (p['hr'] - rest) / median(near) - 1)
    return (median(got), len(got)) if len(got) >= FIRST_LEAST else None


def _swing(points, until, rest):
    """How far the change goes from one week to the next without a break: 19 in 20 are smaller."""
    first = next((i for i, p in enumerate(points) if (points[until]['date'] - p['date']).days <= SWINGS_DAYS), 0)
    seen = [abs(c[0]) for i in range(max(LEAST, first), until) if (points[i]['date'] - points[i - 1]['date']).days < BREAK_DAYS
            and (c := _change(points, i, rest))]
    return max(SMALLEST, sorted(seen)[int(0.95 * len(seen))]) if len(seen) >= SWINGS_LEAST else SWING


def _check(points, doubt, rest):
    """dict(pct, swing_pct, sessions, clear, from: the first one's day) of the first sessions back, or the latest of a month of less,
    beside those before it; or None."""
    since = doubt['since']
    points = sorted((p for p in points if p['hr'] > rest + 30), key=lambda p: p['date'])
    if doubt['kind'] == 'less':
        points = [p for p in points if p['date'] < since] + [p for p in points if p['date'] >= since][-FIRST:]
    i = next((i for i, p in enumerate(points) if p['date'] >= since), None)
    found = _change(points, i, rest) if i else None
    if not found:
        return None
    swing = _swing(points, i, rest)
    return dict(pct=round(100 * found[0], 1), swing_pct=round(100 * swing, 1), sessions=found[1], clear=found[0] < -swing, **{'from': str(points[i]['date'])})


def _usual(tss, before):
    """The weekly load of the USUAL_DAYS up to and including `before`."""
    return sum(v for d, v in tss.items() if before - timedelta(days=USUAL_DAYS) < d <= before) / USUAL_DAYS * 7


def _less(tss, as_of):
    """(first day, last day) of the latest month at LESS of the usual load, in the last LOOK_DAYS; or None. tss: {date: load}."""
    first = min(tss, default=as_of)
    total = lambda a, b: sum(v for d, v in tss.items() if a < d <= b)
    for back in range(LOOK_DAYS + 1):
        end = as_of - timedelta(days=back)
        start = end - timedelta(days=LESS_DAYS)
        before = start - timedelta(days=USUAL_DAYS)
        if before < first - timedelta(days=1):
            return None
        usual = _usual(tss, start)
        if usual >= USUAL_TSS and total(start, end) / LESS_DAYS * 7 <= LESS * usual:
            return start + timedelta(days=1), end
    return None


def _in_doubt(tss, gaps, measured, as_of):
    """dict(kind 'off' or 'less', start, end, since) of what puts a threshold last measured on `measured` in doubt, or None."""
    gaps = [g for g in gaps if (g[1] - g[0]).days + 1 >= BREAK_DAYS]
    if any(b >= as_of for _, b in gaps):
        return None   # still away: nothing is scored with it
    last = max((g for g in gaps if (as_of - g[1]).days <= LOOK_DAYS), key=lambda g: g[1], default=None)
    if last and measured <= last[1] and _usual(tss, last[0] - timedelta(days=1)) >= USUAL_TSS:
        return dict(kind='off', start=last[0], end=last[1], since=last[1] + timedelta(days=1))
    less = _less(tss, as_of)
    if less and measured < less[0]:
        return dict(kind='less', start=less[0], end=less[1], since=less[0])
    return None


def _held(efforts, kind, since, value, lthr):
    """Whether a stretch since then says the threshold stands: it implies nearly as much, or was nearly at it without the heart rate
    going over threshold."""
    mine = HELD * (1000 / value if kind == 'pace' else value)
    return any(hr and hints.HARD_HR * lthr <= hr <= hints.HR_MOST * lthr and (v * hints.SHARE[d] >= mine or (v >= mine and hr <= lthr))
               for e in efforts if e['date'] >= since for d, v, hr, _ in hints.stretches(e, kind))


def find(series, sports, measured, temporary, suggested, rest, as_of):
    """The thresholds in doubt: [dict(id, field, sport, value, kind, start, end, since, temporary, dates, check, value_then, value_from)], days as text.
    dates: of the sessions since that were scored with it; value_then: a value to use meanwhile, from value_from, or None.
    sports: {'bike'/'run': dict(tss {date: load}, scored [the date of each session scored with it], gaps [(first, last day without)], efforts (threshold_hints.find's), points [dict(date,
    v: power or speed, hr: average, indoor)])}; measured: {field: the day it was last measured}; temporary: {field: the day of its
    temporary value}; suggested: fields a hard session since then already gives a value for: {field: day}."""
    out = []
    for field, sport, kind, beats in (('ftp_w', 'bike', 'power', 'lthr'), ('run_threshold_pace', 'run', 'pace', 'run_lthr')):
        value, basis, _ = series[field].on(as_of)
        lthr = series[beats].on(as_of)[0] or series['lthr'].on(as_of)[0]
        x = sports.get(sport)
        if not x or not value or basis not in ('config', 'source') or field not in measured or not lthr:
            continue
        doubt = _in_doubt(x['tss'], x['gaps'], measured[field], as_of)
        dates = sorted(d for d in x['scored'] if doubt and d >= doubt['since'])
        if not doubt or not dates or _held(x['efforts'], kind, doubt['since'], value, lthr):
            continue
        since = doubt['since']
        temp = temporary.get(field) is not None and temporary[field] >= since
        check = _check(x['points'], doubt, rest) if rest else None
        then = None
        if check and check['clear'] and not temp and suggested.get(field, since) <= since:
            k = 1 - min(MOST, SHARE * -check['pct'] / 100)
            then = round(value / k if kind == 'pace' else value * k)
        out.append(dict({k: str(v) for k, v in doubt.items()}, id=f'threshold:{sport}:back:{since}' if doubt['kind'] == 'off' else f'threshold:{sport}:less:{measured[field]}', field=field, sport=sport, value=value, temporary=temp,
                        dates=[str(d) for d in dates], check=check, value_then=then, value_from=check['from'] if check and doubt['kind'] == 'less' else str(since)))
    return out
