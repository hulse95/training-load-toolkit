"""What the edits that change a file's structure share (phase 3): where a time or distance falls, laps and sessions
built again from their records, and messages added in a layout that is in force where they go. Pure."""
import bisect, re
from dataclasses import replace
from datetime import datetime, timezone

from trainingload.fittools import edit, profile as P, summary
from trainingload.fittools.edits import shift
from trainingload.fittools.model import Definition, Message
from trainingload.platform import fit
from trainingload.platform.errors import DataError

PAUSE_S = 10    # a gap between records longer than this is a pause: timer time stops
NEW_LOCAL = 15  # the local type a new layout is defined in (the one in force there is defined again after it)
EVENT_TIMER, EVENT_LAP, EVENT_SESSION, EVENT_ACTIVITY = 0, 9, 8, 26
START, STOP, STOP_ALL = 0, 1, 4
TRIGGERS = dict(manual=0, time=1, distance=2, session_end=7)


# ---------------------------------------------------------------- where
def records(f):
    """[(timestamp, distance or None, message)] of the records with a time, in file order."""
    return [(m.timestamp, m.get('distance'), m) for m in f.messages(P.RECORD) if m.timestamp is not None]


def point(f, text, recs=None):
    """A place in the file as a timestamp: '+10m' (after the start), '-5m' (before the end), '12.5km' or '3mi' of
    distance, or a date and time (ISO; UTC without an offset). A bare '10m' is refused: minutes or metres?"""
    recs = recs if recs is not None else records(f)
    if not recs:
        raise DataError('The file has no records with a time.')
    t = str(text).strip()
    if re.fullmatch(r'\d+(?:\.\d+)?\s*m', t):
        raise DataError(f'Is {t} minutes or metres? +{t} is that long after the start; a distance is in km or mi '
                        '(0.8km).')
    m = re.fullmatch(r'(\d+(?:\.\d+)?)\s*(km|mi)', t)
    if m:
        metres = float(m.group(1)) * (1000 if m.group(2) == 'km' else 1609.344)
        at = next((ts for ts, d, _ in recs if d is not None and d - (recs[0][1] or 0) >= metres), None)
        if at is None:
            raise DataError(f'The file covers less than {t}, or has no distance.')
        return at
    if t[:1] in '+-' and not re.match(r'[+-]\d{2}:\d{2}$', t):
        s = shift.seconds(t[1:])   # the same "1h30m" as tl fit shift
        return recs[0][0] + s if t[0] == '+' else recs[-1][0] - s
    try:
        when = datetime.fromisoformat(t)
    except ValueError:
        raise DataError(f'A place in the file is like +10m, -5m, 12.5km or 2026-12-18T07:30; got {text!r}.') from None
    when = when if when.tzinfo else when.replace(tzinfo=timezone.utc)
    return int((when - fit.FIT_EPOCH).total_seconds())


# ---------------------------------------------------------------- totals
def totals(m, recs, start, end, pauses=None):
    """{field number: raw value} for a lap or session that runs from start to end over recs: its times and
    distance. Timer time follows the device: if it had no pauses, it is the elapsed time; otherwise pauses are gaps
    of more than PAUSE_S between records. pauses True or False says instead (an edit made pauses, or filled them)."""
    elapsed = max(0, end - start)
    had_pauses = pauses if pauses is not None else \
        (m.get('total_elapsed_time') or 0) - (m.get('total_timer_time') or 0) > 1
    timer = elapsed
    if had_pauses:
        ts = [t for t, _, _ in recs]
        timer = sum(b - a for a, b in zip(ts, ts[1:]) if b - a <= PAUSE_S)
    d = [x for _, x, _ in recs if x is not None]
    n = m.num
    out = {2: start, P.TIMESTAMP: end, 7: edit.to_raw(n, 7, elapsed), 8: edit.to_raw(n, 8, timer)}
    out[9] = edit.to_raw(n, 9, d[-1] - d[0]) if len(d) > 1 else None
    # speed from what is left: a drive home cut off takes its 90 km/h with it
    speeds = [x for x in ((r[2].get('enhanced_speed') if r[2].get('enhanced_speed') is not None else r[2].get('speed'))
                          for r in recs) if x is not None]
    avg = (d[-1] - d[0]) / timer if len(d) > 1 and timer > 0 else None
    top = max(speeds) if speeds else None
    for field, v in zip(SPEED.get(n, ()), (avg, top, avg, top)):
        if v is not None:   # records without speed: the device's own maximum stays
            out[field] = edit.to_raw(n, field, v)
    return out


def _timer(m):
    t = m.get('total_timer_time')
    return t if t is not None else m.get('total_elapsed_time')


SPEED = {P.SESSION: (14, 15, 124, 125), P.LAP: (13, 14, 110, 111)}   # avg, max (and their enhanced fields)


def rebuild(f, msg, recs, start, end, scale_calories=None, pauses=None):
    """msg (a lap or session) with its times, distance and every summary worked out again from recs."""
    return rebuild_many(f, [(msg, recs, start, end, scale_calories, pauses)])


def rebuild_many(f, jobs):
    """rebuild for several laps and sessions at once: [(msg, recs, start, end, scale_calories, pauses)]. One pass
    over the file for their totals and one for their summaries, however many laps there are."""
    new, timer = {}, {}
    for msg, recs, start, end, scale_calories, pauses in jobs:
        values = totals(msg, recs, start, end, pauses)
        if scale_calories is not None and msg.get('total_calories') is not None:
            values[11] = int(round(msg.get('total_calories') * scale_calories))
        new[id(msg)] = edit.with_values(msg, values)
        timer[id(new[id(msg)])] = _timer(msg)   # before: TSS follows the time too
    if not new:
        return f
    out = edit.update(f, lambda m: new.get(id(m), m))
    mine = {id(m) for m in new.values()}
    out, _ = summary.recompute(out, list(summary.RECORD_FIELD), only=lambda m: id(m) in mine,
                               timer_before=lambda m: timer.get(id(m)))
    return out


end_of = summary.end_of


def between(recs, start, end):
    """The records from start to end (inclusive) of records(f), in file order. A binary search where they are in
    time order, as they nearly always are; a plain look at each where a clock went backwards."""
    ts = [r[0] for r in recs]
    if all(a <= b for a, b in zip(ts, ts[1:])):
        return recs[bisect.bisect_left(ts, start):bisect.bisect_right(ts, end)]
    return [r for r in recs if start <= r[0] <= end]


def partition(f, keep=()):
    """The laps made to tile the session: each starts where the one before ended (the first where the session
    starts) and runs on to where the next one starts if that is later, the last ends where the session does, and
    their elapsed time and distance follow from those edges, so they add up to it. The last lap takes what is left of the session's distance (a device's own total can differ
    from its records'). Their summaries are worked out again for the edges that moved. keep: laps whose values
    stay as they are (none, usually)."""
    session = f.first(P.SESSION)
    laps = list(f.messages(P.LAP))
    recs = records(f)
    if session is None or not laps or not recs:
        return f
    s_start = session.get('start_time') if session.get('start_time') is not None else recs[0][0]
    s_end = end_of(session) or recs[-1][0]
    marks = sorted((t, d) for t, d, _ in recs if d is not None)
    times = [t for t, _ in marks]

    def at(t):   # the distance covered by t: the last record at or before it
        k = bisect.bisect_right(times, t)
        return marks[k - 1][1] if k else (marks[0][1] if marks else None)
    new, start, so_far = {}, s_start, 0.0
    for n, lap in enumerate(laps):
        start = min(start, s_end)   # no lap starts after the session ends
        last = n == len(laps) - 1
        own_next = laps[n + 1].get('start_time') if not last else None
        end = end_of(lap) or start
        if own_next is not None and own_next > end:
            end = own_next   # a pause before the next lap is in this one, as a device counts it
        end = s_end if last else min(max(end, start), s_end)
        d = None
        if marks:
            d = at(end) - at(start) if n else at(end) - (at(s_start) if s_start > times[0] else marks[0][1])
            total = session.get('total_distance')
            if last and total is not None and total - so_far >= 0:
                d = total - so_far
            so_far += d
        values = {2: start, P.TIMESTAMP: end, 7: edit.to_raw(P.LAP, 7, end - start),
                  9: edit.to_raw(P.LAP, 9, d) if d is not None else lap.raw().get(9)}
        timer = lap.get('total_timer_time')
        if timer is not None and timer > end - start:
            values[8] = edit.to_raw(P.LAP, 8, end - start)
        new[id(lap)] = edit.with_values(lap, values)
        start = end
    out = edit.update(f, lambda m: new.get(id(m), m))
    mine = {id(m) for m in new.values()}
    out, _ = summary.recompute(out, list(summary.RECORD_FIELD), only=lambda m: id(m) in mine)
    return out


def finish_activity(f):
    """The activity message after the session changed: its time, timer time and session count, in the same time
    zone as before."""
    sessions = list(f.messages(P.SESSION))
    if not sessions:
        return f
    end, timer = end_of(sessions[-1]), sum(s.get('total_timer_time') or 0 for s in sessions)

    def one(m):
        if m.num != P.ACTIVITY or end is None:
            return m
        v = m.values()
        zone = v['local_timestamp'] - m.timestamp if v.get('local_timestamp') is not None and m.timestamp else None
        values = {P.TIMESTAMP: end, 0: edit.to_raw(P.ACTIVITY, 0, timer), 1: len(sessions)}
        if zone is not None:
            values[5] = end + zone
        return edit.with_values(m, values)
    return edit.update(f, one)


def duration(s):
    s = int(s)
    return f'{s // 3600}:{s // 60 % 60:02d}:{s % 60:02d}'


def when(ts):
    return fit.to_datetime(ts).strftime('%Y-%m-%d %H:%M:%S UTC') if ts is not None and fit.is_absolute(ts) else f'+{ts}s'


# ---------------------------------------------------------------- items
def items(f):
    """The one segment's items. Chained files, and files of more than one session (multisport), are refused: the
    tools that change structure work on one activity of one sport."""
    if len(f.segments) != 1:
        raise DataError('This tool works on one file at a time, and this one is several chained together.')
    if sum(1 for _ in f.messages(P.SESSION)) > 1:
        raise DataError('This file has several sessions (multisport): this tool works on one session.')
    return f.segments[0].items


def with_items(f, new_items):
    out = edit.copy(f)
    out.segments[0].items = list(new_items)
    return out


def settle(f):
    """A file whose messages may have been dropped, added or moved, made sound again: each message is preceded by
    its own layout wherever another one is in force for its local type, and a compressed timestamp that can no
    longer be told from the message before it (its base was dropped, or is 32 s or more back) is written in full.
    A file nothing was done to comes back as it was."""
    full: dict[Definition, Definition] = {}
    out = edit.copy(f)
    for seg in out.segments:
        in_force, last, new = {}, None, []
        for i in seg.items:
            if isinstance(i, Definition):
                new.append(i)
                in_force[i.local] = i
                continue
            if i.compressed:
                if last is not None and i.timestamp is not None and 0 <= i.timestamp - last < 32:
                    i = replace(i, header=(i.header & 0xE0) | (i.timestamp & 0x1F))
                else:
                    i = _in_full(i, full)
            if in_force.get(i.definition.local) is not i.definition:
                new.append(i.definition)
                in_force[i.definition.local] = i.definition
            new.append(i)
            if i.timestamp is not None:   # the base of the next compressed timestamp, as the decoder takes it
                last = i.timestamp
        seg.items = new
    return out


def _in_full(m, full):
    """A compressed-timestamp message as an ordinary one: its layout with a timestamp field first."""
    d = m.definition
    if d not in full:
        full[d] = Definition(header=0x40 | (0x20 if d.dev_fields else 0) | NEW_LOCAL, arch=d.arch,
                             global_num=d.global_num, fields=((P.TIMESTAMP, 4, 0x86),) + d.fields,
                             dev_fields=d.dev_fields)
    nd = full[d]
    ts = edit._pack_field(m.timestamp, 4, 0x86, nd.endian)
    return Message(header=NEW_LOCAL, definition=nd, payload=ts + m.payload, timestamp=m.timestamp)


def layout(gnum, fields, local=NEW_LOCAL):
    return Definition(header=0x40 | local, arch=0, global_num=gnum, fields=tuple(tuple(x) for x in fields))


def message(definition, values):
    m = Message(header=definition.local, definition=definition, payload=edit.pack(definition, values))
    return replace(m, timestamp=values.get(P.TIMESTAMP))


def renumber_laps(f):
    """Laps numbered 0, 1, 2... in file order (message_index), and each session's lap count and first lap."""
    n = 0

    def one(m):
        nonlocal n
        if m.num == P.LAP:
            m, n = edit.with_values(m, {254: n}), n + 1
        return m
    out = edit.update(f, one)
    return edit.update(out, lambda m: edit.with_values(m, {25: 0, 26: n}) if m.num == P.SESSION else m)
