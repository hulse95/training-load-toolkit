"""tl: the training-load toolkit in one command.

Everyday
  tl refresh                 pull new data from every connector, ingest it, analyse, open the dashboard
  tl status                  what you have, how fresh it is, today's numbers, and what to do next
  tl open [run]              open the dashboard (default: the latest run)
  tl mcp                     an MCP server (stdio) for AI assistants: Claude, ChatGPT desktop, VS Code, Cursor, ...
                             (--print-config: the lines to add to a client's settings)
  tl tools [--format mcp|anthropic|openai]   the same tools as definitions for any model's API
  tl tools call <tool> [--args JSON]         run one tool (get_today, propose_move_session, apply_change, ...)
  tl serve                   the dashboard as a local app: add events, record thresholds, make, move, skip and adapt
                             plan sessions from the page (127.0.0.1 only; Ctrl-C stops it)

Data
  tl pull <connector>        pull from one connector and ingest it (tl sources lists them)
  tl pull garmin --print-script   print the filled-in Garmin pull script instead (for an agent or manual paste)
  tl pull garmin --full      request all history again (quarterly: picks up old edits and deletions)
  tl pull <api> --backfill   fetch history's per-second data in tranches until done (Ctrl-C stops; progress is kept)
  tl ingest <file>           ingest one file you already have (Strava export, FIT/TCX/GPX, JSON bundle)
  tl sources                 list connectors and the file formats ingest reads
  tl connect garmin          once: keep your Garmin personal API key in the keychain, so pulls need no browser
                             (--check: what Garmin offers the key; --disconnect: remove it)
  tl data <status|window|rebuild|verify>   extract management (same as scripts/ingest.py)
  tl data <retire|restore|deleted|forget|unforget>   leave an extract or activities out, reversibly
  tl data backup <folder>    one verified zip of everything that can't be regenerated (keep it off this machine)

Races and events
  tl events                  list events.csv (races, camps, illness, injury, tests) and check it for problems
  tl events import           copy config.json's old events and markers into events.csv (created if missing)
  tl events add --name N --start D --type T [--end D --priority A --limits only:run ...]
                             add a race, trip, illness or test; then the analysis runs again
  tl events edit <id> [--start D --end D --result ... ]   change an event (its id stays)

Thresholds
  tl thresholds              the dated thresholds you've recorded (config.json -> thresholds.history)
  tl thresholds set [--from D] --ftp-w 280 [--lthr 172 --run-threshold-pace 4:20 ...]
                             record a new value from a date (a test, a race); sessions from then are rescored

Analysis and plans
  tl analyse [--as-of DATE]  a new analysis run, then the dashboard
  tl plan new --hours 6-10 [--event ID --start D --approach balanced --sports bike,run]
                             a plan generated for a race (default: your next A race) and the hours you have
  tl plan move <day> <to day> [--slot N]   move a session (days: 2026-12-17, today, tomorrow, thu)
  tl plan skip <day> [--slot N]            take a session out of the plan
  tl plan <folder> [--json]  build a training plan, then refresh the dashboard
  tl plan adapt [<folder>] [--apply] [--json]
                             what you did against the plan, and changes it proposes (written with --apply)
  tl prune [--delete]        list (or delete) old analysis runs: keeps recent ones, one per month, and any a
                             plan uses or you added notes to

Changes (events add/edit, thresholds set, plan new/move/skip) show what they'd do first: on a terminal they ask,
elsewhere --apply writes. The previous plan is kept in its revisions/ folder, config.json as config.json.bak.
Most commands open the dashboard when they change it. --no-open touches nothing on screen: no dashboard, no browser
tab, no clipboard (for agents and scripts). tl status --json and tl refresh --json print one JSON object on stdout,
with progress messages on stderr.
Settings: config.json -> connectors (which connectors `refresh` uses, and each one's settings; see RUNBOOK.md).
"""
import argparse, json, os, sys, time
from datetime import datetime

from trainingload import connectors, sources
from trainingload.analysis import runs
from trainingload.analysis.runs import latest_run
from trainingload.cli import ingest as ingest_cli, plan as plan_cli, term
from trainingload.cli.analyse import LEVEL_MARK, finish_with_dashboard, run_with_progress as analyse, today_facts
from trainingload.cli.change import EVENT_FIELDS, THRESHOLD_ARGS, cmd_event_change, cmd_plan_change, cmd_thresholds
from trainingload.cli.connect import cmd_connect
from trainingload.cli.host import TerminalHost
from trainingload.cli.term import emit_json
from trainingload.dashboard import build as dashboard
from trainingload.domain import thresholds as thr
from trainingload.ingestion import service
from trainingload.ops import plan as op_plan
from trainingload.ops.queries import run_summary
from trainingload.plan import build as plan_build, revise as plan_revise
from trainingload.platform import changelog, clock, config, events, files, paths as paths_mod
from trainingload.web import server as web_server
from trainingload.assist import catalogue as assist_catalogue, formats as assist_formats, mcp as assist_mcp
from trainingload.platform.errors import DataError, ToolkitError
from trainingload.store import connector_state, extracts, master

STALE_DAYS = 3   # status suggests a refresh after this many days without new data


# ---------------------------------------------------------------- building blocks
def pull_and_ingest(p, cfg, key, host, ingest_options=None, full=False, backfill=False):
    """Run one connector and ingest what it returns. Returns the ingest results. A folder connector reports a bad
    file and carries on with the rest; any other connector's failure is raised. Every run is logged with the
    connector's state (store.connector_state); the state itself is saved only if everything was ingested."""
    con = connectors.get(key)
    ctx = connectors.Context(paths=p, window=service.window(p, key, full=full), host=host,
                             settings=(cfg.get('connectors') or {}).get(key) or {}, state=connector_state.load(p, key),
                             backfill=backfill)
    run = dict(at=clock.now().isoformat(timespec='seconds'), ok=False, full=bool(full), files=[], skipped=[], notes=[])
    if backfill:
        run['backfill'] = True
    try:
        results = _ingest_pulled(p, con, ctx, host, ingest_options, run)
    except BaseException as e:
        run['error'] = str(e) or type(e).__name__
        connector_state.record(p, key, run)
        raise
    run['ok'] = True
    connector_state.record(p, key, run, state=ctx.state if not run['skipped'] else None)
    return results


def _ingest_pulled(p, con, ctx, host, ingest_options, run):
    ui = term.reporter_for(host)
    pulled = con.pull(ctx)
    if not any(f.path for f in pulled):
        ui.info(f'Nothing new from {con.NAME}.')
    # tranches: what's still to fetch, and whether the service asked to wait (tl pull --backfill, tl status)
    run.update(more=any(f.more for f in pulled), left=sum(f.left or 0 for f in pulled) or None,
               wait_s=max((f.wait_s for f in pulled if f.wait_s), default=None),
               stopped='; '.join(f.stopped for f in pulled if f.stopped))
    results = []
    for f in (f for f in pulled if f.path):
        name = os.path.basename(f.path.rstrip(os.sep))
        if f.note:
            ui.warn(f'Note: {f.note}')
            run['notes'].append(f.note)
        try:
            with ui.progress(f'reading {name}') as prog:
                r = service.ingest(p, f.path, f.adapter, ingest_options, keep=not f.remove_after_ingest, progress=prog)
        except service.AlreadyIngested as e:
            if not f.remove_after_ingest:
                raise
            if e.retired:   # the user may mean to use it again: keep the file and say how (tl data restore)
                ui.warn(f'{name} (left in place): {e}')
                run['skipped'].append(name)
                continue
            service.remove_input(f.path)   # an identical copy is already in extracts/
            ui.info(f'{name}: already ingested as extract {e.extract_id}; removed from the inbox.')
            continue
        except DataError as e:
            if con.KIND != 'folder':
                raise
            ui.warn(f'Skipped {name} (left in place): {e}')
            run['skipped'].append(name)
            for d in e.details[:5]:
                ui.detail(f'- {d}', indent=4)
            continue
        for w in r['warnings']:
            ui.warn(w)
        ui.ok(f"Ingested {name} as {r['source']}: {merge_summary(r['merge'])}.")
        results.append(dict(r, file=os.path.basename(f.path)))
        run['files'].append(name)
    return results


merge_summary = ingest_cli.merge_summary   # what an ingest changed, in words


def latest_as_of(p):
    try:
        return files.read_json(os.path.join(latest_run(p), 'metrics.json'))['as_of']
    except DataError:
        return None


def headline(s):
    return [f"Readiness: {s['readiness']['verdict']} ({s['readiness']['level']}). {s['readiness']['advice']}",
            f"Fitness (CTL) {s['ctl']} · fatigue (ATL) {s['atl']} · form (TSB) {s['tsb']:+} ({s['form_zone']}) · "
            f"goal CTL {s['goal_ctl']} (gap {s['gap_to_goal_ctl']})"]


# ---------------------------------------------------------------- commands
def cmd_refresh(p, a, host):
    cfg = config.load_config(p)   # a problem in events.csv shouldn't stop a pull; the analysis reports it
    chosen = a.source or (cfg.get('connectors') or {}).get('refresh')
    keys = chosen or list(connectors.DEFAULT_REFRESH)
    for k in keys:
        connectors.get(k)   # unknown keys fail before anything runs
    ingested, failed, report = 0, [], {}
    ui = term.reporter_for(host)
    for k in keys:
        ui.section(connectors.get(k).NAME)
        ready = getattr(connectors.get(k), 'ready', None)
        if ready and not chosen:   # not set up, and only here by default: say so and go on
            ok, why = ready()
            if not ok:
                ui.info(f'Skipped: {why}')
                report[k] = dict(ok=True, skipped=why, ingested=[])
                continue
        try:
            results = pull_and_ingest(p, cfg, k, host)
            ingested += len(results)
            last = (connector_state.runs(p, k) or [{}])[-1]
            report[k] = dict(ok=True, ingested=[{x: r[x] for x in ('file', 'source', 'extract_id', 'merge', 'warnings')}
                                                for r in results],
                             **({'more': True, 'left': last.get('left')} if last.get('more') else {}))
        except ToolkitError as e:
            failed.append(k)
            report[k] = dict(ok=False, error=str(e), details=list(e.details))
            ui.fail(f'Failed: {e}')
            for d in e.details[:5]:
                ui.detail(f'- {d}', indent=4)
    today = str(clock.today(p))
    analysed = bool(ingested or latest_as_of(p) != today)
    try:
        ui.section('Analysis')
        if analysed:
            out = analyse(p, clock.today(p), host)
        else:
            out = latest_run(p)
            ui.info(f'No new data, and today is already analysed ({os.path.basename(out)}).')
        summary = finish_with_dashboard(p, out, host, not a.no_open)
    except ToolkitError as e:
        if a.json:   # an agent still gets one parseable result
            emit_json(dict(ok=False, connectors=report, analysed=False, today=None, error=str(e)))
        raise
    if a.json:
        emit_json(dict(ok=not failed, connectors=report, analysed=analysed, today=summary))
    if failed:
        raise ToolkitError(f'Refresh finished, but {", ".join(failed)} failed (see above). Fix it and run tl refresh again.')


TRANCHE_MAX = 500        # tl pull --backfill: tranches in one run, at most
TRANCHE_MAX_WAIT_S = 3600   # a rate-limit wait longer than this ends the run instead


def backfill(p, a, host):
    """tl pull <key> --backfill: pull tranche after tranche, each ingested on its own, until the connector has
    nothing more to fetch. Waits when the service asks (rate limit), stops on Ctrl-C (between or during a tranche:
    every finished tranche is kept), on a failure, or when a tranche stops early for another reason."""
    con = connectors.get(a.connector)
    cfg = config.load_optional(p)
    settings = (cfg.get('connectors') or {}).get(con.KEY) or {}
    if not (hasattr(con, 'tranches') and con.tranches(settings)):
        raise ToolkitError(f'{con.NAME} has no backfill: only API connectors fetch history in tranches '
                           f'({"connect a key with tl connect " + con.KEY if con.KEY == "garmin" else "see tl sources"}).')
    ui = term.reporter_for(host)
    n = got = 0
    before = None   # activities left after the previous tranche
    try:
        while n < TRANCHE_MAX:
            n += 1
            ui.section(f'{con.NAME}: tranche {n}')
            new = len(pull_and_ingest(p, cfg, con.KEY, host, service.parse_options(a.option), backfill=True))
            got += new
            last = connector_state.runs(p, con.KEY)[-1]
            if not last.get('more'):
                ui.ok(f'{con.NAME}: history complete after {n} tranche(s).')
                break
            left = f" ({last['left']} left)" if last.get('left') else ''
            wait = last.get('wait_s')
            if not wait and not last.get('stopped') and (not new or (last.get('left') and last['left'] == before)):
                # nothing came in, or the same ones failed again: another tranche now would do the same
                ui.warn(f'Stopped after tranche {n}: no progress (the downloads that are left keep failing; '
                        f'tl status shows why). Run tl pull {con.KEY} --backfill again later{left}.')
                break
            before = last.get('left')
            if wait and wait <= TRANCHE_MAX_WAIT_S:
                with ui.waiting(f'{con.NAME} rate limit: waiting {round(wait / 60) or 1} min before the next tranche{left} '
                                '(Ctrl-C stops; finished tranches are kept)', timeout=wait):
                    time.sleep(wait)
            elif last.get('stopped'):
                ui.warn(f"Stopped after tranche {n}: {last['stopped']}. Run tl pull {con.KEY} --backfill again later{left}.")
                break
            elif wait:
                ui.warn(f'{con.NAME} asks to wait {round(wait / 3600, 1)} h: run tl pull {con.KEY} --backfill again then{left}.')
                break
    except KeyboardInterrupt:
        ui.warn(f'Stopped. Every finished tranche is kept; tl pull {con.KEY} --backfill continues from there.')
    if got and a.analyse:
        finish_with_dashboard(p, analyse(p, clock.today(p), host), host, not a.no_open)
    elif got:
        ui.info('Run `tl analyse` (or `tl refresh`) to update the analysis and dashboard.')


def cmd_pull(p, a, host):
    con = connectors.get(a.connector)
    if a.backfill:
        return backfill(p, a, host)
    if a.print_script:
        if not hasattr(con, 'script'):
            raise ToolkitError(f'{con.NAME} has no script to print (only browser connectors do).')
        host.say(con.script(service.window(p, a.connector, full=a.full)))
        return
    ui = term.reporter_for(host)
    ui.section(con.NAME)
    results = pull_and_ingest(p, config.load_optional(p), a.connector, host, service.parse_options(a.option), a.full)
    if results and a.analyse:
        finish_with_dashboard(p, analyse(p, clock.today(p), host), host, not a.no_open)
    elif results:
        ui.info('Run `tl analyse` (or `tl refresh`) to update the analysis and dashboard.')


def cmd_ingest(p, a, host):
    ingest_cli.cmd_ingest(p, a, term.reporter_for(host))
    if a.analyse:
        finish_with_dashboard(p, analyse(p, clock.today(p), host), host, not a.no_open)


def cmd_analyse(p, a, host):
    as_of = datetime.strptime(a.as_of, '%Y-%m-%d').date() if a.as_of else clock.today(p)
    finish_with_dashboard(p, analyse(p, as_of, host, a.label), host, not a.no_open)


def cmd_plan(p, a, host):
    if a.args[0] == 'adapt':
        return cmd_plan_adapt(p, a, host)
    if a.args[0] in ('new', 'move', 'skip') and not os.path.isdir(a.args[0]):
        return cmd_plan_change(p, a, host)
    if len(a.args) != 1 or a.apply:
        raise DataError('Usage: tl plan <folder> | tl plan adapt [<folder>] [--apply] | tl plan new|move|skip ...')
    a.folder = a.args[0]
    if not a.json:
        plan_cli.main([a.folder])
    else:   # one JSON object on stdout; the dashboard's progress goes to stderr
        try:
            _, s = plan_build.build(p, a.folder)
        except ToolkitError as e:
            emit_json(dict(ok=False, error=str(e), details=getattr(e, 'details', None)))
            raise
    run = latest_run(p)
    dashboard.build(p, run)
    finish_with_dashboard(p, run, host, not a.no_open)
    if a.json:
        emit_json(dict(ok=True, folder=os.path.abspath(a.folder), **dict(s, start_ctl=round(s['start_ctl'], 1))
                       if 'start_ctl' in s else s))


def cmd_plan_adapt(p, a, host):
    """Propose changes to the plan in force from what was done and today's readiness; write them with --apply."""
    if len(a.args) > 2:
        raise DataError('Usage: tl plan adapt [<folder>] [--apply]')
    try:
        r = plan_revise.propose(p, a.args[1] if len(a.args) == 2 else None, apply=a.apply)
    except ToolkitError as e:
        if a.json:
            emit_json(dict(ok=False, error=str(e), details=getattr(e, 'details', None)))
        raise
    if r['applied']:   # the plan changed: the dashboard shows the new version
        run = latest_run(p)
        dashboard.build(p, run)
        finish_with_dashboard(p, run, host, not a.no_open)
    if a.json:
        emit_json(dict(ok=True, **r))
    else:
        plan_cli.print_adapt(r)


# ---------------------------------------------------------------- changes (ADR 0028): propose, ask or --apply, follow up
def follow_up(p, host):
    """What runs after a change is written (ops result -> a new analysis, or the dashboard rebuilt)."""
    def run(r):
        if 'analyse' in r['follow_up']:
            analyse(p, clock.today(p), host)
        else:
            dashboard.build(p, latest_run(p))
    return run


def tl_command():
    """How a client starts tl: (python, [scripts/tl.py])."""
    import trainingload
    return sys.executable, [os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(trainingload.__file__))),
                                         'scripts', 'tl.py')]


def cmd_mcp(p, a, host):
    """An MCP server on stdin/stdout (ADR 0029). stdout carries only protocol messages."""
    py, args = tl_command()
    if a.print_config:
        env = {'TRAININGLOAD_ROOT': os.environ['TRAININGLOAD_ROOT']} if os.environ.get('TRAININGLOAD_ROOT') else {}
        entry = dict(command=py, args=args + ['mcp'], **({'env': env} if env else {}))
        print('Claude Desktop, Cursor, Windsurf and most MCP clients (claude_desktop_config.json, .cursor/mcp.json):')
        print(json.dumps({'mcpServers': {'training-load': entry}}, indent=2))
        print('\nVS Code (.vscode/mcp.json):')
        print(json.dumps({'servers': {'training-load': dict(type='stdio', **entry)}}, indent=2))
        print('\nClaude Code:')
        print(f"  claude mcp add training-load -- {py} {' '.join(args)} mcp")
        print('\nChatGPT and other web apps need a remote (HTTPS) server: not offered, so the data stays on this '
              'computer.')
        return
    real, sys.stdout = sys.stdout, sys.stderr   # anything printed by mistake goes to the log, not the protocol
    err = TerminalHost(out=sys.stderr, open_browser=False, clipboard=False)
    try:
        ai = assist_catalogue.Assistant(p, follow_up(p, err))
        assist_mcp.Server(ai, log=err.say).serve(sys.stdin, real)
    finally:
        sys.stdout = real


def cmd_tools(p, a, host):
    """The assistant tools as definitions for a model's API, or one tool run from a shell (ADR 0029)."""
    if a.action == 'list':
        return emit_json(assist_formats.tools(a.format))
    if not a.args:
        raise DataError(f"Which tool? tl tools call <tool> [--args JSON]; tools: {', '.join(assist_catalogue.BY_NAME)}")
    name = a.args[0]
    if name not in assist_catalogue.BY_NAME:
        raise DataError(f"No tool {name!r}; tools: {', '.join(assist_catalogue.BY_NAME)}")
    try:
        args = json.loads(a.call_args or '{}')
    except ValueError as e:
        raise DataError(f'--args: not valid JSON ({e})')
    err = TerminalHost(out=sys.stderr, open_browser=False, clipboard=False)
    result, is_error = assist_catalogue.Assistant(p, follow_up(p, err)).call(name, args)
    emit_json(dict(ok=not is_error, tool=name, result=result))
    if is_error:
        sys.exit(1)


def cmd_serve(p, a, host):
    """The dashboard as a local web app (ADR 0028). Runs until Ctrl-C."""
    run = latest_run(p)
    dashboard.build(p, run)   # the page this toolkit version draws

    app = web_server.App(p, follow_up(p, host), log=host.say)
    srv, port = web_server.make_server(app, a.port)
    url = app.url(port)
    host.say(f'Serving the dashboard at {url} (this computer only; the link carries a key for this session). '
             'Ctrl-C stops it.')
    if not a.no_open:
        host.open_url(url)
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        host.say('Stopped.')
    finally:
        srv.server_close()


def cmd_open(p, a, host):
    run = latest_run(p)
    if a.run:   # a run folder name (as `tl status` shows it) or a path
        run = a.run if os.path.isdir(a.run) else os.path.join(p.runs, a.run)
        if not os.path.isfile(os.path.join(run, 'run_meta.json')):
            raise DataError(f'No analysis run {a.run!r} in {p.runs}.')
    dashboard.build(p, run)
    finish_with_dashboard(p, run, host, True)


def cmd_event_links(p, a, host):
    """tl events link|unlink <event id> [uid ...]: set which activities an event was (event_activities.csv)."""
    if not a.args:
        raise DataError(f'Which event? tl events {a.action} <event id> {"<uid> ..." if a.action == "link" else "[uid ...]"} '
                        '(tl events lists the ids; an activity id looks like garmin:123)')
    _, problems = events.read(p)
    if problems:
        raise DataError(f'events.csv has {len(problems)} problem(s); fix them first (tl events lists them).')
    events.assign_ids(p)
    ev = next((e for e in events.read(p)[0] if e['id'].lower() == a.args[0].lower()), None)
    if not ev:
        raise DataError(f'No event has the id {a.args[0]!r}: tl events lists them.')
    uids = a.args[1:]
    if a.action == 'unlink':
        gone = events.unlink(p, ev['id'], uids or None)
        if gone:
            changelog.record(p, 'events.unlink', f"Unlinked {', '.join(gone)} from {ev['name']} ({ev['id']}).",
                             [events.links_path(p)])
        host.say(f"Unlinked {len(gone)} activit{'y' if len(gone) == 1 else 'ies'} from {ev['name']}"
                 + ('' if gone else ' (none were linked)') + '.'
                 + (' With no links left, the analysis matches its sessions itself again.' if gone and not uids else ''))
        return
    if not uids:
        raise DataError('Which activities? tl events link <event id> <uid> ... (an activity id looks like garmin:123)')
    known = set()
    for act in master.load(p).activities.values():
        known.update([act['uid']] + list(act.get('merged_from', [])))
    missing = [u for u in uids if u not in known]
    if missing:
        raise DataError(f"Not in your data: {', '.join(missing)}. Activity ids look like garmin:123 (the Garmin "
                        'activity number); tl data deleted lists forgotten ones.')
    new = events.link(p, ev['id'], uids, note=a.note or '')
    if new:
        changelog.record(p, 'events.link', f"Linked {', '.join(new)} to {ev['name']} ({ev['id']}).",
                         [events.links_path(p)])
    host.say(f"Linked {len(new)} activit{'y' if len(new) == 1 else 'ies'} to {ev['name']} ({ev['id']})"
             + (f'; {len(uids) - len(new)} already were' if len(new) < len(uids) else '')
             + '. Its sessions are now exactly the linked ones; run tl analyse to see it.')


def cmd_events(p, a, host):
    cfg = config.load_config(p)
    if a.action in ('link', 'unlink'):
        return cmd_event_links(p, a, host)
    if a.action in ('add', 'edit'):
        return cmd_event_change(p, a, host)
    if a.action == 'import':
        existed = os.path.exists(events.file_path(p))
        added = events.import_legacy(p, cfg)
        where = events.file_path(p)
        if added:
            host.say(f"Copied {len(added)} event(s) from config.json into {where}:")
            for e in added:
                host.say(f"  {e['start']}  {e['type']:<8} {e['name']}")
            if any(e['legacy'] == 'markers' for e in added):
                host.say('Markers came in as type "other": change the races to type race (and give them a priority, '
                         'A/B/C) and any tests to type test.')
            host.say('Then delete "events" and "markers" from config.json; events.csv is where they live now.')
        else:
            host.say(f"Nothing to copy: config.json has no events or markers that {where} lacks."
                     + ('' if existed else f' Created {where} with the column headers.'))
        return
    if events.assign_ids(p):
        host.say(f'Gave every event in {events.file_path(p)} an id (its key in links and runs; keep it when you edit).')
    evs, problems = events.read(p)
    links, link_problems = events.load_links(p, evs) if not problems else ([], [])
    legacy = events.not_imported(p, cfg)
    up = [e for e in events.merged(evs, legacy) if e['start'] > str(clock.today(p))]
    try:
        m = files.read_json(os.path.join(latest_run(p), 'metrics.json')) or {}
    except DataError:
        m = {}
    sugg = (m.get('races') or {}).get('suggestions') or []
    if a.json:
        clean = lambda es: [{k: v for k, v in e.items() if not k.startswith('_')} for e in es]
        emit_json(dict(file=events.file_path(p), exists=os.path.exists(events.file_path(p)), problems=problems,
                       events=clean(evs), from_config=clean(legacy), upcoming=clean(up), links=links,
                       link_problems=link_problems + ((m.get('races') or {}).get('link_problems') or []),
                       race_suggestions=sugg))
        return
    if not os.path.exists(events.file_path(p)):
        host.say(f"No events.csv yet. Create {events.file_path(p)} (copy scripts/events.example.csv) or run "
                 '`tl events import` to start it from config.json.')
    n_links = {}
    for ln in links:
        n_links[ln['event_id']] = n_links.get(ln['event_id'], 0) + 1
    for e in events.merged(evs, legacy):
        pri = f" {e['priority']}" if e['priority'] else ''
        host.say(f"  {e['id']:<12} {e['start']}{' – ' + e['end'] if e['end'] != e['start'] else '':<13} {e['type'] + pri:<9} "
                 f"{e['name']}" + (' (config.json)' if e.get('legacy') else '')
                 + (f" [{n_links[e['id']]} linked]" if e['id'] in n_links else ''))
    for x in link_problems:
        host.say('  ' + x)
    if problems:
        host.say(f'events.csv has {len(problems)} problem(s):')
        for x in problems:
            host.say('  ' + x)
    if legacy:
        host.say(f'{len(legacy)} of these are still in config.json only: `tl events import` copies them into events.csv.')
    if sugg:
        host.say(f"{len(sugg)} session(s) tagged as a race at the source aren't in events.csv:")
        for x in sugg[-8:]:
            host.say(f"  {x['date']}  {x['sport']:<5} {x['name']} ({x['hours']} h, {x['km']} km, {x['tss']} TSS)")


def cmd_prune(p, a, host):
    ui = term.reporter_for(host)
    keep, drop = runs.prune_plan(p, a.keep)
    mb = sum(b for _, b in drop) / 1e6
    ui.say(f'{len(keep)} runs kept, {len(drop)} could go ({mb:.1f} MB).')
    ui.table([['keep', name, why] for name, why in keep]
             + [['delete' if a.delete else 'could go', name, f'{b / 1e6:.1f} MB'] for name, b in drop],
             head=['', 'run', 'why kept / size'])
    if drop and a.delete:
        if not a.yes and term.interactive():   # on a terminal, permanent deletion is confirmed once; --yes skips
            if not term.confirm(f'Delete these {len(drop)} runs ({mb:.1f} MB)? This cannot be undone.'):
                ui.info('Nothing deleted.')
                return
        runs.delete(p, [n for n, _ in drop])
        ui.ok(f'Deleted {len(drop)} runs. `tl analyse` can make a run for any date again (with today\'s code).')
    elif drop:
        ui.info('Nothing deleted. Run `tl prune --delete` to remove the runs listed as "could go".')


def cmd_changes(p, a, host):
    """tl changes: what was changed in your files, when, and from where (the CLI, tl serve or an assistant)."""
    rows = changelog.read(p, a.last)
    if a.json:
        emit_json(dict(changes=rows))
        return
    if not rows:
        host.say('No changes recorded yet. Plan, event, threshold and data changes are recorded from this version on.')
        return
    for r in rows:
        host.say(f"{r.get('at', '?')}  {r.get('via', '?'):<9} {r.get('op', '?'):<16} {r.get('summary', '')}")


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
        _, lp = events.load_links(p, events.read(p)[0])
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
    for x in service.superseded_exports(man):
        add('info', 'data', f"Strava export {x['id']} ({x['mb']:.0f} MB) is superseded by the newer full export "
            f"{x['by']}, which holds all its history", f"tl data retire {x['id']}")
    garmin = service.with_locations(man)
    if garmin:
        add('info', 'data', f"{len(garmin)} Garmin extract{'s' if len(garmin) > 1 else ''} from before v0.10.2 may hold "
            'where each activity started and ended (coordinates and place names the toolkit never reads); trimming '
            'takes them out and changes no data (ADR 0030)', 'tl data trim --garmin')
    exports = {'strava_export': 'Strava export', 'whoop_export': 'WHOOP export'}   # ADR 0016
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
    gone = len(service.deleted_at_source(p)) if src else 0
    if gone:
        add('info', 'data', f'{gone} activities are no longer at their source (probably deleted there)',
            'tl data deleted, then tl data forget --deleted if they should not count')
    retired, forgotten = sum(1 for e in man['extracts'] if e.get('retired')), len(extracts.tombstones(man))
    if retired or forgotten:
        add('info', 'data', f'{retired} retired extract(s), {forgotten} forgotten activit{"y" if forgotten == 1 else "ies"} '
            'are left out of the analysis', 'tl data status lists them')
    if latest:
        run = os.path.join(p.runs, latest['run'])
        try:
            runs.check(run)
        except DataError as e:
            add('warn', 'analysis', str(e), 'tl analyse')
            return out
        m = files.read_json(os.path.join(run, 'metrics.json'))
        used = set((files.read_json(os.path.join(run, 'run_meta.json')) or {}).get('extracts_in_master') or [])
        new = [e['id'] for e in extracts.active(man) if e['id'] not in used]
        if new or used - {e['id'] for e in extracts.active(man)}:
            add('warn', 'analysis', f"the latest analysis ({latest['run']}) doesn't reflect the current data"
                + (f" ({len(new)} extract(s) ingested since)" if new else ' (extracts retired since)'), 'tl analyse')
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
    gone = len(service.deleted_at_source(p)) if src else 0
    stale = [k for k, v in src.items() if v['days_since_pull'] is not None and v['days_since_pull'] >= STALE_DAYS]
    nxt = None
    if not src:
        nxt = 'tl refresh (nothing ingested yet; see README -> Your first hour)'
    elif stale or waiting:
        nxt = 'tl refresh' + (f" ({', '.join(stale)} not pulled for {STALE_DAYS}+ days)" if stale else ' (files waiting in the inbox)')
    elif latest is None:
        nxt = 'tl analyse'
    return dict(today=str(today), sources=src, inbox_waiting=[os.path.basename(f.path) for f in waiting],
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


# ---------------------------------------------------------------- argument parsing
def parser():
    ap = argparse.ArgumentParser(prog='tl', description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sp = ap.add_subparsers(dest='cmd', required=True, metavar='command')
    no_open = argparse.ArgumentParser(add_help=False)
    no_open.add_argument('--no-open', action='store_true',
                         help="touch nothing on screen: no dashboard, browser tab or clipboard (agents, scripts)")
    as_json = argparse.ArgumentParser(add_help=False)
    as_json.add_argument('--json', action='store_true', help='print one JSON result on stdout (messages go to stderr)')
    apply = argparse.ArgumentParser(add_help=False)
    apply.add_argument('--apply', action='store_true',
                       help='write the change (without it, a change is shown and, at a terminal, asked about)')

    r = sp.add_parser('refresh', parents=[no_open, as_json], help='pull, ingest, analyse, open the dashboard')
    r.add_argument('--source', action='append', metavar='CONNECTOR', help='only this connector (repeatable)')
    r.set_defaults(f=cmd_refresh)

    sp.add_parser('status', parents=[as_json], help='data freshness, latest numbers, what to do next').set_defaults(f=cmd_status)
    o = sp.add_parser('open', help='open the dashboard'); o.add_argument('run', nargs='?'); o.set_defaults(f=cmd_open)
    mc = sp.add_parser('mcp', help='an MCP server on stdio for AI assistants (Claude, ChatGPT desktop, VS Code, Cursor)')
    mc.add_argument('--print-config', action='store_true', help="print the settings to add to an MCP client, and stop")
    mc.set_defaults(f=cmd_mcp)
    tt = sp.add_parser('tools', help='the assistant tools as definitions for any model API, or run one')
    tt.add_argument('action', nargs='?', choices=['list', 'call'], default='list')
    tt.add_argument('args', nargs='*', help='for call: the tool name')
    tt.add_argument('--format', default='mcp', choices=assist_formats.FORMATS)
    tt.add_argument('--args', dest='call_args', metavar='JSON', help='for call: the tool\'s arguments as a JSON object')
    tt.set_defaults(f=cmd_tools)
    sv = sp.add_parser('serve', parents=[no_open], help='the dashboard as a local app you can change the plan from')
    sv.add_argument('--port', type=int, default=8765, help='port on 127.0.0.1 (default 8765; 0 picks a free one)')
    sv.set_defaults(f=cmd_serve)

    pl = sp.add_parser('pull', parents=[no_open], help='pull from one connector and ingest')
    pl.add_argument('connector', help='e.g. garmin, inbox (tl sources lists them)')
    pl.add_argument('--print-script', action='store_true', help='print the filled-in browser script and stop')
    pl.add_argument('--full', action='store_true', help='request all history again, not just what is new (quarterly)')
    pl.add_argument('--backfill', action='store_true',
                    help="api connectors: fetch history's per-second data in tranches until done (Ctrl-C stops)")
    pl.add_argument('--option', action='append', metavar='KEY=VALUE', help='adapter setting for the pulled files')
    pl.add_argument('--analyse', action='store_true', help='analyse afterwards')
    pl.set_defaults(f=cmd_pull)

    i = sp.add_parser('ingest', parents=[no_open], help='ingest one file you already have')
    i.add_argument('bundle', metavar='file')
    i.add_argument('--source', help='force an adapter (default: detect from the file)')
    i.add_argument('--option', action='append', metavar='KEY=VALUE', help='adapter setting, e.g. tz=Europe/London')
    k = i.add_mutually_exclusive_group()
    k.add_argument('--keep', dest='keep', action='store_true', default=None, help='keep the file (default, except Garmin bundles)')
    k.add_argument('--remove', dest='keep', action='store_false', help='delete the file after ingest')
    i.add_argument('--analyse', action='store_true', help='analyse afterwards')
    i.set_defaults(f=cmd_ingest)

    sp.add_parser('sources', help='list connectors and readable formats').set_defaults(f=cmd_sources)
    ch = sp.add_parser('changes', parents=[as_json], help='what was changed in your files, when, and from where')
    ch.add_argument('--last', type=int, default=20, help='how many, newest last (default 20; 0 for all)')
    ch.set_defaults(f=cmd_changes)
    cn = sp.add_parser('connect', help='set up an API connector once (asks for its key or app credentials; e.g. garmin, strava)')
    cn.add_argument('connector')
    cn.add_argument('--disconnect', action='store_true', help='remove its credentials from the keychain')
    cn.add_argument('--check', action='store_true',
                    help='show which API paths answer the stored credentials, with field names only (e.g. garmin)')
    cn.add_argument('--json', action='store_true', help='with --check: one JSON object on stdout')
    cn.set_defaults(f=cmd_connect)
    pr = sp.add_parser('prune', help='list or delete old analysis runs')
    pr.add_argument('--keep', type=int, default=runs.KEEP_LAST, help=f'newest runs always kept (default {runs.KEEP_LAST})')
    pr.add_argument('--delete', action='store_true', help='delete the runs listed as "could go" (default: only list them)')
    pr.add_argument('--yes', action='store_true', help='with --delete: don\'t ask (on a terminal it asks once)')
    pr.set_defaults(f=cmd_prune)
    d = sp.add_parser('data', help='extract management: status, window, rebuild, verify, backup, retire, deleted, forget')
    d.add_argument('args', nargs=argparse.REMAINDER)
    d.set_defaults(f=lambda p, a, host: ingest_cli.main(a.args or ['--help']))

    an = sp.add_parser('analyse', parents=[no_open], help='a new analysis run')
    an.add_argument('--as-of', help='YYYY-MM-DD (default today)')
    an.add_argument('--label', default='analysis')
    an.set_defaults(f=cmd_analyse)

    ev = sp.add_parser('events', parents=[no_open, as_json, apply],
                       help='list and check events.csv; add or edit an event; import old config events')
    ev.add_argument('action', nargs='?', choices=['list', 'add', 'edit', 'import', 'link', 'unlink'], default='list',
                    help='add --name --start --type ...; edit <id> --field ...; link <event id> <uid>...: those '
                         'activities are the event; unlink <event id> [uid...]')
    ev.add_argument('args', nargs='*', help='for edit: the event id; for link/unlink: the event id, then activity ids')
    ev.add_argument('--note', help='for link: a note kept with the links')
    for f in EVENT_FIELDS:
        ev.add_argument('--' + f.replace('_', '-'), dest=f, metavar=f.upper(),
                        help={'start': 'YYYY-MM-DD, today, tomorrow or a weekday', 'type': ', '.join(events.TYPES),
                              'limits': 'e.g. only:run, no:bike, cap:z2, max_h:1, cleared:2027-02-01',
                              'priority': 'A (the goal), B or C'}.get(f))
    ev.set_defaults(f=cmd_events)

    th = sp.add_parser('thresholds', parents=[no_open, as_json, apply], help='list or record dated thresholds')
    th.add_argument('action', nargs='?', choices=['list', 'set'], default='list')
    th.add_argument('--from', dest='date', metavar='DATE', help='the date the values hold from (default today)')
    for f in THRESHOLD_ARGS:
        th.add_argument('--' + f.replace('_', '-'), dest=f, metavar='PACE' if f in config.PACE_FIELDS else 'N')
    th.add_argument('--clear', action='append', choices=THRESHOLD_ARGS, metavar='FIELD',
                    help='remove this field from the entry dated --from')
    th.set_defaults(f=cmd_thresholds)

    pn = sp.add_parser('plan', parents=[no_open, as_json, apply],
                       help='make, build, change or adapt a training plan')
    pn.add_argument('args', nargs='+', metavar='folder',
                    help='<folder>: build it. adapt [<folder>]: propose changes from what was done and readiness '
                         '(default: the plan in force). new: a generated plan. move <day> <to day>. skip <day>.')
    pn.add_argument('--slot', type=int, help='move/skip: which session of the day (when it has two)')
    pn.add_argument('--note', help='move/skip: why, kept with the change')
    pn.add_argument('--plan', metavar='FOLDER', help='move/skip: a plan folder other than the one in force')
    pn.add_argument('--hours', help='new: hours a week, min-max (6-10) or a max (8)')
    pn.add_argument('--event', metavar='ID', help='new: the race (default: your next A race)')
    pn.add_argument('--start', metavar='DATE', help='new: a Monday (default: the next one)')
    pn.add_argument('--approach', default='balanced', choices=op_plan.APPROACHES, help='new: how fast load may rise')
    pn.add_argument('--sports', help='new: e.g. bike or bike,run (default: the race\'s sport)')
    pn.add_argument('--long-day', default='Sat', choices=('Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat', 'Sun'))
    pn.add_argument('--no-run-minimum', action='store_true',
                    help='new: no minimum of easy running when the race is not a run (ADR 0031)')
    pn.add_argument('--working', action='append', metavar='FIELD=VALUE',
                    help='new: a threshold the sessions are written for, e.g. ftp_w=245 (default: your current ones)')
    pn.set_defaults(f=cmd_plan)
    return ap


def main(argv=None, host=None):
    a = parser().parse_args(argv)
    quiet = getattr(a, 'no_open', False)
    host = host or TerminalHost(out=sys.stderr if getattr(a, 'json', False) else sys.stdout,
                                open_browser=not quiet, clipboard=not quiet)
    a.f(paths_mod.default(), a, host)


if __name__ == '__main__':
    from trainingload.cli import run
    run(main)
