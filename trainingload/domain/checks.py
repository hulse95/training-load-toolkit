"""Data that imported cleanly but can't be right, or needs explaining (ADR 0044). Pure: rows in, findings out.

A finding: {id, check, date, uids, message}. Its id names the check and the sessions, so once the athlete says it is
fine (data_reviews.csv) it isn't raised again. The limits are set so that a season of ordinary training raises almost
nothing: a check that cries wolf is one nobody reads.
"""
import re
from datetime import datetime, timedelta
from statistics import median

from trainingload.domain import load, schema

# average km/h over a whole session that nobody, or nobody amateur, holds; sports not listed aren't checked
MAX_KMH = {'ride': 50, 'virtual_ride': 55, 'indoor_ride': 55, 'mtb_ride': 40, 'gravel_ride': 45, 'run': 21,
           'treadmill_run': 21, 'track_run': 22, 'virtual_run': 21, 'trail_run': 18, 'walk': 9, 'hike': 8,
           'swim': 6.5, 'open_water_swim': 6.5, 'row': 20}
SPEED_MIN_H = 5 / 60          # shorter ones are too noisy to judge
MAX_IF = ((1.0, 1.10), (1 / 3, 1.25))   # (hours, intensity): an hour at threshold is 1.0 by definition
FIT_MIN_H = 0.4               # load against heart rate: at least this long...
FIT_RATIO = 3.0               # ...and one at least this many times the other...
FIT_MIN_TSS = 10              # ...and apart by this much, so a short spin isn't raised
OVERLAP_MIN_S = 600           # two counted sessions at the same time for this long
USUAL_OF, USUAL_MIN = 10, 9   # a sport usually has heart rate or power when 9 of its last 10 sessions did
USUAL_MIN_H = 0.5             # a flat rate on a session shorter than this changes little
GUESS_MIN_H = 3               # one this long matters whatever is usual
CHANGED_TSS, CHANGED_SHARE = 5, 0.15   # a past session's load changed: by this much and this share...
CHANGED_CTL = 1.0                      # ...or past fitness by this much
SOURCE_FTP_OFF = 0.12         # the FTP behind a source's score against yours, and against the rides around it: this far off
SOURCE_FTP_DAYS, SOURCE_FTP_RIDES = 60, 5   # the rides around it: within this many days, and at least this many
SOURCE_FTP_GAP_DAYS = 21      # wrong ones this close together are one finding
SOURCE_FTP_MIN_TSS = 20       # one that moves less load than this in all isn't worth a look
PART_OF, PART_MIN_H = 0.75, 1  # a load that stands for under this share of the ride, for rides of at least an hour
SETTLED_DAYS = 3              # sessions newer than this before the earlier analysis can still be changing at the source


def _finding(check, date, uids, message):
    return dict(id=':'.join([check, '+'.join(uids)]), check=check, date=str(date), uids=list(uids), message=message)


def _name(r):
    return f"{r['a']['start_local'][:16]} {r['a'].get('name') or r['type'].replace('_', ' ')}"


def speed(rows):
    out = []
    for r in rows:
        hours, top = load.moving_seconds(r['a']) / 3600, MAX_KMH.get(r['type'])
        if top and hours >= SPEED_MIN_H and r['km'] / hours > top:
            out.append(_finding('speed', r['date'], [r['a']['uid']], f"{_name(r)}: {r['km']:.1f} km in {hours * 60:.0f} min "
                                f"moving is {r['km'] / hours:.0f} km/h, too fast for a {r['type'].replace('_', ' ')}"))
    return out


def intensity(rows):
    """Load no one can do in the time: usually a threshold far too low, or a power meter reading high."""
    out = []
    for r in rows:
        if r['method'] in ('manual', 'rpe', 'est') or r['hours'] <= 0:
            continue
        hours = load.moving_seconds(r['a']) / 3600
        i_f = (r['tss'] / hours / 100) ** 0.5 if hours else 0
        if any(hours >= h and i_f > top for h, top in MAX_IF):
            out.append(_finding('intensity', r['date'], [r['a']['uid']], f"{_name(r)}: {r['tss']:.0f} TSS in {hours:.1f} h is "
                                f'{i_f:.0%} of threshold, more than can be held that long'))
    return out


def fit(rows, thresholds_on):
    """Load from power, pace or a moving time that heart rate contradicts. thresholds_on(date) -> {field: value}."""
    out = []
    for r in rows:
        hr, hours = r['hr'], r['hours']
        if not hr or hours < FIT_MIN_H or r['method'] in ('manual', 'rpe', 'est') or r['group'] not in ('bike', 'run'):
            continue
        th = thresholds_on(r['date'])
        rhr, lthr = th.get('resting_hr'), th.get(load.lthr_for(r['group'], th))
        if not rhr or not lthr or lthr <= rhr + load.HR_TSS_MIN_ABOVE_RHR or hr <= rhr + load.HR_TSS_MIN_ABOVE_RHR:
            continue
        by_hr = load.hr_tss(hours, hr, rhr, lthr)   # over the whole session, stops included
        lo, hi = sorted((by_hr, r['tss']))
        if hi - lo >= FIT_MIN_TSS and hi >= FIT_RATIO * max(lo, 0.1):
            out.append(_finding('fit', r['date'], [r['a']['uid']], f"{_name(r)}: {r['tss']:.0f} TSS ({r['method']}), but {hr:.0f} bpm "
                                f'for {hours:.1f} h suggests about {by_hr:.0f}'))
    return out


def overlaps(rows):
    """Two sessions that both count and took place at the same time. One added by hand has rough times, so it isn't
    compared, nor is a multisport recording, which holds its legs."""
    def span(a, utc):
        s = datetime.fromisoformat((a['start_utc'] if utc else a['start_local'])[:19])
        return s, s + timedelta(seconds=a.get('duration_s') or 0)
    acts = sorted((r['a'] for r in rows if r['a']['source'] != 'manual' and not r['a'].get('day_only') and 'multi' not in (r['a'].get('sport_raw') or '')
                   and len(r['a']['start_local']) >= 19), key=lambda a: a['start_local'])
    out = []
    for i, a in enumerate(acts):
        end = span(a, False)[1]
        for b in acts[i + 1:]:
            if span(b, False)[0] >= end:
                break
            utc = bool(a.get('start_utc') and b.get('start_utc'))
            (s1, e1), (s2, e2) = span(a, utc), span(b, utc)
            both = (min(e1, e2) - max(s1, s2)).total_seconds()
            if both >= OVERLAP_MIN_S:
                out.append(_finding('overlap', a['start_local'][:10], sorted([a['uid'], b['uid']]),
                                    f"{a['start_local'][:16]} {a.get('name') or a['sport']} and {b.get('name') or b['sport']} "
                                    f'({b["start_local"][11:16]}) both count, but share {both / 60:.0f} min'))
    return out


def guessed(rows):
    """Sessions scored on a flat hourly rate, for want of heart rate or power, that matter: long ones, and those of a
    sport that usually has better. One after another they become usual, so a strap that is retired is raised once or
    twice, not for ever."""
    out: list = []
    seen: dict = {}
    for r in sorted(rows, key=lambda r: r['a']['start_local']):
        if r['a']['source'] == 'manual' or r['hours'] < USUAL_MIN_H:
            continue
        past, est = seen.setdefault(r['type'], []), r['method'] == 'est'
        usual = len(past) >= USUAL_OF and sum(past[-USUAL_OF:]) >= USUAL_MIN
        if est and (usual or r['hours'] >= GUESS_MIN_H):
            out.append(_finding('guess', r['date'], [r['a']['uid']], f"{_name(r)}: {r['tss']:.0f} TSS is a flat rate for "
                                f"{r['hours']:.1f} h, as it has no usable heart rate or power"
                                + (f", which {sum(past[-USUAL_OF:])} of the {USUAL_OF} before it had" if usual else '')))
        past.append(not est)
    return out


def partial_power(rows, thresholds_on):
    """A ride scored by the source on power that was recorded for only part of it: its load is that of the part."""
    out = []
    for r in rows:
        i_f, hours = r.get('if_') or 0, load.moving_seconds(r['a']) / 3600
        if r['method'] != 'power' or i_f <= 0.3 or hours < PART_MIN_H:
            continue
        held = r['tss'] / (i_f * i_f * 100)   # the hours that load is at that intensity
        if held >= PART_OF * hours:
            continue
        th = thresholds_on(r['date'])
        rhr, lthr = th.get('resting_hr'), th.get(load.lthr_for(r['group'], th))
        by_hr = load.hr_tss(hours, r['hr'], rhr, lthr) if r['hr'] and rhr and lthr and lthr > rhr + load.HR_TSS_MIN_ABOVE_RHR \
            and r['hr'] > rhr + load.HR_TSS_MIN_ABOVE_RHR else None
        out.append(_finding('partial', r['date'], [r['a']['uid']], f"{_name(r)}: {r['tss']:.0f} TSS stands for about {held:.1f} of its "
                            f'{hours:.1f} h, so much of its power is probably missing'
                            + (f'; heart rate over all of it suggests about {by_hr:.0f}' if by_hr else '')))
    return out


def _off(value, ref):
    """-1 or 1 where value is well under or over ref, else 0."""
    return -1 if value < ref * (1 - SOURCE_FTP_OFF) else 1 if value > ref * (1 + SOURCE_FTP_OFF) else 0


def source_ftp(rows, thresholds_on, ftp_known=lambda day: True):
    """Rides the source scored on an FTP it had wrong for a while (ADR 0077): well off yours that day, and the same way
    off the one behind the rides around them, so that yours alone being a poor estimate raises nothing. Each stretch of
    them is one finding. ftp_known(date): False where yours is only back-filled."""
    rides = [(r, r['np'] / r['if_']) for r in sorted(rows, key=lambda r: r['a']['start_local'])
             if r['group'] == 'bike' and r.get('np') and (r.get('if_') or 0) > 0.3]
    spells: list = []
    for i, (r, theirs) in enumerate(rides):
        ours = thresholds_on(r['date']).get('ftp_w')
        if r['method'] != 'power' or not ours or not ftp_known(r['date']) or r['np'] / ours > load.SOURCE_FTP_MAX_IF:
            continue
        near = [f for j, (x, f) in enumerate(rides) if j != i and abs((x['date'] - r['date']).days) <= SOURCE_FTP_DAYS]
        way = _off(theirs, ours)
        if not way or len(near) < SOURCE_FTP_RIDES or _off(theirs, median(near)) != way:
            continue
        one = dict(r=r, way=way, theirs=theirs, ours=ours, tss=load.power_tss(r['np'], ours, load.moving_seconds(r['a']))[0])
        if spells and spells[-1][-1]['way'] == way and (r['date'] - spells[-1][-1]['r']['date']).days <= SOURCE_FTP_GAP_DAYS:
            spells[-1].append(one)
        else:
            spells.append([one])
    out = []
    for s in spells:
        was, now = sum(x['r']['tss'] for x in s), sum(x['tss'] for x in s)
        if abs(was - now) < SOURCE_FTP_MIN_TSS:
            continue
        first, last, n = s[0]['r']['date'], s[-1]['r']['date'], len(s)
        when = str(first) if first == last else f'{first} to {last}'
        out.append(dict(_finding('source_ftp', last, [x['r']['a']['uid'] for x in s],
                                 f"{when}: {n} ride{'s' if n > 1 else ''} scored by the source on an FTP of about "
                                 f"{median(x['theirs'] for x in s):.0f} W, when yours was about {median(x['ours'] for x in s):.0f} W: "
                                 f'{was:.0f} TSS in all, about {now:.0f} on yours'),
                        id=f"source_ftp:{s[0]['r']['a']['uid']}:{n}"))   # not every uid: it is typed at a terminal
    return out


def clock(wrong, as_of):
    """Recordings left out because their times can't be right: [(activity, why)] (combine.wrong_clock). Dated as_of, as
    their own date is what is wrong: it would hide them among the old ones."""
    return [_finding('clock', as_of, [a['uid']], f"{a['start_local'][:16]} {a.get('name') or a['sport']}: {why}, so it "
                     'is left out. Correct its times (tl fit shift or cut) and bring it in again, or tl data forget it')
            for a, why in wrong]


def find(rows, thresholds_on, ftp_known=lambda day: True, wrong=(), as_of=None):
    """Every finding in the analysed sessions, newest first. wrong: what clock() takes. A ride whose source had its FTP wrong is raised for that,
    not also for the impossible load it leads to."""
    ftp = source_ftp(rows, thresholds_on, ftp_known)
    known = {u for f in ftp for u in f['uids']}
    out = ftp + clock(wrong, as_of) + [f for f in intensity(rows) + fit(rows, thresholds_on) + partial_power(rows, thresholds_on) if not known & set(f['uids'])] \
        + speed(rows) + overlaps(rows) + guessed(rows)
    return sorted(out, key=lambda f: (f['date'], f['id']), reverse=True)


def history(before, after, mine=()):
    """What changed in the past between two analyses: {id, check, date, uids, message, ...} or None. before and after:
    dict(run, as_of, tss {uid: (date, tss)}, ctl {date: ctl}). mine: uids the athlete corrected, whose change they know."""
    settled = str(datetime.fromisoformat(before['as_of']) - timedelta(days=SETTLED_DAYS))[:10]
    old = {u: t for u, (day, t) in before['tss'].items() if day <= settled and u not in mine}
    new = {u: t for u, (day, t) in after['tss'].items() if day <= settled and u not in mine}
    gone, come = [u for u in old if u not in new], [u for u in new if u not in old]
    moved = [u for u in new if u in old and abs(new[u] - old[u]) >= max(CHANGED_TSS, CHANGED_SHARE * old[u])]
    known = any(before['tss'].get(u) != after['tss'].get(u) for u in mine)   # they moved fitness themselves
    ctl = {} if known else {d: after['ctl'][d] - before['ctl'][d] for d in before['ctl'] if d in after['ctl'] and d <= settled}
    worst = max(ctl, key=lambda d: (abs(ctl[d]), d), default=None)
    shift = ctl[worst] if worst else 0.0
    if not (gone or come or moved) and abs(shift) < CHANGED_CTL:
        return None
    bits = [f'{len(x)} {what}' for x, what in ((moved, 'with a different load'), (come, 'added'), (gone, 'gone')) if x]
    msg = f"Since {before['run']}, past sessions changed: {', '.join(bits) or 'none, but fitness did'}"
    if worst and abs(shift) >= 0.1:
        msg += f"; fitness (CTL) moved by up to {shift:+.1f} ({worst})"
    uids = sorted(moved + come + gone)
    top = max(uids, key=lambda u: (abs(new.get(u, 0) - old.get(u, 0)), u), default=None)
    if top:
        msg += f"; largest: {top} {old.get(top, 0):.0f} -> {new.get(top, 0):.0f} TSS"
    name = re.sub(r'[^\w.-]+', '_', before['run']).strip('_')   # typed at a terminal: no spaces or brackets
    return dict(id=f"history:{name}:{len(uids)}:{shift:+.1f}", check='history', date=before['as_of'],
                uids=uids, message=msg)


assert set(MAX_KMH) <= set(schema.SPORTS)   # a renamed sport would silently lose its limit
