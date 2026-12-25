"""Whether a hard run or ride says that a threshold has moved (ADR 0098). Pure.

measure() reads the best steady stretches of 20, 30 and 60 minutes from a recording, with the heart rate during them; the
sample store's index keeps them. find() holds the recent ones against the thresholds in force. What it returns is a
suggestion: nothing changes until the athlete records it.

  higher  a stretch implies a threshold MARGIN or more above the one in force (SHARE of its pace or power). It need not have
          been all-out: whoever held it can hold at least that. Its heart rate must have been that of hard work, or the
          speed or power is what is wrong
  lower   a stretch at threshold heart rate or above, slower than LOWER of the threshold: at that heart rate it should
          have been at threshold pace at least. Taken as it was held, not as a share of it, so a threshold workout, held at
          threshold, never says the threshold is lower. Not when another effort shows more
  heart rate  the last 20 minutes of a hard, even 30, as in Friel's field test, above the one in force. Never lower: an
          effort that wasn't all-out looks just the same
"""
from datetime import timedelta

from trainingload.domain import graded, heat, zones
from trainingload.domain.load import pace_counts

SPANS = (1200, 1800, 3600)
SHARE = {1200: 0.95, 1800: 0.97, 3600: 1.0}   # of what was held that long, the threshold: 95% of 20 minutes, all of an hour
MARGIN, LOWER, MOST = 0.015, 0.97, 0.15       # smaller is noise; more than MOST above is a measuring error
HARD_HR = 0.88            # of threshold heart rate, over the stretch, for hard work
HR_LAST_S, HR_SHARE, HR_MOST = 1200, 0.9, 1.08   # the heart rate is read over the last 20 minutes; 8% above threshold is a sensor's error
HR_MARGIN = 2             # bpm
NEAR = 0.92               # a heart rate says something about the threshold only at this share of its pace or power
EVEN, EVEN_BAND = 0.8, 0.1   # an even stretch: this share of its minutes within 10% of its average
WINDOW_DAYS = 42
RUN_MOST_MPS = 7          # faster for 20 minutes isn't running
VERSION = 1               # of what measure() returns: another one measures the stored recordings again


def _seconds(values, time):
    """Samples -> one a second, None while the recording was paused: a stretch doesn't reach across a stop."""
    out = []
    for i, v in enumerate(values):
        gap = round(time[i + 1] - time[i]) if i + 1 < len(values) else 1
        out += [v] * max(gap, 0) if gap <= zones.HOLD_S else [v] + [None] * min(gap - 1, max(SPANS))
    return out


def _sums(values):
    out, total = [0.0], 0.0
    for v in values:
        total += v or 0
        out.append(total)
    return out


def _level(speed, alt):
    """The speed on level ground that costs the same, second by second; as it was where the hills can't be right."""
    gone, out, last = _sums(speed), [], len(speed) - 1
    for i, v in enumerate(speed):
        a, b = max(0, i - graded.GRADE_S), min(last, i + graded.GRADE_S)
        far, low, high = gone[b] - gone[a], alt[a], alt[b]
        out.append(v if not v or low is None or high is None or far < graded.LEAST_M else v * graded.cost((high - low) / far))
    return out if sum(x or 0 for x in out) <= graded.HILLS_MOST * gone[-1] else speed


def _best(effort, hr):
    """{"<seconds>": [average held, heart rate over its last 20 minutes or None, share of its minutes near the average]}."""
    pre, beats, known = _sums(effort), _sums(hr), _sums([1 if v else 0 for v in hr])
    out = {}
    for d in SPANS:
        if d > len(effort):
            break
        total, a = max((pre[i + d] - pre[i], i) for i in range(len(effort) - d + 1))
        if total <= 0:
            continue
        b, held = a + d, total / d
        seen = known[b] - known[b - HR_LAST_S]
        minutes = [(pre[i + 60] - pre[i]) / 60 for i in range(a, b, 60)]
        out[str(d)] = [round(held, 3), round((beats[b] - beats[b - HR_LAST_S]) / seen, 1) if seen >= HR_SHARE * HR_LAST_S else None,
                       round(sum(abs(m - held) <= EVEN_BAND * held for m in minutes) / len(minutes), 2)]
    return out


def measure(ch):
    """{'pace': _best of the graded speed, 'power': _best of the power}, either only if there is one; or None."""
    time = ch.get('time_s')
    if not time or time[-1] - time[0] < SPANS[0]:
        return None
    get = lambda k: _seconds(ch[k], time) if any(v for v in ch.get(k) or ()) else None
    speed, power = get('speed_mps'), get('power_w')
    some = speed or power
    if not some:
        return None
    hr, out = get('hr_bpm') or [None] * len(some), {}
    if speed:
        out['pace'] = _best(_level(speed, get('altitude_m') or [None] * len(speed)), hr)
        if any(v[0] > RUN_MOST_MPS for v in out['pace'].values()):
            del out['pace']
    if power:
        out['power'] = _best(power, hr)
    return {k: v for k, v in out.items() if v} or None


def _since(series, as_of):
    """(the value in force, its basis, efforts after this day count) of a threshold, or None where a hint has no place: none is known,
    or it is estimated from the efforts already."""
    value, basis, entry = series.on(as_of)
    if not value or basis not in ('config', 'source'):
        return None
    return value, basis, max(entry.start, as_of - timedelta(days=WINDOW_DAYS))


def _stretches(e, kind):
    """[(seconds, held, heart rate, evenness)] of an effort: speeds in m/s, or power on the scale its meter is calibrated to."""
    k = (e['a'].get('_calibrated') or 1) if kind == 'power' else 1
    return [(int(d), v * k, hr, even) for d, (v, hr, even) in ((e['found'] or {}).get(kind) or {}).items()]


def _effort_hint(field, now, efforts, kind, lthr):
    """The one suggestion for a threshold pace or power: dict(field, value, was, basis, higher, e, s, held, hr), or None."""
    value, basis, since = now
    mine = 1000 / value if kind == 'pace' else value
    sure = [(e, d, v, hr, even) for e in efforts if e['date'] > since for d, v, hr, even in _stretches(e, kind)
            if hr and HARD_HR * lthr <= hr <= HR_MOST * lthr and v * SHARE[d] <= (1 + MOST) * mine]
    if not sure:
        return None
    say = lambda x, held, higher: dict(field=field, value=round(1000 / held) if kind == 'pace' else round(held), was=value, basis=basis, higher=higher,
                                       e=x[0], s=x[1], held=x[2], hr=x[3])
    top = max(sure, key=lambda x: x[2] * SHARE[x[1]])
    if top[2] * SHARE[top[1]] >= (1 + MARGIN) * mine:
        return say(top, top[2] * SHARE[top[1]], True)
    slow = [x for x in sure if x[3] >= lthr and x[4] >= EVEN and not _hot(x[0])]
    best = max(slow, key=lambda x: x[2], default=None)
    if best and best[2] < LOWER * mine and top[2] <= best[2] / LOWER:   # nothing recent was held clearly faster
        return say(best, best[2], False)
    return None


def _hot(e):
    return (e['a'].get('avg_temp_c') or 0) >= heat.WARM_C


def _hr_hint(field, now, efforts, kind, threshold):
    """A higher threshold heart rate, from the hard, even 30 minutes with the highest; or None."""
    value, basis, since = now
    if not threshold:
        return None
    mine = 1000 / threshold if kind == 'pace' else threshold
    got = [(hr, e, v) for e in efforts if e['date'] > since and not _hot(e) for d, v, hr, even in _stretches(e, kind)
           if d == 1800 and hr and even >= EVEN and v >= NEAR * mine and value + HR_MARGIN <= hr <= HR_MOST * value]
    if not got:
        return None
    hr, e, v = max(got, key=lambda x: (x[0], x[1]['date']))
    return dict(field=field, value=round(hr), was=value, basis=basis, higher=True, e=e, s=HR_LAST_S, held=v, hr=hr)


def find(series, efforts, as_of):
    """The suggestions, one for each session that gives any: [dict(id, date, sport, uid, name, hints=[dict(field, value, was, basis,
    higher, s, held, hr)])], the latest first. series: thresholds.build's; efforts: [dict(date, sport 'run' or 'bike', a: the
    activity, found: measure()'s)]."""
    at = lambda f: series[f].on(as_of)[0]
    runs = [e for e in efforts if e['sport'] == 'run' and e['a'].get('sport') != 'treadmill_run' and pace_counts(e['a'])]   # a belt's speed is anyone's guess
    rides = [e for e in efforts if e['sport'] == 'bike']
    run_lthr = 'run_lthr' if at('run_lthr') else 'lthr'
    got = []
    for field, es, kind, lthr in (('run_threshold_pace', runs, 'pace', run_lthr), ('ftp_w', rides, 'power', 'lthr')):
        now, beats = _since(series[field], as_of), _since(series[lthr], as_of)
        if now and at(lthr):
            got.append(_effort_hint(field, now, es, kind, at(lthr)))
        if beats and (field == 'ftp_w' or lthr == 'run_lthr'):
            got.append(_hr_hint(lthr, beats, es, kind, at(field)))
    out: dict = {}
    for h in filter(None, got):
        e = h.pop('e')
        key = f"threshold:{e['sport']}:{e['date']}"
        row = out.setdefault(key, dict(id=key, date=str(e['date']), sport=e['sport'], uid=e['a']['uid'], name=e['a'].get('name') or '', hints=[]))
        row['hints'].append(dict(h, held=round(h['held'], 3), hr=round(h['hr'])))
    return sorted(out.values(), key=lambda r: r['id'].rsplit(':', 1)[1], reverse=True)
