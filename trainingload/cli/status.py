"""tl status, tl sources, tl changes and tl open: what the data is, what needs attention, and what changed."""
import os
from datetime import datetime

from trainingload import connectors, sources
from trainingload.analysis import charts, runs
from trainingload.analysis.runs import latest_run
from trainingload.cli import term
from trainingload.cli.analyse import LEVEL_MARK, finish_with_dashboard, today_facts, unreflected
from trainingload.cli.change import follow_up
from trainingload.cli.term import emit_json
from trainingload.dashboard import build as dashboard
from trainingload.domain import thresholds as thr
from trainingload.ingestion import lifecycle, service
from trainingload.ops import checks as op_checks, follow_up as ops_follow_up, pending
from trainingload.ops.queries import run_summary
from trainingload.athlete import config, event_links, events
from trainingload.platform import changelog, clock, files
from trainingload.platform.errors import DataError
from trainingload.store import connector_state, extracts, layout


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
        host.say(f'  {k:<8} {kind:<8} {who:<11} {m.SUMMARY}')
    host.say('File formats ingest reads (tl ingest <file>, or drop the file in the inbox):')
    host.say('  canonical      a bundle in the toolkit\'s own format (SCHEMA.md), from any source or agent')
    for k, m in sources.ADAPTERS.items():
        host.say(f"  {k:<14} {(m.__doc__ or '').strip().splitlines()[0]}")


EST_SHARE_NOTE = 0.25        # health: mention flat-rate TSS when at least this share of sessions use it


BACKFILL_SHARE_NOTE = 0.5    # health: mention back-filled thresholds when at least this share of scores rest on them


def health(p, src, latest, cfg=None):
    """Pipeline health: what needs attention, each with how to fix it. [{level: warn|info, about, message, fix}].
    Reads the connector run logs, the manifest and the latest run; changes nothing."""
    out = []
    add = lambda level, about, message, fix='': out.append(dict(level=level, about=about, message=message, fix=fix))
    todo = layout.pending(p)
    if todo:
        add('warn', 'data', f'the data folder needs {len(todo)} format change(s) for this version of the toolkit',
            'tl data backup <folder>, then tl data migrate')
    if files.exposed(p.root):
        add('warn', 'privacy', 'other accounts on this computer can open your project folder and its health data',
            'tl data private')
    if not charts.available():
        add('info', 'charts', 'matplotlib is not installed, so runs have no chart images (the dashboard has its own)',
            charts.INSTALL)
    due = op_checks.backup_due(p, clock.today(p), config.backup_warn_days(p)) if src else None
    if due:
        add('warn', 'backup', due, 'tl data backup <folder on another disk> (backup_warn_days in config.json: 0 turns this off)')
    for key, con in connectors.CONNECTORS.items():
        note = con.attention() if hasattr(con, 'attention') else None   # e.g. an API key about to expire
        if note:
            add(note[0], key, note[1], note[2])
        log = connector_state.runs(p, key)
        last = log[-1] if log else None
        if not last:
            continue
        when = last['at'][:16].replace('T', ' ')
        if not last.get('ok'):
            add('warn', key, f"last pull failed ({when}): {last.get('error') or 'unknown error'}", f'tl pull {key}')
        elif last.get('skipped'):
            add('warn', key, f"last pull skipped {len(last['skipped'])} file(s) it couldn't ingest: "
                + ', '.join(last['skipped'][:3]), 'fix or remove them, then tl refresh (the reason was shown at the time)')
        elif last.get('stopped'):
            add('warn', key, f"last pull ({when}) stopped early: {last['stopped']}", f'tl pull {key} --backfill')
        elif last.get('notes') and not last.get('more'):
            add('warn', key, f"last pull ({when}): {'; '.join(last['notes'])}", f'tl pull {key}')
        if last.get('ok') and last.get('more'):
            left = f" ({last['left']} still to fetch)" if last.get('left') else ''
            add('info', key, f'history is being fetched in tranches{left}: each pull takes one',
                f'tl pull {key} --backfill (all of it now, in tranches)')
    old_names = [e['id'] for e in extracts.load_manifest(p)['extracts'] if not extracts.CURRENT_ID.fullmatch(e['id'])]
    if old_names:
        add('info', 'data', f'{len(old_names)} extract(s) still have an older folder name (e.g. {old_names[0]})',
            'tl data relabel (renames them to YYYY-MM-DD-HH-MM_<source>_<method>; the old names keep working)')
    _, ev_problems = events.read(p)
    if ev_problems:
        add('warn', 'events', f'events.csv has {len(ev_problems)} problem(s), e.g. {ev_problems[0]}; the analysis '
            "won't run until they're fixed", 'fix events.csv (tl events lists every problem)')
    else:
        _, lp = event_links.load_links(p, events.read(p)[0])
        if lp:
            add('warn', 'events', f'event_activities.csv: {len(lp)} link(s) left out, e.g. {lp[0]}',
                'fix or remove those rows (tl events unlink <event id> <uid>)')
    legacy = events.not_imported(p, cfg) if cfg else []
    if legacy:
        add('info', 'events', f"config.json still holds {len(legacy)} event(s) or marker(s) that events.csv doesn't have",
            'tl events import')
    elif cfg and cfg.get('legacy_events'):
        add('info', 'events', "config.json's events and markers are all in events.csv now",
            'delete "events" and "markers" from config.json')
    man = extracts.load_manifest(p)
    for x in lifecycle.superseded_exports(man):
        add('info', 'data', f"Export {x['id']} ({x['mb']:.0f} MB) is superseded by the newer full export "
            f"{x['by']}, which holds all its history", f"tl data retire {x['id']}")
    garmin = lifecycle.with_locations(man)
    if garmin:
        add('info', 'data', f"{len(garmin)} Garmin extract{'s' if len(garmin) > 1 else ''} from before v0.10.2 may hold "
            'where each activity started and ended (coordinates and place names the toolkit never reads); trimming '
            'takes them out and changes no data (ADR 0030)', 'tl data trim --garmin')
    exports = {'strava_export': 'Strava export', 'whoop_export': 'WHOOP export', 'apple_health_export': 'Apple Health export'}   # ADR 0016
    for e in extracts.active(man):
        if e.get('adapter') in exports and not e.get('trimmed'):
            add('info', 'data', f"{exports[e['adapter']]} {e['id']} is stored whole ({(e.get('bytes') or 0) / 1e6:.0f} MB, with "
                'messages, contacts and photos the toolkit never reads)', f"tl data trim {e['id']}")
    newest = {}
    for e in extracts.active(man):
        newest[service.source_of(e)] = e
    for s, e in newest.items():
        if e.get('partial') or e.get('failed_windows'):
            n = len(e.get('failed_windows') or [])
            add('warn', s, f"latest extract {e['id']} is incomplete" + (f' ({n} date windows failed)' if n else ' (partial pull)'),
                f'tl pull {s}' + (' --full' if e.get('mode') == 'full' else ''))
        else:   # an earlier pull's, still missing: the next pull asks again, a few times
            for k, g in service.gaps(man, s).items():
                given_up = g['tries'] >= service.GAP_TRIES
                add('warn', s, f"{k} {'from ' + g['since'] if g['since'] else 'of your full history'} failed to download and "
                    f"{'is' if k in ('hrv', 'rhr', 'sleep', 'weight') else 'are'} still missing"
                    + (f" after {g['tries']} more tries" if given_up else '; the next pull asks again'),
                    f'tl pull {s}' + (' --full' if given_up else ''))
    gone = len(lifecycle.deleted_at_source(p)) if src else 0
    if gone:
        add('info', 'data', f'{gone} activities are no longer at their source (probably deleted there)',
            'tl data deleted, then tl data forget --deleted if they should not count')
    retired, forgotten = sum(1 for e in man['extracts'] if e.get('retired')), len(extracts.tombstones(man))
    if retired or forgotten:
        add('info', 'data', f'{retired} retired extract(s), {forgotten} forgotten activit{"y" if forgotten == 1 else "ies"} '
            'are left out of the analysis', 'tl data status lists them')
    waiting = pending.Pending(p).list()
    if waiting:
        add('info', 'changes', f'{len(waiting)} proposed change(s) waiting for your yes (e.g. {waiting[0]["summary"]})',
            'tl changes pending')
    if latest:
        run = os.path.join(p.runs, latest['run'])
        try:
            runs.check(run)
        except DataError as e:
            add('warn', 'analysis', str(e), 'tl analyse')
            return out
        r = runs.Run(run)
        m = r.metrics
        new, gone_since = unreflected(p, run)
        if new or gone_since:
            add('warn', 'analysis', f"the latest analysis ({latest['run']}) doesn't reflect the current data"
                + (f" ({len(new)} extract(s) ingested since)" if new else ' (extracts retired since)'), 'tl analyse')
        odd = op_checks.open_findings(p)['findings']
        if odd:
            add('warn', 'data', f"{len(odd)} thing{'s' if len(odd) > 1 else ''} in your data look{'' if len(odd) > 1 else 's'} "
                f"wrong, e.g. {odd[0]['message']}", 'tl check lists them; tl check ok <id> marks one as fine')
        tc = m.get('tss_method_counts') or {}
        total = sum(tc.values())
        if total and tc.get('est', 0) / total >= EST_SHARE_NOTE:
            add('info', 'analysis', f"{tc['est']} of {total} sessions ({tc['est'] / total:.0%}) have no power or usable "
                'heart rate, so their TSS is a flat rate per hour',
                'another source with HR or power for those sessions (e.g. a Strava export) would replace the estimates')
        sw = (m.get('thresholds') or {}).get('scored_with') or {}
        for f, label in (('ftp_w', 'FTP'), ('lthr', 'LTHR')):
            n = sum((sw.get(f) or {}).values())
            b = (sw.get(f) or {}).get('backfill', 0)
            if n and b / n >= BACKFILL_SHARE_NOTE:
                add('info', 'analysis', f'{b} of {n} sessions scored with {label} use a back-filled value (none known '
                    'for their date)', 'add dated test results to config.json -> thresholds.history')
        fixes = m.get('corrections') or {}
        if fixes.get('problems'):
            x = fixes['problems']
            add('warn', 'activities', f"{len(x)} correction(s) left out of the last analysis, e.g. {x[0]}",
                'tl activities uncorrect <uid> (or fix activity_corrections.csv)')
        for r in fixes.get('redundant') or []:
            add('info', 'activities', f"{r['uid']}: the source now says the same {' and '.join(r['fields'])} as your "
                'correction', f"tl activities uncorrect {r['uid']}")
        sugg = (m.get('races') or {}).get('suggestions') or []
        unused = [x for x in (m.get('races') or {}).get('link_problems') or [] if 'analysed activities' in x]
        if unused:
            add('warn', 'events', f'{len(unused)} linked activit{"y" if len(unused) == 1 else "ies"} left out of the last '
                f'analysis, e.g. {unused[0]}', 'tl events unlink <event id> <uid>, or tl data unforget <uid>')
        if sugg:
            add('info', 'events', f"{len(sugg)} session(s) tagged as a race at the source aren't in events.csv "
                f"(latest {sugg[-1]['date']} {sugg[-1]['name']})".rstrip(), 'tl events lists them; add a row to events.csv for each race')
        for f, h in ((m.get('thresholds') or {}).get('likely_high') or {}).items():
            add('warn', 'analysis', thr.high_text(f, h),
                f'after checking it, add {{"from": "{h["date"]}", "{f}": {h["suggest"]}}} to thresholds.history in '
                'scripts/config.json, then tl analyse (sessions from that date are rescored)')
        for f, c in ((m.get('thresholds') or {}).get('compared') or {}).items():
            if c.get('held') and c.get('in_use'):
                add('info', 'analysis', f"{thr.LABELS[f]} estimate {c['estimate']:g} W is {thr.held_text(c['held'])}",
                    f'a test, or add a dated {f} to thresholds.history in scripts/config.json')
        n_runs = (m.get('thresholds') or {}).get('runs_on_general_lthr') or 0
        if n_runs:
            add('info', 'analysis', f"{n_runs} run{'s' if n_runs > 1 else ''} scored from heart rate with your general "
                '(cycling) LTHR; a running threshold (LTHR, pace or running FTP) scores runs more accurately',
                'set thresholds.run_lthr or run_threshold_pace in config.json, or pull again from Garmin (tl refresh) '
                'if your watch knows them')
    return out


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
    elif any(unreflected(p, os.path.join(p.runs, latest['run']))):
        nxt = 'tl analyse (the data changed since the last analysis)'
    return dict(ok=True, today=str(today), sources=src, inbox_waiting=[os.path.basename(f.path) for f in waiting],
                deleted_at_source=gone, health=health(p, src, latest, cfg), latest_analysis=latest,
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
    if d['health']:
        ui.section('Health')
        ui.checklist([dict(name=h['about'], level='warn' if h['level'] == 'warn' else 'info', detail=h['message'],
                           fix=h['fix']) for h in sorted(d['health'], key=lambda h: h['level'] != 'warn')])
    ui.footer('Up to date' if not d['next'] else 'Something to do', level='ok' if not d['next'] else 'warn',
              next=d['next'] or 'nothing: train, and tl refresh tomorrow')
