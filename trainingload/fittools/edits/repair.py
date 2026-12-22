"""Make a damaged recording whole again (fitfiletools' Corrupt Time Fixer, and more): what the decoder could read
is kept, a clock that jumped (to 1989, to the year 2000, a day out) is put back in step, and a lap, session or
activity the device never wrote (it stopped before saving) is built from the records. Writing the file again gives
it a new header, size and checksum. What was cut off the end can't come back."""
from dataclasses import replace

from trainingload.fittools import edit, profile as P, structure as S, validate
from trainingload.fittools.edits import laps, shift
from trainingload.fittools.model import Message
from trainingload.platform import fit as fit_mod
from trainingload.platform.errors import DataError

JUMP_S = validate.JUMP_S   # a step between records longer than this, or backwards, is the clock and not the ride

SESSION_FIELDS = [(P.TIMESTAMP, 4, 0x86), (254, 2, 0x84), (0, 1, 0x00), (1, 1, 0x00), (2, 4, 0x86), (5, 1, 0x00),
                  (6, 1, 0x00), (7, 4, 0x86), (8, 4, 0x86), (9, 4, 0x86), (25, 2, 0x84), (26, 2, 0x84),
                  (28, 1, 0x00), (11, 2, 0x84),
                  # the summaries summary.recompute fills: heart rate, cadence, power (NP, TSS, IF, work), climbing
                  (16, 1, 0x02), (17, 1, 0x02), (18, 1, 0x02), (19, 1, 0x02), (20, 2, 0x84), (21, 2, 0x84),
                  (34, 2, 0x84), (35, 2, 0x84), (36, 2, 0x84), (48, 4, 0x86), (22, 2, 0x84), (23, 2, 0x84)]
ACTIVITY_FIELDS = [(P.TIMESTAMP, 4, 0x86), (0, 4, 0x86), (1, 2, 0x84), (2, 1, 0x00), (3, 1, 0x00), (4, 1, 0x00)]


def repair(f):
    if len(f.segments) != 1:
        raise DataError('This file is several chained together: repair works on one recording.')
    if not S.records(f):
        raise DataError('Nothing can be repaired: the file has no records with a time.')
    changes = [f'read as far as it goes: {why}' for code, why in f.problems
               if code in ('truncated', 'partial_message', 'never_closed', 'crc', 'header_crc', 'undefined_local',
                           'bad_definition', 'bad_timestamp')]
    f, moved = _clock(f)
    if moved:
        changes.append(moved)
    f, built = _missing(f)
    changes += built
    out = S.settle(f)
    out.problems = []
    if f.trailer:
        out.trailer = b''
        changes.append(f'{len(f.trailer)} byte(s) after the end that were not FIT taken off')
    if not changes:
        return edit.Edited(out, ['nothing to repair: the file reads whole, and its clock and summaries are in order'])
    return edit.Edited(out, changes + ['written again with a new header, size and checksum'])


# ---------------------------------------------------------------- the clock
def _clock(f):
    """The runs of records between clock jumps put back in step with one of them: the first on a real date (a
    device's own count from power-on, before it had the time, never wins over the date the ride happened). The
    runs after it carry on one record interval after the one before; the runs before it end one interval before
    the one after. Every date and time field moves with its run, not only the timestamp."""
    items = S.items(f)
    step = _step(f)
    runs, which, last = [], [], None   # runs: [first, last, records]; which: each item's run
    for i in items:
        if isinstance(i, Message) and i.num == P.RECORD and i.timestamp is not None:
            t = i.timestamp
            if last is None or not 0 <= t - last <= JUMP_S:
                runs.append([t, t, 0])
            runs[-1][1:] = [t, runs[-1][2] + 1]
            last = t
        which.append(max(len(runs) - 1, 0))
    if len(runs) < 2:
        return f, None
    anchor = next((k for k, r in enumerate(runs) if fit_mod.is_absolute(r[0])), 0)
    by = [0] * len(runs)
    for k in range(anchor + 1, len(runs)):
        by[k] = runs[k - 1][1] + by[k - 1] + step - runs[k][0]
    for k in range(anchor - 1, -1, -1):
        by[k] = runs[k + 1][0] + by[k + 1] - step - runs[k][1]
    out = [_moved(i, by[k]) if by[k] and isinstance(i, Message) else i for i, k in zip(items, which)]
    return S.with_items(f, out), (f'the clock jumped {len(runs) - 1} time(s): the records were put back in step '
                                  'with the first stretch on a real date')


def _step(f):
    ts = sorted(t for t, _, _ in S.records(f))
    steps = sorted(b - a for a, b in zip(ts, ts[1:]) if 0 < b - a <= 60)
    return steps[len(steps) // 2] if steps else 1


def _moved(m, by):
    raw = m.raw()
    new = edit.with_values(m, {n: raw[n] + by for n in shift.dates(m) if isinstance(raw.get(n), int)})
    if m.compressed and m.timestamp is not None:   # settle writes the header
        new = replace(new, timestamp=m.timestamp + by)
    return new


# ---------------------------------------------------------------- what the device didn't write
def _missing(f):
    """A lap, session and activity where there are none; a summary that doesn't match its records worked out
    again."""
    recs = S.records(f)
    start, end = recs[0][0], recs[-1][0]
    sp, sub = _sport(f)
    built = []
    if f.first(P.LAP) is None:
        lap = S.message(S.layout(P.LAP, laps.LAP_FIELDS), {P.TIMESTAMP: end, 254: 0, 0: S.EVENT_LAP, 1: S.STOP, 2: start,
                                                         24: S.TRIGGERS['session_end'], 25: sp, 39: sub})
        f = _append(f, lap)
        f = S.rebuild(f, lap, recs, start, end)
        built.append('a lap built from the records')
    if f.first(P.SESSION) is None:
        session = S.message(S.layout(P.SESSION, SESSION_FIELDS), {P.TIMESTAMP: end, 254: 0, 0: S.EVENT_SESSION, 1: S.STOP,
                                                          2: start, 5: sp, 6: sub, 25: 0, 28: 1})
        f = _append(f, session)
        f = S.rebuild(f, session, recs, start, end)
        f = S.renumber_laps(f)
        built.append('a session built from the records')
    if built:
        f = S.partition(f)
    if f.first(P.ACTIVITY) is None:
        activity = S.message(S.layout(P.ACTIVITY, ACTIVITY_FIELDS), {P.TIMESTAMP: end, 1: 1, 2: 0,
                                                                     3: S.EVENT_ACTIVITY, 4: S.STOP})
        f = S.finish_activity(_append(f, activity))
        built.append('the activity message added')
    return f, built


def _append(f, m):
    """m after the last message (settle defines its layout)."""
    return S.with_items(f, S.items(f) + [m])


def _sport(f):
    """The sport the file names elsewhere (its sport message, a lap), or generic."""
    for num, a, b in ((P.SPORT_MESSAGE, 0, 1), (P.LAP, 25, 39)):
        m = f.first(num)
        if m is not None and m.raw().get(a) is not None:
            return m.raw()[a], m.raw().get(b)
    return 0, 0
