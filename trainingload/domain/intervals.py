"""Each hard effort of a planned workout, found in the recording and measured (ADR 0078). Pure: steps and channels in,
numbers out.

Nothing marks where an effort began, and nobody starts them to the second: the warm-up runs long, a rest is stretched at a
red light. So the efforts are placed where they fit best: windows of the planned lengths, in order, with rests between
them of roughly the planned length, with the most power (or speed) above a level halfway between resting and the target.
The jump up at an effort's start counts a little too, or one cut short would be placed early, over the end of the one before.
An effort cut short is measured over its planned length, so it shows as below its target; those left out at the end add
nothing above that level, and are said not to have been done. Once all are found, more of the same are looked for around
them: whole ones, at the target or harder, with a rest between.
"""
from collections import deque

from trainingload.domain import zones

GAP_LEAST, GAP_MOST, GAP_SLACK_S = 0.4, 2.5, 120   # a rest may be this much of the planned one, and this much longer at most
CAP = 1.5                 # power or speed over this much of the target's top counts as that: a sprint isn't an effort
CELLS = 300_000           # efforts x moments looked at, at most: a long recording is searched in steps of a few seconds
TOLERANCE = 0.03          # an average this close outside its target is on it
EDGE, EDGE_S = 0.12, 30   # the jump at an effort's start (30 s before against after) counts as this much of its length
SHORT, SHORT_OVER_S = 0.15, 30   # more of an effort than this spent nearer to resting, over half a minute at a time: not all of it
CLEAR = 1.08              # efforts this much harder than what is between them stand out
REST = {'power': zones.ZONE_IF['z1'], 'speed': zones.ZONE_IF_RUN['z1'], 'hr': 0.75}   # a usual rest, as a fraction of the anchor
NO = float('-inf')        # nowhere to begin: the effort wouldn't fit
CHANNEL = {'power': 'power_w', 'speed': 'speed_mps', 'hr': 'hr_bpm'}


def efforts(sport, steps, basis, limits=None):
    """[dict(seconds, lo, hi, rest)] of the hard steps in order, or []: bounds as fractions of the anchor (None: open), rest the
    planned seconds of easier steps after it."""
    if not zones.work(zones.zone_minutes(sport, steps, limits)):
        return []
    out: list = []
    for minutes, target in _in_order(steps):
        zone, seconds = zones.zone_of(sport, target, limits), round(minutes * 60)
        if zone < zones.WORK_FROM:
            if out:
                out[-1]['rest'] += seconds
            continue
        same = isinstance(target, tuple) and basis == zones.ANCHOR.get(sport)   # % of FTP says nothing about heart rate
        lo, hi = target if same else zones.bounds(sport, basis, limits)[zone]   # zone_of is z3 or above here: lo is never open
        if lo == float('inf'):   # a zone this method doesn't have: the one below, open above
            lo, hi = zones.bounds(sport, basis, limits)['z5'][0], None
        out.append(dict(seconds=seconds, lo=lo, hi=hi, rest=0))
    return [e for e in out if e['seconds'] > 0]


def _in_order(steps):
    for s in steps:
        if s[0] == 'repeat':
            for _ in range(s[1]):
                yield from _in_order(s[2])
        elif s[0] != 'exercise':
            yield s[0], s[1]


def place(signal, wanted):
    """The start (in seconds) of each wanted effort in a one-a-second signal, None for those left out at the end; or None
    where not even the first fits. Each effort's `level` is taken off what its window adds up to."""
    grid = max(1, -(-len(signal) * len(wanted) // CELLS))
    total = [0.0]
    for i in range(0, len(signal), grid):
        total.append(total[-1] + sum(signal[i:i + grid]))
    n = len(total) - 1
    best: list = []
    back: list = []
    ends: list = []
    for k, e in enumerate(wanted):
        size = max(1, round(e['seconds'] / grid))
        off = e['level'] * size * grid
        near = max(1, min(size, round(EDGE_S / grid)))
        here = [total[t + size] - total[t] - off + EDGE * size * _jump(total, t, near) if t + size <= n else NO for t in range(n)]
        if k:
            before = wanted[k - 1]
            length = max(1, round(before['seconds'] / grid))
            least = length + int(GAP_LEAST * before['rest'] / grid)
            most = length + int((GAP_MOST * before['rest'] + GAP_SLACK_S) / grid)
            here, came = _after(best, here, least, most)
            back.append(came)
        best = here
        top = max(best, default=NO)
        if top == NO:
            break
        ends.append((top, best.index(top)))
    if not ends:
        return None
    last = max(range(len(ends)), key=lambda k: ends[k][0])
    at = [ends[last][1]]
    for came in reversed(back[:last]):
        at.append(came[at[-1]])
    return [t * grid for t in reversed(at)] + [None] * (len(wanted) - 1 - last)


def _jump(total, t, near):
    """How much more the `near` moments from t add up to than those before it, per moment (0 at the very start)."""
    if t < near or t + near >= len(total):
        return 0
    return (total[t + near] - 2 * total[t] + total[t - near]) / near


def _after(best, here, least, most):
    """The best total of the efforts so far with the next at each moment, and where the one before it then began: the
    highest of `best` between `most` and `least` earlier (a sliding maximum)."""
    out, came = [NO] * len(here), [0] * len(here)
    window: deque = deque()
    for t, own in enumerate(here):
        new = t - least
        if new >= 0 and best[new] > NO:
            while window and best[window[-1]] <= best[new]:
                window.pop()
            window.append(new)
        while window and window[0] < t - most:
            window.popleft()
        if own > NO and window:
            out[t], came[t] = best[window[0]] + own, window[0]
    return out, came


def extras(signal, wanted, starts):
    """[(effort, start)] of those done beyond the planned, each like the planned one beside it: before the first, between two
    or after the last, about a planned rest away, whole and not under its target. What is between them must be easier, or one
    effort that ran long would count as two."""
    rests = [e['rest'] for e in wanted[:-1]] or [min(wanted[0]['rest'], wanted[0]['seconds'])]
    least, most = round(GAP_LEAST * min(rests)), round(GAP_MOST * max(rests) + GAP_SLACK_S)
    total = [0.0]
    for v in signal:
        total.append(total[-1] + v)
    mean = lambda a, b: (total[b] - total[a]) / max(1, b - a)
    placed, new = sorted(zip(starts, wanted), key=lambda x: x[0]), []
    k = 0   # the gap looked at: before placed[k], or after the last
    while k <= len(placed):
        before, after = placed[k - 1] if k else None, placed[k] if k < len(placed) else None
        e = placed[max(0, k - 1)][1]
        size, near = e['seconds'], max(1, min(e['seconds'], EDGE_S))
        end = before[0] + before[1]['seconds'] if before else None
        first = max(0, placed[0][0] - most - size) if end is None else end + least
        last = min(len(signal) - size, after[0] - least - size if after else end + most)
        at = max(range(first, last + 1), key=lambda t: total[t + size] - total[t] + EDGE * size * _jump(total, t, near), default=None)
        k += 1
        if at is None:
            continue
        avg = mean(at, at + size)
        eased = all(b <= a or avg >= CLEAR * mean(a, b) for a, b in ([(end, at)] if before else []) + ([(at + size, after[0])] if after else []))
        if eased and avg >= e['lo_abs'] * (1 - TOLERANCE) and not _short(signal[at:at + size], e['level']):
            placed.insert(k - 1, (at, e))
            new.append((e, at))
            k -= 1   # and the gap before it again
    return new


def _short(part, level):
    """Whether too much of an effort was spent nearer to resting: stopped early, or broken up."""
    return sum(v < level for v in zones.smooth(part, SHORT_OVER_S)) > SHORT * len(part)


def measure(sport, steps, channels, basis, anchor, limits=None):
    """dict(basis, anchor, clear, extra, efforts) of a planned workout in a recording's channels, or None without hard steps, that
    channel, or room for them. Each effort: at (seconds in, pauses left out), seconds, lo and hi (the target in the basis's unit), avg, hr,
    in_s (seconds at the target or harder) and result: under, on, over, short (stopped early or broken up), or missed
    (left out; nothing else then). clear: whether they stand out from the rest. extra: how many of them are beyond the
    planned (looked for only when all of those were found and stand out)."""
    wanted, time = efforts(sport, steps, basis, limits), channels.get('time_s')
    raw = channels.get(CHANNEL[basis])
    if not wanted or not raw or not any(raw) or not anchor:
        return None
    values = [v or 0 for v in zones.per_second(raw, time)]
    if basis != 'hr':
        values = zones.smooth(values, zones.SMOOTH_S)
    beats = zones.per_second(channels['hr_bpm'], time) if any(channels.get('hr_bpm') or ()) else []
    top = anchor * CAP * max(e['hi'] or e['lo'] for e in wanted)
    wanted = [dict(e, level=anchor * (REST[basis] + e['lo']) / 2, lo_abs=e['lo'] * anchor) for e in wanted]
    signal = [min(v, top) for v in values]
    starts = place(signal, wanted)
    if starts is None:
        return None

    def one(e, at):
        lo, hi = e['lo'] * anchor, e['hi'] * anchor if e['hi'] else None
        if at is None:
            return dict(at=None, seconds=e['seconds'], lo=round(lo, 3), hi=round(hi, 3) if hi else None, avg=None, hr=None, in_s=0,
                        result='missed')
        part = values[at:at + e['seconds']]
        avg, heart = sum(part) / len(part), [b for b in beats[at:at + e['seconds']] if b]
        return dict(at=at, seconds=e['seconds'], lo=round(lo, 3), hi=round(hi, 3) if hi else None, avg=round(avg, 3),
                    hr=round(sum(heart) / len(heart)) if heart else None, in_s=sum(v >= lo for v in part),
                    result='short' if _short(part, e['level']) else 'under' if avg < lo * (1 - TOLERANCE)
                    else 'over' if hi and avg > hi * (1 + TOLERANCE) else 'on')

    out = [one(e, at) for e, at in zip(wanted, starts)]
    did = [e for e in out if e['at'] is not None]
    between = [v for a, b in zip(did, did[1:]) for v in values[a['at'] + a['seconds']:b['at']]]
    rest = between or values[:did[0]['at']] + values[did[-1]['at'] + did[-1]['seconds']:]
    hard = sum(e['avg'] * e['seconds'] for e in did) / sum(e['seconds'] for e in did)
    clear = not rest or hard >= CLEAR * sum(rest) / len(rest)
    more = [one(e, at) for e, at in extras(signal, wanted, starts)] if clear and len(did) == len(out) else []
    if more:
        out = sorted(out + more, key=lambda e: e['at'])
    return dict(basis=basis, anchor=anchor, clear=clear, extra=len(more), efforts=out)
