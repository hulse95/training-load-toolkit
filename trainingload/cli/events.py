"""tl events: list, add and edit events (events.csv), and link an event to the activities it was."""
import os

from trainingload.analysis import runs
from trainingload.cli.change import cmd_event_change
from trainingload.cli.term import emit_json
from trainingload.athlete import config, event_links, events
from trainingload.platform import changelog, clock
from trainingload.platform.errors import DataError
from trainingload.store import master


def cmd_event_links(p, a, host):
    """tl events link|unlink <event id> [uid ...]: set which activities an event was (event_activities.csv)."""
    if not a.args:
        raise DataError(f'Which event? tl events {a.action} <event id> {"<uid> ..." if a.action == "link" else "[uid ...]"} '
                        '(tl events lists the ids; an activity id looks like garmin:123)')
    _, problems = events.read(p)
    if problems:
        raise DataError(f'events.csv has {len(problems)} problem(s); fix them first (tl events lists them).')
    events.assign_ids(p)
    ev = next((e for e in events.read(p)[0] if e['id'].lower() == a.args[0].lower()), None)
    if not ev:
        raise DataError(f'No event has the id {a.args[0]!r}: tl events lists them.', code='not_found')
    uids = a.args[1:]
    if a.action == 'unlink':
        gone = event_links.unlink(p, ev['id'], uids or None)
        if gone:
            changelog.record(p, 'events.unlink', f"Unlinked {', '.join(gone)} from {ev['name']} ({ev['id']}).",
                             [event_links.links_path(p)])
        host.say(f"Unlinked {len(gone)} activit{'y' if len(gone) == 1 else 'ies'} from {ev['name']}"
                 + ('' if gone else ' (none were linked)') + '.'
                 + (' With no links left, the analysis matches its sessions itself again.' if gone and not uids else ''))
        if a.json:
            emit_json(dict(ok=True, event_id=ev['id'], unlinked=list(gone)))
        return
    if not uids:
        raise DataError('Which activities? tl events link <event id> <uid> ... (an activity id looks like garmin:123)')
    known = set()
    for act in master.load(p).activities.values():
        known.update([act['uid']] + list(act.get('merged_from', [])))
    missing = [u for u in uids if u not in known]
    if missing:
        raise DataError(f"Not in your data: {', '.join(missing)}. Activity ids look like garmin:123 (the Garmin "
                        'activity number); tl data deleted lists forgotten ones.')
    new = event_links.link(p, ev['id'], uids, note=a.note or '')
    if new:
        changelog.record(p, 'events.link', f"Linked {', '.join(new)} to {ev['name']} ({ev['id']}).",
                         [event_links.links_path(p)])
    host.say(f"Linked {len(new)} activit{'y' if len(new) == 1 else 'ies'} to {ev['name']} ({ev['id']})"
             + (f'; {len(uids) - len(new)} already were' if len(new) < len(uids) else '')
             + '. Its sessions are now exactly the linked ones; run tl analyse to see it.')
    if a.json:
        emit_json(dict(ok=True, event_id=ev['id'], linked=list(new)))


def cmd_events(p, a, host):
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
