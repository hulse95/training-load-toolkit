"""tl: the training-load toolkit in one command.

Everyday
  tl setup                   start here: bring your data in from any platform, answer a few questions, open the dashboard
  tl menu                    pick from the everyday commands (--launcher: a file to double-click, on a Mac)
  tl refresh                 pull new data from every connector, ingest it, analyse, open the dashboard
  tl schedule [on --at 08:00 | off | test]   refresh every day by itself (a Mac; off until you turn it on)
  tl status                  what you have, how fresh it is, today's numbers, and what to do next
  tl check                   data that looks wrong: impossible speeds, sessions counted twice, load that doesn't fit,
                             past numbers that changed (tl check ok <id> marks one as fine)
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
  tl ingest <file>           ingest one file you already have (a Garmin, Strava, TrainingPeaks, WHOOP or Apple Health
                             export, FIT/TCX/GPX, JSON bundle)
  tl sources                 list connectors and the file formats ingest reads
  tl fit info|validate <file>   what a FIT file holds, and what is wrong with it (also: fittools; no data folder)
  tl fit <tool> <file> ...   change a copy: sport, device, shift, power, spikes, strip, elevation, trim, cut, laps,
                             join, merge, fill-gaps, repair (shows it; --apply writes <name>.<tool>.fit)
  tl fit convert <file> --format tcx|gpx|csv   the file as another format, beside it
  tl connect garmin          once: keep your Garmin personal API key in the keychain, so pulls need no browser
                             (--check: what Garmin offers the key; --disconnect: remove it)
  tl data <status|window|rebuild|verify|...>   extract management
  tl data <retire|restore|deleted|forget|unforget>   leave an extract or activities out, reversibly
  tl export <folder> [--tables-only]   all your data in one zip to read or take elsewhere: CSV tables with a guide,
                             second-by-second samples and the original files
  tl data backup <folder>    one verified zip of everything that can't be regenerated (keep it off this machine)

Races and events
  tl events                  list events.csv (races, camps, illness, injury, tests) and check it for problems
  tl events import           copy config.json's old events and markers into events.csv (created if missing)
  tl events add --name N --start D --type T [--end D --priority A --limits only:run ...]
                             add a race, trip, illness or test; then the analysis runs again
  tl events edit <id> [--start D --end D --result ... ]   change an event (its id stays)
  tl events remove <id>      delete an event (a duplicate, a cancelled trip) and its links to activities

Activities
  tl activities [--days 30]  recent sessions, with their ids, load and any correction
  tl activities correct <id|date[#n]> [--sport strength --rpe 7 | --tss 40 --race yes|no --name "..." --timezone <zone>]
                             correct a session the source got wrong (the source's data is kept as it was)
  tl activities uncorrect <id|date[#n]> [--field sport]   take a correction back
  tl activities add <date> --sport strength --minutes 45 [--rpe 7 | --tss 40] [--time 18:30]
                             a session no device recorded; tl activities remove manual:<id> takes it out

Thresholds
  tl thresholds              the dated thresholds you've recorded (config.json -> thresholds.history)
  tl thresholds set [--from D] --ftp-w 280 [--lthr 172 --run-threshold-pace 4:20 ...]
                             record a new value from a date (a test, a race); sessions from then are rescored
  tl power                   rides recorded on two power meters: do they agree? (ADR 0054)
  tl power calibrate [Zwift] [--against "Edge 840"] [--from D]   put one meter on the other's scale
  tl power uncalibrate <device> [--from D]   take a calibration out
  tl zones                   your training zones, and the methods to set them by (config.json -> zones)
  tl zones set run hr --method max_hr --max-hr 190      (or your own: tl zones set bike power --tops 140,190,230,265,305)
  tl strength                the exercise library and your strength maxes (config.json -> strength.history)
  tl availability [set 2027-01-14=off 2027-01-16..2027-01-17=1.5 --note "away"]
                             your time: days you can't train or have less time; the plans that hold them are rebuilt
  tl lab read report.pdf     (or photos of it) what the report says, read on this computer; saves nothing
  tl lab [add --date 2026-03-14 --sport bike --vo2max 52 --lt2 240 --lt2-hr 168 | edit ID ... | remove ID]
                             tests done in a laboratory, and the commands to use their thresholds and zones
  tl injuries [add --area ankle --what sprain --when 2019 --sets-off long_run | edit ID ... | remove ID]
                             past and recurring injuries: a reminder on the dashboard, never a change to the plan
  tl calendar [choose KEY=off KEY=limit:1.5 KEY=trip:only:run KEY=show | ignore-rest | use NAME ...]
                             the events in your own calendar: choose which matter for training; the rest change nothing
  tl strength set [--from D] back_squat=100 single_leg_rdl=8x20
                             record maxes in kg, or estimate one from a set (reps x kg); plans show kilograms

Analysis and plans
  tl analyse [--as-of DATE]  a new analysis run, then the dashboard
  tl plan new --hours 6-10 [--event ID --start D --approach balanced --sports bike,run]
                             a plan generated for a race (default: your next A race) and the hours you have
  tl plan move <day> <to day> [--slot N]   move a session (days: 2026-12-17, today, tomorrow, thu)
  tl plan skip <day> [--slot N]            take a session out of the plan
  tl plan add <day> --sport S --session "..." --hours H [--tss N]   put a session into the plan
  tl plan edit <day> [<day> ...] [--session "..."] [--hours H] [--tss N] [--sport S]   change what a session is
  tl plan add|edit <day> --exercises back_squat,single_leg_rdl [--stage max]   a strength session of those exercises
  tl plan undo [--to REVISION] [--list]   put back the plan as it was before its last change (or that revision)
  tl plan rebuild            a generated plan built again from this week: your fitness now, its goal, its settings
  tl plan end [--on DATE]    end a plan the day before the next starts (one plan at a time), or on that day
  tl plan settings [--hours 8-11 --approach A --long-day Sun --strength 1 ...]   a generated plan's settings; rebuild from today
  tl plan availability [mon=0 sat=4:bike 2026-12-24=off thu=clear]   the hours you have each day; rebuild from today
  tl plan week [2027-01-04=7:easy 2027-01-11=clear]   one week's hours, or make it easy; rebuilds keep it
  tl plan <folder> [--json]  build a training plan, then refresh the dashboard
  tl plan adapt [<folder>] [--apply] [--json]
                             what you did against the plan, and changes it proposes (written with --apply)
  tl prune [--delete]        list (or delete) old analysis runs: keeps recent ones, one per month, and any a
                             plan uses or you added notes to

Changes (events add/edit, thresholds set, plan new/move/skip) show what they'd do first: on a terminal they ask,
elsewhere --apply writes. tl undo puts back the files as they were before the last change (--list shows them all).
Most commands open the dashboard when they change it. --no-open touches nothing on screen: no dashboard, no browser
tab, no clipboard (for agents and scripts). tl status --json and tl refresh --json print one JSON object on stdout,
with progress messages on stderr.
Settings: config.json -> connectors (which connectors `refresh` uses, and each one's settings; see docs/RUNBOOK.md).
"""
import argparse, os, re, sys

from trainingload.analysis import runs
from trainingload.analysis.runs import latest_run
from trainingload.cli import fit as fit_cli, ingest as ingest_cli, plan as plan_cli, term
from trainingload.cli.analyse import finish_with_dashboard, run_with_progress as analyse
from trainingload.cli.change import EVENT_FIELDS, THRESHOLD_ARGS, after_change, cmd_availability, cmd_plan_change, cmd_power, \
    cmd_strength, cmd_thresholds, cmd_undo, cmd_zones
from trainingload.cli.calendar import cmd_calendar
from trainingload.cli import injuries, lab
from trainingload.cli.check import cmd_check
from trainingload.cli.connect import cmd_connect
from trainingload.cli.export import cmd_export
from trainingload.cli.host import TerminalHost
from trainingload.cli.term import emit_json
from trainingload.cli.activities import cmd_activities
from trainingload.cli.events import cmd_events
from trainingload.cli.menu import cmd_menu
from trainingload.cli.pull import cmd_ingest, cmd_pull, cmd_refresh
from trainingload.cli.schedule import cmd_schedule
from trainingload.cli.serve import cmd_mcp, cmd_serve, cmd_tools
from trainingload.cli.setup import cmd_setup
from trainingload.cli.status import cmd_changes, cmd_open, cmd_sources, cmd_status
from trainingload.dashboard import build as dashboard
from trainingload.ops import actions as op_actions, dates as op_dates, plan as op_plan
from trainingload.plan import build as plan_build
from trainingload.athlete import config_checks, events
from trainingload.platform import clock, paths as paths_mod
from trainingload.assist import formats as assist_formats
from trainingload.platform.errors import DataError



def cmd_analyse(p, a, host):
    as_of = op_dates.parse(a.as_of, clock.today(p)) if a.as_of else clock.today(p)
    if as_of > clock.today(p):
        raise DataError(f"--as-of {as_of} is in the future: an analysis covers what was done up to its day.")
    if not re.fullmatch(r'\w[\w .()-]{0,59}', a.label):   # it names the run's folder
        raise DataError(f'--label {a.label!r}: letters, digits, spaces, dots, brackets and dashes, up to 60.')
    finish_with_dashboard(p, analyse(p, as_of, host, a.label), host, not a.no_open)


def is_plan_folder(name):
    """A folder of that name with a plan in it: `tl plan tests` is the action even beside a tests/ folder."""
    return any(os.path.exists(os.path.join(name, f)) for f in ('plan.json', 'plan.py', 'sessions.csv'))


def cmd_plan(p, a, host):
    if a.args[0] == 'adapt':
        return cmd_plan_adapt(p, a, host)
    if a.args[0] in ('new', 'move', 'skip', 'add', 'edit', 'undo', 'settings', 'availability', 'week', 'tests', 'rebuild', 'end', 'list',
                     'archive', 'restore', 'delete') and not is_plan_folder(a.args[0]):
        return cmd_plan_change(p, a, host)
    if len(a.args) != 1 or a.apply:
        raise DataError('Usage: tl plan <folder> | tl plan adapt [<folder>] [--apply] | tl plan new|move|skip|add|edit ...')
    a.folder = a.args[0]
    if not a.json:
        plan_cli.main([a.folder])
    else:   # one JSON object on stdout; the dashboard's progress goes to stderr
        _, s = plan_build.build(p, a.folder)
    run = latest_run(p)
    dashboard.build(p, run)
    finish_with_dashboard(p, run, host, not a.no_open)
    if a.json:
        s = dict(s, start_ctl=round(s['start_ctl'], 1)) if 'start_ctl' in s else s
        emit_json(dict(s, ok=True, folder=os.path.abspath(a.folder)))


def cmd_plan_adapt(p, a, host):
    """Propose changes to the plan in force from what was done and today's readiness; write them with --apply."""
    if len(a.args) > 2:
        raise DataError('Usage: tl plan adapt [<folder>] [--apply]')
    done = op_plan.adapt(p, a.args[1] if len(a.args) == 2 else None, apply=a.apply)
    if not a.json:
        plan_cli.print_adapt(done['detail'])
    if done['applied']:   # the plan changed: the dashboard shows the new version
        done = after_change(p, host, done, not a.no_open)
    if a.json:
        emit_json(dict(ok=True, **done['detail'], **{k: done[k] for k in ('follow_up_error', 'warnings') if k in done}))


def cmd_actions(p, a, host):
    """The threshold tests and weigh-ins due (ADR 0053). Reads only."""
    d = op_actions.listing(p)
    if a.json:
        emit_json(d)
        return
    ui = term.reporter_for(host)
    ui.section(f"Actions · from the analysis of {d['as_of']}")
    if not d['actions']:
        ui.info('Nothing to measure: no goal or sport in play needs a test or a weigh-in.')
    for x in d['actions']:
        ui.say(f"{ui.mark('warn' if x['status'] in ('overdue', 'due') else 'ok' if x['status'] in ('planned', 'ok') else 'info')} "
               f"{op_actions.headline(x)}")
        ui.say(f"    {x['why']}")
        if x['status'] != 'ok':
            ui.say(f"    How: {x['how']}")
            if x.get('record'):
                ui.say(f"    Record it: {x['record']}")
    if any(x['kind'] == 'test' and x['status'] not in ('planned', 'ok') for x in d['actions']):
        ui.info('tl plan tests puts the tests into your plan (a preview first).')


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


# ---------------------------------------------------------------- argument parsing
# The options each action of a command takes (a command not here takes all of its own). One given to an action that
# doesn't use it is an error: ignored, it would look as if it had been done.
_SESSION = {'sport', 'session', 'hours', 'tss', 'key', 'workout', 'exercises', 'stage', 'note', 'plan'}
INJURY_FIELDS = injuries.injuries.EDITABLE
LAB_FIELDS = lab.lab_tests.EDITABLE
_PLAN_SETTINGS = {'hours', 'approach', 'sports', 'long_day', 'no_run_minimum', 'strength', 'equipment'}
TAKES: dict[str, dict[str, set[str]]] = {
    'thresholds': {'list': set(), 'set': {'date', 'clear', 'temporary', *THRESHOLD_ARGS}},
    'schedule': {'show': set(), 'on': {'at'}, 'off': set(), 'test': set(), 'run': set()},
    'power': {'list': set(), 'calibrate': {'device', 'against', 'date'}, 'uncalibrate': {'device', 'date'}},
    'strength': {'list': set(), 'set': {'date', 'values'}},
    'zones': {'list': set(), 'set': {'sport', 'by', 'method', 'max_hr', 'tops'}},
    'availability': {'list': set(), 'set': {'values', 'note'}},
    'calendar': {'list': {'all'}, 'choose': {'values', 'first', 'last'}, 'ignore-rest': {'values'}, 'use': {'values'}},
    'events': {'list': set(), 'import': set(), 'add': {*EVENT_FIELDS}, 'edit': {*EVENT_FIELDS}, 'remove': set(),
               'link': {'note'}, 'unlink': set()},
    'activities': {'list': {'days'}, 'correct': {'sport', 'tss', 'rpe', 'race', 'name', 'note', 'timezone'}, 'uncorrect': {'field'}, 'rescore': {'note'},
                   'add': {'sport', 'tss', 'rpe', 'name', 'note', 'minutes', 'time'}, 'remove': set()},
    'lab': {'list': set(), 'read': {'id', 'sport'}, 'add': {*LAB_FIELDS}, 'edit': {'id', *LAB_FIELDS}, 'remove': {'id'}},
    'injuries': {'list': set(), 'add': {*INJURY_FIELDS}, 'edit': {'id', *INJURY_FIELDS}, 'remove': {'id'}},
    'check': {'list': {'all'}, 'ok': {'note'}, 'reopen': set()},
    'plan': {'build': set(), 'adapt': set(), 'move': {'slot', 'note', 'plan'}, 'skip': {'slot', 'note', 'plan'},
             'add': _SESSION, 'edit': _SESSION | {'slot'}, 'undo': {'to', 'list', 'plan'},
             'new': _PLAN_SETTINGS | {'event', 'start', 'working', 'name', 'goal', 'end', 'weekday_hours', 'weekend_hours',
                     'rest_days', 'max_key', 'replace', 'keep_mine'},
             'settings': _PLAN_SETTINGS | {'run_minimum', 'max_key', 'plan'}, 'availability': {'plan'}, 'week': {'plan'}, 'tests': {'plan'},
             'rebuild': {'plan'}, 'end': {'plan', 'on'}, 'list': set(), 'archive': set(), 'restore': set(), 'delete': set()},
}
ALWAYS = {'cmd', 'f', 'action', 'args', 'ids', 'json', 'no_open', 'apply'}


def check_options(a, defaults):
    """Refuse an option the action doesn't take. defaults(dest): the option's value when it isn't given."""
    if a.cmd not in TAKES:
        return
    actions = TAKES[a.cmd]
    act = a.action if a.cmd != 'plan' else a.args[0] if a.args[0] in actions and not is_plan_folder(a.args[0]) else 'build'
    extra = [k for k, v in vars(a).items() if k not in ALWAYS | actions[act] and v != defaults(k) and v != []]
    if not extra:
        return
    name = lambda k: 'EXERCISE=KG' if k == 'values' else '--not-key' if k == 'key' and not a.key else \
        '--' + {'date': 'from'}.get(k, k).replace('_', '-')
    does = [x for x, takes in actions.items() if set(extra) <= takes]
    raise DataError(f"tl {a.cmd}{'' if act == 'build' else ' ' + act} doesn't take {', '.join(map(name, extra))}"
                    + (f": did you mean tl {a.cmd} {' or '.join(does)}?" if does else '.'))


def whole(v):
    """A count for argparse: 0 or more."""
    if not v.isdigit():
        raise argparse.ArgumentTypeError(f'a whole number, 0 or more, got {v!r}')
    return int(v)


def parser():
    return parsers()[0]


class _Parser(argparse.ArgumentParser):
    """argparse's parser, whose usage errors under --json are a DataError: one JSON object on stdout, as for any
    other failure, not only usage on stderr. Its subcommands' parsers are of this class too."""
    json_errors = False

    def error(self, message):
        if _Parser.json_errors:
            self.print_usage(sys.stderr)
            raise DataError(f'{self.prog}: {message}', code='invalid_data')
        super().error(message)


def _shared(*flags, **kw):
    """An option several commands take, for add_parser(parents=)."""
    p = argparse.ArgumentParser(add_help=False)
    p.add_argument(*flags, action='store_true', **kw)
    return p


NO_OPEN = _shared('--no-open', help="touch nothing on screen: no dashboard, browser tab or clipboard (agents, scripts)")
JSON = _shared('--json', help='print one JSON result on stdout (messages go to stderr)')
APPLY = _shared('--apply', help='write the change (without it, a change is shown and, at a terminal, asked about)')


def parsers():
    """(the parser, {command: its own parser}). The help lists the commands in this order."""
    ap = _Parser(prog='tl', description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sp = ap.add_subparsers(dest='cmd', required=True, metavar='command')
    r = sp.add_parser('refresh', parents=[NO_OPEN, JSON], help='pull, ingest, analyse, open the dashboard')
    r.add_argument('--source', action='append', metavar='CONNECTOR', help='only this connector (repeatable)')
    r.set_defaults(f=cmd_refresh)
    _look_commands(sp)
    _front_end_commands(sp)
    _fetch_commands(sp)
    _upkeep_commands(sp)
    _event_and_activity_commands(sp)
    _threshold_commands(sp)
    injuries.add_command(sp, [NO_OPEN, JSON, APPLY])
    lab.add_command(sp, [NO_OPEN, JSON, APPLY])
    _plan_command(sp)
    return ap, sp.choices


def _look_commands(sp):
    """setup, status, check, export, open"""
    su = sp.add_parser('setup', parents=[NO_OPEN, JSON, APPLY], help='start here: bring your data in, a few questions, your dashboard')
    for flag, kind, what in (('--goal-ctl', int, 'the fitness (CTL) to aim for'), ('--baseline', str, 'days to compare against, 2026-03-01..2026-05-31'),
                             ('--lthr', int, 'threshold heart rate, bpm'), ('--resting-hr', int, 'resting heart rate, bpm'), ('--ftp-w', int, 'cycling FTP, watts')):
        su.add_argument(flag, type=kind, help=f'{what} (default: suggested from your data)')
    su.set_defaults(f=cmd_setup)
    sp.add_parser('status', parents=[NO_OPEN, JSON], help='data freshness, latest numbers, what to do next').set_defaults(f=cmd_status)
    sp.add_parser('actions', parents=[NO_OPEN, JSON],
                  help='threshold tests and weigh-ins due for your goal and plan').set_defaults(f=cmd_actions)
    ck = sp.add_parser('check', parents=[NO_OPEN, JSON, APPLY], help='data that looks wrong; mark a finding as fine')
    ck.add_argument('action', nargs='?', choices=['list', 'ok', 'reopen'], default='list')
    ck.add_argument('ids', nargs='*', help='ok/reopen: the finding ids tl check shows')
    ck.add_argument('--all', action='store_true', help='list: the whole history, not only the last 90 days')
    ck.add_argument('--note', help='ok: why it is fine, kept with it')
    ck.set_defaults(f=cmd_check)
    ex = sp.add_parser('export', parents=[NO_OPEN, JSON], help='all your data in one zip, to read or take elsewhere')
    ex.add_argument('folder', help='where to put the zip (outside the toolkit folder)')
    ex.add_argument('--tables-only', action='store_true', help='leave out the samples and the original files, which can hold GPS tracks')
    ex.set_defaults(f=cmd_export)
    o = sp.add_parser('open', parents=[NO_OPEN], help='rebuild the dashboard for a run (default: the latest) and open it')
    o.add_argument('run', nargs='?')
    o.set_defaults(f=cmd_open)


def _front_end_commands(sp):
    """mcp, tools, serve"""
    mc = sp.add_parser('mcp', help='an MCP server on stdio for AI assistants (Claude, ChatGPT desktop, VS Code, Cursor)')
    mc.add_argument('--print-config', action='store_true', help="print the settings to add to an MCP client, and stop")
    mc.set_defaults(f=cmd_mcp)
    tt = sp.add_parser('tools', parents=[NO_OPEN], help='the assistant tools as definitions for any model API, or run one')
    tt.add_argument('action', nargs='?', choices=['list', 'call'], default='list')
    tt.add_argument('args', nargs='*', help='for call: the tool name')
    tt.add_argument('--format', default='mcp', choices=assist_formats.FORMATS)
    tt.add_argument('--args', dest='call_args', metavar='JSON', help='for call: the tool\'s arguments as a JSON object')
    tt.set_defaults(f=cmd_tools)
    sv = sp.add_parser('serve', parents=[NO_OPEN], help='the dashboard as a local app you can change the plan from')
    sv.add_argument('--port', type=int, default=8765, help='port on 127.0.0.1 (default 8765; 0 picks a free one)')
    sv.set_defaults(f=cmd_serve)
    mn = sp.add_parser('menu', help='pick what to do from a list')
    mn.add_argument('--launcher', nargs='?', const='', metavar='FOLDER',
                    help='on a Mac: make a file to double-click that opens the menu (in the toolkit folder, or in FOLDER)')
    mn.set_defaults(f=cmd_menu)


def _fetch_commands(sp):
    """pull, ingest, sources"""
    pl = sp.add_parser('pull', parents=[NO_OPEN], help='pull from one connector and ingest')
    pl.add_argument('connector', help='e.g. garmin, inbox (tl sources lists them)')
    pl.add_argument('--print-script', action='store_true', help='print the filled-in browser script and stop')
    pl.add_argument('--full', action='store_true', help='request all history again, not just what is new (quarterly)')
    pl.add_argument('--backfill', action='store_true',
                    help="api connectors: fetch history's per-second data in tranches until done (Ctrl-C stops)")
    pl.add_argument('--option', action='append', metavar='KEY=VALUE', help='adapter setting for the pulled files')
    pl.add_argument('--analyse', action='store_true', help='analyse afterwards')
    pl.set_defaults(f=cmd_pull)

    i = sp.add_parser('ingest', parents=[NO_OPEN], help='ingest one file you already have')
    i.add_argument('bundle', metavar='file')
    i.add_argument('--source', help='force an adapter (default: detect from the file)')
    i.add_argument('--option', action='append', metavar='KEY=VALUE', help='adapter setting, e.g. tz=Europe/London')
    k = i.add_mutually_exclusive_group()
    k.add_argument('--keep', dest='keep', action='store_true', default=None, help='keep the file (default, except Garmin bundles)')
    k.add_argument('--remove', dest='keep', action='store_false', help='delete the file after ingest')
    i.add_argument('--analyse', action='store_true', help='analyse afterwards')
    i.set_defaults(f=cmd_ingest)

    sp.add_parser('sources', parents=[NO_OPEN], help='list connectors and readable formats').set_defaults(f=cmd_sources)
    ft = sp.add_parser('fit', parents=[NO_OPEN], help='tools for your own FIT files: look inside one, check it, change it; trim, cut, laps, join, merge, repair, convert',
                       description=fit_cli.__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    fit_cli.add_arguments(ft)
    ft.set_defaults(f=fit_cli.cmd_fit, data_folder=False)   # a file you name: no data folder needed (ADR 0051)


def _upkeep_commands(sp):
    """changes, connect, prune, data, analyse"""
    ch = sp.add_parser('changes', parents=[NO_OPEN, JSON],
                       help='what was changed in your files, and what is proposed and waiting for your yes')
    ch.add_argument('action', nargs='?', choices=['pending', 'apply', 'discard'],
                    help='pending: changes proposed (by tl serve or an assistant) and not yet applied; apply or discard '
                         'one by its id')
    ch.add_argument('id', nargs='?', help='the change id (ch-…), for apply and discard')
    ch.add_argument('--last', type=whole, default=20, help='how many, newest last (default 20; 0 for all)')
    ch.set_defaults(f=cmd_changes)
    un = sp.add_parser('undo', parents=[NO_OPEN, JSON], help='put your files back as they were before a change (events, settings, corrections, plans)')
    un.add_argument('id', nargs='?', help='which change (tl undo --list); default the last one')
    un.add_argument('--list', action='store_true', help='the changes that can be undone, newest first')
    un.add_argument('--last', type=whole, default=20, help='with --list: how many (default 20; 0 for all)')
    un.add_argument('--apply', action='store_true', help='write it (default: show it; on a terminal, ask)')
    un.set_defaults(f=cmd_undo)
    sc = sp.add_parser('schedule', parents=[NO_OPEN, JSON, APPLY], help='refresh every day by itself (a Mac)')
    sc.add_argument('action', nargs='?', default='show', choices=['show', 'on', 'off', 'test', 'run'], help='run: what macOS starts each day')
    sc.add_argument('--at', metavar='HH:MM', help='on: the time of day (default 08:00)')
    sc.set_defaults(f=cmd_schedule)
    cn = sp.add_parser('connect', help='set up an API connector once (asks for its key or app credentials; e.g. garmin, strava)')
    cn.add_argument('connector')
    cn.add_argument('--disconnect', action='store_true', help='remove its credentials from the keychain')
    cn.add_argument('--check', action='store_true',
                    help='show which API paths answer the stored credentials, with field names only (e.g. garmin)')
    cn.add_argument('--json', action='store_true', help='with --check: one JSON object on stdout')
    cn.set_defaults(f=cmd_connect)
    pr = sp.add_parser('prune', parents=[NO_OPEN], help='list or delete old analysis runs')
    pr.add_argument('--keep', type=int, default=runs.KEEP_LAST, help=f'newest runs always kept (default {runs.KEEP_LAST})')
    pr.add_argument('--delete', action='store_true', help='delete the runs listed as "could go" (default: only list them)')
    pr.add_argument('--yes', action='store_true', help='with --delete: don\'t ask (on a terminal it asks once)')
    pr.set_defaults(f=cmd_prune)
    d = sp.add_parser('data', help='extract management: status, window, rebuild, verify, recover, backup, retire, deleted, forget, private, migrate')
    d.add_argument('args', nargs=argparse.REMAINDER)
    d.set_defaults(f=lambda p, a, host: ingest_cli.main([x for x in a.args if x != '--no-open'] or ['--help']))

    an = sp.add_parser('analyse', parents=[NO_OPEN], help='a new analysis run')
    an.add_argument('--as-of', help='YYYY-MM-DD (default today)')
    an.add_argument('--label', default='analysis')
    an.set_defaults(f=cmd_analyse)


def _event_and_activity_commands(sp):
    """events, activities"""
    ev = sp.add_parser('events', parents=[NO_OPEN, JSON, APPLY],
                       help='list and check events.csv; add or edit an event; import old config events')
    ev.add_argument('action', nargs='?', choices=['list', 'add', 'edit', 'remove', 'import', 'link', 'unlink'], default='list',
                    help='add --name --start --type ...; edit <id> --field ...; remove <id>; link <event id> <uid>...: those '
                         'activities are the event; unlink <event id> [uid...]')
    ev.add_argument('args', nargs='*', help='for edit and remove: the event id; for link/unlink: the event id, then activity ids')
    ev.add_argument('--note', help='for link: a note kept with the links')
    for f in EVENT_FIELDS:
        ev.add_argument('--' + f.replace('_', '-'), dest=f, metavar=f.upper(),
                        help={'start': 'YYYY-MM-DD, today, tomorrow or a weekday', 'type': ', '.join(events.TYPES),
                              'limits': 'e.g. only:run, no:bike, cap:z2, max_h:1, cleared:2027-02-01',
                              'timezone': "a trip's: the zone you are in those days (America/Los_Angeles); "
                                          "today and file times follow it",
                              'expected_temp_c': 'the air temperature expected on the day, degrees Celsius',
                              'priority': 'A (the goal), B or C'}.get(f))
    ev.set_defaults(f=cmd_events)

    ac = sp.add_parser('activities', parents=[NO_OPEN, JSON, APPLY],
                       help='recent sessions; correct one, or add one no device recorded')
    ac.add_argument('action', nargs='?', choices=['list', 'correct', 'uncorrect', 'rescore', 'add', 'remove'], default='list')
    ac.add_argument('args', nargs='*', help='correct/uncorrect: the activity id or date[#n]; add: the date; '
                                            'remove: the manual:... id')
    ac.add_argument('--days', type=whole, default=30, help='list: how many days back (default 30)')
    ac.add_argument('--sport', help='correct/add: a sport (strength, ride, run, hike, ...); correct: clear for the source\'s')
    ac.add_argument('--tss', help='correct/add: the session\'s TSS (correct: clear for the source\'s score)')
    ac.add_argument('--rpe', type=float, help='correct/add: how hard it was, 0-10; scored over its time')
    ac.add_argument('--race', help='correct: yes or no (clear for the source\'s)')
    ac.add_argument('--name', help='correct/add: its name')
    ac.add_argument('--timezone', help='correct: the zone it was in, e.g. America/New_York (clear for the source\'s)')
    ac.add_argument('--note', help='correct/add: why, kept with it')
    ac.add_argument('--minutes', type=float, help='add: how long it took')
    ac.add_argument('--time', help='add: when it started, HH:MM (default 12:00)')
    ac.add_argument('--field', action='append', choices=['sport', 'tss', 'race', 'name', 'timezone'],
                    help='uncorrect: only this field (repeatable)')
    ac.set_defaults(f=cmd_activities)


def _threshold_commands(sp):
    """thresholds, zones, strength"""
    th = sp.add_parser('thresholds', parents=[NO_OPEN, JSON, APPLY], help='list or record dated thresholds')
    th.add_argument('action', nargs='?', choices=['list', 'set'], default='list')
    th.add_argument('--from', dest='date', metavar='DATE', help='the date the values hold from (default today)')
    for f in THRESHOLD_ARGS:
        th.add_argument('--' + f.replace('_', '-'), dest=f, metavar='PACE' if f in config_checks.PACE_FIELDS else 'N')
    th.add_argument('--clear', action='append', choices=THRESHOLD_ARGS, metavar='FIELD',
                    help='remove this field from the entry dated --from')
    th.add_argument('--temporary', action='store_true', help='it stands in until a test, e.g. after a break')
    th.set_defaults(f=cmd_thresholds)

    zo = sp.add_parser('zones', parents=[NO_OPEN, JSON, APPLY], help='your training zones, and how they are set')
    zo.add_argument('action', nargs='?', choices=['list', 'set'], default='list')
    zo.add_argument('sport', nargs='?', choices=['bike', 'run', 'other'])
    zo.add_argument('by', nargs='?', choices=['power', 'pace', 'hr'])
    zo.add_argument('--method', metavar='NAME', help='standard, friel, friel_run, coggan, max_hr, hr_reserve or own (tl zones lists them)')
    zo.add_argument('--max-hr', metavar='BPM', help='your maximum heart rate, for max_hr and hr_reserve')
    zo.add_argument('--tops', metavar='A,B,C,D,E', help='your own limits: the tops of zones 1 to 5 in watts, min:sec per km or bpm')
    zo.set_defaults(f=cmd_zones)

    pw = sp.add_parser('power', parents=[NO_OPEN, JSON, APPLY], help='two power meters on one ride: compare, calibrate')
    pw.add_argument('action', nargs='?', choices=['list', 'calibrate', 'uncalibrate'], default='list')
    pw.add_argument('device', nargs='?', help='the meter to scale (calibrate) or put back (uncalibrate), e.g. Zwift')
    pw.add_argument('--against', metavar='NAME', help='calibrate: the meter to trust (default: first in power_preference)')
    pw.add_argument('--from', dest='date', metavar='DATE', help='the date it holds from (calibrate default: the first ride compared)')
    pw.set_defaults(f=cmd_power)

    sg = sp.add_parser('strength', parents=[NO_OPEN, JSON, APPLY], help='the exercise library and your strength maxes')
    sg.add_argument('action', nargs='?', choices=['list', 'set'], default='list')
    sg.add_argument('values', nargs='*', metavar='EXERCISE=KG', help='back_squat=100, or back_squat=8x80 (reps x kg)')
    sg.add_argument('--from', dest='date', metavar='DATE', help='the date the maxes hold from (default today)')
    sg.set_defaults(f=cmd_strength)

    av = sp.add_parser('availability', parents=[NO_OPEN, JSON, APPLY],
                       help="your time: the days you can't train or have less time for (every generated plan reads them)")
    av.add_argument('action', nargs='?', choices=['list', 'set'], default='list')
    av.add_argument('values', nargs='*', metavar='DATE=HOURS',
                    help='2027-01-14=off, 2027-01-16=1.5, 2027-01-16..2027-01-18=1:run, fri=0.75/1 (one session), '
                         '2027-01-14=clear (as usual)')
    av.add_argument('--note', help='set: why, kept with the days (e.g. "work dinner")')
    av.set_defaults(f=cmd_availability)

    cl = sp.add_parser('calendar', parents=[NO_OPEN, JSON, APPLY],
                       help='the events in your own calendar: choose which matter for training (tl connect google-calendar)')
    cl.add_argument('action', nargs='?', choices=['list', 'choose', 'ignore-rest', 'use'], default='list')
    cl.add_argument('values', nargs='*', metavar='KEY=CHOICE',
                    help='choose: <key>=off, limit:1.5[:run][/1], trip[:only:run], show, ignore, clear (as if never chosen) or '
                         'keep (leave what it marked). use: the calendars to read, by name')
    cl.add_argument('--first', metavar='DATE', help="choose: its first day, if not the event's own")
    cl.add_argument('--last', metavar='DATE', help='choose: its last day (e.g. the day after a night flight)')
    cl.add_argument('--all', action='store_true', help='list: the ignored ones too')
    cl.set_defaults(f=cmd_calendar)


def _plan_command(sp):
    """plan"""
    pn = sp.add_parser('plan', parents=[NO_OPEN, JSON, APPLY],
                       help='make, build, change or adapt a training plan')
    pn.add_argument('args', nargs='+', metavar='folder',
                    help='<folder>: build it. adapt [<folder>]: propose changes from what was done and readiness '
                         '(default: the plan in force). new: a generated plan. move <day> <to day>. skip <day>. '
                         'add <day>. edit <day> [<day> ...]. undo [--to REVISION | --list]. settings [--hours ...]. '
                         'availability [mon=0 sat=4 2026-12-24=off ...]. week [2027-01-04=7:easy ...]: one week\'s hours. tests: put the threshold tests due into the plan. '
                         'rebuild: build a generated plan again from this week. end [--on DATE]: end a plan. list: every plan. '
                         'archive/restore/delete <plan>: put a plan away, bring it back, delete an archived one.')
    pn.add_argument('--slot', type=int, help='move/skip/edit: which session of the day (when it has two)')
    pn.add_argument('--note', help='move/skip/add/edit: why, kept with the change')
    pn.add_argument('--plan', metavar='FOLDER', help='move/skip/add/edit/undo/tests: a plan folder other than the one in force')
    pn.add_argument('--to', metavar='REVISION', help='undo: put back the plan as it was before that revision '
                                                     '(tl plan undo --list), not just the last change')
    pn.add_argument('--list', action='store_true', help='undo: list the kept versions of the plan')
    pn.add_argument('--on', metavar='DATE', help='end: the plan\'s last day (default: the day before the next plan starts)')
    pn.add_argument('--hours', help='new: hours a week, min-max (6-10) or a max (8; default: the hours of --weekday-hours and --weekend-hours). add/edit: the session\'s hours (0.75)')
    pn.add_argument('--sport', choices=op_plan.SPORTS, help='add/edit: the session\'s sport (strength: other)')
    pn.add_argument('--session', help='add/edit: what it is, e.g. "Easy run 40 min"')
    pn.add_argument('--tss', help='add/edit: its planned TSS (add\'s default: an easy session\'s for its sport and hours)')
    pn.add_argument('--key', action='store_true', default=None, help='add/edit: a key (hard) session')
    pn.add_argument('--not-key', dest='key', action='store_false', default=None, help='edit: no longer a key session')
    pn.add_argument('--workout', metavar='STEPS', help='add/edit: its steps, e.g. "15m z2, 4x(8m 95-100%% / 4m z1), 10m z1": a time, then a '
                                                       'zone, %% of threshold, watts or pace; its time and TSS come from them')
    pn.add_argument('--exercises', metavar='IDS', help='add/edit: a strength session of these exercises (tl strength '
                                                       'lists them), e.g. back_squat,single_leg_rdl')
    pn.add_argument('--stage', choices=op_plan.STAGES, help='add/edit with --exercises: adapt, max (default), power or '
                                                            'maintain')
    pn.add_argument('--event', metavar='ID', help='new: the race or test it is for (default: your next A race)')
    pn.add_argument('--goal', metavar='GOAL', help='new, without a race: ftp=320 (watts), pace=4:05 (threshold pace per '
                                                   'km) or fitness, reached by --end (it adds a test that day to your events)')
    pn.add_argument('--end', metavar='DATE', help='new with --goal: the day the goal is for')
    pn.add_argument('--name', help='new: the plan\'s name (its folder is "<start> <name>")')
    pn.add_argument('--replace', action='store_true', help='new: archive a plan that starts on a day of the new one')
    pn.add_argument('--keep-mine', action='store_true', help='new: build around your own sessions and set weeks in the plan it takes over from')
    pn.add_argument('--weekday-hours', metavar='H', help='new: hours you have on a weekday (Mon-Fri)')
    pn.add_argument('--weekend-hours', metavar='H', help='new: hours you have on Saturday and Sunday')
    pn.add_argument('--rest-days', metavar='DAYS', help='new: days with no training, e.g. mon,fri'),
    pn.add_argument('--start', metavar='DATE', help='new: a Monday (default: the next one)')
    pn.add_argument('--approach', choices=op_plan.APPROACHES, help='new/settings: how fast load may rise (default balanced)')
    pn.add_argument('--sports', help='new/settings: e.g. bike or bike,run (default: the race\'s sport; settings: none for just it)')
    pn.add_argument('--long-day', choices=('Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat', 'Sun'), help='new/settings: default Sat')
    pn.add_argument('--no-run-minimum', action='store_true',
                    help='new/settings: no minimum of easy running when the race is not a run (ADR 0031)')
    pn.add_argument('--run-minimum', action='store_true', help='settings: a minimum of easy running again')
    pn.add_argument('--max-key', type=int, metavar='N', help='new/settings: hard sessions a week at most (0-4)')
    pn.add_argument('--strength', choices=('auto', 'off', '1', '2'),
                    help='new/settings: strength sessions a week (default auto: 2 in Base and Build, 1 later; ADR 0035)')
    pn.add_argument('--equipment', choices=('bodyweight', 'dumbbells', 'gym'),
                    help='new/settings: what you have for strength sessions (default dumbbells)')
    pn.add_argument('--working', action='append', metavar='FIELD=VALUE',
                    help='new: a threshold the sessions are written for, e.g. ftp_w=245 (default: your current ones)')
    pn.set_defaults(f=cmd_plan)


def main(argv=None, host=None):
    ap, commands = parsers()
    argv = sys.argv[1:] if argv is None else list(argv)
    _Parser.json_errors = '--json' in argv
    try:
        a = ap.parse_args(argv)
    except DataError as e:
        term.emit_failure(e)
        raise
    finally:
        _Parser.json_errors = False
    quiet = getattr(a, 'no_open', False)
    host = host or TerminalHost(out=sys.stderr if getattr(a, 'json', False) else sys.stdout,
                                open_browser=not quiet, clipboard=not quiet)
    try:
        check_options(a, commands[a.cmd].get_default)
        a.f(paths_mod.default() if getattr(a, 'data_folder', True) else None, a, host)
    except Exception as e:
        if getattr(a, 'json', False):   # one JSON object on stdout, whatever happens
            term.emit_failure(e)
        raise


def entry():
    """The installed tl command (pyproject.toml): the same as scripts/tl.py."""
    from trainingload.cli import run
    run(main)


if __name__ == '__main__':
    entry()
