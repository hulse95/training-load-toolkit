"""Move a file in time (a watch with the wrong date), or change only the time zone it says it was in.

Every date_time field moves: each message's timestamp, start times, time_created and the local time. A
compressed-timestamp message keeps its place: its 5-bit offset is worked out again from the moved time, which
decodes the same as long as it is within 32 seconds of the last full timestamp, as it was before."""
import re
from dataclasses import replace
from datetime import datetime, timezone

from trainingload.fittools import edit, profile as P
from trainingload.fittools.model import Message
from trainingload.platform import fit
from trainingload.platform.errors import DataError

UNITS = {'d': 86400, 'h': 3600, 'm': 60, 's': 1}


def seconds(text):
    """'1h30m', '-90s', '2d', '+3600' -> seconds."""
    t = str(text).strip().replace(' ', '')
    sign = -1 if t.startswith('-') else 1
    t = t.lstrip('+-')
    if t.isdigit():
        return sign * int(t)
    parts = re.findall(r'(\d+)([dhms])', t)
    if not parts or ''.join(n + u for n, u in parts) != t:
        raise DataError(f'A time to move by is like 1h30m, -90s or 2d; got {text!r}.')
    return sign * sum(int(n) * UNITS[u] for n, u in parts)


def to_start(f, when):
    """Seconds to move by so that the first session (or record) starts at when (ISO, with a UTC offset or UTC)."""
    try:
        target = datetime.fromisoformat(when)
    except ValueError:
        raise DataError(f'--start is a date and time such as 2026-12-18T07:30 or 2026-12-18T07:30+01:00; got {when!r}.') from None
    target = target if target.tzinfo else target.replace(tzinfo=timezone.utc)
    start = start_of(f)
    if start is None:
        raise DataError('The file has no start time to move from.')
    return int((target - fit.to_datetime(start)).total_seconds())


def start_of(f):
    s = f.first(P.SESSION)
    if s is not None and s.get('start_time') is not None:
        return s.get('start_time')
    return next((m.timestamp for m in f.messages(P.RECORD) if m.timestamp is not None), None)


def offset(text):
    """'+01:00', '-5', '+5:30', 'UTC' -> seconds east of UTC."""
    t = str(text).strip().upper()
    if t in ('UTC', 'Z', '0'):
        return 0
    m = re.fullmatch(r'([+-])(\d{1,2})(?::?(\d{2}))?', t)
    if not m or int(m.group(2)) > 14:
        raise DataError(f'A UTC offset is like +01:00, -05:00 or +5:30; got {text!r}.')
    return (1 if m.group(1) == '+' else -1) * (int(m.group(2)) * 3600 + int(m.group(3) or 0) * 60)


def dates(m):
    """The field numbers of m that hold a date and time (its timestamp, a start time...)."""
    return [n for n, _, _ in m.definition.fields if n == P.TIMESTAMP or (m.num, n) in P.DATE_TIMES]


def move(f, by):
    if not by:
        return edit.Edited(f, ['nothing to move: the shift is 0 seconds'])
    moved = 0

    def one(m):
        nonlocal moved
        nums = dates(m)
        raw = m.raw()
        values = {n: raw[n] + by for n in nums if isinstance(raw.get(n), int)}
        new = edit.with_values(m, values) if values else m
        if m.compressed and m.timestamp is not None:   # the time is in the header, not a field
            ts = m.timestamp + by
            new = replace(new, header=(m.header & 0xE0) | (ts & 0x1F), timestamp=ts)
        moved += new is not m
        return new
    out = edit.update(f, one)
    _check(out, f)
    start = start_of(out)
    return edit.Edited(out, [f'moved by {_say(by)}: {moved} message(s); it now starts {_iso(start)}'])


def _check(out, f):
    if any(isinstance(m, Message) and m.timestamp is not None and m.timestamp < 0 for m in out.messages()):
        raise DataError('That would move the file to before 1990, when FIT time begins.')


def time_zone(f, seconds_east):
    acts = list(f.messages(P.ACTIVITY))
    if not acts:
        return edit.Edited(f, [], ['The file has no activity message, which is where the time zone is kept: nothing changed.'])
    out = edit.widen(f, P.ACTIVITY, [edit.spec(P.ACTIVITY, 5)])
    out = edit.update(out, lambda m: edit.with_values(m, {5: m.timestamp + seconds_east})
                      if m.num == P.ACTIVITY and m.timestamp is not None else m)
    sign = '+' if seconds_east >= 0 else '-'
    hhmm = f'{abs(seconds_east) // 3600:02d}:{abs(seconds_east) // 60 % 60:02d}'
    return edit.Edited(out, [f'time zone: UTC{sign}{hhmm} in {len(acts)} activity message(s); the times themselves are unchanged'])


def _say(s):
    sign, s = ('-' if s < 0 else '+'), abs(s)
    return sign + ' '.join(f'{v}{u}' for v, u in ((s // 86400, 'd'), (s // 3600 % 24, 'h'), (s // 60 % 60, 'm'), (s % 60, 's')) if v) or '0s'


def _iso(ts):
    return fit.to_datetime(ts).isoformat() if ts is not None and fit.is_absolute(ts) else f'at device time {ts}'

