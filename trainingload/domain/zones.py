"""The training zones, one definition for the plan (minutes planned in each) and the analysis (minutes done): their
bounds, a planned workout's zone minutes, and a recording's (ADR 0072). Pure.

A recording is kept as its spread: how many seconds were spent at each watt, speed and heart rate. That doesn't depend
on any threshold, so a new FTP changes the zones of every ride without its samples being read again.
"""
import re
from typing import Any

ZONES = ('z1', 'z2', 'z3', 'z4', 'z5', 'z6')
ZONE_NAMES = {'z1': 'Recovery', 'z2': 'Endurance', 'z3': 'Tempo / sweet spot', 'z4': 'Threshold', 'z5': 'VO2max',
              'z6': 'Anaerobic / sprint'}
# intensity factor at a typical effort in each zone, to estimate TSS (100 x IF^2 per hour): cycling and other sports
# by power (IF = NP / FTP), running by speed (IF = speed / threshold speed, as rTSS scores it)
ZONE_IF = {'z1': 0.50, 'z2': 0.65, 'z3': 0.83, 'z4': 0.97, 'z5': 1.12, 'z6': 1.35}
ZONE_IF_RUN = {'z1': 0.72, 'z2': 0.83, 'z3': 0.915, 'z4': 0.985, 'z5': 1.06, 'z6': 1.15}
# zone bounds as fractions of the anchor, each zone starting where the one below ends: power (% FTP; Coggan), running speed (% threshold speed; close to Daniels'
# E/M/T/I/R) and heart rate (% LTHR; Friel). A bound of None is open.
BOUNDS = {
    'power': {'z1': (None, 0.55), 'z2': (0.55, 0.75), 'z3': (0.75, 0.90), 'z4': (0.90, 1.05), 'z5': (1.05, 1.20), 'z6': (1.20, None)},
    'speed': {'z1': (None, 0.78), 'z2': (0.78, 0.88), 'z3': (0.88, 0.95), 'z4': (0.95, 1.02), 'z5': (1.02, 1.10), 'z6': (1.10, None)},
    'hr': {'z1': (None, 0.81), 'z2': (0.81, 0.89), 'z3': (0.89, 0.93), 'z4': (0.93, 0.99), 'z5': (0.99, 1.06), 'z6': (1.06, None)},
}
ANCHOR = {'bike': 'power', 'run': 'speed'}          # zone bounds per sport (BOUNDS); other sports: by zone
# a typical effort in each zone, as a fraction of the anchor (for TSS: IF; running IF = speed / threshold speed)
ZONE_FRACTION = {'power': ZONE_IF, 'speed': ZONE_IF_RUN}


# ---------------------------------------------------------------- planned: a workout's steps (plan/library.py)
def step_from(d):
    """One step of sessions.csv's `steps` column (its JSON, plan/workout.py) in memory. Malformed: ValueError,
    TypeError, KeyError or AttributeError."""
    if 'e' in d:
        return ('exercise', {k: v for k, v in d.items()})
    if 'x' in d:
        return ('repeat', int(d['x']), [step_from(x) for x in d['s']])
    t = d['t']
    return (float(d['m']), tuple(float(v) for v in t) if isinstance(t, list) else str(t), d.get('l', ''))


def flat(steps, times=1):
    """Steps with repeats expanded: [(minutes, target, label)] (each repeat's minutes multiplied, not listed)."""
    out = []
    for s in steps:
        if s[0] == 'exercise':   # strength (plan/strength.py) has no zone time
            continue
        if s[0] == 'repeat':
            out += flat(s[2], times * s[1])
        else:
            out.append((s[0] * times, s[1], s[2]))
    return out


def fraction(sport, target):
    """A step's typical fraction of the anchor (its IF)."""
    kind = ANCHOR.get(sport, 'power')
    if isinstance(target, tuple):
        return (target[0] + target[1]) / 2
    return ZONE_FRACTION[kind][target]


def bounds(sport, kind, limits=None):
    """{zone: (from, to)} as fractions of the anchor: the standard ones, or the athlete's (limits: thresholds ->
    zone_limits, domain/zone_methods.py). A zone a method doesn't use starts at infinity."""
    tops = ((limits or {}).get(sport if sport in ANCHOR else 'other') or {}).get(kind)
    return with_tops(tops) if tops else BOUNDS[kind]


def with_tops(tops):
    out: dict = {}
    lo = None
    for z, top in zip(ZONES, [*tops, None]):
        out[z] = (lo, top)
        lo = float('inf') if top is None else top
    return out


def zone_of(sport, target, limits=None):
    if isinstance(target, str):
        return target
    f = fraction(sport, target)
    have = bounds(sport, ANCHOR.get(sport, 'power'), limits)
    return next(z for z in ZONES if have[z][1] is None or f < have[z][1])


def zone_minutes(sport, steps, limits=None):
    out: dict[Any, Any] = {}
    for m, target, _ in flat(steps):
        z = zone_of(sport, target, limits)
        out[z] = out.get(z, 0) + m
    return {z: round(v, 1) for z, v in out.items()}


WORK_FROM = 'z3'      # a session's work: its minutes in this zone or above
WORK_MIN = 4          # fewer planned minutes than this (strides) aren't the point of the session


def work(planned):
    """(zone, minutes): what a session is for, of its planned zone minutes: the zone from z3 up with most time, and the
    minutes at that zone or above. None for an easy session."""
    up = [z for z in ZONES[ZONES.index(WORK_FROM):] if planned.get(z)]
    if not up:
        return None
    main = max(up, key=lambda z: planned[z])
    least = at_least(planned, main)
    return (main, round(least, 1)) if least >= WORK_MIN else None


def at_least(minutes, zone):
    """The minutes at this zone or above. minutes: {zone: minutes}."""
    return sum(minutes.get(z) or 0 for z in ZONES[ZONES.index(zone):])


# ---------------------------------------------------------------- done: a recording's samples
HOLD_S = 10        # a gap between samples up to this is a device saving space (the value holds); longer, a pause
SMOOTH_S = 5       # power and speed are averaged over this: one pedal stroke or GPS jump is not a change of zone
STILL_MPS = 0.5    # slower than this, without power, is standing still: not training time
MOVING_SLACK = 1.1 # a recording this much longer than the session's moving time has its stops in it
MAX_SPEED = 8.0    # m/s: only running is zoned by speed, and nobody runs in more than its top zone here
SPEED_STEP = 0.02  # m/s: how finely speeds are kept


def per_second(values, time):
    """Samples -> one a second: each held until the next, a gap over HOLD_S left out. Missing stays None."""
    if not time:
        return list(values)
    out = []
    for i, v in enumerate(values):
        gap = round(time[i + 1] - time[i]) if i + 1 < len(values) else 1
        out += [v] * (max(gap, 0) if gap <= HOLD_S else 1)
    return out


def smooth(values, seconds):
    """Centred moving average of 1 Hz values; a missing one counts as 0."""
    pre, total = [0.0], 0.0
    for v in values:
        total += v or 0
        pre.append(total)
    n, back = len(values), seconds // 2
    return [(pre[min(n, i - back + seconds)] - pre[max(0, i - back)]) / (min(n, i - back + seconds) - max(0, i - back))
            for i in range(n)]


def standing(power, speed, n):
    """([whether each second is spent standing still], whether to doubt it): when the speed says that of most of the
    recording it may be the speed that is wrong (a trainer). power, speed: a value a second, or None."""
    still = [bool(speed) and (v or 0) <= STILL_MPS and not (power and power[i]) for i, v in enumerate(speed or [0] * n)]
    return still, bool(speed) and sum((v or 0) > STILL_MPS for v in speed or ()) < n / 2


def spread(ch):
    """{'power': {watts: seconds}, 'speed': {m/s: seconds}, 'hr': {bpm: seconds}} (keys as text, for JSON) of one
    recording's channels: time_s, power_w, speed_mps, hr_bpm, equal lengths, any missing. Time standing still is left
    out; when the speed says that of most of the recording it may be the speed that is wrong (a trainer), so those seconds
    are kept apart, under 'still' as {channel: ...}, for of() to judge. A channel with nothing but zeros is a sensor that
    sent nothing."""
    time = ch.get('time_s')
    have = {k: per_second(ch[k], time) for k in ('power_w', 'speed_mps', 'hr_bpm') if any(ch.get(k) or ())}
    power, speed, hr = (have.get(k) for k in ('power_w', 'speed_mps', 'hr_bpm'))
    n = max(map(len, have.values()), default=0)
    still, unsure = standing(power, speed, n)
    out: dict[str, Any] = {}

    def count(name, values, key):
        c: dict[str, int] = {}
        stood: dict[str, int] = {}
        for v, s in zip(values, still):
            if v is not None:
                k, to = key(v), stood if s else c
                to[k] = to.get(k, 0) + 1
        out[name] = c
        if unsure and stood:
            out.setdefault('still', {})[name] = stood
    if power:
        count('power', smooth(power, SMOOTH_S), lambda v: str(round(v)))
    if speed:
        count('speed', smooth(speed, SMOOTH_S), lambda v: f'{min(MAX_SPEED, round(v / SPEED_STEP) * SPEED_STEP):.2f}')
    if hr:
        count('hr', [v or None for v in hr], lambda v: str(round(v)))
    return out


def of(spread, channel, moving_s):
    """One channel's {value: seconds} of a recording (spread()), or None. The seconds it seemed to stand still count when
    the session's own moving time has room for them: a trainer without a speed, not a watch left running at a cafe."""
    base, still = (spread or {}).get(channel), ((spread or {}).get('still') or {}).get(channel)
    if not still or sum((base or {}).values()) + sum(still.values()) > MOVING_SLACK * moving_s:
        return base
    return {v: (base or {}).get(v, 0) + still.get(v, 0) for v in {**(base or {}), **still}}


def minutes_done(counts, anchor, kind, tops=None):
    """{zone: minutes} of one channel's spread against its anchor (FTP in W, threshold speed in m/s, LTHR). tops: the
    athlete's own limits as fractions of it (domain/zone_methods.tops), else the standard ones."""
    tops = [float('inf') if t is None else anchor * t for t in tops or [BOUNDS[kind][z][1] for z in ZONES[:-1]]]
    out = dict.fromkeys(ZONES, 0.0)
    for v, seconds in counts.items():
        out[ZONES[sum(float(v) >= top for top in tops)]] += seconds / 60
    return out


_PACES = re.compile(r'(\d{1,2}):(\d\d)(\s*[-–]\s*)(\d{1,2}):(\d\d)(?=\s*/\s?km\b)')


def fast_first(text):
    """A planned session's text with each range of paces from the faster to the slower ('4:45-5:10/km'), as runners read them.
    Plans made before Analysis 3.67 hold them the other way round."""
    def one(m):
        a, b = (int(m[1]), int(m[2])), (int(m[4]), int(m[5]))
        return m[0] if a <= b else f'{m[4]}:{m[5]}{m[3]}{m[1]}:{m[2]}'
    return _PACES.sub(one, text or '')
