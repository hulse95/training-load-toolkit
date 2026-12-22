"""What the dashboard's Data review tab shows: the latest analysis's data checks not yet marked fine (ADR 0044), the
corrections in force (ADR 0036) and the sessions added by hand. Read when the page is built, from the run and the
athlete's own files; the page explains how to change each."""
from datetime import timedelta

from trainingload.analysis import runs
from trainingload.athlete import activity_corrections, data_reviews

RECENT_DAYS = 90   # as tl check: older findings only with --all
MAX_SHOWN = 50


def gather(paths, run_dir, as_of, recent):
    """{findings, older, reviewed, corrections, problems, manual}. recent: the page's recent activities, to name them."""
    names = {r.get('uid'): f"{str(r.get('start') or '')[:10]} {r.get('name') or r.get('type') or ''}".strip() for r in recent}
    try:
        done = data_reviews.read(paths)
    except Exception:   # noqa: BLE001 - a broken data_reviews.csv: tl check says what is wrong; the page shows it all
        done = {}
    run = runs.Run(run_dir)
    rows = [dict(r, uids=r['uids'].split()) for r in run.rows('checks')] if run.has('checks') else []
    left = [f for f in rows if f['id'] not in done]
    since = str(as_of - timedelta(days=RECENT_DAYS))
    shown = sorted((f for f in left if f['date'] >= since), key=lambda f: (f['date'], f['id']), reverse=True)
    for f in shown:
        f['names'] = [names.get(u, u) for u in f['uids']]
    fixes, problems = activity_corrections.read(paths)
    corrections = [dict(uid=c['uid'], name=names.get(c['uid'], c['uid']), fields=activity_corrections.corrected_fields(c),
                        sport=c.get('sport'), tss=activity_corrections.tss_text(c) or None, race=c.get('race'), timezone=c.get('timezone'),
                        note=c.get('note') or '', at=c.get('at') or '') for c in fixes]
    manual = [dict(uid=r['uid'], name=names.get(r['uid'], r['uid'])) for r in recent if str(r.get('uid', '')).startswith('manual:')]
    return dict(findings=shown[:MAX_SHOWN], more=max(0, len(shown) - MAX_SHOWN), older=len(left) - len(shown),
                reviewed=len(rows) - len(left), corrections=sorted(corrections, key=lambda c: c['at'], reverse=True),
                problems=problems, manual=manual)
