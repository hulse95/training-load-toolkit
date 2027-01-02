"""The athlete's alcohol log (ADR 0116): previewed, written and undone like any change. Nothing here changes a plan or a verdict.
The summaries never say what was logged: they are kept in the change log, which assistants and exports can read."""
from datetime import timedelta

from trainingload.athlete import alcohol
from trainingload.ops import changes, result
from trainingload.platform.errors import DataError

LONGEST = 31   # days in one change


def _read(paths):
    got, problems = alcohol.read(paths)
    if problems:   # writing would lose the lines that can't be read
        raise DataError(f'{alcohol.NAME} has {len(problems)} problem(s); fix them first:', problems)
    return {e['date']: e for e in got}


def _days(first, last):
    last = last or first
    if last < first:
        raise DataError(f'The last day ({last}) is before the first ({first}).')
    if (last - first).days >= LONGEST:
        raise DataError(f'At most {LONGEST} days at a time.')
    return [str(first + timedelta(days=i)) for i in range((last - first).days + 1)]


def _result(op, verb, paths, log, new, days, apply):
    diff = [dict(date=d, before=log.get(d), after=new.get(d)) for d in days if log.get(d) != new.get(d)]
    if apply and diff:
        alcohol.write(paths, list(new.values()))
    n = len(diff)
    return result(op, f"{verb} {n} day{'s' if n != 1 else ''} in your alcohol log. Readiness and your plan stay as they are." if n else 'Nothing to change.',
                  changes=diff, applied=bool(apply and diff), written=[alcohol.file_path(paths)] if apply and diff else [], follow_up=['dashboard'])


@changes
def set_days(paths, first, last, fields, today, apply=False):
    """Log the days first to last (dates; last None: one day) alike, in place of what was logged on them."""
    e = alcohol.tidy(fields)
    bad = alcohol.check(e)
    if bad:
        raise DataError(f'The day has {len(bad)} problem(s):', bad)
    days = _days(first, last)
    if days[-1] > str(today):
        raise DataError('Only today and days before it can be logged.')
    log = _read(paths)
    return _result('alcohol.set', 'Logged' if apply else 'Log', paths, log, {**log, **{d: dict(date=d, **e) for d in days}}, days, apply)


@changes
def remove(paths, first, last=None, apply=False):
    """Take days off the log: they are then not logged, rather than without alcohol."""
    days, log = _days(first, last), _read(paths)
    if not any(d in log for d in days):
        raise DataError('Nothing is logged then (tl alcohol lists the days).', code='not_found')
    return _result('alcohol.remove', 'Removed' if apply else 'Remove', paths, log, {d: e for d, e in log.items() if d not in days}, days, apply)
