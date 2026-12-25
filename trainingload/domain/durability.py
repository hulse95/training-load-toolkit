"""How a long ride's second half compares with its first (ADR 0086). Pure.

Durability: the best power after a lot of work, beside the best while fresh. Drift (aerobic decoupling): how much less
power each heartbeat gives in the second half. Both are read once from a recording and kept in the sample store's index;
which rides are steady enough to judge drift by is decided by the analysis (compute.durability_rows).
"""
from trainingload.domain import metrics, zones

MIN_S = 75 * 60            # a shorter ride says little about either; the length aerobic efficiency asks for too
FRESH_KJ, TIRED_KJ = 1000, 1500   # an effort is fresh if it starts before this much work, tired if after that much
SPANS = (300, 1200)        # seconds
WARMUP_S = 600             # left out of drift: the heart rate is still rising
HR_SHARE = 0.9             # of each half that needs a heart rate
VERSION = 1                # of what measure() returns: another one measures the stored recordings again


def _with_stops(values, time):
    """Samples -> one a second, with 0 while the recording was paused: an effort doesn't reach across a stop."""
    out = []
    for i, v in enumerate(values):
        gap = round(time[i + 1] - time[i]) if i + 1 < len(values) else 1
        out += [v or 0] * max(gap, 0) if gap <= zones.HOLD_S else [v or 0] + [0] * min(gap - 1, max(SPANS))
    return out


def _bests(power):
    """{seconds: [best average started fresh, best started tired]}, in W; None where there was no such effort."""
    pre = [0]
    for w in power:
        pre.append(pre[-1] + w)
    out = {}
    for d in SPANS:
        fresh = tired = None
        for i in range(len(power) - d + 1):
            done, joules = pre[i], pre[i + d] - pre[i]
            if done < FRESH_KJ * 1000:
                fresh = joules if fresh is None or joules > fresh else fresh
            elif done >= TIRED_KJ * 1000:
                tired = joules if tired is None or joules > tired else tired
        out[d] = [None if x is None else round(x / d, 1) for x in (fresh, tired)]
    return out


def _drift(power, hr, moving):
    """dict(pct, np: [first half, second], hr: [...]) or None. pct: how much less power a heartbeat gives in the second half."""
    on = [i for i in moving if i >= WARMUP_S]
    half, got = len(on) // 2, []
    if half < WARMUP_S:
        return None
    for part in (on[:half], on[half:]):
        beats = [hr[i] for i in part if hr[i]]
        np_ = metrics.normalized_power([power[i] for i in part])
        if len(beats) < HR_SHARE * len(part) or not np_:
            return None
        got.append((np_, sum(beats) / len(beats)))
    (a, ha), (b, hb) = got
    return dict(pct=round(100 * (1 - (b / hb) / (a / ha)), 1), np=[round(a), round(b)], hr=[round(ha), round(hb)])


def measure(ch):
    """{'s': seconds, 'kj': work done, 'best': {'300': [fresh, tired], '1200': [...]}, 'drift': {...} or None} of a recording's channels
    (time_s, power_w, hr_bpm, speed_mps), or None without power or shorter than MIN_S."""
    time = ch.get('time_s')
    if not time or not any(ch.get('power_w') or ()):
        return None
    power = [w or 0 for w in zones.per_second(ch['power_w'], time)]
    if len(power) < MIN_S:
        return None
    hr = zones.per_second(ch['hr_bpm'], time) if any(ch.get('hr_bpm') or ()) else None
    still, unsure = zones.standing(power, zones.per_second(ch['speed_mps'], time) if any(ch.get('speed_mps') or ()) else None, len(power))
    moving = [i for i, s in enumerate(still) if unsure or not s]
    return dict(s=len(power), kj=round(sum(power) / 1000), best={str(d): v for d, v in _bests(_with_stops(ch['power_w'], time)).items()},
                drift=_drift(power, hr, moving) if hr else None)
