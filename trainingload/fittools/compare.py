"""Compare the recordings of one session made by several devices (ADR 0055): a trainer through Zwift and a bike
computer reading pedals, a watch's optical heart rate and a chest strap. Pure: FIT files in, one result out.

Each file's records become one value per second per channel (power, heart rate, cadence, speed, altitude,
temperature). Device clocks differ by seconds, so every file is lined up on the first (the reference) by the offset,
within MAX_OFFSET_S, at which a channel both have follows the reference's most closely: power first, then cadence,
speed, heart rate. An offset can be given instead. Then, over the stretch all of them cover (or the part asked for):
per channel and device the average, the maximum, gaps, and against the reference the difference, the typical
second-by-second difference and how closely they follow each other; for power also NP and the best 5 and 20
minutes; per lap of the reference the averages; and the series themselves, for a chart.

Position is never read, and no serial number is given (ADR 0051)."""
import math, statistics

from trainingload.domain import metrics
from trainingload.fittools import info, profile as P, summary
from trainingload.platform import fit
from trainingload.platform.errors import DataError

# channel -> (record fields, first found wins; unit; how a value is shown, rounded to)
CHANNELS = {
    'power': (('power',), 'W', 0),
    'heart_rate': (('heart_rate',), 'bpm', 0),
    'cadence': (('cadence',), 'rpm', 0),
    'speed': (('enhanced_speed', 'speed'), 'km/h', 1),
    'altitude': (('enhanced_altitude', 'altitude'), 'm', 1),
    'temperature': (('temperature',), '°C', 1),
}
ALIGN_BY = ('power', 'cadence', 'speed', 'heart_rate')
MAX_OFFSET_S = 300      # clocks further apart than this are not one session's devices: give the offset
COARSE_S = 5            # the first search, on 5-second averages; then each second around the best
MIN_OVERLAP_S = 120     # a channel must overlap this long to align on it or compare it
MAX_FILES = 4
MAX_POINTS = 12000      # per series in the result: a longer ride is shown at 2 s, 3 s, ...
BEST = (300, 1200)      # power: best 5 and 20 minutes


def _label(f, name):
    """The device that made the file, as a model name; else the file's name."""
    devs = info.brief(f)['devices']
    creator = next((d for d in devs if d['role'] == 'creator' and d['name']), None)
    first = next((d for d in devs if d['name']), None)
    return (creator or first or {}).get('name') or name


def series(f):
    """{channel: {second (FIT time): value}} from the records; speed in km/h. The last value in a second wins."""
    out: dict[str, dict[int, float]] = {}
    for m in f.messages(P.RECORD):
        if m.timestamp is None or not fit.is_absolute(m.timestamp):
            continue
        v = m.values()
        for ch, (fields, _, _) in CHANNELS.items():
            x = next((v[k] for k in fields if isinstance(v.get(k), (int, float))), None)
            if x is not None:
                out.setdefault(ch, {})[m.timestamp] = x * 3.6 if ch == 'speed' else float(x)
    return {ch: s for ch, s in out.items() if s}


def _pearson(pairs):
    if len(pairs) < 3:
        return None
    xs, ys = zip(*pairs)
    mx, my = statistics.fmean(xs), statistics.fmean(ys)
    sx = math.sqrt(sum((x - mx) ** 2 for x in xs))
    sy = math.sqrt(sum((y - my) ** 2 for y in ys))
    if not sx or not sy:
        return None
    return sum((x - mx) * (y - my) for x, y in pairs) / (sx * sy)


def _binned(s, step):
    """{bin start: mean} of a {second: value} series in bins of step seconds."""
    acc: dict[int, list[float]] = {}
    for t, v in s.items():
        acc.setdefault(t - t % step, []).append(v)
    return {t: statistics.fmean(vs) for t, vs in acc.items()}


def _fit_at(ref, other, offset, step=1):
    """How closely other, moved by offset seconds, follows ref: (correlation, seconds compared)."""
    pairs = [(ref[t + offset], v) for t, v in other.items() if t + offset in ref]
    return _pearson(pairs), len(pairs) * step


def align(ref, other):
    """(offset in seconds to add to other's times, the channel, correlation), or None when no channel both have
    overlaps MIN_OVERLAP_S or follows the other at all."""
    for ch in ALIGN_BY:
        if ch not in ref or ch not in other:
            continue
        a, b = _binned(ref[ch], COARSE_S), _binned(other[ch], COARSE_S)
        coarse = []
        for k in range(-MAX_OFFSET_S // COARSE_S, MAX_OFFSET_S // COARSE_S + 1):
            r, n = _fit_at(a, b, k * COARSE_S, COARSE_S)
            if r is not None and n >= MIN_OVERLAP_S:
                coarse.append((r, -abs(k), k * COARSE_S))
        if not coarse:
            continue
        _, _, around = max(coarse)
        fine = []
        for off in range(around - COARSE_S, around + COARSE_S + 1):
            r, n = _fit_at(ref[ch], other[ch], off)
            if r is not None and n >= MIN_OVERLAP_S:
                fine.append((r, -abs(off), off))
        if fine:
            r, _, off = max(fine)
            if r > 0.3:
                return off, ch, round(r, 3)
    return None


def _stats(vals, ch):
    """Average, maximum (and for power NP and best efforts) of a channel's values in the range: None for gaps."""
    have = [v for v in vals if v is not None]
    if not have:
        return None
    nd = CHANNELS[ch][2]
    rnd = (lambda x: round(x, nd)) if nd else (lambda x: round(x))
    out = dict(avg=rnd(statistics.fmean(have)), max=rnd(max(have)), samples=len(have), gaps_s=len(vals) - len(have))
    if ch == 'power':
        w = [v if v is not None else 0.0 for v in vals]
        np_ = metrics.normalized_power(w)
        out['np'] = round(np_) if np_ else None
        mm = metrics.mean_max(w, BEST)
        out.update({f'best_{d // 60}min': round(mm[str(d)]) if str(d) in mm else None for d in BEST})
    return out


def _against(ref, other):
    """other against ref over the seconds both have: difference of the averages (and in percent), the median
    second-by-second difference, and the correlation."""
    pairs = [(a, b) for a, b in zip(ref, other) if a is not None and b is not None]
    if len(pairs) < MIN_OVERLAP_S:
        return None
    ma, mb = statistics.fmean(a for a, _ in pairs), statistics.fmean(b for _, b in pairs)
    r = _pearson(pairs)
    return dict(diff=round(mb - ma, 1), diff_pct=round((mb / ma - 1) * 100, 1) if ma else None,
                median_abs_diff=round(statistics.median(abs(b - a) for a, b in pairs), 1),
                correlation=round(r, 3) if r is not None else None, seconds=len(pairs))


def _laps(f, start, end):
    """The reference's laps within the range: [(start, end)] in FIT seconds."""
    out = []
    for m in f.messages(P.LAP):
        s, e = m.get('start_time'), summary.end_of(m)
        if s is None or e is None or e <= start or s >= end:
            continue
        out.append((max(s, start), min(e, end)))
    return sorted(out)


def compare(files, offsets=None, begin=None, end=None):
    """files: [(FitFile, name)], the reference first. offsets: {name: seconds} for any file not to align by itself.
    begin, end: seconds after the reference's first record (default: the stretch all of them cover)."""
    if not 2 <= len(files) <= MAX_FILES:
        raise DataError(f'Compare takes 2 to {MAX_FILES} files of one session.')
    offsets = offsets or {}
    unknown = set(offsets) - {n for _, n in files}
    if unknown:
        raise DataError(f"An offset is for one of the files: {', '.join(sorted(unknown))} isn't one.")
    out: list[dict] = []
    labels: dict[str, int] = {}
    for f, name in files:
        s = series(f)
        if not s:
            raise DataError(f'{name}: no records with a time and any of {", ".join(CHANNELS)}.')
        label = _label(f, name)
        labels[label] = labels.get(label, 0) + 1
        out.append(dict(name=name, label=label if labels[label] == 1 else f'{label} ({labels[label]})', s=s))
    ref = out[0]
    ref.update(offset_s=0, aligned_by='reference', correlation=None)
    for x in out[1:]:
        if x['name'] in offsets:
            x.update(offset_s=int(offsets[x['name']]), aligned_by='given', correlation=None)
            continue
        found = align(ref['s'], x['s'])
        if not found:
            raise DataError(f"{x['name']} can't be lined up with {ref['name']}: no power, cadence, speed or heart rate "
                            f'that follows it within {MAX_OFFSET_S // 60} minutes. Line it up by hand: --align <file>=<seconds>.')
        x.update(offset_s=found[0], aligned_by=found[1], correlation=found[2])
    for x in out:
        x['t'] = {ch: {t + x['offset_s']: v for t, v in s.items()} for ch, s in x['s'].items()}
        span = [t for s in x['t'].values() for t in s]
        x['first'], x['last'] = min(span), max(span)
    t0 = ref['first']
    lo, hi = max(x['first'] for x in out), min(x['last'] for x in out)
    if begin is not None:
        lo = t0 + int(begin)
    if end is not None:
        hi = t0 + int(end)
    if hi - lo < MIN_OVERLAP_S:
        raise DataError(f'The files share less than {MIN_OVERLAP_S // 60} minutes'
                        + (' in that range.' if begin is not None or end is not None else ': are they of one session?'))
    seconds = range(lo, hi + 1)
    channels = []
    for ch, (_, unit, _) in CHANNELS.items():
        have = [x for x in out if ch in x['t']]
        if not have:
            continue
        cols = {x['label']: [x['t'][ch].get(t) for t in seconds] for x in have}
        first = cols[have[0]['label']]
        rows = []
        for x in have:
            st = _stats(cols[x['label']], ch)
            if st is None:
                continue
            rows.append(dict(device=x['label'], **st, **({'against': _against(first, cols[x['label']])}
                                                        if x is not have[0] else {})))
        if rows:
            channels.append(dict(channel=ch, unit=unit, reference=have[0]['label'], devices=rows))
    laps = []
    for i, (s, e) in enumerate(_laps(files[0][0], lo, hi), 1):
        row = dict(lap=i, start_s=s - t0, seconds=e - s)
        for ch in ('power', 'heart_rate', 'cadence'):
            vals = {x['label']: [v for t, v in x['t'].get(ch, {}).items() if s <= t < e] for x in out if ch in x['t']}
            row[ch] = {k: round(statistics.fmean(v)) for k, v in vals.items() if v}
        laps.append(row)
    step = max(1, math.ceil(len(seconds) / MAX_POINTS))
    chart = {ch['channel']: {x['label']: [_mean_at(x['t'][ch['channel']], t, step) for t in range(lo, hi + 1, step)]
                             for x in out if ch['channel'] in x['t']} for ch in channels}
    return dict(
        files=[dict(name=x['name'], device=x['label'], offset_s=x['offset_s'], aligned_by=x['aligned_by'],
                    correlation=x['correlation'], channels=sorted(x['s']), start=info.when(x['first'] - x['offset_s']),
                    seconds=x['last'] - x['first'] + 1) for x in out],
        reference=ref['label'], range=dict(start_s=lo - t0, end_s=hi - t0, seconds=hi - lo + 1, start=info.when(lo)),
        channels=channels, laps=laps, chart=dict(step_s=step, start_s=lo - t0, series=chart))


def _mean_at(s, t, step):
    if step == 1:
        v = s.get(t)
        return None if v is None else round(v, 1)
    vs = [s[k] for k in range(t, t + step) if k in s]
    return round(statistics.fmean(vs), 1) if vs else None


def headline(r):
    """One line per compared device: power against the reference, and heart rate."""
    out = []
    for ch in r['channels']:
        if ch['channel'] not in ('power', 'heart_rate'):
            continue
        for d in ch['devices'][1:]:
            a = d.get('against')
            if a and a.get('diff_pct') is not None:
                out.append(f"{d['device']} {ch['channel'].replace('_', ' ')} reads {a['diff_pct']:+.1f}% against "
                           f"{ch['reference']} (median {a['median_abs_diff']} {ch['unit']} apart each second)")
    return out

