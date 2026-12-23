"""Events from the athlete's own calendar: which one is which between fetches, what has changed since one was chosen, and
the days the chosen ones mark (ADR 0076). Pure.

An event has a key that never changes while it is the same event, whatever happens to its time, title or calendar:
  cal-1a2b3c4d5e6f              an event, or a whole repeating series
  cal-1a2b3c4d5e6f/2027-01-14   one date of a series: the date the series gave it, even if it has moved since
It is made from the event's iCalendar UID, the same in every calendar that holds it.

An event as fetched: dict(key, title, start, end, all_day, free, kind, calendars). start and end are dates (all day; end
is the last day) or moments in UTC, 2027-01-14T18:00Z.

A choice (one row of calendar_choices.csv): dict(key, title, choice, when, dates, max_h, sport, slots, event_id, calendar).
  when    the event's times when it was chosen, 'start/end' each: what a later fetch is compared with
  dates   the days it marks: [first, last] each
"""
import hashlib, re
from datetime import date, datetime, timedelta, timezone

CHOICES = ('off', 'limit', 'trip', 'show', 'ignore')
MARKING = ('off', 'limit')
SOON = timedelta(days=28)      # a series is asked about again when a date not covered yet is this close
NIGHT = timedelta(hours=6)     # an evening that ends by 6:00 belongs to the day it began; a night flight to both
SPLIT = re.compile(r'_R\d{8}(T\d{6}Z?)?(?=@|$)')   # Google's mark on the series that "this and following" splits off


def series_key(uid):
    return 'cal-' + hashlib.sha1(SPLIT.sub('', uid).encode(), usedforsecurity=False).hexdigest()[:12]


def key_of(uid, original=None):
    """original: for one date of a series, the date (YYYY-MM-DD) the series gave it."""
    return series_key(uid) + (f'/{original}' if original else '')


def merged(events):
    """One event a key: the same event in two calendars once, with both; two times on one date of a series by their time."""
    out: dict = {}
    for e in events:
        k = e['key']
        same = out.get(k)
        if same and same['start'] != e['start'] and '/' in k:
            k = f"{k}T{e['start'][11:16].replace(':', '')}"
            same = out.get(k)
        if same:
            same['calendars'] = list(dict.fromkeys(same['calendars'] + e['calendars']))
            same['free'] = same['free'] and e['free']
        else:
            out[k] = dict(e, key=k)
    return sorted(out.values(), key=lambda e: (e['start'], e['key']))


# ---------------------------------------------------------------- days
def _moment(v):
    return datetime.strptime(v, '%Y-%m-%dT%H:%MZ').replace(tzinfo=timezone.utc)


def local(e, zone):
    """(start, end) as the athlete's clock shows them: dates, or 2027-01-14T18:00. zone: a tzinfo, or None for this
    computer's."""
    if e['all_day']:
        return e['start'], e['end']
    return tuple(_moment(v).astimezone(zone).strftime('%Y-%m-%dT%H:%M') for v in (e['start'], e['end']))


def days_of(e, zone):
    """[first, last] day it takes up."""
    s, t = local(e, zone)
    if e['all_day']:
        return [s, max(s, t)]
    last = (datetime.fromisoformat(t) - NIGHT).date()
    return [s[:10], max(s[:10], str(last))]


def shifted(days, was, now):
    """The days chosen for an event, moved as the event has: by its start, and longer or shorter by its length."""
    d = lambda v: date.fromisoformat(v[:10])
    move = d(now[0]) - d(was[0])
    grow = (d(now[1]) - d(now[0])) - (d(was[1]) - d(was[0]))
    first = d(days[0]) + move
    return [str(first), str(max(first, d(days[1]) + move + grow))]


def each_day(spans):
    out = set()
    for a, b in spans:
        x, last = date.fromisoformat(a), date.fromisoformat(b)
        while x <= last:
            out.add(str(x))
            x += timedelta(days=1)
    return out


# ---------------------------------------------------------------- the list
def when_of(item):
    return [f"{o['start']}/{o['end']}" for o in item['occurrences']]


def items(events, choices, zone):
    """What there is to choose about: a single event, a whole series (its dates still to come, less any chosen by
    itself), and each date of a series chosen by itself. {key: item}."""
    out: dict = {}
    for e in events:
        first, last = days_of(e, zone)
        a, b = local(e, zone)
        one = dict(key=e['key'], start=e['start'], end=e['end'], first=first, last=last, from_=a, to=b, title=e['title'])
        base, _, on = e['key'].partition('/')
        alone = not on or e['key'] in choices
        it = out.setdefault(e['key'] if alone else base, dict(
            key=e['key'] if alone else base, title=e['title'], series=not alone, part_of=base if on and alone else None,
            all_day=e['all_day'], free=e['free'], kind=e['kind'], calendars=e['calendars'], occurrences=[]))
        it['occurrences'].append(one)
    return out


def rank(item):
    """1: may well matter for training; 2: might; 3: a reminder, something marked free, a short thing in the working day.
    Only the order they are shown in."""
    o = item['occurrences'][0]
    several = o['first'] != o['last']
    flight = item['kind'] == 'fromGmail' or re.search(r'\bflights?\b|\bfly(ing)?\b', item['title'], re.I)
    if flight or item['kind'] == 'outOfOffice' or (several and not item['free']):
        return 1
    if item['free']:
        return 3
    if item['all_day']:
        return 2
    begins, hours = o['from_'][11:16], (_moment(o['end']) - _moment(o['start'])).total_seconds() / 3600
    free_time = begins >= '17:00' or begins < '08:00' or date.fromisoformat(o['first']).weekday() >= 5
    return 2 if hours >= 1 and free_time or hours >= 4 else 3


def state(item, choice, today):
    """'new', 'ignored', 'set', or 'changed' (not as it was when chosen)."""
    if not choice:
        return 'new'
    if choice['choice'] == 'ignore':
        return 'ignored'
    if not choice['calendar']:   # left as it is: no longer followed
        return 'set'
    now, was = when_of(item), choice['when']
    if not item['series']:
        return 'set' if now == was else 'changed'
    ahead = lambda w: w[:10] >= str(today)
    lost = [w for w in was if ahead(w) and w not in now]
    near = [o for o, w in zip(item['occurrences'], now) if w not in was and o['first'] <= str(today + SOON)]
    return 'changed' if lost or near else 'set'


def gone(choices, listed, used, today, until):
    """The keys of chosen events that aren't in the calendar any more: still ahead, in what was fetched, from a calendar
    that is still read."""
    return [k for k, c in choices.items() if c['choice'] != 'ignore' and k not in listed and c['calendar'] in used
            and any(w[:10] >= str(today) and w[:10] <= str(until) for w in c['when'])]


# ---------------------------------------------------------------- the days marked
def marks(choices):
    """{YYYY-MM-DD: dict(max_h, sport, slots, notes)}: the days the chosen events take, the strictest where two meet."""
    out: dict = {}
    for _, c in sorted(choices.items()):
        if c['choice'] not in MARKING:
            continue
        v = dict(max_h=float(c['max_h'] or 0) if c['choice'] == 'limit' else 0.0, sport=c['sport'] or 'any',
                 slots=int(c['slots'] or 2), notes=c['title'])
        for d in each_day(c['dates']):
            out[d] = _stricter(out[d], v) if d in out else v
    return out


def _stricter(a, b):
    lo, hi = sorted((a, b), key=lambda v: v['max_h'])
    if not lo['max_h']:
        return lo
    return dict(max_h=lo['max_h'], sport=lo['sport'] if lo['sport'] != 'any' else hi['sport'], slots=min(a['slots'], b['slots']),
                notes=' + '.join(dict.fromkeys([a['notes'], b['notes']])))


def same_mark(a, b):
    if a is None or b is None:
        return a is b
    f = lambda v: (float(v['max_h']), v.get('sport') or 'any', int(v.get('slots') or 2))
    return f(a) == f(b)
