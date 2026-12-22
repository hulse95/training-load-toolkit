"""Lap and session summaries from their records, after an edit changed the records: average and maximum power,
heart rate and cadence; normalised power, with intensity factor and TSS scaled to it; work; climbing. Only the
channels an edit touched are recomputed, and only fields a summary already has are written: a device's own
numbers for anything else (calories, Training Effect, time in zones) stay as it wrote them."""
import bisect

from trainingload.domain import metrics
from trainingload.fittools import edit, profile as P

# message -> channel -> {what: field number}
FIELDS = {
    P.SESSION: dict(power=dict(avg=20, max=21, np=34, tss=35, intensity=36, work=48), heart_rate=dict(avg=16, max=17),
                    cadence=dict(avg=18, max=19), altitude=dict(ascent=22, descent=23)),
    P.LAP: dict(power=dict(avg=19, max=20, np=33, work=41), heart_rate=dict(avg=15, max=16),
                cadence=dict(avg=17, max=18), altitude=dict(ascent=21, descent=22)),
}
RECORD_FIELD = dict(power='power', heart_rate='heart_rate', cadence='cadence', altitude='altitude')
CLIMB_STEP_M = 1.0   # a rise or fall counts once it reaches this: noise below it is not climbing


def end_of(m):
    """When a lap or session ended: its start plus its elapsed time where it has both, else its timestamp. Some
    devices write a lap's timestamp at its start, and many write a session's when it was saved, after the end."""
    start, elapsed = m.get('start_time'), m.get('total_elapsed_time')
    if start is not None and elapsed is not None:
        return start + int(round(elapsed))
    return m.timestamp


def recompute(f, channels, only=None, timer_before=None):
    """-> (new file, the number of laps and sessions changed). only(m): just those laps and sessions.
    timer_before(m): its timer time before an edit changed it (trim, cut, join), which TSS is scaled by."""
    samples = _samples(f, channels)
    times = {ch: [t for t, _ in s] for ch, s in samples.items()}
    changed = 0

    def one(m):
        nonlocal changed
        wanted = FIELDS.get(m.num)
        if not wanted or (only is not None and not only(m)):
            return m
        start, end = m.get('start_time'), end_of(m)
        if start is None or end is None:
            return m
        values = {}
        for ch in channels:
            if ch in wanted:
                at = bisect.bisect_left(times[ch], start), bisect.bisect_right(times[ch], end)
                values.update(_channel(m, ch, wanted[ch], samples[ch][at[0]:at[1]],
                                       timer_before(m) if timer_before else None))
        new = edit.with_values(m, values)
        changed += new.payload != m.payload
        return new
    return edit.update(f, one), changed


def _samples(f, channels):
    out: dict[str, list[tuple[int, float]]] = {ch: [] for ch in channels}
    for m in f.messages(P.RECORD):
        if m.timestamp is None:
            continue
        v = m.values()
        for ch in channels:
            x = v.get(RECORD_FIELD[ch])
            if ch == 'altitude' and x is None:
                x = v.get('enhanced_altitude')
            if x is not None:
                out[ch].append((m.timestamp, x))
    return {ch: sorted(s, key=lambda x: x[0]) for ch, s in out.items()}   # in time order, for bisect


def _channel(m, ch, nums, samples, timer_was=None):
    """{field number: raw value} for one channel of one lap or session."""
    xs = [x for _, x in samples]
    if ch == 'altitude':
        up, down = climb(xs) if xs else (None, None)
        return {nums['ascent']: _r(up), nums['descent']: _r(down)}
    out = {nums['avg']: _r(sum(xs) / len(xs)) if xs else None, nums['max']: _r(max(xs)) if xs else None}
    if ch == 'power':
        out.update(_power(m, nums, samples, timer_was))
    return out


def _power(m, nums, samples, timer_was=None):
    t0 = samples[0][0] if samples else 0
    w = metrics.resample_1hz([x for _, x in samples], [t - t0 for t, _ in samples]) if samples else []
    np_new = metrics.normalized_power(w) if w else None
    out = {nums['np']: _r(np_new), nums['work']: _r(sum(w)) if w else None}
    np_old = m.get('normalized_power')
    timer_now = m.get('total_timer_time') if m.get('total_timer_time') is not None else m.get('total_elapsed_time')
    hours = timer_now / timer_was if timer_was and timer_now is not None else 1.0
    for what, name, power in (('tss', 'training_stress_score', 2), ('intensity', 'intensity_factor', 1)):
        if what in nums:
            old = m.get(name)
            # the same threshold: IF moves with NP; TSS with its square and with the time (TSS = hours x IF^2 x 100)
            new = old * (np_new / np_old) ** power * (hours if what == 'tss' else 1.0) \
                if old is not None and np_old and np_new else None
            out[nums[what]] = edit.to_raw(m.num, nums[what], new)
    return out


def climb(alts):
    """(metres up, metres down) of an altitude series, counting a change once it reaches CLIMB_STEP_M."""
    up = down = 0.0
    ref = alts[0]
    for a in alts[1:]:
        if a - ref >= CLIMB_STEP_M:
            up, ref = up + a - ref, a
        elif ref - a >= CLIMB_STEP_M:
            down, ref = down + ref - a, a
    rest = alts[-1] - ref   # what is left at the end, under a step, still happened
    return up + max(rest, 0.0), down + max(-rest, 0.0)


def _r(x):
    return None if x is None else int(round(x))
