"""Fill the gaps in a recording with rest (fitfiletools' Break Remover): a record each second where the device
recorded none for longer than a few seconds (auto-pause, a stop at the lights, a dropout), with no power, cadence
or speed and the distance held. Averages then count the stop as rest, as a coach's software does with zeros
included, and the timer runs through it. Heart rate, position and the rest are left empty: they weren't measured."""
from dataclasses import replace

from trainingload.fittools import edit, profile as P, structure as S
from trainingload.fittools.model import Message
from trainingload.platform.errors import DataError

OVER_S = 5            # a gap longer than this is filled
MAX_FILL_S = 6 * 3600  # a gap longer than this is not a break but two recordings: join or cut, not fill
REST = {4: 0, 6: 0, 7: 0, 73: 0}   # cadence, speed, power, enhanced_speed: zero; distance is held


def fill(f, over=None):
    over = OVER_S if over is None else int(over)
    if over < 1:
        raise DataError('--over is the shortest gap to fill, in seconds: 1 or more.')
    items = S.items(f)
    recs = S.records(f)
    if len(recs) < 2:
        raise DataError('The file has too few records to have gaps.')
    gaps = [(a, b) for (a, _, _), (b, _, _) in zip(recs, recs[1:]) if b - a > over]
    long = [g for g in gaps if g[1] - g[0] > MAX_FILL_S]
    if long:
        raise DataError(f'A gap of {S.duration(long[0][1] - long[0][0])} is not a break: these are two recordings. '
                        'tl fit cut takes the gap out; nothing fills it.')
    if not gaps:
        return edit.Edited(f, [f'no gaps longer than {over} s: nothing to fill'])
    across = {id(m): (a, b) for (a, _, m), (b, _, _) in zip(recs, recs[1:]) if b - a > over}
    out, added = [], 0
    for i in items:
        if isinstance(i, Message) and i.num == P.EVENT and _inside_a_gap(i, gaps):
            continue   # the timer stopped and started again here: now it runs through
        out.append(i)
        if isinstance(i, Message) and id(i) in across:
            rest, (a, b) = _rest(i), across[id(i)]
            for t in range(a + 1, b):
                out.append(_at(rest, t))
                added += 1
    f2 = S.with_items(f, out)
    recs2 = S.records(f2)
    f2 = S.rebuild_many(f2, [(m, S.between(recs2, m.get('start_time'), S.end_of(m)), m.get('start_time'), S.end_of(m),
                              None, False) for m in [*f2.messages(P.LAP), *f2.messages(P.SESSION)]
                             if m.get('start_time') is not None and S.end_of(m) is not None])
    f2 = S.finish_activity(S.partition(f2))
    total = sum(b - a - 1 for a, b in gaps)
    return edit.Edited(S.settle(f2), [f'{len(gaps)} gap(s) longer than {over} s filled with {added:,} rest record(s) '
                                      f'({S.duration(total)}); the timer runs through them now'])


def _rest(m):
    """A record like m, in its layout, at rest: every field empty (developer fields too) but the distance and the
    zeros. A compressed timestamp stays compressed: settle writes its header."""
    d = m.definition
    values = {n: v for n, v in REST.items() if any(x[0] == n for x in d.fields)}
    if m.raw().get(5) is not None:
        values[5] = m.raw()[5]
    dev = b'\xff' * sum(x[1] for x in d.dev_fields)
    return Message(header=m.header, definition=d, payload=edit.pack(d, values, dev), timestamp=None)


def _at(rest, t):
    return replace(edit.with_values(rest, {P.TIMESTAMP: t}), timestamp=t)


def _inside_a_gap(m, gaps):
    """A timer stop at or after a gap's start, or a start up to its end: the pause the gap was."""
    v = m.values()
    t, kind = m.timestamp, v.get('event_type')
    if v.get('event') != S.EVENT_TIMER or t is None:
        return False
    if kind in (S.STOP, S.STOP_ALL):
        return any(a <= t < b for a, b in gaps)
    return kind == S.START and any(a < t <= b for a, b in gaps)
