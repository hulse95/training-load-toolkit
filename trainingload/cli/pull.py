"""tl refresh, tl pull (and --backfill) and tl ingest: fetch from the connectors, ingest, then analyse."""
import os, time

from trainingload import connectors
from trainingload.analysis import runs
from trainingload.analysis.runs import latest_run
from trainingload.cli import ingest as ingest_cli, term
from trainingload.cli.check import after_refresh
from trainingload.cli.analyse import finish_with_dashboard, run_with_progress as analyse
from trainingload.cli.ingest import merge_summary
from trainingload.cli.term import emit_json
from trainingload.ingestion import service
from trainingload.athlete import config, personal_calendar
from trainingload.ops import health, personal_calendar as calendar_ops
from trainingload.ops.checks import open_findings
from trainingload.ops.queries import run_summary
from trainingload.platform import clock
from trainingload.platform.errors import DataError, ToolkitError
from trainingload.store import connector_state, extracts


# ---------------------------------------------------------------- building blocks
def pull_and_ingest(p, cfg, key, host, ingest_options=None, full=False, backfill=False):
    """Run one connector and ingest what it returns. Returns the ingest results. A folder connector reports a bad
    file and carries on with the rest; any other connector's failure is raised. Every run is logged with the
    connector's state (store.connector_state); the state itself is saved only if everything was ingested."""
    con = connectors.get(key)
    ctx = connectors.Context(paths=p, window=service.window(p, key, full=full), host=host,
                             settings=(cfg.get('connectors') or {}).get(key) or {}, state=connector_state.load(p, key),
                             backfill=backfill)
    run = dict(at=clock.now().isoformat(timespec='seconds'), ok=False, full=bool(full), files=[], skipped=[], why={}, notes=[])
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
    for f in (f for f in pulled if f.calendar):
        keep_calendar(p, f, ui, run)
    if not any(f.path or f.calendar for f in pulled):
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
                run['why'][name] = str(e)
                continue
            service.remove_input(f.path)   # an identical copy is already in extracts/
            ui.info(f'{name}: already ingested as extract {e.extract_id}; removed from the inbox.')
            continue
        except DataError as e:
            if con.KIND != 'folder':
                raise
            ui.warn(f'Skipped {name} (left in place): {e}')
            run['skipped'].append(name)
            run['why'][name] = '; '.join([str(e), *e.details[:5]])
            for d in e.details[:5]:
                ui.detail(f'- {d}', indent=4)
            continue
        for w in r['warnings']:
            ui.warn(w)
        ui.ok(f"Ingested {name} as {r['source']}: {merge_summary(r['merge'])}.")
        results.append(dict(r, file=os.path.basename(f.path)))
        run['files'].append(name)
    return results


def keep_calendar(p, f, ui, run):
    """A calendar's events (ADR 0076): kept for the athlete to choose from. No training data, so nothing to analyse."""
    if f.note:
        ui.warn(f'Note: {f.note}')
        run['notes'].append(f.note)
    personal_calendar.save_fetched(p, f.calendar)
    run['calendar'] = n = calendar_ops.listing(p, clock.today(p))['counts']
    ui.ok(f"{len(f.calendar['events'])} event(s) to {f.calendar['until']}: {n['new']} not chosen yet, {n['set']} chosen.")
    moved = n['changed'] + n['gone']
    if moved:
        ui.warn(f'{moved} event(s) you chose moved or went from the calendar: tl calendar shows them.')


def latest_as_of(p):
    try:
        return runs.latest(p).as_of
    except DataError:
        return None


def headline(s):
    return [f"Readiness: {s['readiness']['verdict']} ({s['readiness']['level']}). {s['readiness']['advice']}",
            f"Fitness (CTL) {s['ctl']} · fatigue (ATL) {s['atl']} · form (TSB) {s['tsb']:+} ({s['form_zone']}) · "
            f"goal CTL {s['goal_ctl']} (gap {s['gap_to_goal_ctl']})"]


# ---------------------------------------------------------------- commands
def _never_used(p, key):
    """There is data here, and none of it from this source. An empty folder says nothing: its owner may be about to start."""
    have = {service.source_of(e) for e in extracts.load_manifest(p)['extracts']} - {'manual'}
    return bool(have) and key not in have


def _skip(p, con, cfg, chosen, unattended):
    """(why a refresh leaves this connector out, whether it is only not set up), or None. By default those not set up are, and
    one pulled through the athlete's browser that they have never used (ADR 0104); with nobody at the terminal
    (unattended: the dashboard's button), so is any that needs their browser."""
    ready = getattr(con, 'ready', None)
    if ready and not chosen:
        ok, why = ready()
        if not ok:
            return why, True
    settings = (cfg.get('connectors') or {}).get(con.KEY) or {}
    if connectors.unattended(con.KEY, settings):
        return None
    if not chosen and not settings and _never_used(p, con.KEY):
        return f'none of your data is from {con.NAME}. To start using it: tl pull {con.KEY}, or tl connect {con.KEY}.', True
    if unattended:
        return (f'{con.NAME} is fetched through your own browser, so run tl refresh in a terminal; or connect a key once '
                f'(tl connect {con.KEY}) and it works from here.', False)
    return None


def fetch(p, cfg, keys, chosen, host, unattended=False):
    """Pull and ingest from each connector: (files ingested, connectors that failed, {key: report})."""
    ingested, failed, report = 0, [], {}
    ui = term.reporter_for(host)
    for k in keys:
        ui.section(connectors.get(k).NAME)
        try:
            skip = _skip(p, connectors.get(k), cfg, chosen, unattended)
            if skip:
                ui.info(f'Skipped: {skip[0]}')
                report[k] = dict(ok=True, skipped=skip[0], ingested=[], **({'not_set_up': True} if skip[1] else {}))
                continue
            results = pull_and_ingest(p, cfg, k, host)
            ingested += len(results)
            last = (connector_state.runs(p, k) or [{}])[-1]
            report[k] = dict(ok=True, ingested=[{x: r[x] for x in ('file', 'source', 'extract_id', 'merge', 'warnings')}
                                                for r in results],
                             **({'left_in_place': [dict(file=f, why=(last.get('why') or {}).get(f)) for f in last['skipped']]}
                                if last.get('skipped') else {}),
                             **({'calendar': last['calendar']} if last.get('calendar') else {}),
                             **({'notes': last['notes']} if last.get('notes') else {}),
                             **({'more': True, 'left': last.get('left')} if last.get('more') else {}))
        except ToolkitError as e:
            failed.append(k)
            report[k] = dict(ok=False, **e.as_dict())
            ui.fail(f'Failed: {e}')
            for d in e.details[:5]:
                ui.detail(f'- {d}', indent=4)
    return ingested, failed, report


def analyse_if_needed(p, ingested, host):
    """(the run folder, whether it is new): a new analysis where something came in or today has none yet."""
    ui = term.reporter_for(host)
    ui.section('Analysis')
    if ingested or latest_as_of(p) != str(clock.today(p)) or any(health.unreflected(p, latest_run(p))):
        return analyse(p, clock.today(p), host), True
    out = latest_run(p)
    ui.info(f'No new data, and today is already analysed ({os.path.basename(out)}).')
    return out, False


def analyse_new_day(p, host):
    """The dashboard was opened (tl serve, ADR 0106): analyse today if the newest analysis is of an earlier day. It fetches
    nothing. Only an earlier one: after a flight west, it can be of tomorrow."""
    last = latest_as_of(p)
    if last is not None and last < str(clock.today(p)):
        term.reporter_for(host).say('A new day: analysing it before showing the dashboard.')
        analyse(p, clock.today(p), host)


def connector_notes():
    """{key: what the connector says needs attention (an API key about to expire), or None}, for the health report."""
    return {key: con.attention() if hasattr(con, 'attention') else None for key, con in connectors.CONNECTORS.items()}


def refreshable(cfg):
    """The sources tl refresh can fetch here: its connectors that are set up, the inbox aside."""
    keys = (cfg.get('connectors') or {}).get('refresh') or connectors.DEFAULT_REFRESH
    cons = {k: connectors.CONNECTORS[k] for k in keys if k in connectors.CONNECTORS}
    return {k for k, con in cons.items() if con.KIND != 'folder' and (not hasattr(con, 'ready') or con.ready()[0])}


def refresh_keys(cfg, sources=None):
    """(the connectors to refresh, whether someone chose them)."""
    chosen = sources or (cfg.get('connectors') or {}).get('refresh')
    keys = chosen or list(connectors.DEFAULT_REFRESH)
    for k in keys:
        connectors.get(k)   # unknown keys fail before anything runs
    return keys, bool(chosen)


def from_dashboard(p, host):
    """A refresh asked for on the dashboard (tl serve, ADR 0078): what each connector brought, in words, and today's
    numbers. A connector that fails is reported with the rest, as the others' data is in."""
    cfg = config.load_config(p)
    keys, chosen = refresh_keys(cfg)
    ingested, _, report = fetch(p, cfg, keys, chosen, host, unattended=True)
    out, new = analyse_if_needed(p, ingested, host)
    sources = []
    for k, r in report.items():
        if r.get('not_set_up'):   # nobody asked for it
            continue
        came = [merge_summary(x['merge']) for x in r.get('ingested') or []]
        sources.append(dict(name=connectors.get(k).NAME, ok=r['ok'], skipped=r.get('skipped'), error=r.get('error'),
                            came=[c for c in came if not c.startswith('nothing new')],
                            notes=[*(r.get('notes') or []), *(f"{x['file']} was left in the inbox: {x['why']}" for x in r.get('left_in_place') or [])]))
    return _told(p, sources, out, new)


def read_files(p, files_, host):
    """Bring in files someone picked: [{name, ok, skipped, error, came, notes}], one for each. One that can't be read is
    reported with the rest, as the others are in."""
    ui, out = term.reporter_for(host), []
    for path in files_:
        name = os.path.basename(path.rstrip(os.sep))
        r = dict(name=name, ok=True, skipped=None, error=None, came=[], notes=[])
        out.append(r)
        ui.say(f'Reading {name}')
        try:
            done = service.ingest(p, path, keep=True)
        except service.AlreadyIngested as e:
            r['skipped'] = str(e) if e.retired else 'You already have what it holds.'
        except DataError as e:
            r.update(ok=False, error=' '.join([str(e), *e.details[:3]]))
        else:
            came = merge_summary(done['merge'])
            r['notes'] = done['warnings']
            if came.startswith('nothing new'):
                r['skipped'] = 'You already have what it holds.'
            else:
                r['came'] = [came]
    return out


def import_from_dashboard(p, files_, host):
    """Files picked on the dashboard (tl serve, ADR 0105), read and then analysed: as from_dashboard reports a refresh."""
    sources = read_files(p, files_, host)
    out, new = analyse_if_needed(p, sum(bool(s['came']) for s in sources), host)
    return _told(p, sources, out, new)


def _told(p, sources, out, new):
    s = run_summary(out)
    return dict(sources=sources, analysed=new, readiness=s['readiness']['verdict'], advice=s['readiness']['advice'],
                ctl=s['ctl'], tsb=s['tsb'], findings=len(open_findings(p, today=clock.today(p))['findings']))


def cmd_refresh(p, a, host):
    cfg = config.load_config(p)   # a problem in events.csv shouldn't stop a pull; the analysis reports it
    keys, chosen = refresh_keys(cfg, a.source)
    ui = term.reporter_for(host)
    ingested, failed, report = fetch(p, cfg, keys, chosen, host)
    try:
        out, analysed = analyse_if_needed(p, ingested, host)
        found = after_refresh(p, ui)
        summary = finish_with_dashboard(p, out, host, not a.no_open)
    except ToolkitError as e:
        if a.json:   # an agent still gets one parseable result
            term.emit_failure(e, connectors=report, analysed=False, today=None)
        raise
    if failed:
        err = ToolkitError(f'Refresh finished, but {", ".join(failed)} failed (see above). Fix it and run tl refresh again.')
        if a.json:
            term.emit_failure(err, connectors=report, analysed=analysed, today=summary, data_checks=found)
        raise err
    if a.json:
        emit_json(dict(ok=True, connectors=report, analysed=analysed, today=summary, data_checks=found))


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
