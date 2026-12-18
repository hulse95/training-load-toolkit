"""What is wrong with a FIT file: its structure (sizes, checksums, messages cut short) and, for an activity file,
what Garmin's activity-file rules and the services that read it expect (one file_id first, records, laps and a
session whose totals agree, time that only moves forward). Each finding is {level, code, message}; level is
"error" (services will likely refuse it or read it wrong), "warning" or "info"."""
from trainingload.fittools import profile as P
from trainingload.fittools.model import Definition, Message
from trainingload.platform.fit import is_absolute

READ_LEVELS = {'trailing_bytes': 'warning', 'header_crc': 'warning'}   # every other problem found reading is an error
JUMP_S = 86400   # a step between records this long is a clock that jumped (Strava: "corrupted time data")


def check(f):
    out = [finding(READ_LEVELS.get(code, 'error'), code, msg) for code, msg in f.problems]
    out += _start(f)
    if _is_activity(f):
        out += _messages(f) + _times(f) + _totals(f)
    out += _developer_fields(f)
    return out


def finding(level, code, message):
    return dict(level=level, code=code, message=message)


def errors(findings):
    return [x for x in findings if x['level'] == 'error']


def _is_activity(f):
    fid = f.first(P.FILE_ID)
    return fid is None or fid.get('type') in (None, P.ACTIVITY_FILE)


def _start(f):
    first = next(f.messages(), None)
    if first is None:
        return [finding('error', 'empty', 'the file holds no messages')]
    out = []
    if first.num != P.FILE_ID:
        out.append(finding('error', 'file_id_first', f'the first message is {first.name}, not file_id'))
    fid = f.first(P.FILE_ID)
    t = fid.get('type') if fid else None
    if fid and t is None:
        out.append(finding('warning', 'file_type', 'file_id does not say what kind of file this is'))
    elif t is not None and t != P.ACTIVITY_FILE:
        out.append(finding('info', 'not_activity', f'a {P.FILE_TYPES.get(t, f"type {t}")} file, not an activity: '
                                                   'the activity checks are skipped'))
    return out


def _messages(f):
    n = {k: sum(1 for _ in f.messages(k)) for k in (P.RECORD, P.LAP, P.SESSION, P.ACTIVITY)}
    out = []
    if not n[P.RECORD]:
        out.append(finding('warning', 'no_records', 'no record messages: no samples over time'))
    if not n[P.SESSION]:
        out.append(finding('error', 'no_session', 'no session message: Garmin Connect and Strava need one'))
    if not n[P.LAP]:
        out.append(finding('warning', 'no_lap', 'no lap message: every session should have at least one'))
    if not n[P.ACTIVITY]:
        out.append(finding('warning', 'no_activity', 'no activity message (it holds the local time offset)'))
    for a in f.messages(P.ACTIVITY):
        said = a.get('num_sessions')
        if said is not None and said != n[P.SESSION]:
            out.append(finding('warning', 'num_sessions', f'the activity says {said} session(s); the file has {n[P.SESSION]}'))
    return out


def _times(f):
    ts = [m.timestamp for m in f.messages(P.RECORD) if m.timestamp is not None]
    out = []
    if ts and not all(is_absolute(t) for t in ts):
        out.append(finding('warning', 'system_time', 'some records are timed from when the device was switched on, '
                                                     'not by the date'))
    back = sum(1 for a, b in zip(ts, ts[1:]) if b < a)
    jumps = sum(1 for a, b in zip(ts, ts[1:]) if b - a > JUMP_S)
    if back:
        out.append(finding('warning', 'time_backwards', f'time goes backwards {back} time(s) between records'))
    if jumps:
        out.append(finding('error', 'time_jump', f'the clock jumps forward by more than a day {jumps} time(s): '
                                                 'Strava refuses this as corrupted time data'))
    return out


def _totals(f):
    """Laps should add up to their sessions (Garmin's activity-file rules): time to the second, distance to 1%."""
    out = []
    for key, what, tol in (('total_elapsed_time', 'elapsed time', lambda s: max(2.0, s * 0.01)),
                           ('total_distance', 'distance', lambda s: max(10.0, s * 0.01))):
        laps = [m.get(key) for m in f.messages(P.LAP)]
        sessions = [m.get(key) for m in f.messages(P.SESSION)]
        if not laps or not sessions or None in laps or None in sessions:
            continue
        lt, st = sum(laps), sum(sessions)
        if abs(lt - st) > tol(st):
            out.append(finding('warning', 'lap_totals', f'the laps add up to {lt:.0f} and the sessions to {st:.0f} '
                                                        f'({what})'))
    return out


def _developer_fields(f):
    """A developer field needs its field_description before the definition that uses it."""
    out, missing = [], set()
    for seg in f.segments:
        described = set()
        for item in seg.items:
            if isinstance(item, Message) and item.num == P.FIELD_DESCRIPTION:
                r = item.raw()
                described.add((r.get(0), r.get(1)))
            elif isinstance(item, Definition):
                missing |= {(i, n) for n, _, i in item.dev_fields if (i, n) not in described}
    if missing:
        out.append(finding('warning', 'undescribed_developer_field',
                           f'{len(missing)} developer field(s) are used without a description; apps will skip them'))
    return out
