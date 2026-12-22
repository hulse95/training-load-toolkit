"""Two or more files into one. join: one after another into one activity (a ride split by a flat battery or a
café stop saved by mistake): the gap between them is a pause, the distance carries on, every lap is kept, and the
session is built again over the whole. merge: one ride recorded on two devices: channels from the second (heart
rate from a watch, power from a bike computer) put into the first, record by record."""
import bisect

from trainingload.fittools import edit, profile as P, structure as S, summary, validate
from trainingload.fittools.model import Message
from trainingload.platform.errors import DataError

DROP_FROM_LATER = {P.FILE_ID, 49, P.SESSION, P.ACTIVITY}   # 49: file_creator. The first file's stand for the whole
MAX_GAP_S = validate.JUMP_S   # files further apart than this are two activities, not one stopped
MATCH_S = 5   # a record of the second device within this many seconds is the same moment
# channel -> [(record field, size, base type)] it is in
TAKE = {'heart_rate': [(3, 1, 0x02)], 'power': [(7, 2, 0x84)], 'cadence': [(4, 1, 0x02)],
        'gps': [(0, 4, 0x85), (1, 4, 0x85)], 'altitude': [(2, 2, 0x84), (78, 4, 0x86)], 'temperature': [(13, 1, 0x01)]}


def join(files):
    if len(files) < 2:
        raise DataError('Join needs two files or more: --with <file> for each after the first.')
    for f in files:
        S.items(f)   # one file, one session each
        if f.first(P.SESSION) is None:
            raise DataError('Each file needs a session to join: tl fit repair builds one.')
    recs = {id(f): S.records(f) for f in files}
    if not all(recs.values()):
        raise DataError('Each file needs records with a time to join.')
    files = sorted(files, key=lambda f: recs[id(f)][0][0])
    spans = [(recs[id(f)][0][0], recs[id(f)][-1][0]) for f in files]
    for (_, end), (start, _) in zip(spans, spans[1:]):
        if start <= end:
            raise DataError('The files overlap in time: for one ride recorded on two devices, use merge.')
        if start - end > MAX_GAP_S:
            raise DataError('The files are more than a day apart: they are two activities, not one that stopped.')
    warnings, out = [], [i for i in S.items(files[0]) if not _is(i, P.SESSION, P.ACTIVITY)]
    end_d = _last_distance(files[0])
    for f in files[1:]:
        f, warned = _developer_fields_agree(files[0], f)
        warnings += warned
        first_d = next((d for _, d, _ in S.records(f) if d is not None), None)
        offset = (end_d or 0) - (first_d or 0)
        for i in S.items(f):
            if _is(i, *DROP_FROM_LATER):
                continue
            if isinstance(i, Message) and i.num == P.RECORD and i.get('distance') is not None:
                if offset:
                    i = edit.with_values(i, {5: edit.to_raw(P.RECORD, 5, i.get('distance') + offset)})
                end_d = i.get('distance')
            out.append(i)
    session = files[0].first(P.SESSION)
    activity = files[0].first(P.ACTIVITY)
    out += [session] + ([activity] if activity else [])
    joined = S.with_items(files[0], out)
    recs = S.records(joined)
    sessions = [f.first(P.SESSION) for f in files]
    start = min(sessions[0].get('start_time') or recs[0][0], recs[0][0])
    joined = S.rebuild(joined, session, recs, start, max(recs[-1][0], S.end_of(sessions[-1]) or 0), pauses=True)
    # the devices' own totals, added up, where each has them: the laps they wrote add up to those
    own = {}
    for num, name in ((8, 'total_timer_time'), (9, 'total_distance'), (11, 'total_calories')):
        values = [s.get(name) for s in sessions]
        if all(v is not None for v in values):
            own[num] = edit.to_raw(P.SESSION, num, sum(values)) if num != 11 else int(sum(values))
    joined = edit.update(joined, lambda m: edit.with_values(m, own) if m.num == P.SESSION else m)
    joined = S.finish_activity(S.partition(S.renumber_laps(joined)))
    gaps = ', '.join(S.duration(b0 - a1) for (_, a1), (b0, _) in zip(spans, spans[1:]))
    return edit.Edited(S.settle(joined), [f'{len(files)} files joined into one activity: a pause of {gaps} between them; '
                                          f'{sum(1 for _ in joined.messages(P.LAP))} lap(s); the session built again'],
                       warnings)


def _is(i, *nums):
    return isinstance(i, Message) and i.num in nums


def _last_distance(f):
    return next((d for _, d, _ in reversed(S.records(f)) if d is not None), None)


def _developer_fields_agree(first, later):
    """A later file's developer fields are kept if they mean what the first file's do (same index, same fields);
    otherwise they are taken out of it, with a warning."""
    def described(f):
        return {(m.get('developer_data_index'), m.get('field_definition_number'), m.get('field_name'))
                for m in f.messages(P.FIELD_DESCRIPTION)}
    a, b = described(first), described(later)
    if not b or b <= a or not ({x[:2] for x in a} & {x[:2] for x in b}):
        return later, []
    stripped, _ = edit.drop_developer_fields(later)
    return stripped, ['A later file has developer fields numbered as the first file\'s but meaning something else: '
                      'they were taken out of it.']


def merge(base, other, take):
    """base with the channels in take from other, record by record (the nearest within MATCH_S seconds)."""
    take = list(dict.fromkeys(take))
    if not take or any(t not in TAKE for t in take):
        raise DataError(f"Say what to take from the second file: {', '.join(TAKE)}.")
    S.items(base)
    theirs = sorted(((t, m.raw()) for t, _, m in S.records(other)), key=lambda x: x[0])   # two in one second: file order
    if not theirs:
        raise DataError('The second file has no records with a time.')
    times = [t for t, _ in theirs]
    out = base
    for ch in take:
        out = edit.widen(out, P.RECORD, TAKE[ch])
    matched = 0

    def one(m):
        nonlocal matched
        if m.num != P.RECORD or m.timestamp is None:
            return m
        k = bisect.bisect_left(times, m.timestamp)
        near = min((j for j in (k - 1, k) if 0 <= j < len(times)), key=lambda j: abs(times[j] - m.timestamp))
        if abs(times[near] - m.timestamp) > MATCH_S:
            return m   # no reading of the second device then: the record keeps its own
        matched += 1
        raw = theirs[near][1]
        values = {num: raw.get(num) for ch in take for num, _, _ in TAKE[ch]}
        if 'altitude' in take:   # many devices write only enhanced_altitude (78): one height, in both fields
            a = raw.get(78) if raw.get(78) is not None else raw.get(2)   # the same scale and offset; 78 is wider
            values.update({78: a, 2: a if a is not None and a < 0xFFFF else None})
        return edit.with_values(m, values)
    out = edit.update(out, one)
    if not matched:
        raise DataError(f'No record of the second file is within {MATCH_S} s of one of this file: are they the same '
                        'ride, and are both clocks right? tl fit shift can move one.')
    have = {ch: sum(1 for m in out.messages(P.RECORD) if any(m.raw().get(n) is not None for n, _, _ in TAKE[ch]))
            for ch in take}
    out, laps = summary.recompute(out, [ch for ch in take if ch in summary.RECORD_FIELD])
    n = sum(1 for m in base.messages(P.RECORD) if m.timestamp is not None)
    changes = [f'{matched:,} of {n:,} record(s) matched a record of the second file within {MATCH_S} s (the rest '
               'keep their own); '
               + ', '.join(f"{ch.replace('_', ' ')} in {k:,}" for ch, k in have.items())
               + (f'; {laps} lap/session summaries worked out again' if laps else '')]
    warnings = [] if matched >= n * 0.8 else [f'Only {matched / n:.0%} of the records found a match: are they the same ride, '
                                              'and are both clocks right? tl fit shift can move one.']
    return edit.Edited(out, changes, warnings)
