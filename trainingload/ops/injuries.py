"""The athlete's injury list (ADR 0087): previewed, written and undone like any change. Nothing here changes a plan. The
summaries never say what an injury is: they are kept in the change log, which assistants and exports can read."""
from trainingload.athlete import injuries
from trainingload.ops import changes, result
from trainingload.platform.errors import DataError


def _read(paths):
    got, problems = injuries.read(paths)
    if problems:   # writing would lose the lines that can't be read
        raise DataError(f'{injuries.NAME} has {len(problems)} problem(s); fix them first:', problems)
    return got


def _find(got, eid):
    e = next((x for x in got if x['id'] == eid), None)
    if not e:
        raise DataError(f'No injury has the id {eid!r} (tl injuries lists them).', code='not_found')
    return e


def _checked(fields):
    e = injuries.tidy(fields)
    bad = injuries.check(e)
    if bad:
        raise DataError(f'The entry has {len(bad)} problem(s):', bad)
    return e


def _result(op, summary, before, after, paths, apply):
    return result(op, summary, changes=[dict(before=before, after=after)] if before != after else [], applied=apply and before != after,
                  written=[injuries.file_path(paths)] if apply and before != after else [], follow_up=['dashboard'])


@changes
def add(paths, fields, apply=False):
    got, e = _read(paths), _checked(fields)
    e = dict(id=injuries.new_id(e, {x['id'] for x in got}), **e)
    if apply:
        injuries.write(paths, [*got, e])
    return _result('injuries.add', f"{'Added' if apply else 'Add'} an entry to your injury list. Your plan stays as it is.", None, e, paths, apply)


@changes
def edit(paths, eid, fields, apply=False):
    """Change the fields given; '' clears one."""
    got = _read(paths)
    was = _find(got, eid)
    e = dict(id=was['id'], **_checked({**was, **{k: v for k, v in fields.items() if k in injuries.EDITABLE}}))
    if apply and e != was:
        injuries.write(paths, [e if x is was else x for x in got])
    return _result('injuries.edit', f"{'Changed' if apply else 'Change'} an entry in your injury list." if e != was else 'Nothing to change.', was, e, paths, apply)


@changes
def remove(paths, eid, apply=False):
    got = _read(paths)
    was = _find(got, eid)
    if apply:
        injuries.write(paths, [x for x in got if x is not was])
    return _result('injuries.remove', f"{'Removed' if apply else 'Remove'} an entry from your injury list.", was, None, paths, apply)
