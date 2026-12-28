"""tl events: list, add and edit events (events.csv), and link an event to the activities it was."""
import os

from trainingload.analysis import runs
from trainingload.cli.change import cmd_event_change, run_change
from trainingload.cli.term import emit_json
from trainingload.athlete import config, event_links, events
from trainingload.ops import events as op_events, queries
from trainingload.platform import clock, files
from trainingload.platform.errors import DataError


def cmd_event_links(p, a, host):
    """tl events link|unlink <event id> [uid ...]: set which activities an event was (event_activities.csv). Shown
    first, like every change; --apply (or a yes at a terminal) writes it and runs the analysis again."""
    if not a.args:
        raise DataError(f'Which event? tl events {a.action} <event id> {"<uid> ..." if a.action == "link" else "[uid ...]"} '
                        '(tl events lists the ids; an activity id looks like garmin:123)')
    eid, uids = a.args[0], a.args[1:]
    if a.action == 'unlink':
        return run_change(p, a, host, lambda apply: op_events.unlink(p, eid, uids or None, apply=apply))
    return run_change(p, a, host, lambda apply: op_events.link(p, eid, uids, note=a.note or '', apply=apply))


def cmd_routes(p, a, host):
    """tl events route <event id> <file.gpx> [--name]; unroute <event id> <route>."""
    if len(a.args) != 2:
        raise DataError('tl events route <event id> <file.gpx>' if a.action == 'route' else 'tl events unroute <event id> <route name>')
    eid, what = a.args
    if a.action == 'unroute':
        return run_change(p, a, host, lambda apply: op_events.route_remove(p, eid, what, apply=apply))
    path = os.path.expanduser(what)
    if not os.path.isfile(path):
        raise DataError(f'No file {path}.', code='not_found')
    data = files.read_bytes(path)
    return run_change(p, a, host, lambda apply: op_events.route_add(p, eid, a.name or os.path.basename(path), data, apply=apply))


def cmd_show(p, a, host):
    """tl events show <id>: everything events.csv says of one event, and its routes."""
    e = next((x for x in queries.events(p)['events'] if a.args and x['id'].lower() == a.args[0].lower()), None)
    if not e:
        raise DataError('Which event? tl events show <id> (tl events lists the ids)', code='not_found')
    if a.json:
        return emit_json(dict(ok=True, event=e))
    host.say(e['name'])
    for k, v in e.items():
        if k not in ('name', 'routes'):
            host.say(f"  {k.replace('_', ' '):<16} {f'{v:g}' if isinstance(v, float) else v}")
    for r in e.get('routes', []):
        host.say(f"  route            {r['name']}: {r['km']:g} km" + (f", {r['up_m']:,} m up, highest {r['highest_m']:,} m" if r['up_m'] is not None else ''))


def cmd_events(p, a, host):
    if a.action in ('route', 'unroute'):
        return cmd_routes(p, a, host)
    if a.action == 'show':
        return cmd_show(p, a, host)
    cfg = config.load_config(p)
    if a.action in ('link', 'unlink'):
        return cmd_event_links(p, a, host)
    if a.action in ('add', 'edit', 'remove'):
        return cmd_event_change(p, a, host)
    if a.action == 'import':
        existed = os.path.exists(events.file_path(p))
        added = events.import_legacy(p, cfg)
        where = events.file_path(p)
        if added:
            host.say(f"Copied {len(added)} event(s) from config.json into {where}:")
            for e in added:
                host.say(f"  {e['start']}  {e['type']:<8} {e['name']}")
            if any(e['legacy'] == 'markers' for e in added):
                host.say('Markers came in as type "other": change the races to type race (and give them a priority, '
                         'A/B/C) and any tests to type test.')
            host.say('Then delete "events" and "markers" from config.json; events.csv is where they live now.')
        else:
            host.say(f"Nothing to copy: config.json has no events or markers that {where} lacks."
                     + ('' if existed else f' Created {where} with the column headers.'))
        if a.json:
            emit_json(dict(ok=True, file=where, imported=[{k: e[k] for k in ('start', 'type', 'name')} for e in added]))
        return
    if events.assign_ids(p):
        host.say(f'Gave every event in {events.file_path(p)} an id (its key in links and runs; keep it when you edit).')
    evs, problems = events.read(p)
    links, link_problems = event_links.load_links(p, evs) if not problems else ([], [])
    legacy = events.not_imported(p, cfg)
    up = [e for e in events.merged(evs, legacy) if e['start'] > str(clock.today(p))]
    try:
        m = runs.latest(p).metrics
    except DataError:
        m = {}
    sugg = (m.get('races') or {}).get('suggestions') or []
    if a.json:
        clean = lambda es: [{k: v for k, v in e.items() if not k.startswith('_')} for e in es]
        emit_json(dict(ok=True, file=events.file_path(p), exists=os.path.exists(events.file_path(p)), problems=problems,
                       events=clean(evs), from_config=clean(legacy), upcoming=clean(up), links=links,
                       link_problems=link_problems + ((m.get('races') or {}).get('link_problems') or []),
                       race_suggestions=sugg))
        return
    if not os.path.exists(events.file_path(p)):
        host.say(f"No events.csv yet. Create {events.file_path(p)} (copy examples/events.example.csv) or run "
                 '`tl events import` to start it from config.json.')
    n_links = {}
    for ln in links:
        n_links[ln['event_id']] = n_links.get(ln['event_id'], 0) + 1
    for e in events.merged(evs, legacy):
        pri = f" {e['priority']}" if e['priority'] else ''
        host.say(f"  {e['id']:<12} {e['start']}{' – ' + e['end'] if e['end'] != e['start'] else '':<13} {e['type'] + pri:<9} "
                 f"{e['name']}" + (' (config.json)' if e.get('legacy') else '')
                 + (f" [{n_links[e['id']]} linked]" if e['id'] in n_links else ''))
    for x in link_problems:
        host.say('  ' + x)
    if problems:
        host.say(f'events.csv has {len(problems)} problem(s):')
        for x in problems:
            host.say('  ' + x)
    if legacy:
        host.say(f'{len(legacy)} of these are still in config.json only: `tl events import` copies them into events.csv.')
    if sugg:
        host.say(f"{len(sugg)} session(s) tagged as a race at the source aren't in events.csv:")
        for x in sugg[-8:]:
            host.say(f"  {x['date']}  {x['sport']:<5} {x['name']} ({x['hours']} h, {x['km']} km, {x['tss']} TSS)")
