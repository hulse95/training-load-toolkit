"""How hard a run was by its pace, second by second (ADR 0091). Pure.

Average pace hides fast blocks and hills. This is the steady level speed that would have cost the same: each second's
speed is scaled by what its gradient costs, then averaged as normalised power is, towards the hard parts.
"""
from trainingload.domain import metrics, zones

GRADE_S = 15       # the gradient at a second is over this long either side of it
GRADE_MAX = 0.3    # the cost was measured on slopes up to about this
LEAST_M = 20       # moved less than this in that time: no gradient to speak of
HILLS_MOST = 1.05  # on a run of up to 20 m/km (load.PACE_MAX_CLIMB_M_PER_KM)
VERSION = 2        # of what measure() returns: another one measures the stored recordings again


def cost(grade):
    """What running at this gradient costs, against the level (Minetti et al. 2002, J Appl Physiol 93:1039-46, its fit)."""
    g = max(-GRADE_MAX, min(GRADE_MAX, grade))
    return (155.4 * g**5 - 30.4 * g**4 - 43.3 * g**3 + 46.3 * g**2 + 19.5 * g + 3.6) / 3.6


def measure(ch):
    """{'s': seconds moving, 'avg': speed while moving, 'level': normalised speed as if all of it were level, 'mps': with its
    gradients} of a recording's channels (time_s, speed_mps, altitude_m), or None without a speed."""
    time = ch.get('time_s')
    if not time or not any(ch.get('speed_mps') or ()):
        return None
    speed = [v or 0 for v in zones.per_second(ch['speed_mps'], time)]
    alt = zones.per_second(ch['altitude_m'], time) if any(v is not None for v in ch.get('altitude_m') or ()) else [None] * len(speed)
    gone = [0.0]
    for v in speed:
        gone.append(gone[-1] + v)
    flat, out, last = [], [], len(speed) - 1
    for i, v in enumerate(speed):
        if v <= zones.STILL_MPS:
            continue
        a, b = max(0, i - GRADE_S), min(last, i + GRADE_S)
        flat.append(v)
        far = gone[b] - gone[a]
        low, high = alt[a], alt[b]
        out.append(v if low is None or high is None or far < LEAST_M else v * cost((high - low) / far))
    if len(out) < 30:
        return None
    return dict(s=len(out), avg=round(sum(flat) / len(flat), 3), level=round(metrics.normalized_power(flat), 3),
                mps=round(metrics.normalized_power(out), 3))


def speed_of(m):
    """The speed to judge a fairly flat run by, from measure(). Its hills can't add much, so where they seem to it is the
    altitude that is wrong (GPS without a barometer invents hills), and the run counts as level."""
    return m['mps'] if m['mps'] <= HILLS_MOST * m['level'] else m['level']
