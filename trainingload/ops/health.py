"""What needs attention, each with how to fix it, for any front-end: the data and its pulls (ingestion/health.py), your
own files, and the latest analysis (ADR 0010). Reads only.

Each finding is {level: warn|info, about, message, fix}."""
import os
from datetime import timedelta

from trainingload.analysis import runs
from trainingload.athlete import config, event_links, events
from trainingload.domain import thresholds as thr
from trainingload.ingestion import health as data_health
from trainingload.ingestion.health import item
from trainingload.plan import revise
from trainingload.ops import checks, pending, personal_calendar, plan, queries
from trainingload.platform import clock, files, plan_folders, windows
from trainingload.platform.errors import ConfigError, DataError, ToolkitError
from trainingload.platform.paths import unused_names

EST_SHARE_NOTE = 0.25        # mention flat-rate TSS when at least this share of sessions use it
BACKFILL_SHARE_NOTE = 0.5    # mention back-filled thresholds when at least this share of scores rest on them


def report(p, any_data, latest, cfg=None, connectors=None):
    """Every finding. any_data: whether anything is stored yet. latest: the latest run's folder name, or None.
    connectors: {key: (level, message, fix) or None}, what each connector says about itself (a key about to expire)."""
    man = data_health.manifest(p)
    out = data_health.data_format(p) + data_health.lost_extracts(p, man) + _computer(p, any_data) + _zone(p, any_data)
    for key, note in (connectors or {}).items():
        out += [item(note[0], key, note[1], note[2])] if note else []
        out += data_health.last_pull(p, key)
    out += data_health.old_names(man) + _settings(p, any_data) + _events(p, cfg) + _plan_files(p)
    out += data_health.to_trim(man) + data_health.incomplete(man) + data_health.left_out(p, man, any_data)
    out += _calendar(p) + (_running(p) + _clashes(p, latest) + _outlook(p, latest) if latest else [])
    waiting = pending.Pending(p).list()
    if waiting:
        out.append(item('info', 'changes', f'{len(waiting)} proposed change(s) waiting for your yes (e.g. {waiting[0]["summary"]})',
                        'tl changes pending'))
    return out + (_analysis(p, latest) if latest else [])


def unreflected(p, run):
    """(extracts ingested since this run, extracts it used that have been retired since): its data is out of date if any."""
    used = set(runs.Run(run).meta.get('extracts_in_master') or [])
    now = data_health.active_ids(p)
    return [x for x in now if x not in used], sorted(used - set(now))


def _settings(p, any_data):
    """config.json that can't be read: status and the dashboard go on without it, with thresholds that aren't yours."""
    try:
        config.load_config(p)
    except ConfigError as e:
        return [item('warn', 'config', '; '.join([str(e), *e.details[:2]]), 'correct config.json')] if any_data else []
    return []


def _plan_files(p):
    """A plan in force (or ahead) whose own files can't be read: it shows as no plan, or a part of one."""
    out = []
    for folder in plan_folders.ahead(p, clock.today(p)):
        try:
            plan.check_files(p, folder)
        except ToolkitError as e:
            out.append(item('warn', 'plan', f'{os.path.basename(folder)}: {e}',
                            'tl plan undo puts back the last good version' if revise.revisions(folder) else 'correct that file'))
    return out


def _calendar(p):
    """Chosen events that moved or went since: what they mark is out of date."""
    try:
        n = personal_calendar.listing(p, clock.today(p))['counts']
    except DataError as e:
        return [item('warn', 'calendar', '; '.join([str(e), *e.details[:1]]), 'fix or delete those rows')]
    moved = n.get('changed', 0) + n.get('gone', 0)
    return [item('warn', 'calendar', f'{moved} calendar event(s) you chose moved or went from the calendar since',
                 'tl calendar, or My calendar on the Plan page (tl serve)')] if moved else []


def _running(p):
    """Running in the plan's next two weeks that rises faster than legs get used to it: a heads-up."""
    today = clock.today(p)
    try:
        jumps = plan.running_ahead(p, today, today + timedelta(days=13))
    except DataError:   # no plan in force, or one that tl plan says more about
        return []
    return [item('info', 'running', ' '.join(j['message'] for j in jumps),
                 'shorten or space out those runs (tl plan edit, tl plan move), or carry on if it feels fine')] if jumps else []


def _clashes(p, latest):
    """Planned sessions that today's readiness or an event says to change, as the dashboard marks them (ADR 0081)."""
    found = queries.clashes(p, os.path.join(p.runs, latest), clock.today(p))
    return [item('warn', 'plan', ' '.join(f"{s['session']} on {d:%a %d %b}: {s['clash']['text']}" for d, s in found[:3])
                 + (f' And {len(found) - 3} more.' if len(found) > 3 else ''),
                 'tl plan adapt, or Adapt on the Plan page (tl serve)')] if found else []


def _outlook(p, latest):
    """What the plan in force leaves short of its goal, as the Plan page says it (ADR 0082)."""
    look = queries.outlook(p, os.path.join(p.runs, latest), clock.today(p))
    texts = [look['check']['text']] if look and look['check'] and look['check']['level'] != 'likely' else []
    texts += look['notes'] if look else []
    return [item('info', 'plan', ' '.join(texts), 'nothing you must do: change the plan (tl plan settings), the goal (tl events edit) or '
                 'neither')] if texts else []


def _computer(p, any_data):
    out = []
    if windows.here and not clock.zone_text(p):   # days would be UTC's, without a word
        out.append(item('warn', 'timezone', "this PC's time zone can't be read, so days and file times are in UTC",
                        'in the toolkit\'s folder: python -m pip install -e .   (it brings tzdata and tzlocal)'))
    if files.exposed(p.root):
        out.append(item('warn', 'privacy', 'other accounts on this computer can open your project folder and its health data',
                        'tl data private'))
    for old, new in unused_names(p):
        out.append(item('warn', 'names', f'both {new} and {old} are in your data folder: {new} is used, and {old} is not',
                        f'move anything you still need from {old} into {new}, then delete {old}'))
    if config.unused_file(p):
        out.append(item('warn', 'config', 'there are two settings files: config.json is used, and scripts/config.json is not',
                        f'copy anything you still need into config.json, then delete {config.unused_file(p)}'))
    due = checks.backup_due(p, clock.today(p), config.backup_warn_days(p)) if any_data else None
    if due:
        out.append(item('warn', 'backup', due, 'tl data backup <folder on another disk> (backup_warn_days in config.json: 0 turns this off)'))
    return out


def _zone(p, any_data):
    """When this computer's clock is in another zone than the one tl dates days in: on a trip with no timezone in
    events.csv, "today" is home's, and a session is skipped or counted missed on the wrong day."""
    here = clock.here(p)
    if here is None:
        return [item('info', 'timezone', "config.json has no timezone, so days and file times follow this computer's "
                     'zone, which changes when you travel', 'set "timezone" in config.json, e.g. "Europe/London"')] if any_data else []
    now = clock.utc_now()
    mine = now.astimezone()
    if now.astimezone(here).utcoffset() == mine.utcoffset():
        return []
    where = getattr(here, 'key', str(here))
    return [item('warn', 'timezone', f'this computer is on {mine.tzname()} time, but tl dates days in {where}: it is '
                 f'{mine.date()} here and {now.astimezone(here).date()} for tl, so a session can be moved, skipped or '
                 'counted missed on the wrong day',
                 "on a trip: give its event the zone you're in (tl events edit <trip id> --timezone America/Los_Angeles, "
                 'or tl events add --type travel ... --timezone ...); if you have moved, change "timezone" in config.json')]


def _events(p, cfg):
    out = []
    evs, problems = events.read(p)
    if problems:
        out.append(item('warn', 'events', f'events.csv has {len(problems)} problem(s), e.g. {problems[0]}; the analysis '
                        "won't run until they're fixed", 'fix events.csv (tl events lists every problem)'))
    else:
        _, links = event_links.load_links(p, evs)
        if links:
            out.append(item('warn', 'events', f'event_activities.csv: {len(links)} link(s) left out, e.g. {links[0]}',
                            'fix or remove those rows (tl events unlink <event id> <uid>)'))
    legacy = events.not_imported(p, cfg) if cfg else []
    if legacy:
        out.append(item('info', 'events', f"config.json still holds {len(legacy)} event(s) or marker(s) that events.csv doesn't have",
                        'tl events import'))
    elif cfg and cfg.get('legacy_events'):
        out.append(item('info', 'events', "config.json's events and markers are all in events.csv now",
                        'delete "events" and "markers" from config.json'))
    return out


# ---------------------------------------------------------------- the latest analysis
def _analysis(p, latest):
    run = os.path.join(p.runs, latest)
    try:
        runs.check(run)
    except DataError as e:
        return [item('warn', 'analysis', str(e), 'tl analyse')]
    m, out = runs.Run(run).metrics, []
    new, retired = unreflected(p, run)
    if new or retired:
        out.append(item('warn', 'analysis', f"the latest analysis ({latest}) doesn't reflect the current data"
                        + (f" ({len(new)} extract(s) ingested since)" if new else ' (extracts retired since)'), 'tl analyse'))
    odd = checks.open_findings(p)['findings']
    if odd:
        out.append(item('warn', 'data', f"{len(odd)} thing{'s' if len(odd) > 1 else ''} in your data look{'' if len(odd) > 1 else 's'} "
                        f"wrong, e.g. {odd[0]['message']}", 'tl check lists them; tl check ok <id> marks one as fine'))
    return out + _scoring(m) + _corrections(m) + _races(m) + _thresholds(m)


def _scoring(m):
    """Sessions scored on a guess: a flat rate, or a threshold from another time."""
    out = []
    methods = m.get('tss_method_counts') or {}
    total = sum(methods.values())
    if total and methods.get('est', 0) / total >= EST_SHARE_NOTE:
        out.append(item('info', 'analysis', f"{methods['est']} of {total} sessions ({methods['est'] / total:.0%}) have no power or usable "
                        'heart rate, so their TSS is a flat rate per hour',
                        'another source with HR or power for those sessions (e.g. a Strava export) would replace the estimates'))
    used = (m.get('thresholds') or {}).get('scored_with') or {}
    for f, label in (('ftp_w', 'FTP'), ('lthr', 'LTHR')):
        n = sum((used.get(f) or {}).values())
        b = (used.get(f) or {}).get('backfill', 0)
        if n and b / n >= BACKFILL_SHARE_NOTE:
            out.append(item('info', 'analysis', f'{b} of {n} sessions scored with {label} use a back-filled value (none known '
                            'for their date)', 'add dated test results to config.json -> thresholds.history'))
    return out


def _corrections(m):
    fixes, out = m.get('corrections') or {}, []
    if fixes.get('problems'):
        x = fixes['problems']
        out.append(item('warn', 'activities', f"{len(x)} correction(s) left out of the last analysis, e.g. {x[0]}",
                        'tl activities uncorrect <uid> (or fix activity_corrections.csv)'))
    out += [item('info', 'activities', f"{r['uid']}: the source now says the same {' and '.join(r['fields'])} as your "
                 'correction', f"tl activities uncorrect {r['uid']}") for r in fixes.get('redundant') or []]
    return out


def _races(m):
    races, out = m.get('races') or {}, []
    unused = [x for x in races.get('link_problems') or [] if 'analysed activities' in x]
    if unused:
        out.append(item('warn', 'events', f'{len(unused)} linked activit{"y" if len(unused) == 1 else "ies"} left out of the last '
                        f'analysis, e.g. {unused[0]}', 'tl events unlink <event id> <uid>, or tl data unforget <uid>'))
    tagged = races.get('suggestions') or []
    if tagged:
        out.append(item('info', 'events', f"{len(tagged)} session(s) tagged as a race at the source aren't in events.csv "
                        f"(latest {tagged[-1]['date']} {tagged[-1]['name']})".rstrip(), 'tl events lists them; add a row to events.csv for each race'))
    return out


def _thresholds(m):
    th, out = m.get('thresholds') or {}, []
    hinted = {h['field'] for s in th.get('suggested') or [] for h in s['hints']}   # said among the actions (ADR 0098)
    for f, h in (th.get('likely_high') or {}).items():
        if f in hinted:
            continue
        out.append(item('warn', 'analysis', thr.high_text(f, h),
                        f"after checking it, tl thresholds set --{f.replace('_', '-')} {h['suggest']} --from {h['date']} (a preview first)"))
    for f, c in (th.get('compared') or {}).items():
        if c.get('held') and c.get('in_use') and (th.get('sources') or {}).get(f) == 'estimate':   # not once a test took over
            out.append(item('info', 'analysis', f"{thr.LABELS[f]} estimate {c['estimate']:g} W is {thr.held_text(c['held'])}",
                            f'a test, or add a dated {f} to thresholds.history in config.json'))
    n = th.get('runs_on_general_lthr') or 0
    if n:
        out.append(item('info', 'analysis', f"{n} run{'s' if n > 1 else ''} scored from heart rate with your general "
                        '(cycling) LTHR; a running threshold (LTHR, pace or running FTP) scores runs more accurately',
                        'set thresholds.run_lthr or run_threshold_pace in config.json, or refresh (tl refresh) if your '
                        'watch or app knows them'))
    return out
