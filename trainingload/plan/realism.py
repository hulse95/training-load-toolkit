"""Pure: how likely a goal FTP or threshold pace is by its day (ADR 0069).

A rule of thumb, not a prediction. In trained cyclists, six weeks of well-made training raised power at lactate threshold
by about 9% when polarised and 2% when mostly at threshold (Neal et al. 2013, 12 riders); gains slow down after that, and no
study we know of gives a rate for a whole season. So: LIKELY is a half per cent a week up to 8%, STRETCH one per cent a week
up to 16%. Running pace moves about half as much (oxygen cost rises with speed, and trained runners' economy changes slowly):
practice, not a trial. Fitness once held comes back sooner than it was first built (practice), so a goal at or under the
best of the last three years is judged one step kinder.
"""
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
