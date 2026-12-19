"""tl status, tl sources, tl changes and tl open: what the data is, what needs attention, and what changed."""
import os
from datetime import datetime

from trainingload import connectors, sources
from trainingload.analysis import runs
from trainingload.analysis.runs import latest_run
from trainingload.cli import term
from trainingload.cli.analyse import LEVEL_MARK, finish_with_dashboard, today_facts
from trainingload.cli.change import follow_up
from trainingload.cli.term import emit_json
from trainingload.dashboard import build as dashboard
from trainingload.ingestion import lifecycle, service
from trainingload.ops import actions as op_actions, follow_up as ops_follow_up, health, pending
from trainingload.ops.queries import run_summary
from trainingload.athlete import config
from trainingload.platform import changelog, clock
from trainingload.platform.errors import DataError


STALE_DAYS = 3   # status suggests a refresh after this many days without new data


def cmd_open(p, a, host):
    run = latest_run(p)
    if a.run:   # a run folder name (as `tl status` shows it) or a path
        run = a.run if os.path.isdir(a.run) else os.path.join(p.runs, a.run)
        if not runs.is_run(run):
            raise DataError(f'No analysis run {a.run!r} in {p.runs}.')
    dashboard.build(p, run)
    finish_with_dashboard(p, run, host, not a.no_open)


def cmd_changes(p, a, host):
    """tl changes: what was changed in your files, when, and from where (the CLI, tl serve or an assistant).
    tl changes pending | apply <id> | discard <id>: the changes proposed and waiting for a yes (ops/pending.py)."""
    if a.action:
        return cmd_pending(p, a, host)
    rows = changelog.read(p, a.last)
    if a.json:
        emit_json(dict(ok=True, changes=rows))
        return
    if not rows:
        host.say('No changes recorded yet. Plan, event, threshold and data changes are recorded from this version on.')
        return
    for r in rows:
        host.say(f"{r.get('at', '?')}  {r.get('via', '?'):<9} {r.get('op', '?'):<16} {r.get('summary', '')}")


def cmd_pending(p, a, host):
    store = pending.Pending(p)
    if a.action == 'pending':
        rows = store.list()
        if a.json:
            return emit_json(dict(ok=True, pending=rows))
        if not rows:
            return host.say('Nothing waiting for your yes.')
        for r in rows:
            host.say(f"{r['id']}  {r['op']:<14} {r['summary']}  (proposed {r['proposed']} via {r['via']}, "
                     f"until {r['until']})")
            for w in r['warnings']:
                host.say(f'    ! {w}')
        return host.say('Apply one with tl changes apply <id>, or drop it with tl changes discard <id>.')
    if not a.id:
        raise DataError(f'tl changes {a.action} needs a change id (tl changes pending lists them).')
    if a.action == 'discard':
        store.discard(a.id)
        return emit_json(dict(ok=True, discarded=a.id)) if a.json else host.say(f'Discarded {a.id}.')
    r = store.apply(a.id, clock.today(p))
    r = ops_follow_up(r, follow_up(p, host))
    if a.json:
        return emit_json(dict(ok=True, **r))
    if r.get('follow_up_error'):
        term.reporter_for(host).fail(r['warnings'][0])
    host.say(r['summary'] if r.get('applied') else r.get('note') or 'Nothing written.')
    if r.get('change_id'):
        host.say(f"New preview: {r['change_id']}. Apply it with tl changes apply {r['change_id']}.")


def cmd_sources(p, a, host):
    host.say('Connectors (tl pull <key>; tl refresh runs ' + ', '.join(
        (config.load_optional(p).get('connectors') or {}).get('refresh') or connectors.DEFAULT_REFRESH) + '):')
    cfg = config.load_optional(p).get('connectors') or {}
    for k, m in connectors.CONNECTORS.items():
        kind = connectors.kind(k, cfg.get(k))
        who = 'unattended' if kind in connectors.UNATTENDED else 'needs you'
        use = 'any use' if k in connectors.for_cloud() else 'personal'
        host.say(f'  {k:<8} {kind:<8} {who:<11} {use:<9} {m.SUMMARY}')
        host.say(f'  {"":<40} {m.TERMS}')
    host.say('File formats ingest reads (tl ingest <file>, or drop the file in the inbox):')
    host.say('  canonical      a bundle in the toolkit\'s own format (docs/SCHEMA.md), from any source or agent')
    for k, m in sources.ADAPTERS.items():
        host.say(f"  {k:<14} {(m.__doc__ or '').strip().splitlines()[0]}")


def connector_notes():
    """{key: what the connector says needs attention (an API key about to expire), or None}, for the health report."""
    return {key: con.attention() if hasattr(con, 'attention') else None for key, con in connectors.CONNECTORS.items()}


def refreshable(cfg):
    """The sources tl refresh can fetch here: its connectors that are set up, the inbox aside."""
    keys = (cfg.get('connectors') or {}).get('refresh') or connectors.DEFAULT_REFRESH
    cons = {k: connectors.CONNECTORS[k] for k in keys if k in connectors.CONNECTORS}
    return {k for k, con in cons.items() if con.KIND != 'folder' and (not hasattr(con, 'ready') or con.ready()[0])}


def status_data(p, host):
    """Everything `tl status` reports, as data. Reads only; changes nothing."""
    cfg, today = config.load_optional(p), clock.today(p)
    s, pulls = service.status(p, cfg), service.last_pulls(p)
    src = {}
    for k, (n, cov) in s['by_source'].items():
        last = pulls.get(k)
        src[k] = dict(activities=n, last_activity=cov['last'], last_pull=last,
                      days_since_pull=(today - datetime.strptime(last, '%Y-%m-%d').date()).days if last else None)
    ictx = connectors.Context(p, {}, (cfg.get('connectors') or {}).get('inbox') or {}, host)
    waiting = connectors.inbox.pull(ictx) if os.path.isdir(connectors.inbox.folder(ictx)) else []
    try:
        latest = run_summary(latest_run(p))
    except DataError:
        latest = None
    plan = dashboard.find_plan(p, today)
    gone = len(lifecycle.deleted_at_source(p)) if src else 0
    can = refreshable(cfg)   # an export brought in by hand isn't something a refresh can renew
    stale = [k for k, v in src.items() if k in can and v['days_since_pull'] is not None and v['days_since_pull'] >= STALE_DAYS]
    nxt = None
    if not src:
        nxt = 'tl refresh (nothing ingested yet; see README -> Your first hour)'
    elif stale or waiting:
        nxt = 'tl refresh' + (f" ({', '.join(stale)} not pulled for {STALE_DAYS}+ days)" if stale else ' (files waiting in the inbox)')
    elif latest is None:
        nxt = 'tl analyse'
    elif latest['as_of'] < str(today):
        nxt = f"tl refresh (today isn't analysed yet: the numbers are from {latest['as_of']})"
    elif any(health.unreflected(p, os.path.join(p.runs, latest['run']))):
        nxt = 'tl analyse (the data changed since the last analysis)'
    try:
        acts = op_actions.listing(p, today)['actions'] if latest else []
    except DataError:
        acts = []   # an analysis from before actions: tl refresh makes one
    urgent = [x for x in acts if x['status'] in op_actions.URGENT]
    if nxt is None and urgent:
        nxt = f"tl actions ({op_actions.headline(urgent[0])})"
    return dict(ok=True, today=str(today), sources=src, actions=acts, inbox_waiting=[os.path.basename(f.path) for f in waiting],
                deleted_at_source=gone, health=health.report(p, bool(src), (latest or {}).get('run'), cfg, connector_notes()), latest_analysis=latest,
                next_race=(latest or {}).get('next_race'), plan=os.path.basename(plan) if plan else None, next=nxt)


def cmd_status(p, a, host):
    d = status_data(p, host)
    if a.json:
        emit_json(d)
        return
    ui = term.reporter_for(host)
    ui.section('Data')
    if not d['sources']:
        ui.info('Nothing ingested yet.')
    else:
        ago = lambda n: '' if n is None else 'today' if n == 0 else f'{n} day{"s" if n != 1 else ""} ago'
        ui.table([[k, v['activities'], v['last_activity'] or '-', f"{v['last_pull'] or '-'} {ago(v['days_since_pull'])}".strip()]
                  for k, v in d['sources'].items()], head=['source', 'activities', 'latest activity', 'last pull'],
                 align=['left', 'right'])
    if d['inbox_waiting']:
        ui.warn(f"inbox: {len(d['inbox_waiting'])} waiting: " + ', '.join(d['inbox_waiting'][:3]))
    la = d['latest_analysis']
    ui.section('Today' + (f" · {la['as_of']}" if la else ''))
    if la:
        r = la['readiness']
        ui.say(f"{ui.mark(LEVEL_MARK.get(r['level'], 'info'))} Readiness: {r['verdict']}")
        ui.checklist([dict(name=x['key'], level=LEVEL_MARK.get(x['level'], 'info'),
                           detail=f"{x['value']}  {x['label']}") for x in r['signals']])
        ui.facts(today_facts(la) + [('plan', d['plan'] or 'none (optional: tl plan <folder>, see README)'),
                                    ('run', la['run'])])
    else:
        ui.info('Analysis: none yet.')
    shown = [x for x in d['actions'] if x['status'] != 'ok']
    if shown:
        ui.section('Actions')
        ui.checklist([dict(name=x['label'], level='warn' if x['status'] in ('overdue', 'due') else 'info',
                           detail=op_actions.headline(x).split(': ', 1)[1]) for x in shown])
    if d['health']:
        ui.section('Health')
        ui.checklist([dict(name=h['about'], level='warn' if h['level'] == 'warn' else 'info', detail=h['message'],
                           fix=h['fix']) for h in sorted(d['health'], key=lambda h: h['level'] != 'warn')])
    ui.footer('Up to date' if not d['next'] else 'Something to do', level='ok' if not d['next'] else 'warn',
              next=d['next'] or 'nothing: train, and tl refresh tomorrow')
