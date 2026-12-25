"""What heat costs an athlete's efficiency, measured from their own sessions (ADR 0089). Pure.

In the heat the heart also pumps blood to the skin, so the same power costs more heartbeats. How much differs between people
(and with acclimatisation), so it is fitted, never assumed: each session is compared with those around it in time, which leaves
fitness out, and its length is allowed for, as long sessions are less efficient and are often the hot ones.
"""
import bisect, math
from datetime import timedelta

FROM_C = 18          # below this, temperature costs nothing worth measuring
AROUND_DAYS = 45     # a session is compared with those this many days either side
NEIGHBOURS = 4       # and needs this many of them
HOT_LEAST = 20       # sessions above FROM_C it takes to measure
SURE = 2.5           # the effect has to be this many times its own standard error
MOST_PCT = 2.0       # % per degree: more than this isn't heat

# exposure (ADR 0090): a guide from published averages, not a measurement of this athlete
WARM_C = 25          # a session averaging this much at the device counts as time in the heat
FULL_H = 1.0         # an hour of it makes a heat day; less counts for its share
GAIN = 0.2           # a heat day closes this much of what is left to adapt: 5 days two thirds, 10 days nine tenths
FADE = 0.025         # a day without heat loses this share of it (Daanen, Racinais and Periard 2018)
TRACE = 0.01         # less than this is none


def over(temp_c):
    return max(0.0, temp_c - FROM_C)


def fit(sessions):
    """sessions: [(day number, efficiency, temperature in C, hours)]. {'pct_per_c': % of efficiency lost per degree above
    FROM_C, 'error': its standard error, 'sessions', 'hot'}, or None if it can't be told from nothing."""
    s = sorted(sessions)
    days = [x[0] for x in s]
    pts = [(math.log(v), over(c), math.log(h)) for _, v, c, h in s]
    rows = []
    hot = 0
    for i, p in enumerate(pts):
        near = pts[bisect.bisect_left(days, days[i] - AROUND_DAYS):bisect.bisect_right(days, days[i] + AROUND_DAYS)]
        n = len(near) - 1
        if n < NEIGHBOURS:
            continue
        rows.append([p[k] - (sum(q[k] for q in near) - p[k]) / n for k in range(3)])
        hot += p[1] > 0
    if hot < HOT_LEAST:
        return None
    yy, yh, yl, hh, hl, ll = (sum(r[a] * r[b] for r in rows) for a, b in ((0, 0), (0, 1), (0, 2), (1, 1), (1, 2), (2, 2)))
    if not hh:
        return None
    if ll * hh - hl * hl > 1e-9 * ll * hh:
        det = hh * ll - hl * hl
        b, length = (yh * ll - yl * hl) / det, (yl * hh - yh * hl) / det
        spread = ll / det
    else:   # every session as long as the next
        b, length, spread = yh / hh, 0.0, 1 / hh
    left = max(0.0, yy - b * yh - length * yl) / (len(rows) - 2)
    cost, error = -100 * b, 100 * math.sqrt(left * spread)
    if not 0 < cost <= MOST_PCT or cost < SURE * error:
        return None
    return dict(pct_per_c=round(cost, 2), error=round(error, 2), from_c=FROM_C, sessions=len(rows), hot=hot)


def adjusted(value, temp_c, effect):
    """The efficiency as it would have been in the cool."""
    return value * math.exp(effect['pct_per_c'] / 100 * over(temp_c))


def exposure(warm, until):
    """warm: {date: hours in the heat}. [(date, hours, adapted 0-1)] from the first of them, days with neither left out."""
    out: list[tuple] = []
    if not warm:
        return out
    day, a = min(warm), 0.0
    while day <= until:
        h = warm.get(day, 0.0)
        share = min(1.0, h / FULL_H)
        a += share * GAIN * (1 - a) - (1 - share) * FADE * a
        if h or a >= TRACE:
            out.append((day, h, a))
        day += timedelta(days=1)
    return out
