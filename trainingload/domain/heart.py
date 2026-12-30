"""How hard a session was by its heart rate, second by second (ADR 0115). Pure.

An average over the whole session hides its hard parts, and standing about pulls it down. Load goes with the square of the
heart rate, so each second is scored by itself. A stop counts for its first minute: the heart rate follows the effort late,
so what it still shows then was earned before; after that it is rest.
"""
from trainingload.domain import zones

STOP_S = 60        # of each stop, this much counts
COVERS = 0.8       # a recording with heart rate for less of the moving time than this doesn't speak for the session
VERSION = 1        # of what measure() returns: another one measures the stored recordings again


def measure(ch):
    """{'s': seconds moving with a heart rate, 'hr': {bpm: seconds} of those and the start of each stop} of a recording's channels
    (time_s, hr_bpm, speed_mps, power_w), or None without heart rate. 'rest': {bpm: seconds} of what is left of the stops, only
    when the speed says most of the recording was one and may be wrong (zones.standing), for counted() to judge."""
    time = ch.get('time_s')
    if not time or not any(ch.get('hr_bpm') or ()):
        return None
    hr = zones.per_second(ch['hr_bpm'], time)
    power, speed = (zones.per_second(ch[k], time) if any(ch.get(k) or ()) else None for k in ('power_w', 'speed_mps'))
    still, unsure = zones.standing(power, speed, len(hr))
    counts: dict[str, int] = {}
    rest: dict[str, int] = {}
    moving = stood = 0
    for v, s in zip(hr, still):
        stood = stood + 1 if s else 0
        if not v:
            continue
        moving += not s
        to = rest if stood > STOP_S else counts
        to[str(round(v))] = to.get(str(round(v)), 0) + 1
    return dict(s=moving, hr=counts, **({'rest': rest} if unsure and rest else {}))


def counted(m, moving_s):
    """The {bpm: seconds} to score a session of this moving time by, from measure(), or None where it covers too little of it.
    A recording that seemed to stand still counts whole when the moving time has room for it: a trainer without a speed."""
    hr, rest = m['hr'], m.get('rest') or {}
    total = sum(hr.values()) + sum(rest.values())
    if rest and COVERS * moving_s <= total <= zones.MOVING_SLACK * moving_s:
        return {v: hr.get(v, 0) + rest.get(v, 0) for v in {**hr, **rest}}
    return hr if hr and m['s'] >= COVERS * moving_s else None
