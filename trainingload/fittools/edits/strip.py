"""Take data out of a file: a channel from a faulty sensor (power, heart rate, cadence, temperature), the GPS
track, the serial numbers, or the developer (Connect IQ) fields. A value taken out is left invalid, which every
reader treats as absent; the laps and the session lose the summaries that came from it."""
from trainingload.fittools import edit, profile as P, summary
from trainingload.platform.errors import DataError

# what -> (record fields, lap/session channel to work out again)
CHANNELS = {'power': ((7, 29, 30), 'power'), 'heart_rate': ((3,), 'heart_rate'), 'cadence': ((4, 53), 'cadence'),
            'temperature': ((13,), None)}
WHAT = (*CHANNELS, 'gps', 'serial', 'developer')


def strip(f, what):
    what = list(dict.fromkeys(what))
    unknown = [w for w in what if w not in WHAT]
    if unknown or not what:
        raise DataError(f"Say what to take out: {', '.join(WHAT)}" + (f"; not {', '.join(unknown)}." if unknown else '.'))
    out, changes, recompute = f, [], []
    for w in what:
        if w in CHANNELS:
            nums, channel = CHANNELS[w]
            out, n = _clear(out, {(P.RECORD, k) for k in nums})
            changes.append(f"{w.replace('_', ' ')}: taken out of {n:,} record(s)")
            recompute += [channel] if channel and n else []
        elif w == 'gps':
            out, n = _clear(out, P.POSITION)
            changes.append(f'GPS: taken out of {n:,} message(s) (records, laps, session, segments, climbs, jumps); '
                           'distance and speed stay')
            if 'developer' not in what and edit.has_developer_fields(out):
                changes.append('developer (Connect IQ) fields are kept and can hold a position: add --what developer '
                               'to take them out too')
        elif w == 'serial':
            out, n = _clear(out, P.SERIAL)
            changes.append(f'serial numbers: taken out of {n} message(s)')
        else:
            out, n = edit.drop_developer_fields(out)
            changes.append(f'developer fields: taken out of {n:,} message(s), with their descriptions')
    if recompute:
        out, laps = summary.recompute(out, recompute)
        changes.append(f'{laps} lap/session summaries worked out again')
    return edit.Edited(out, changes)


def _clear(f, fields):
    """Every (message, field) in fields set invalid where it has a value -> (new file, messages changed)."""
    n = 0

    def one(m):
        nonlocal n
        raw = m.raw()
        values = {k: None for (num, k) in fields if num == m.num and raw.get(k) is not None}
        n += bool(values)
        return edit.with_values(m, values) if values else m
    return edit.update(f, one), n
