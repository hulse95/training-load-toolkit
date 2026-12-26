"""What a recording holds, and the riding its moving time leaves out (ADR 0043). Samples are dicts of equal-length
lists under Strava's stream names ("time", "watts", "heartrate", "velocity_smooth", "distance", ...), None = no sample."""
import statistics
from typing import Any

# stream name -> data type, in the order shown (schema.RECORDED)
CHANNELS = {'heartrate': 'hr', 'watts': 'power', 'cadence': 'cadence', 'velocity_smooth': 'speed',
            'distance': 'distance', 'altitude': 'altitude', 'temp': 'temp'}
ZERO_IS_DATA = {'altitude', 'temp'}   # elsewhere nothing but zeros is a sensor that sent nothing

FROZEN_MIN_S = 60        # distance that stands still this long...
JUMP_MIN_M = 100         # ...then moves on by this much between two samples...
JUMP_MIN_MPS = 25.0      # ...faster than anyone rides: the signal came back, and the distance was covered meanwhile...
TRAVEL_MPS = (1.0, 25.0)   # ...at a speed (over the whole stretch) that is neither a stop nor a position error
LATE_START_MIN_S = 300   # a speed sensor that wakes late: no speed at all for this long from the start...
SETTLE_MOST_S = 1800     # a device or sensor from indoors has settled to the air outside by this long (ADR 0103)...
SETTLED_OVER_S = 1200    # ...so what it reads in the time after that is what it settles at...
SETTLED_C = 1.0          # ...and once a minute's average comes this close to it, the readings count
SETTLE_LEAST_S = 1200    # a recording shorter than this can't show it
LATE_HR_MARGIN = 5       # ...with a heart rate no more than this below the rest of the session (a wait is far lower)


def channels(samples):
    """The data types with at least one real sample, e.g. ['hr', 'speed', 'distance'], or None."""
    def real(k, v):
        return any(x is not None and (x or k in ZERO_IS_DATA) for x in v or ())
    return [name for k, name in CHANNELS.items() if real(k, (samples or {}).get(k))] or None


def settled_from(time, temp):
    """Seconds into a recording from which its temperature is the air's: the first minute that averages within SETTLED_C
    of what it settles at, and at most SETTLE_MOST_S or half the recording. 0 for a device that was outside already."""
    most = min(SETTLE_MOST_S, (time[-1] - time[0]) / 2)
    at = [(t - time[0], v) for t, v in zip(time, temp) if v is not None]
    after = [v for t, v in at if most <= t <= most + SETTLED_OVER_S]
    if not after:
        return most
    level = statistics.median(after)
    minutes: dict[int, list] = {}
    for t, v in at:
        if t < most:
            minutes.setdefault(int(t // 60), []).append(v)
    return next((m * 60 for m, v in sorted(minutes.items()) if abs(statistics.mean(v) - level) <= SETTLED_C), most)


def temperature(samples):
    """{avg_temp_c, max_temp_c} at the device, or {} without. The start is left out until it has settled, as it may have
    come from indoors (settled_from); a recording under SETTLE_LEAST_S has none to give. It is the air around the device
    (higher in the sun), never the body's (ADR 0058)."""
    s = samples or {}
    temp = s.get('temp') or []
    time = s.get('time') or []
    if len(time) == len(temp) and time and None not in time:
        if time[-1] - time[0] < SETTLE_LEAST_S:
            return {}
        start = time[0] + settled_from(time, temp)
        temp = [v for t, v in zip(time, temp) if t >= start]
    got = [v for v in temp if v is not None]
    return dict(avg_temp_c=round(sum(got) / len(got), 1), max_temp_c=max(got)) if got else {}


def signal_gap(samples):
    """Seconds under way while the distance signal was lost, which a source's moving time leaves out; 0 when the
    samples don't show it. A stop isn't a gap: distance goes on from where it stood, and heart rate falls."""
    s = samples or {}
    time, dist = s.get('time') or [], s.get('distance') or []
    if not time or len(time) != len(dist):
        return 0
    total, whole_start = 0.0, False
    at: Any = None
    since = prev = time[0]   # the distance stood at `at` from `since`; prev: last sample
    for t, x in zip(time, dist):
        if x is None or t is None:
            continue
        if at is None or x < at:   # the first sample, or a counter that started again
            at, since = x, t
        elif x - at >= 1:
            jump, waited = x - at, t - since
            if (prev - since >= FROZEN_MIN_S and jump >= JUMP_MIN_M and jump > JUMP_MIN_MPS * max(t - prev, 1)
                    and TRAVEL_MPS[0] <= jump / waited <= TRAVEL_MPS[1]):
                total += waited
                whole_start = whole_start or since == time[0]
            at, since = x, t
        prev = t
    return round(total + (0 if whole_start else _late_start(s, time, dist)))


def _late_start(s, time, dist):
    """Seconds at the start without any speed or distance while heart rate was already at the session's level."""
    speed, hr = s.get('velocity_smooth') or [], s.get('heartrate') or []
    if not len(time) == len(speed) == len(hr):
        return 0
    n = next((i for i, v in enumerate(speed) if v is not None), 0)
    if not n or time[n - 1] - time[0] < LATE_START_MIN_S or any(dist[:n]):
        return 0
    before, after = [v for v in hr[:n] if v], [v for v in hr[n:] if v]
    if not before or not after or sum(before) / len(before) < sum(after) / len(after) - LATE_HR_MARGIN:
        return 0
    return time[n - 1] - time[0]
