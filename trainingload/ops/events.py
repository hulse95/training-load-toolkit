"""Add or change an event in events.csv (ADR 0028). platform/events validates and writes; this says what changes."""
from trainingload.ops import changes, result
from trainingload.platform import events as events_mod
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
