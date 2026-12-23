"""The athlete's own calendar (ADR 0076): its events listed, and what the athlete chooses about each. Nothing in it
touches training until it is chosen; choosing works as every change does, a preview first.

  off, limit   the days it takes are marked in your time (availability.csv), and the plans that hold them rebuilt
  trip         a row in events.csv, with limits (running only, say)
  show         on the plan calendar, and nothing more
  ignore       off the list for good; only its key is kept
  clear        as if it had never been chosen: what it marked or added goes
  keep         (it moved or went from the calendar) leave what it marked, and stop following it

A day you marked yourself is never overwritten. An ignored event's title isn't in the result, the change log or any
file but the last fetch, so nothing passes it on.
"""
from datetime import date

from trainingload.athlete import availability as your_time, config, events as events_mod, personal_calendar as store
from trainingload.domain import calendar_events as ce
from trainingload.ops import availability as op_availability, changes, events as op_events, history, result, undo
from trainingload.platform import clock
from trainingload.platform.errors import ConfigError, DataError

KEY = 'google-calendar'   # the connector's key: which calendars it reads is a setting of its own
TRIP_TYPES = ('travel', 'holiday', 'camp', 'other')
WORDS = {'show': 'on the plan calendar only', 'ignore': 'ignored', 'off': "can't train"}
SPORTS = {'bike': 'cycling', 'run': 'running', 'swim': 'swimming', 'low': 'low intensity', 'other': 'other sports'}


def _zone(paths):
    return clock.Travelling(clock.zone(paths), clock.trips(paths))


def _split(w, zone):
    a, b = w.split('/')
    return ce.local(dict(start=a, end=b, all_day=len(a) == 10), zone)


def _days(spans):
    return ', '.join(a if a == b else f'{a} to {b}' for a, b in spans[:3]) + (f' and {len(spans) - 3} more' if len(spans) > 3 else '')


def words(c):
    """What a choice does, in words."""
    if c is None:
        return 'not chosen'
    if c['choice'] == 'trip':
        return f"in your events, {_days(c['dates'])}"
    if c['choice'] == 'limit':
        what = f"up to {float(c['max_h']):g} h" + (f" of {SPORTS[c['sport']]} only" if c['sport'] not in ('', 'any') else '') \
            + (', one session' if str(c['slots']) == '1' else '')
    else:
        what = WORDS[c['choice']]
    return f"{what}, {_days(c['dates'])}" if c['choice'] in ce.MARKING else what


# ---------------------------------------------------------------- reading
def listing(paths, today):
    """Every event fetched, with what was chosen: what a front-end lists. For the athlete's own eyes: it isn't in the
    dashboard file, and no assistant tool returns it."""
    got, choices, zone = store.fetched(paths), store.read_checked(paths), _zone(paths)
    if not got:
        return dict(fetched=None, until=None, calendars=[], items=[], counts={})
    names = {c['tag']: c['name'] for c in got['calendars']}
    listed = ce.items(got['events'], choices, zone)
    trips = [e for e in events_mod.read(paths)[0] if e['type'] in events_mod.LIMIT_TYPES]
    out = []
    for k, it in listed.items():
        c, first = choices.get(k), it['occurrences'][0]
        if it['occurrences'][-1]['last'] < str(today):
            continue
        st = ce.state(it, c, today)
        during = next((e['name'] for e in trips if e['start'] <= first['first'] and (e['end'] or e['start']) >= first['last']
                       and not (c and c['event_id'] == e['id'])), None)
        out.append(dict(key=k, title=it['title'], state=st, rank=ce.rank(it), series=it['series'], part_of=it['part_of'],
                        all_day=it['all_day'], free=it['free'], calendars=[names.get(t, '') for t in it['calendars']], during=during,
                        dates=[dict(key=o['key'], start=o['from_'], end=o['to'], first=o['first'], last=o['last']) for o in it['occurrences']],
                        **_chosen(c, it, st, zone)))
    used = {c['tag'] for c in got['calendars'] if c['used']}
    for k in ce.gone(choices, listed, used, today, got['until']):
        c = choices[k]
        a, b = _split(c['when'][0], zone)
        out.append(dict(key=k, title=c['title'], state='gone', rank=1, series=len(c['when']) > 1, part_of=None, all_day=len(a) == 10,
                        free=False, calendars=[names.get(c['calendar'], '')], during=None,
                        dates=[dict(key=k, start=a, end=b, first=c['dates'][0][0] if c['dates'] else a[:10],
                                    last=c['dates'][-1][-1] if c['dates'] else b[:10])], chosen=_row(c), words=words(c)))
    out.sort(key=lambda x: (x['dates'][0]['start'], x['key']))
    counts = {s: sum(1 for x in out if x['state'] == s) for s in ('new', 'changed', 'gone', 'set', 'ignored')}
    return dict(fetched=got['at'], until=got['until'], items=out, counts=counts,
                calendars=[dict(tag=c['tag'], name=c['name'], used=c['used']) for c in got['calendars']])


def _row(c):
    return {k: c[k] for k in ('choice', 'max_h', 'sport', 'slots', 'dates', 'event_id')}


def _chosen(c, it, st, zone):
    """What was chosen; for one that moved, what it was then and the days its marks would move to."""
    if not c or c['choice'] == 'ignore':
        return {}
    out = dict(chosen=_row(c), words=words(c))
    if st == 'changed' and not it['series']:
        was, o = _split(c['when'][0], zone), it['occurrences'][0]
        out.update(was=dict(start=was[0], end=was[1]))
        if c['dates']:
            out['moved'] = ce.shifted(c['dates'][0], was, (o['from_'], o['to']))
    return out


# ---------------------------------------------------------------- choosing
def _number(v, what, low, high):
    try:
        x = float(v)
    except (TypeError, ValueError):
        raise DataError(f'{what}: a number, got {v!r}') from None
    if not low < x <= high:
        raise DataError(f'{what}: more than {low:g} and at most {high:g}, got {x:g}')
    return x


def _choice(q, item, tag, today):
    """The row for one event from what was asked: {choice, first, last, max_h, sport, slots}. first and last: other days
    than the ones it takes (the day after a night flight, say)."""
    kind, title = q['choice'], item['title']
    c = dict(key=item['key'], title='' if kind == 'ignore' else title, choice=kind, when=[] if kind == 'ignore' else ce.when_of(item),
             dates=[], max_h='', sport='', slots='', event_id='', calendar=tag, at=str(today))
    if kind == 'ignore':
        return c
    if q.get('first') or q.get('last'):
        if item['series']:
            raise DataError(f'{title!r} repeats: choose one of its dates to give it other days.')
        try:
            first = str(date.fromisoformat(str(q.get('first') or item['occurrences'][0]['first'])))
            last = str(date.fromisoformat(str(q.get('last') or max(first, item['occurrences'][0]['last']))))
        except ValueError:
            raise DataError(f'{title!r}: its days are YYYY-MM-DD.') from None
        if last < first:
            raise DataError(f'{title!r}: the last day ({last}) is before the first ({first}).')
        c['dates'] = [[first, last]]
    else:
        c['dates'] = [[o['first'], o['last']] for o in item['occurrences']]
    if len(ce.each_day(c['dates'])) > 400:
        raise DataError(f'{title!r}: more than a year of days.')
    if kind == 'trip' and item['series']:
        raise DataError(f'{title!r} repeats: a trip is one of its dates, so choose that date.')
    if kind == 'limit':
        c['max_h'] = f"{_number(q.get('max_h'), 'hours at most', 0, your_time.MAX_H):g}"
        c['sport'], c['slots'] = q.get('sport') or 'any', '1' if str(q.get('slots')) == '1' else '2'
        if c['sport'] != 'any' and c['sport'] not in your_time.SPORTS:
            raise DataError(f"sport is any or one of {', '.join(your_time.SPORTS)}, got {c['sport']!r}")
    return c


def _after(got, before, asked, zone, today):
    """The choices as they would be, and the keys that were asked about."""
    after = {k: dict(c) for k, c in before.items()}
    for k, q in asked.items():
        if q['choice'] in ('clear', 'keep'):
            if k not in before:
                raise DataError(f'Nothing was chosen for {k!r}.', code='not_found')
            if q['choice'] == 'clear':
                del after[k]
            else:
                after[k]['calendar'] = ''
        else:
            after.setdefault(k, dict(choice='show', when=[]))   # so that one date of a series stands by itself below
    listed, tags = ce.items(got['events'] if got else [], after, zone), {c['tag'] for c in got['calendars'] if c['used']} if got else set()
    for k, q in asked.items():
        if q['choice'] not in ('clear', 'keep'):
            if k not in listed:
                raise DataError(f"No event {k!r} in the calendar's last fetch (tl calendar lists them).", code='not_found')
            tag = next((t for t in listed[k]['calendars'] if t in tags), '')
            row = _choice(q, listed[k], tag, today)
            row['event_id'] = (before.get(k) or {}).get('event_id', '') if row['choice'] == 'trip' else ''
            after[k] = row
    for k in {k.partition('/')[0] for k in asked if '/' in k}:   # a date taken from its series, or given back to it
        if after.get(k, {}).get('choice') not in (None, 'ignore') and k in listed and k not in asked:
            after[k].update(when=ce.when_of(listed[k]), dates=[[o['first'], o['last']] for o in listed[k]['occurrences']])
    return after


def _marked(paths, before, after, today):
    """({date: mark or None} to write in your time, [what is left alone because you marked it yourself])."""
    was, now, mine = ce.marks(before), ce.marks(after), your_time.read_checked(paths)
    put, kept = {}, []
    for d in sorted(set(was) | set(now)):
        if d < str(today) or (ce.same_mark(was.get(d), now.get(d)) and (was.get(d) or {}).get('notes') == (now.get(d) or {}).get('notes')):
            continue
        if not ce.same_mark(mine.get(d), was.get(d)):
            if not ce.same_mark(mine.get(d), now.get(d)):
                kept.append(f"{d}: you marked it yourself ({op_availability.show(mine.get(d))}), so it stays as it is.")
            continue
        put[d] = now.get(d)
    return put, kept


def _trips(paths, before, after, asked):
    """[(operation, its arguments, the key)] for the events.csv rows that come, change or go."""
    todo: list[tuple] = []
    warnings: list[str] = []
    rows = {e['id']: e for e in events_mod.read(paths)[0]}
    for k in sorted(set(before) | set(after)):
        b, a, q = before.get(k), after.get(k), asked.get(k, {})
        if k not in asked or q['choice'] == 'keep':
            continue
        had = rows.get(b['event_id']) if b and b['choice'] == 'trip' else None
        touched = had and [had['start'], had['end'] or had['start']] != b['dates'][0]
        if a and a['choice'] == 'trip':
            first, last = a['dates'][0]
            fields = {f: q[f] for f in ('type', 'limits', 'timezone') if q.get(f) is not None}
            if fields.get('type') not in (None, *TRIP_TYPES):
                raise DataError(f"type is one of {', '.join(TRIP_TYPES)}, got {fields['type']!r}")
            if had:
                todo.append((op_events.edit, (had['id'], dict(fields, start=first, end=last)), k))
            else:
                other = [e['name'] for e in rows.values() if e['type'] in events_mod.LIMIT_TYPES and e['start'] <= last and (e['end'] or e['start']) >= first]
                warnings += [f"{a['title']}: your events already have {n} then." for n in other]
                todo.append((op_events.add, (dict(dict(type='travel'), **fields, name=a['title'], start=first, end=last),), k))
        elif had:
            if touched:
                warnings.append(f"{had['name']}: you changed its dates in your events, so it stays there. Remove it with tl events remove {had['id']}.")
            else:
                todo.append((op_events.remove, (had['id'],), k))
    return todo, warnings


def _said(k, before, after, q):
    b, a = before.get(k), after.get(k)
    title = (a or {}).get('title') or (b or {}).get('title') or 'an event'
    return dict(key=k, title=title, before=words(b), after='left as it is, and no longer followed' if q['choice'] == 'keep' else words(a))


@changes
def choose(paths, asked, ignore=(), apply=False, today=None):
    """asked: {key: {choice: off|limit|trip|show|ignore|clear|keep, first, last, max_h, sport, slots, type, limits,
    timezone}}; ignore: more keys to ignore. Previews, and with apply writes, the choices and all they do together."""
    today = today or clock.today(paths)
    asked = {**{k: dict(choice='ignore') for k in ignore}, **asked}
    for k, q in asked.items():
        if not isinstance(q, dict) or q.get('choice') not in (*ce.CHOICES, 'clear', 'keep'):
            raise DataError(f"{k}: choice is one of {', '.join((*ce.CHOICES, 'clear', 'keep'))}")
    before, zone = store.read_checked(paths), _zone(paths)
    after = _after(store.fetched(paths), before, asked, zone, today)
    strip = lambda c: c and {k: v for k, v in c.items() if k != 'at'}
    keys = [k for k in asked if strip(before.get(k)) != strip(after.get(k))]
    trips, warnings = _trips(paths, before, after, asked)
    fields = [t for t in trips if t[0] is op_events.edit and any(asked[t[2]].get(f) is not None for f in ('type', 'limits', 'timezone'))]
    if not keys and not fields:
        return result('calendar.choose', 'Nothing changes: those events are chosen that way already.', plans=[], weeks=[], sessions=[])
    put, kept = _marked(paths, before, after, today)
    out = _write(paths, after, put, trips, apply, today)
    quiet = [k for k in keys if after.get(k, {}).get('choice') == 'ignore' and k not in before]
    said = [_said(k, before, after, asked[k]) for k in asked if k not in quiet and (k in keys or any(t[2] == k for t in fields))]
    parts = [f"{c['title']}: {c['after']}" for c in said[:4]] + ([f'{len(said) - 4} more'] if len(said) > 4 else [])
    parts += [f"{len(quiet)} event{'s' if len(quiet) != 1 else ''} ignored"] if quiet else []
    n = len(out['sessions'])
    warnings += kept + out['warnings']
    follow = ['analyse'] if trips else ['dashboard'] if put or any(after.get(k, before.get(k))['choice'] != 'ignore' for k in keys) else []
    return result('calendar.choose', ('Chosen' if apply else 'Choose') + ' from your calendar: ' + '; '.join(parts) + '.'
                  + (f" {n} session{'s' if n != 1 else ''} change{'s' if n == 1 else ''}." if n else ''),
                  changes=said + ([dict(ignored=len(quiet), keys=quiet)] if quiet else []), warnings=warnings, applied=apply,
                  written=[store.choices_path(paths), *out['written']] if apply else [], follow_up=follow,
                  days=[dict(date=d, after=v) for d, v in sorted(put.items())], plans=out['plans'], weeks=out['weeks'], sessions=out['sessions'])


def _write(paths, after, put, trips, apply, today):
    """Your time, then events.csv, then the choices: all of them, or on a failure none."""
    out: dict[str, list] = dict(warnings=[], written=[], plans=[], weeks=[], sessions=[])
    was = history.snapshot(paths) if apply else {}
    try:
        if put:
            r = op_availability.set_days.__wrapped__(paths, put, apply=apply, today=today)   # this change's log entry says it all
            out.update({k: r[k] for k in ('plans', 'weeks', 'sessions')})
            out['warnings'] += r['warnings']
            out['written'] += r['written']
        for op, args, k in trips:
            r = op.__wrapped__(paths, *args, apply=apply)
            out['warnings'] += r['warnings']
            out['written'] += [w for w in r['written'] if w not in out['written']]
            if op is op_events.add:
                after[k]['event_id'] = r['event']['id']
        if apply:
            store.write(paths, after)
    except BaseException:
        now = history.snapshot(paths) if apply else {}
        undo._write(paths, {n: was.get(n) for n in {**was, **now} if was.get(n) != now.get(n)})
        raise
    return out


# ---------------------------------------------------------------- which calendars
@changes
def use(paths, names, apply=False):
    """Which calendars to read, by name: a setting of the connector. The next fetch brings their events."""
    got = store.fetched(paths)
    if not got:
        raise DataError('No calendar has been read yet: tl connect google-calendar, then tl pull google-calendar.', code='needs_connect')
    by = {c['name'].strip().lower(): c for c in got['calendars']}
    unknown = [n for n in names if str(n).strip().lower() not in by]
    if unknown or not names:
        raise DataError(f"{'No calendar called ' + ', '.join(map(repr, unknown)) if unknown else 'Which calendars?'} "
                        f"Yours: {', '.join(c['name'] for c in got['calendars'])}.", code='not_found')
    chosen = [by[str(n).strip().lower()] for n in names]
    return set_calendars.__wrapped__(paths, [c['id'] for c in chosen], [c['name'] for c in chosen], apply)


@changes
def set_calendars(paths, ids, names, apply=False):
    new = config.raw(paths)
    cons = new.setdefault('connectors', {})
    was = (cons.get(KEY) or {}).get('calendars')
    if was == ids:
        return result('calendar.use', f"Nothing changes: {', '.join(names)} are the calendars read already.")
    cons[KEY] = dict(cons.get(KEY) or {}, calendars=ids)
    bad = config.problems_of(new)
    if bad:
        raise ConfigError(f'config.json has {len(bad)} problem(s):', bad)
    if apply:
        config.write_raw(paths, new)
    return result('calendar.use', f"{'Reading' if apply else 'Read'} these calendars: {', '.join(names)}. The next fetch brings their events "
                  '(tl pull google-calendar).', changes=[dict(before=was, after=names)], applied=apply,
                  written=[config.file_path(paths)] if apply else [])
