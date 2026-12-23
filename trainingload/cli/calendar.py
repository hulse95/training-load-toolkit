"""tl calendar: the events of the athlete's own calendar, and what they choose about each (ADR 0076)."""
from datetime import date

from trainingload.cli.change import run_change
from trainingload.cli.term import emit_json
from trainingload.ops import personal_calendar as op_calendar
from trainingload.platform import clock
from trainingload.platform.errors import DataError

HEADS = (('changed', 'Moved or changed since you chose them'), ('gone', 'Chosen, but not in the calendar any more'),
         ('new', 'Not chosen yet, the likeliest to matter first'), ('set', 'Chosen'), ('ignored', 'Ignored'))
CHOOSE = ('tl calendar choose <key>=off | =limit:1.5[:run][/1] | =trip[:only:run] | =show | =ignore | =clear | =keep '
          '[--first DATE --last DATE] (a preview first)')


def cmd_calendar(p, a, host):
    today = clock.today(p)
    if a.action == 'list':
        return _list(op_calendar.listing(p, today), a, host)
    if a.action == 'use':
        return run_change(p, a, host, lambda apply: op_calendar.use(p, a.values, apply=apply))
    if a.action == 'ignore-rest':
        if a.values:
            raise DataError('tl calendar ignore-rest takes no events: it ignores every one not chosen yet.')
        rest = [x['key'] for x in op_calendar.listing(p, today)['items'] if x['state'] == 'new']
        if not rest:
            raise DataError('Every event is chosen or ignored already.')
        return run_change(p, a, host, lambda apply: op_calendar.choose(p, {}, rest, apply=apply, today=today))
    asked = dict(_choice(v) for v in a.values)
    if not asked:
        raise DataError('Usage: ' + CHOOSE)
    if (a.first or a.last) and len(asked) > 1:
        raise DataError('--first and --last are for one event at a time.')
    for q in asked.values():
        q.update({k: v for k, v in (('first', a.first), ('last', a.last)) if v})
    return run_change(p, a, host, lambda apply: op_calendar.choose(p, asked, apply=apply, today=today))


def _choice(kv):
    """cal-1a2b=limit:1.5:run/1 -> (key, {choice, max_h, sport, slots})."""
    key, sep, v = kv.partition('=')
    kind, _, rest = v.strip().partition(':')
    if not sep or not kind:
        raise DataError(f'{kv!r}: {CHOOSE}')
    q = dict(choice=kind.lower())
    if kind == 'limit':
        rest, _, slots = rest.partition('/')
        q['max_h'], _, q['sport'] = rest.partition(':')
        q['slots'] = slots
    elif kind == 'trip' and rest:
        q['limits'] = rest
    elif rest:
        raise DataError(f'{kv!r}: {CHOOSE}')
    return key.strip(), q


def _when(x):
    o = x['dates'][0]
    one = lambda d: f'{date.fromisoformat(d[:10]):%a %d %b %Y}'
    if o['first'] != o['last'] and x['all_day']:
        out = f"{one(o['start'])} - {one(o['end'])}"
    else:
        out = one(o['start']) + ('' if x['all_day'] else f" {o['start'][11:]}-{o['end'][11:]}")
    return out + (f" and {len(x['dates']) - 1} more" if len(x['dates']) > 1 else '')


def _list(got, a, host):
    if a.json:
        return emit_json(dict(ok=True, **got))
    if not got['fetched']:
        return host.say('No calendar read yet. Connect one: tl connect google-calendar (once), then tl pull google-calendar.')
    host.say(f"Your calendar to {got['until']}, read {got['fetched'][:16].replace('T', ' ')} "
             f"({', '.join(c['name'] for c in got['calendars'] if c['used'])}). Nothing here affects training until you choose it.")
    for state, head in HEADS:
        rows = [x for x in got['items'] if x['state'] == state]
        if not rows:
            continue
        if state == 'ignored' and not a.all:
            host.say(f'{head}: {len(rows)} (--all lists them)')
            continue
        host.say(f'{head}:')
        for x in sorted(rows, key=lambda x: x['rank']) if state == 'new' else rows:
            notes = [n for n in (x.get('words'), 'marked free' if x['free'] else '', f"during {x['during']}" if x['during'] else '',
                                 f"was {x['was']['start'].replace('T', ' ')}" if x.get('was') else '') if n]
            host.say(f"  {x['key']}  {_when(x)}  {x['title']}" + (f"  [{'; '.join(notes)}]" if notes else ''))
    host.say(CHOOSE)
    host.say('tl calendar ignore-rest ignores every one not chosen yet.')
