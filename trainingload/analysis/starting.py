"""Settings to start from, worked out from the sessions someone already has (tl setup, ADR 0105). Pure.

An analysis needs a goal, a baseline to compare against, and heart-rate thresholds. Each suggestion comes with where it is from,
as the athlete is asked about it, and only what no source gives is suggested at all: a source's own thresholds are used as they are.
"""
import copy, statistics
from datetime import timedelta

from trainingload.analysis import compute
from trainingload.athlete import config
from trainingload.platform.errors import ConfigError, DataError

BLOCK_DAYS = 84          # the baseline: this long a block
LOOK_BACK_DAYS = 730     # and the goal: the best within this
MAX_HR_DAYS = 730
LTHR_OF_MAX = 0.9        # LTHR is commonly 85 to 92% of the highest heart rate
GUESS = {'lthr': 160, 'resting_hr': 55}   # no heart rate at all: these then score nothing, but must be there
LEAST_GOAL = 20
LEAST_HIGH_HR = 130      # sessions that never go above this say nothing about a maximum


def _held(master, field):
    return any(s.get(field) for s in master.thresholds)


def _high_hr(acts, since):
    """The third highest of the sessions' maximum heart rates (a strap or wrist can spike once or twice), or None."""
    top = sorted((a['max_hr'] for a in acts if a.get('max_hr') and a['start_local'][:10] >= since), reverse=True)
    high = top[min(2, len(top) - 1)] if top else 0
    return high if high >= LEAST_HIGH_HR else None


def thresholds(master, as_of):
    """(the config's thresholds section, {field: where it is from}) for what no source gives."""
    acts, out, why, estimate = list(master.activities.values()), {}, {}, []
    if not _held(master, 'lthr'):
        high = _high_hr(acts, str(as_of - timedelta(days=MAX_HR_DAYS)))
        out['lthr'] = round(high * LTHR_OF_MAX) if high else GUESS['lthr']
        why['lthr'] = f'about 90% of the highest heart rate you reach ({high:.0f})' if high else 'a guess: your sessions show no maximum heart rate'
    if not _held(master, 'resting_hr'):
        if master.daily.get('rhr'):
            estimate.append('resting_hr')
        else:
            out['resting_hr'], why['resting_hr'] = GUESS['resting_hr'], 'a guess: no source gives your resting heart rate'
    if not _held(master, 'ftp_w') and any(a.get('mean_max_power') for a in acts):
        estimate.append('ftp_w')
    if estimate:
        out['estimate'] = estimate
    return out, why


def settings(th, baseline, goal_ctl, goal_name):
    """The config.json to write. baseline: (name, first day, last day)."""
    name, start, end = baseline
    span = dict(name=name, start=str(start), end=str(end))
    return {'_comment': 'Made by tl setup. examples/config.example.json explains every setting, these and the optional ones.',
            'thresholds': th, 'baseline_window': span,
            'power_curve_windows': [dict(name='All-time', start='2000-01-01', end=None), dict(span), dict(name='Last 28 days', days=28)],
            'goal': dict(name=goal_name, ctl=goal_ctl)}


def _block(rows, as_of):
    """(name, first day, last day) of the BLOCK_DAYS with the most load in the last LOOK_BACK_DAYS; all there is, when shorter."""
    recent = [r['date'] for r in rows if r['date'] > as_of - timedelta(days=LOOK_BACK_DAYS)]
    first = min(recent or [r['date'] for r in rows])   # nothing lately: the best of all there is
    load: dict = {}
    for r in rows:
        load[r['date']] = load.get(r['date'], 0) + r['tss']
    days = [first + timedelta(days=n) for n in range((as_of - first).days + 1)]
    if len(days) <= BLOCK_DAYS:
        start, end, what = days[0], days[-1], 'So far'
    else:
        total = best = sum(load.get(x, 0) for x in days[:BLOCK_DAYS])
        at = 0
        for i in range(1, len(days) - BLOCK_DAYS + 1):
            total += load.get(days[i + BLOCK_DAYS - 1], 0) - load.get(days[i - 1], 0)
            if total > best + 1e-6:
                best, at = total, i
        start, end, what = days[at], days[at + BLOCK_DAYS - 1], 'Best 12 weeks'
    return f'{what} ({start:%b %Y} to {end:%b %Y})', start, end


def _scored(master, th, as_of):
    draft = {**copy.deepcopy(config.DEFAULTS), **settings(th, ('-', as_of, as_of), LEAST_GOAL, '-')}
    return compute.analyse(master, draft, as_of, scores_only=True)[0]


def suggest(master, as_of):
    """{config: what tl setup would write, why: {setting: where its value is from}, ctl: fitness now}. Raises DataError without sessions."""
    th, why = thresholds(master, as_of)
    if not master.activities:
        raise DataError('No sessions yet: bring your data in first.')
    try:
        rows = _scored(master, th, as_of)
    except ConfigError:   # too few days of resting heart rate to follow it over time: their middle one, for every day
        days = [float(r['resting_hr']) for r in master.daily['rhr'].values() if r.get('resting_hr')]
        rest = [f for f in th.pop('estimate') if f != 'resting_hr']
        th = {**th, **({'estimate': rest} if rest else {}), 'resting_hr': round(statistics.median(days)) if days else GUESS['resting_hr']}
        why['resting_hr'] = f'the middle of the {len(days)} day(s) your data has'
        rows = _scored(master, th, as_of)
    pmc = compute.pmc_series(rows, as_of)
    best = max((x for x in pmc if x['date'] > as_of - timedelta(days=LOOK_BACK_DAYS)), key=lambda x: x['ctl'])
    goal = max(LEAST_GOAL, round(best['ctl']))
    baseline = _block(rows, as_of)
    why['goal'] = f"your highest in the last two years, on {best['date'].day} {best['date']:%b %Y}" if goal > LEAST_GOAL else 'a first step'
    why['baseline_window'] = 'your 12 weeks with the most training' if baseline[0].startswith('Best') else 'all your training so far'
    return dict(config=settings(th, baseline, goal, 'My best form' if goal > LEAST_GOAL else 'A first goal'), why=why, ctl=round(pmc[-1]['ctl'], 1),
                sessions=len(rows), first=str(min(r['date'] for r in rows)), last=str(max(r['date'] for r in rows)))
