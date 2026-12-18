"""Scale power (a power meter that read high or low), and remove spikes (a reading no rider or heart makes).
The laps and the session are worked out again from the records."""
from trainingload.fittools import edit, profile as P, summary
from trainingload.platform.errors import DataError

MAX_FACTOR = 2.0
LIMITS = dict(power=(7, 'W'), heart_rate=(3, 'bpm'), cadence=(4, 'rpm'))


def scale(f, factor):
    if not 0 < factor <= MAX_FACTOR:
        raise DataError(f'Scale power by more than 0 and at most {MAX_FACTOR} (0.92 takes 8% off); got {factor}.')
    n = 0

    def one(m):
        nonlocal n
        if m.num != P.RECORD:
            return m
        raw = m.raw()
        values = {k: int(round(raw[k] * factor)) for k in (7, 29) if isinstance(raw.get(k), int)}
        n += 7 in values
        return edit.with_values(m, values) if values else m
    if not any(isinstance(m.raw().get(7), int) for m in f.messages(P.RECORD)):
        raise DataError('The file has no power to scale.')
    out, laps = summary.recompute(edit.update(f, one), ['power'])
    pct = (factor - 1) * 100
    return edit.Edited(out, [f'power x {factor:g} ({pct:+.1f}%) in {n:,} record(s); {laps} lap/session summaries worked out again'])


def spikes(f, limits):
    """limits: {'power': 2000, 'heart_rate': 220, 'cadence': 250}: a value above is removed (left invalid)."""
    limits = {k: v for k, v in limits.items() if v is not None}
    if not limits:
        raise DataError('Say what a spike is: --power-max, --hr-max or --cadence-max.')
    removed = {k: 0 for k in limits}

    def one(m):
        if m.num != P.RECORD:
            return m
        raw = m.raw()
        values: dict[int, int | None] = {}
        for ch, top in limits.items():
            num = LIMITS[ch][0]
            if isinstance(raw.get(num), int) and raw[num] > top:
                values[num] = None
                removed[ch] += 1
        return edit.with_values(m, values) if values else m
    out = edit.update(f, one)
    touched = [ch for ch, n in removed.items() if n]
    out, laps = summary.recompute(out, touched) if touched else (out, 0)
    said = [f"{n:,} {ch.replace('_', ' ')} value(s) above {limits[ch]} {LIMITS[ch][1]}" for ch, n in removed.items()]
    return edit.Edited(out, ['removed ' + ', '.join(said) + (f'; {laps} lap/session summaries worked out again' if laps else '')])
