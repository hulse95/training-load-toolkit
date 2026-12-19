"""CSV: a row a record, for a spreadsheet. The columns are the channels the file has (in the profile's order) and
its developer fields by name; time in UTC and seconds since the start; position in degrees, where the file has
it. A value the record hasn't is an empty cell."""
import csv as csv_mod

from trainingload.fittools import formats as F, profile as P
from trainingload.platform import fit
from trainingload.platform.errors import DataError

# record fields written as columns of their own, or not at all
SKIP = {P.TIMESTAMP, 0, 1}   # time and position have their own columns


def write(f):
    recs = [m for m in f.messages(P.RECORD) if m.timestamp is not None and fit.is_absolute(m.timestamp)]
    if not recs:
        raise DataError('The file has no records with a time to write.')
    t0 = recs[0].timestamp
    nums = sorted({n for m in recs for n, v in m.raw().items() if v is not None and n not in SKIP})
    names = [_column(n) for n in nums]
    dev = F.developer_fields(f)
    dev_keys = sorted({(i, n) for m in recs for i, n, _ in m.dev() if (i, n) in dev})
    track = any(m.raw().get(0) is not None and m.raw().get(1) is not None for m in recs)
    head = ['time_utc', 'elapsed_s'] + (['latitude', 'longitude'] if track else []) + names + \
        [_dev_column(dev[k]) for k in dev_keys]
    buf = _Lines()
    w = csv_mod.writer(buf, lineterminator='\n')
    w.writerow(head)
    for m in recs:
        raw, values = m.raw(), m.values()
        row = [F.iso(fit.to_datetime(m.timestamp)), m.timestamp - t0]
        if track:
            lat, lon = raw.get(0), raw.get(1)
            row += [F.number(lat * F.SEMICIRCLE, 7), F.number(lon * F.SEMICIRCLE, 7)] if lat is not None and \
                lon is not None else ['', '']
        row += [F.number(values.get(P.field(P.RECORD, n)[0]), 3) for n in nums]
        mine = {(i, n): b for i, n, b in m.dev()}
        row += [_cell(dev[k][2](mine[k], m.definition.endian)) if k in mine else '' for k in dev_keys]
        w.writerow(row)
    return ''.join(buf.parts).encode('utf-8'), dict(format='csv', laps=0, points=len(recs), track=track,
                                                columns=len(head))


class _Lines:
    """Where csv.writer puts its text: in memory, kept as it comes."""

    def __init__(self):
        self.parts = []

    def write(self, text):
        self.parts.append(text)


def _column(n):
    name, _, _, units = P.field(P.RECORD, n)
    return f'{name}_{units}'.replace('/', '_per_') if units and units != 'semicircles' else name


def _dev_column(d):
    name, units, _ = d
    return f'{name}_{units}' if units else name


def _cell(x):
    """A developer field's value as a cell; text that a spreadsheet would run as a formula is kept as text."""
    if isinstance(x, str):
        return "'" + x if x[:1] in ('=', '+', '-', '@', '\t', '\r') else x
    return F.number(x, 3)
