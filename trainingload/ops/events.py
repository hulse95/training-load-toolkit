"""Add, change or remove an event in events.csv (ADR 0028). athlete/events validates and writes; this says what
changes."""
import glob, os

from trainingload.ops import changes, result
from trainingload.athlete import event_links, events as events_mod
from trainingload.ingestion import service
from trainingload.platform import files
from trainingload.platform.errors import DataError


def _clean(e):
    return None if e is None else {k: v for k, v in e.items() if not k.startswith('_') and v not in (None, '')}


@changes
def add(paths, fields, apply=False):
    """fields: events.csv column -> value (name, start and type required)."""
    e, problems = events_mod.prepare_add(paths, fields)
    if problems:
        raise DataError(f'The event has {len(problems)} problem(s):', problems)
    warnings = []
    if e['_limits'] and e['type'] in events_mod.LIMIT_TYPES:
        warnings.append('Its limits apply to the plan: tl plan adapt swaps or drops sessions that break them.')
    span = e['start'] + (f" to {e['end']}" if e['end'] != e['start'] else '')
    if apply:
        events_mod.add(paths, e)
    return result('events.add', f"{'Added' if apply else 'Add'} {e['type']} {e['name']!r}, {span} (id {e['id']}).",
                  changes=[dict(before=None, after=_clean(e))], warnings=warnings, applied=apply,
                  written=[events_mod.file_path(paths)] if apply else [], follow_up=['analyse'], event=_clean(e))


@changes
def edit(paths, event_id, fields, apply=False):
    """Change some of an event's fields (not its id); a field set to '' or None is cleared."""
    before, after, problems = events_mod.prepare_update(paths, event_id, fields)
    if not before and not any(x.startswith('events.csv has a problem') for x in problems):
        raise DataError(problems[0], code='not_found')
    if problems:
        raise DataError(f'The change has {len(problems)} problem(s):', problems)
    diff = {k: dict(before=before.get(k), after=after.get(k)) for k in events_mod.EDITABLE if before.get(k) != after.get(k)}
    if not diff:
        return result('events.edit', f"Nothing to change: {before['name']} already has those values.",
                      event=_clean(before))
    if apply:
        events_mod.update(paths, before['id'], after)
    what = ', '.join(f"{k} {v['before'] if v['before'] not in (None, '') else '(blank)'} -> "
                     f"{v['after'] if v['after'] not in (None, '') else '(blank)'}" for k, v in diff.items())
    return result('events.edit', f"{'Changed' if apply else 'Change'} {before['name']} ({before['id']}): {what}.",
                  changes=[dict(before=_clean(before), after=_clean(after), fields=diff)], applied=apply,
                  written=[events_mod.file_path(paths)] if apply else [], follow_up=['analyse'], event=_clean(after))


def _plans_with_goal(paths, event_id):
    out = []
    for f in sorted(glob.glob(os.path.join(paths.plans, '*', 'plan.json'))):
        try:
            meta = files.read_json(f)
        except (OSError, ValueError):
            continue
        goal = meta.get('goal') if isinstance(meta, dict) else None
        if isinstance(goal, dict) and str(goal.get('event_id') or '').lower() == event_id.lower():
            out.append(os.path.basename(os.path.dirname(f)))
    return out


@changes
def remove(paths, event_id, apply=False):
    """Delete an event's row, and its links to activities. Analysis runs already written keep what they said."""
    evs, problems = events_mod.read(paths)
    if problems:
        raise DataError(f'events.csv has {len(problems)} problem(s); fix them first:', problems)
    e = events_mod.find(evs, event_id)
    if not e:
        raise DataError(f'No event has the id {event_id!r} (tl events lists them).', code='not_found')
    all_links, problems = event_links.read_links(paths)
    if problems:   # its links go with it: both files or neither
        raise DataError(f'event_activities.csv has {len(problems)} problem(s); fix them first:', problems)
    links = [ln['uid'] for ln in all_links if ln['event_id'].lower() == e['id'].lower()]
    warnings = []
    if links:
        warnings.append(f"Its {len(links)} link(s) to activities in event_activities.csv go with it: {', '.join(links)}.")
    for plan in _plans_with_goal(paths, e['id']):
        warnings.append(f'{plan} has it as its goal: its sessions stay, but tl plan would then need another goal.')
    if e.get('result'):
        warnings.append(f"Its result ({e['result']}) goes with it; analysis runs already written keep it.")
    if e['_limits'] and e['type'] in events_mod.LIMIT_TYPES:
        warnings.append('Its limits no longer apply: sessions tl plan adapt changed for them stay as they are.')
    span = e['start'] + (f" to {e['end']}" if e['end'] != e['start'] else '')
    written = []
    if apply:
        events_mod.remove(paths, e['id'])
        written.append(events_mod.file_path(paths))
        if links:
            event_links.unlink(paths, e['id'])
            written.append(event_links.links_path(paths))
    return result('events.remove', f"{'Removed' if apply else 'Remove'} {e['type']} {e['name']!r}, {span} (id {e['id']}).",
                  changes=[dict(before=_clean(e), after=None)], warnings=warnings, applied=apply, written=written,
                  follow_up=['analyse'], event=_clean(e))


def _event(paths, event_id):
    _, problems = events_mod.read(paths)
    if problems:
        raise DataError(f'events.csv has {len(problems)} problem(s); fix them first (tl events lists them).')
    events_mod.assign_ids(paths)
    ev = next((e for e in events_mod.read(paths)[0] if e['id'].lower() == str(event_id).lower()), None)
    if not ev:
        raise DataError(f'No event has the id {event_id!r}: tl events lists them.', code='not_found')
    return ev


def _sessions(paths, uids):
    """{id: its session}, for every id a session answers to (its own and those merged into it); `uids` must be there."""
    known = {u: act for act in service.activities(paths)[0].values() for u in [act['uid'], *act.get('merged_from', [])]}
    missing = [u for u in uids if u not in known]
    if missing:
        raise DataError(f"Not in your data: {', '.join(missing)}. Activity ids look like garmin:123 (the Garmin "
                        'activity number); tl data deleted lists forgotten ones.', code='not_found')
    return known


@changes
def activities(paths, event_id, uids, apply=False):
    """Set an event's links to exactly these activities; none: the analysis matches its sessions itself again. A link
    under another id of the same session (a duplicate merged into it) stays as it is."""
    ev = _event(paths, event_id)
    known = _sessions(paths, uids)
    links, problems = event_links.read_links(paths)
    if problems:
        raise DataError(f'event_activities.csv has {len(problems)} problem(s); fix them first:', problems)
    session = lambda u: known[u]['uid'] if u in known else u
    name = lambda u: (known.get(u) or {}).get('name') or ''
    mine = [ln for ln in links if ln['event_id'].lower() == ev['id'].lower()]
    want, have = {session(u) for u in uids}, {session(ln['uid']) for ln in mine}
    gone = [ln for ln in mine if session(ln['uid']) not in want]
    new = list({session(u): u for u in reversed(uids) if session(u) not in have}.values())[::-1]
    changed = bool(gone or new)
    if apply and changed:   # one write, so never half of it
        event_links.write_links(paths, [ln for ln in links if ln not in gone] + [dict(event_id=ev['id'], uid=u, note='') for u in new])
    n = len(want)
    summary = (f"{ev['name']} {'is' if apply else 'would be'} " + (f"exactly {n} linked activit{'y' if n == 1 else 'ies'}." if n else
               'matched to its activities by the analysis again.')) if changed else \
        f"Nothing to change: {ev['name']} " + ('has those activities already.' if n else 'has no linked activities.')
    return result('events.activities', summary, changes=[dict(event_id=ev['id'], uid=ln['uid'], name=name(ln['uid']), before='linked', after=None) for ln in gone]
                  + [dict(event_id=ev['id'], uid=u, name=name(u), before=None, after='linked') for u in new],
                  applied=bool(apply and changed), written=[event_links.links_path(paths)] if apply and changed else [],
                  follow_up=['analyse'], event_id=ev['id'])


@changes
def link(paths, event_id, uids, note='', apply=False):
    """Say which activities an event was (event_activities.csv): its sessions are then exactly the linked ones."""
    ev = _event(paths, event_id)
    if not uids:
        raise DataError('Which activities? tl events link <event id> <uid> ... (an activity id looks like garmin:123)')
    _sessions(paths, uids)
    links, problems = event_links.read_links(paths)
    if problems:
        raise DataError(f'event_activities.csv has {len(problems)} problem(s); fix them first:', problems)
    have = {ln['uid'] for ln in links if ln['event_id'].lower() == ev['id'].lower()}
    new = [u for u in dict.fromkeys(uids) if u not in have]
    if apply and new:
        event_links.link(paths, ev['id'], new, note=note or '')
    done = 'Linked' if apply else 'Link'
    summary = (f"{done} {', '.join(new)} to {ev['name']} ({ev['id']})"
               + (f'; {len(uids) - len(new)} already were' if len(new) < len(uids) else '')
               + '. Its sessions are then exactly the linked ones.') if new else \
        f"Nothing to change: {', '.join(uids)} {'is' if len(uids) == 1 else 'are'} linked to {ev['name']} already."
    return result('events.link', summary, changes=[dict(event_id=ev['id'], uid=u, before=None, after='linked') for u in new],
                  applied=bool(apply and new), written=[event_links.links_path(paths)] if apply and new else [],
                  follow_up=['analyse'], event_id=ev['id'], linked=new)


@changes
def unlink(paths, event_id, uids=None, apply=False):
    """Take links of an event away (those activities, or all); with none left, the analysis matches it itself again."""
    ev = _event(paths, event_id)
    links, problems = event_links.read_links(paths)
    if problems:
        raise DataError(f'event_activities.csv has {len(problems)} problem(s); fix them first:', problems)
    gone = [ln['uid'] for ln in links if ln['event_id'].lower() == ev['id'].lower() and (not uids or ln['uid'] in uids)]
    if apply and gone:
        event_links.unlink(paths, ev['id'], uids or None)
    left = sum(1 for ln in links if ln['event_id'].lower() == ev['id'].lower()) - len(gone)
    summary = (f"{'Unlinked' if apply else 'Unlink'} {', '.join(gone)} from {ev['name']} ({ev['id']})."
               + (' With no links left, the analysis matches its sessions itself again.' if not left else '')) if gone else \
        f"Nothing to change: {ev['name']} has {'none of those' if uids else 'no'} linked activities."
    return result('events.unlink', summary, changes=[dict(event_id=ev['id'], uid=u, before='linked', after=None) for u in gone],
                  applied=bool(apply and gone), written=[event_links.links_path(paths)] if apply and gone else [],
                  follow_up=['analyse'], event_id=ev['id'], unlinked=gone)
