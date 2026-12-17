"""Add, change or remove an event in events.csv (ADR 0028). athlete/events validates and writes; this says what
changes."""
import glob, os

from trainingload.ops import changes, result
from trainingload.athlete import event_links, events as events_mod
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
