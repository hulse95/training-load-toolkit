"""Scoring rides on your own FTP where the source had it wrong (ADR 0077)."""
from trainingload.analysis import runs
from trainingload.analysis.effect import effect, own_tss
from trainingload.athlete import activity_corrections as fixes
from trainingload.ops import changes, result
from trainingload.platform import clock
from trainingload.platform.errors import DataError


@changes
def rescore(paths, uids, note='', apply=False):
    """Score rides from their power and your FTP that day, not on the source's score: a correction to each one's load."""
    run = runs.latest(paths)
    rows, have = {r['uid']: r for r in run.rows('activities')}, {c['uid']: c for c in fixes.require(paths)}
    new: dict = {}
    problems: list = []
    todo: list = []
    for u in dict.fromkeys(uids):
        r = rows.get(u)
        tss = own_tss(run, r) if r and r['sport'] == 'bike' else None
        if tss is None:
            problems.append(f"{u}: {'not in the latest analysis' if not r else 'not a ride with power on a day your FTP is known'}")
        elif fixes.tss_text(have.get(u) or {}) != 'ftp':
            new[u] = (r, tss)
            todo.append(dict(have.get(u) or dict(uid=u, sport=None, race=None, name=None, timezone=None, note=''), manual_tss=None,
                             rpe=None, rescore=True, at=clock.now().isoformat(timespec='seconds'),
                             **({'note': note} if note else {})))
    if problems or not uids:
        raise DataError(f'{len(problems)} of these cannot be scored on your FTP:' if problems else 'Which rides?', problems)
    if not new:
        return result('activities.rescore', 'Nothing to change: they are scored on your FTP already.')
    if apply:
        fixes.put_all(paths, todo)
    was, now, n = sum(float(r['tss']) for r, _ in new.values()), sum(t for _, t in new.values()), len(new)
    return result('activities.rescore', f"{'Scored' if apply else 'Score'} {n} ride{'s' if n > 1 else ''} on your own FTP: {was:.0f} TSS -> "
                  f'about {now:.0f}.', changes=[dict(uid=u, name=f"{r['start'][:10]} {r['name']}", before=round(float(r['tss'])), after=round(t))
                                                for u, (r, t) in new.items()], applied=apply,
                  written=[fixes.file_path(paths)] if apply else [], follow_up=['analyse'], effect=effect(run, new))
