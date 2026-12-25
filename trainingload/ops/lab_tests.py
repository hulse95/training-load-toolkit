"""The athlete's lab tests (ADR 0096): previewed, written and undone like any change. Recording one changes nothing else; its
values are used through thresholds.set and zones.set, each with its own preview. The summaries never say a result: they are
kept in the change log, which assistants and exports can read."""
from trainingload.athlete import lab_tests
from trainingload.ops import changes, result
from trainingload.platform import clock
from trainingload.platform.errors import DataError


def _read(paths):
    got, problems = lab_tests.read(paths)
    if problems:   # writing would lose the lines that can't be read
        raise DataError(f'{lab_tests.NAME} has {len(problems)} problem(s); fix them first:', problems)
    return got


def _find(got, eid):
    e = next((x for x in got if x['id'] == eid), None)
    if not e:
        raise DataError(f'No lab test has the id {eid!r} (tl lab lists them).', code='not_found')
    return e


def _checked(paths, fields):
    e = lab_tests.tidy(fields)
    bad = lab_tests.check(e)
    if not bad and e['date'] > str(clock.today(paths)):
        bad = ['date: is in the future']
    if bad:
        raise DataError(f'The test has {len(bad)} problem(s):', bad)
    return e


def _result(op, summary, before, after, paths, apply):
    return result(op, summary, changes=[dict(before=before, after=after)] if before != after else [], applied=apply and before != after,
                  written=[lab_tests.file_path(paths)] if apply and before != after else [], follow_up=['dashboard'])


@changes
def add(paths, fields, apply=False):
    got, e = _read(paths), _checked(paths, fields)
    e = dict(id=lab_tests.new_id(e, {x['id'] for x in got}), **e)
    if apply:
        lab_tests.write(paths, [*got, e])
    return _result('lab.add', f"{'Added' if apply else 'Add'} a lab test. Your thresholds and zones stay as they are until you use it for them.", None, e, paths, apply)


@changes
def edit(paths, eid, fields, apply=False):
    """Change the fields given; '' clears one."""
    got = _read(paths)
    was = _find(got, eid)
    e = dict(id=was['id'], **_checked(paths, {**was, **{k: v for k, v in fields.items() if k in lab_tests.EDITABLE}}))
    if apply and e != was:
        lab_tests.write(paths, [e if x is was else x for x in got])
    return _result('lab.edit', f"{'Changed' if apply else 'Change'} a lab test." if e != was else 'Nothing to change.', was, e, paths, apply)


@changes
def remove(paths, eid, apply=False):
    got = _read(paths)
    was = _find(got, eid)
    if apply:
        lab_tests.write(paths, [x for x in got if x is not was])
    return _result('lab.remove', f"{'Removed' if apply else 'Remove'} a lab test. Thresholds and zones you set from it stay.", was, None, paths, apply)


def uses(e):
    """The commands that put a test's values to use: thresholds first, as zones are kept as shares of them."""
    run, th = e['sport'] == 'run', []
    best = e['threshold'] or e['lt2']
    if best:
        th.append(f"--{'run-threshold-pace' if run else 'ftp-w'} {best}")
    if e['lt2_hr']:
        th.append(f"--{'run-lthr' if run else 'lthr'} {e['lt2_hr']}")
    out = [f"tl thresholds set --from {e['date']} {' '.join(th)}"] if th else []
    for field, by in (('zones', 'pace' if run else 'power'), ('zones_hr', 'hr')):
        if e[field]:
            out.append(f"tl zones set {e['sport']} {by} --tops {e[field].replace(' ', ',')}")
    return out
