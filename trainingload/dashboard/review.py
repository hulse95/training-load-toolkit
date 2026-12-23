"""What the dashboard's Data & tools tab shows: the latest analysis's data checks not yet marked fine (ADR 0044, 0077), the
corrections in force (ADR 0036) and the sessions added by hand. Read when the page is built, from the run and the
athlete's own files; the page explains how to change each."""
from datetime import timedelta

from trainingload.analysis import effect, runs
from trainingload.athlete import activity_corrections, data_reviews

RECENT_DAYS = 90   # as tl check: older findings only with --all
MAX_SHOWN = 300   # of the older ones, those that count most


def _weighed(run, found):
    """Each finding with its activities' names, impact (the TSS in question) and, for rides scored on a wrong FTP, effect: what
    scoring them on yours does to fitness."""
    acts = {r['uid']: r for r in run.rows('activities')}
    for f in found:
        rows = [acts[u] for u in f['uids'] if u in acts]
        f['names'] = [f"{acts[u]['start'][:10]} {acts[u]['name'] or acts[u]['type']}".strip() if u in acts else u for u in f['uids']]
        f['impact'] = round(sum(float(r['tss'] or 0) for r in rows))
        own = {r['uid']: (r, effect.own_tss(run, r)) for r in rows} if f['check'] == 'source_ftp' else {}
        if own and all(t is not None for _, t in own.values()):
            f['effect'] = effect.effect(run, own)
            f['impact'] = abs(f['effect']['tss']) if f['effect'] else 0
    return found


def gather(paths, run_dir, as_of, recent):
    """{findings (the last 90 days, newest first), old (earlier, those that count most first), more, older, reviewed, fine,
    corrections, problems, manual}. recent: the page's recent activities, for the ones added by hand."""
    try:
        done = data_reviews.read(paths)
    except Exception:   # noqa: BLE001 - a broken data_reviews.csv: tl check says what is wrong; the page shows it all
        done = {}
    run = runs.Run(run_dir)
    rows = [dict(r, uids=r['uids'].split()) for r in run.rows('checks')] if run.has('checks') else []
    left = _weighed(run, [f for f in rows if f['id'] not in done])
    since = str(as_of - timedelta(days=RECENT_DAYS))
    shown = sorted((f for f in left if f['date'] >= since), key=lambda f: (f['date'], f['id']), reverse=True)
    old = sorted((f for f in left if f['date'] < since), key=lambda f: (-f['impact'], f['id']))
    fine = [dict(id=f['id'], message=f['message'], note=done[f['id']].get('note') or '') for f in rows if f['id'] in done]
    names = {r['uid']: f"{r['start'][:10]} {r['name'] or r['type']}".strip() for r in run.rows('activities')}
    fixes, problems = activity_corrections.read(paths)
    corrections = [dict(uid=c['uid'], name=names.get(c['uid'], c['uid']), fields=activity_corrections.corrected_fields(c),
                        sport=c.get('sport'), tss=activity_corrections.tss_text(c) or None, race=c.get('race'), timezone=c.get('timezone'),
                        note=c.get('note') or '', at=c.get('at') or '') for c in fixes]
    manual = [dict(uid=r['uid'], name=names.get(r['uid'], r['uid'])) for r in recent if str(r.get('uid', '')).startswith('manual:')]
    return dict(findings=shown, old=old[:MAX_SHOWN], more=max(0, len(old) - MAX_SHOWN), older=len(old), reviewed=len(fine), fine=fine,
                corrections=sorted(corrections, key=lambda c: c['at'], reverse=True), problems=problems, manual=manual)
