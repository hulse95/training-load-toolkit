"""Set the elevation of an indoor ride or treadmill run (which has none), or move a whole profile up or down (a
barometer that wasn't calibrated). A climb is spread over the distance (or the time, without distance) as a steady
ramp. Elevation from a terrain model, which would need the route, isn't done here (ADR 0051)."""
from trainingload.fittools import edit, profile as P, summary
from trainingload.platform.errors import DataError

ALTITUDE, ENHANCED = 2, 78
LOWEST, HIGHEST = -400, 9000   # metres: where anyone has ridden or run, and what the altitude field holds


def ramp(f, start, gain):
    """Altitude from start metres, climbing gain metres steadily to the end."""
    if gain < 0 or not LOWEST <= start <= HIGHEST or not LOWEST <= start + gain <= HIGHEST:
        raise DataError(f'Start and end height must be between {LOWEST} and {HIGHEST} m, and the gain 0 or more.')
    records = [m for m in f.messages(P.RECORD) if m.timestamp is not None]
    if not records:
        raise DataError('The file has no records to set an elevation in.')
    share = _shares(records)
    out = edit.widen(f, P.RECORD, [edit.spec(P.RECORD, ALTITUDE)])
    order = iter(share)   # the records come in the same order in the widened file

    def one(m):
        if m.num != P.RECORD or m.timestamp is None:
            return m
        alt = start + gain * next(order)
        return edit.with_values(m, {ALTITUDE: edit.to_raw(P.RECORD, ALTITUDE, alt), ENHANCED: edit.to_raw(P.RECORD, ENHANCED, alt)})
    out = edit.update(out, one)
    for num, fields in ((P.SESSION, (22, 23)), (P.LAP, (21, 22))):   # Garmin Connect shows the climb the session says
        out = edit.widen(out, num, [edit.spec(num, k) for k in fields])
    out, laps = summary.recompute(out, ['altitude'])
    by = 'distance' if _distances(records) else 'time'
    return edit.Edited(out, [f'elevation: {start:g} m rising {gain:g} m, spread over the {by}, in {len(records):,} record(s); '
                             f'{laps} lap/session climbs worked out again'])


def offset(f, metres):
    """Every altitude up (or down) by metres."""
    n = 0

    def one(m):
        nonlocal n
        if m.num != P.RECORD:
            return m
        v = m.values()
        values = {num: edit.to_raw(P.RECORD, num, v[name] + metres) for num, name in
                  ((ALTITUDE, 'altitude'), (ENHANCED, 'enhanced_altitude')) if v.get(name) is not None}
        n += bool(values)
        return edit.with_values(m, values) if values else m
    out = edit.update(f, one)
    if not n:
        raise DataError('The file has no elevation to move: use --gain (and --height) to set one.')
    return edit.Edited(out, [f'elevation moved {metres:+g} m in {n:,} record(s); climbing is unchanged'])


def _distances(records):
    d = [m.get('distance') for m in records]
    return d if all(x is not None for x in d) and d[-1] > d[0] else None


def _shares(records):
    """How far along each record is, 0 to 1: by distance when every record has one, else by time."""
    d = _distances(records)
    if d:
        return [(x - d[0]) / (d[-1] - d[0]) for x in d]
    t = [m.timestamp for m in records]
    span = (t[-1] - t[0]) or 1
    return [(x - t[0]) / span for x in t]
