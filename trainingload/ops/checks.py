"""The data checks (ADR 0044): what looks wrong in the latest analysis, and marking a finding as fine."""
from datetime import date, timedelta

from trainingload.analysis import runs
from trainingload.domain import actions, checks
from trainingload.ops import changes, result
from trainingload.athlete import data_reviews
from trainingload.platform import changelog, clock
from trainingload.platform.errors import DataError

RECENT_DAYS = 90            # findings older than this only with everything=True
BACKUP_OP = 'data.backup'   # how tl data backup is recorded in the change log


def _snapshot(run):
    """What checks.history compares of a run."""
    return dict(run=run.name, as_of=run.as_of, tss={r['uid']: (r['start'][:10], float(r['tss'] or 0)) for r in run.rows('activities')},
                ctl={r['date']: float(r['ctl_fitness'] or 0) for r in run.rows('daily')})


def past_changes(paths, run):
    """[the finding that past numbers changed] since the newest analysis made on an earlier day than this one, or [].
    An earlier day, so that analysing again the same day doesn't hide it. The athlete's own corrections and sessions
    added by hand are left out: they know about those."""
    made = str(run.meta.get('run_at') or '')[:10]
    old = runs.latest_before(paths, made) if made else None
    if old is None or not old.has('activities') or not old.as_of:
        return []
    mine = {r['uid'] for x in (old, run) for r in x.rows('activities') if r.get('corrected') or r['uid'].startswith('manual:')}
    f = checks.history(_snapshot(old), _snapshot(run), mine)
    if not f:
        return []
    why = [text for key, text in (('analysis_version', "the toolkit's scoring"), ('config_sha256', 'your settings'))
           if old.meta.get(key) != run.meta.get(key)]
    return [dict(f, message=f['message'] + (f". Changed in between: {' and '.join(why)}" if why else
                                            '. Neither the toolkit nor your settings changed, so the source data did'))]


def open_findings(paths, everything=False, today=None):
    """{run, since, findings, reviewed, older}: the latest analysis's findings not marked fine, newest first. older: how
    many more there are from before since (none left out with everything)."""
    run = runs.latest(paths)
    today = today or clock.today(paths)
    since = str(today - timedelta(days=RECENT_DAYS))
    done = data_reviews.read(paths)
    found = past_changes(paths, run) + [dict(r, uids=r['uids'].split()) for r in run.rows('checks')]
    left = [f for f in found if f['id'] not in done]
    show = [f for f in left if everything or f['date'] >= since or f['check'] == 'history']
    return dict(run=run.name, since=None if everything else since, findings=show, older=len(left) - len(show),
                reviewed=len(found) - len(left))


def _hints(paths):
    """The thresholds a hard session suggests or a break puts in doubt (ADR 0098, 0099) that were not turned down: marked the same way, with checks.review."""
    done = data_reviews.read(paths)
    th = runs.latest(paths).metrics.get('thresholds') or {}
    return [s for s in (th.get('suggested') or []) + [dict(x, id=actions.doubt_id(x)) for x in th.get('in_doubt') or []] if s['id'] not in done]


@changes
def review(paths, ids, note='', apply=False, today=None):
    """Mark findings as fine: they aren't raised again."""
    have = {f['id']: f for f in open_findings(paths, everything=True, today=today)['findings'] + _hints(paths)}
    ids = list(dict.fromkeys(ids))
    unknown = [i for i in ids if i not in have]
    if unknown or not ids:
        raise DataError(f"Not an open finding: {', '.join(unknown) or '(none given)'} (tl check lists them).", code='not_found')
    if apply:
        at = clock.now().isoformat(timespec='seconds')
        data_reviews.write(paths, {**data_reviews.read(paths), **{i: dict(id=i, note=note or '', at=at) for i in ids}})
    return result('checks.review', f"{'Marked' if apply else 'Mark'} {_things(ids)} as {_fine(ids)}{': ' + ', '.join(ids) if len(ids) < 4 else ''}.",
                  changes=[dict(before=have[i], after=None) for i in ids], applied=apply,
                  written=[data_reviews.file_path(paths)] if apply else [], follow_up=['dashboard'])


def _things(ids):
    return 'the threshold note' if _only_hints(ids) else f'{len(ids)} finding(s)'


def _fine(ids):
    return 'seen' if _only_hints(ids) else 'fine'


def _only_hints(ids):
    return len(ids) == 1 and ids[0].startswith('threshold:')


@changes
def reopen(paths, ids, apply=False):
    """Take back that findings are fine: they are raised again if the data still shows them."""
    done = data_reviews.read(paths)
    unknown = [i for i in ids if i not in done]
    if unknown or not ids:
        raise DataError(f"Not marked as fine: {', '.join(unknown) or '(none given)'}.", code='not_found')
    if apply:
        data_reviews.write(paths, {k: v for k, v in done.items() if k not in ids})
    return result('checks.reopen', f"{'Reopened' if apply else 'Reopen'} {len(ids)} finding(s): {', '.join(ids)}.",
                  changes=[dict(before=done[i], after=None) for i in ids], applied=apply,
                  written=[data_reviews.file_path(paths)] if apply else [], follow_up=['dashboard'])


def last_backup(paths):
    """The date of the last tl data backup on record, or None."""
    made = [e['at'][:10] for e in changelog.read(paths) if e.get('op') == BACKUP_OP and e.get('at')]
    return date.fromisoformat(max(made)) if made else None


def backup_due(paths, today, every_days):
    """What to say about backups, or None: nothing when the last is recent enough, or every_days is 0 (off)."""
    if not every_days:
        return None
    last = last_backup(paths)
    if last is None:
        return 'no backup on record: your corrections, events, plans and imported files exist only on this computer'
    age = (today - last).days
    return f'the last backup was {age} days ago ({last})' if age >= every_days else None
