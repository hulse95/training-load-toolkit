"""Pure: how likely a goal FTP or threshold pace is by its day (ADR 0069), and what a plan leaves out (ADR 0082): days
without a session.

A rule of thumb, not a prediction. In trained cyclists, six weeks of well-made training raised power at lactate threshold
by about 9% when polarised and 2% when mostly at threshold (Neal et al. 2013, 12 riders); gains slow down after that, and no
study we know of gives a rate for a whole season. So: LIKELY is a half per cent a week up to 8%, STRETCH one per cent a week
up to 16%. Running pace moves about half as much (oxygen cost rises with speed, and trained runners' economy changes slowly):
practice, not a trial. Fitness once held comes back sooner than it was first built (practice), so a goal at or under the
best of the last three years is judged one step kinder.
"""
import re
from datetime import date, timedelta

from trainingload.domain import thresholds as thr

RATES = {'ftp': ((0.005, 0.08), (0.010, 0.16)), 'pace': ((0.0025, 0.04), (0.005, 0.08))}   # (a week, at most): likely, stretch
LEVELS = ('likely', 'ambitious', 'very ambitious')


def check(kind, now, goal, weeks, best=None):
    """kind 'ftp' (watts) or 'pace' (seconds per km): dict(level, kind, now, goal, change_pct, weeks, likely, stretch,
    best, text), likely and stretch the values reached by then at each rate; None without a value now or a goal."""
    if not now or not goal or weeks <= 0:
        return None
    gain = goal / now - 1 if kind == 'ftp' else now / goal - 1
    likely, stretch = (min(most, rate * weeks) for rate, most in RATES[kind])
    at = (lambda g: now * (1 + g)) if kind == 'ftp' else (lambda g: now / (1 + g))
    step = 0 if gain <= likely + 1e-9 else 1 if gain <= stretch + 1e-9 else 2
    held = bool(best and (best >= goal if kind == 'ftp' else best <= goal))
    if step and held:
        step -= 1
    out = dict(kind=kind, level=LEVELS[step], now=now, goal=goal, change_pct=round(gain * 100, 1), weeks=weeks,
               likely=round(at(likely)), stretch=round(at(stretch)), best=best if held else None)
    out['text'] = _text(out)
    return out


def show(kind, v):
    return f'{v:g} W' if kind == 'ftp' else f'{round(v) // 60}:{round(v) % 60:02d}/km'


def _text(c):
    k, v = c['kind'], lambda x: show(c['kind'], x)
    if c['change_pct'] <= 0:
        return f"You are at {v(c['now'])} already, so the goal of {v(c['goal'])} asks for nothing more."
    ask = f"{v(c['goal'])} from {v(c['now'])} is {c['change_pct']:g}% {'more' if k == 'ftp' else 'faster'} in {c['weeks']} weeks"
    if c['level'] == 'likely':
        end = ': within reach.'
    else:
        end = (f": {c['level']}. About {v(c['likely'])} is likely by then and {v(c['stretch'])} a stretch (a rule of thumb, not a "
               'prediction).')
        if c['level'] == 'very ambitious':
            end += ' Train for it if you like, but judge the plan by the likely number, or give the goal a later date.'
    return ask + end + (' You have held it before, which helps.' if c['best'] else '')


def of_test(event, values, history, today):
    """check() for a test in events.csv, by its target ("320 W", "4:05/km") or the one in its name, or None: a race can't
    be judged so. values: the thresholds now; history: thresholds.history entries, as the athlete wrote them."""
    if event.get('type') != 'test':
        return None
    target, day = str(event.get('target') or ''), date.fromisoformat(event['start'])
    if not target.strip():
        named = re.findall(r'(?<![\w.:])(?:\d{2,3}\s*W|\d{1,2}:[0-5]\d\s*/\s*km)\b', str(event.get('name') or ''))
        target = named[0] if len(named) == 1 else ''
    watts, pace = re.fullmatch(r'\s*(\d+(?:\.\d+)?)\s*W\s*', target, re.I), re.fullmatch(r'\s*(\d{1,2}:[0-5]\d)\s*/\s*km\s*', target)
    if watts and event.get('sport') == 'bike':
        kind, field, goal, pick = 'ftp', 'ftp_w', float(watts[1]), max
    elif pace and event.get('sport') == 'run':
        kind, field, goal, pick = 'pace', 'run_threshold_pace', thr.seconds(pace[1]), min
    else:
        return None
    since = str(today - timedelta(days=3 * 365))
    try:
        held = [thr.value(field, e[field]) for e in history or []
                if isinstance(e, dict) and e.get(field) and since <= str(e.get('from')) <= str(today)]
    except (TypeError, ValueError):   # not readable: judged without it
        held = []
    now = values.get(field)
    return check(kind, thr.value(field, now) if now else None, goal, (day - today).days // 7, pick(held) if held else None)


NO_REST_DAYS = 14   # this many days in a row with a session: worth a word (practice, not evidence)


def no_rest(days):
    """[(first, last)] of the stretches of over NO_REST_DAYS days, each with a session. days: the dates of the sessions."""
    out: list = []
    for d in sorted(set(days)):
        if out and out[-1][1] == d - timedelta(days=1):
            out[-1][1] = d
        else:
            out.append([d, d])
    return [(a, b) for a, b in out if (b - a).days + 1 > NO_REST_DAYS]


def rest_text(stretches):
    """The longest of no_rest()'s stretches in words, and how many others there are."""
    a, b = max(stretches, key=lambda x: (x[1] - x[0], x[0]))
    more = len(stretches) - 1
    return (f'{(b - a).days + 1} days in a row have a session, {a:%d %b} to {b:%d %b}'
            + (f', and {more} other stretch{"es" if more > 1 else ""} over {NO_REST_DAYS} days' if more else '')
            + '. Most coaches plan a day off every week or two.')
