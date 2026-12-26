"""Training metrics computed by the toolkit itself, so every source is analysed the same way.

Per activity, at ingest (independent of thresholds), from optional 1 Hz-ish streams in a canonical bundle:
  normalised power, average power, best mean-max power per duration, average HR.
(TSS and the fitness model live in trainingload.domain.load.)
Daily:
  HRV 7-day average and a personal baseline band, for sources that don't supply one.
"""
import math, operator, statistics
from datetime import timedelta
from itertools import accumulate

# durations (s) for mean-max power; matches the set Garmin reports, so sources are comparable
MMP_DURATIONS = (1, 2, 5, 10, 20, 30, 60, 120, 300, 600, 900, 1200, 1800, 3600, 7200, 18000)
MAX_FILL_GAP_S = 5   # gaps up to this are smart-recording gaps (hold the last value); longer = stopped, skipped


# ---------------------------------------------------------------- streams
def resample_1hz(values, time=None):
    """Stream -> list at 1 Hz. time: seconds from start (any spacing). Without time, values are taken as 1 Hz.
    Gaps <= MAX_FILL_GAP_S hold the previous value; longer gaps (pauses) are dropped, not filled with zeros."""
    if time is None:
        return [float(v) if v is not None else 0.0 for v in values]
    out, prev_t, prev_v = [], None, None
    for t, v in zip(time, values):
        v = float(v) if v is not None else 0.0
        if prev_t is not None:
            gap = int(round(t - prev_t))
            if 1 < gap <= MAX_FILL_GAP_S:
                out.extend([prev_v] * (gap - 1))
        out.append(v)
        prev_t, prev_v = t, v
    return out


def normalized_power(w):
    """Coggan NP: 30 s rolling mean, 4th power, mean, 4th root. None if under 30 s of data."""
    if len(w) < 30:
        return None
    s = sum(w[:30])
    acc, n = (s / 30) ** 4, 1
    for i in range(30, len(w)):
        s += w[i] - w[i - 30]
        acc += (s / 30) ** 4
        n += 1
    return (acc / n) ** 0.25


def mean_max(w, durations=MMP_DURATIONS):
    """{"<seconds>": best average watts over any window of that length}, for durations the ride covers."""
    pre = list(accumulate(w, initial=0.0))   # the same sums, in the same order, as a running total
    out = {}
    for d in durations:
        if d > len(w):
            break
        out[str(d)] = round(max(map(operator.sub, pre[d:], pre)) / d, 1)   # window sums, compared in C
    return out


def _mean(xs):
    """Mean of a non-empty list of floats: an exactly rounded sum (fsum), so it agrees with statistics.mean at the
    precision kept (0.1) and is far quicker on hours of 1 Hz samples."""
    return math.fsum(xs) / len(xs)


def derive_activity(a):
    """Fill power/HR summary fields from a.streams where the source didn't give them; drop the streams.
    Values the source supplied are kept as they are."""
    st = a.pop('streams', None)
    if not st:
        return a

    def fill(k, v):   # a field that is absent, None or empty counts as missing
        if v not in (None, {}) and a.get(k) in (None, '', {}):
            a[k] = v
    t = st.get('time')
    # nothing but zeros is a meter that sent nothing, not a ride at 0 W: no power
    w = resample_1hz(st['watts'], t) if any(st.get('watts') or ()) else []
    if w:
        fill('avg_power_w', round(_mean(w), 1))
        np_ = normalized_power(w)
        fill('np_w', round(np_, 1) if np_ else None)
        mm = mean_max(w)
        fill('mean_max_power', mm)
        if isinstance(a.get('mean_max_power'), dict):   # the source's curve: add the durations it lacks (900 s)
            a['mean_max_power'] = {**{k: v for k, v in mm.items() if k not in a['mean_max_power']},
                                   **a['mean_max_power']}
    hr = [v for v in (st.get('heartrate') or []) if v]
    if hr:
        fill('avg_hr', round(_mean(hr), 1))
        fill('max_hr', max(hr))
        fill('hr_close_10min', closing_hr(resample_1hz(st['heartrate'], t), w))
    return a


CLOSING_S, CLOSING_MIN_S = 600, 900   # benchmarks: the closing 10 minutes of an effort of 15 minutes or more
EFFORT_S, WHOLE_MAX_S = 1200, 2100    # the effort: the best 20 minutes of power, or (shorter) a session under 35 min


def best_window_end(w, d):
    """The index just past the best d-sample window of w (1 Hz power), or None if w is shorter than d."""
    if len(w) < d:
        return None
    s = sum(w[:d])
    best, end = s, d
    for i in range(d, len(w)):
        s += w[i] - w[i - d]
        if s > best:
            best, end = s, i + 1
    return end


def closing_hr(hr, w=()):
    """Average heart rate over the last CLOSING_S seconds of the session's effort (hr, w: 1 Hz, aligned): in a hard
    effort of 15-30 minutes it sits at or just above LTHR. The effort is the best EFFORT_S of power when the session
    is longer (an FTP test inside a ride), else the whole session, if it lasts CLOSING_MIN_S to WHOLE_MAX_S (a 5 km).
    None otherwise: the end of a longer session without power may be a cool-down."""
    end = best_window_end(w, EFFORT_S) if len(w) > EFFORT_S and len(w) >= len(hr) - 5 else None
    if end is None:
        if not CLOSING_MIN_S <= len(hr) <= WHOLE_MAX_S:
            return None
        end = len(hr)
    last = [v for v in hr[max(0, end - CLOSING_S):end] if v]
    return round(_mean(last), 1) if len(last) >= CLOSING_S // 2 else None


# ---------------------------------------------------------------- HRV
HRV_BASELINE_DAYS = 60   # look-back for the computed band
HRV_BASELINE_MIN = 21    # nights needed before a band is shown
HRV_WEEK_MIN = 4         # nights needed for a 7-day average


def hrv_fill(rows, sources=None):
    """rows: [(date, last_night, weekly_avg|None, low|None, high|None)] sorted by date.
    Fills a missing 7-day average (mean of the last 7 nights, >= 4 nights), and a missing band:
    mean +/- 1 SD of the 7-day averages over the previous 60 days (>= 21 of them). sources: {date: device}; a night
    is only averaged and compared with others from its own device, as two read differently (ADR 0102).
    Returns (rows, n_weekly_computed, n_band_computed)."""
    device = (sources or {}).get
    nightly = {(device(d), d): v for d, v, *_ in rows if v is not None}
    weekly, out, nw, nb = {}, [], 0, 0
    for d, v, wk, lo, hi in rows:
        before = lambda values, n, d=d: [values[k] for i in n if (k := (device(d), d - timedelta(days=i))) in values]
        if wk is None:
            last7 = before(nightly, range(7))
            if len(last7) >= HRV_WEEK_MIN:
                wk, nw = round(statistics.mean(last7), 1), nw + 1
        if wk is not None:
            weekly[device(d), d] = wk
        if lo is None or hi is None:
            prior = before(weekly, range(1, HRV_BASELINE_DAYS + 1))
            if len(prior) >= HRV_BASELINE_MIN:
                m, sd = statistics.mean(prior), statistics.stdev(prior)
                lo, hi, nb = round(m - sd, 1), round(m + sd, 1), nb + 1
        out.append((d, v, wk, lo, hi))
    return out, nw, nb
