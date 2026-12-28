"""tl setup: from nothing to a dashboard (ADR 0105). At a terminal it asks where the training data is, says how to get it from there
and brings it in, then asks a few questions with an answer from the data already filled in. For an agent or script, with --json or
no terminal, it brings nothing in (tl ingest does): it shows the settings it would write, and --apply writes them."""
import os, shlex, textwrap
from types import SimpleNamespace

from trainingload import connectors, sources
from trainingload.athlete import config
from trainingload.cli import term
from trainingload.cli.analyse import finish_with_dashboard, run_with_progress as analyse
from trainingload.cli.connect import cmd_connect
from trainingload.cli.pull import analyse_if_needed, pull_and_ingest, read_files
from trainingload.cli.serve import cmd_serve
from trainingload.cli.term import emit_json
from trainingload.domain import platforms
from trainingload.ops import setup
from trainingload.platform import clock
from trainingload.platform.errors import DataError, ToolkitError
from trainingload.store import master as master_store

ANSWERS = ('goal_ctl', 'baseline', 'lthr', 'resting_hr', 'ftp_w')
RECORDINGS = ('.fit', '.fit.gz', '.tcx', '.tcx.gz', '.gpx', '.gpx.gz')
WAYS = {'garmin': (('connect', 'With a Garmin key: everything, and new data by itself from then on (a few minutes)'),
                   ('browser', 'From your browser, without a key: everything, with one paste each time'),
                   ('file', 'From the export Garmin emails you: a few days’ wait, and summaries only')),
        'strava': (('file', 'From the export Strava emails you'),
                   ('connect', 'With a Strava app of your own (Strava subscribers only): new data by itself from then on'))}


def cmd_setup(p, a, host):
    given = {k: getattr(a, k) for k in ANSWERS if getattr(a, k) is not None}
    if a.json or a.apply or given or not term.interactive():
        return _unattended(p, a, host, given)
    ui, had = term.reporter_for(host), config.exists(p)
    ui.section('Set up')
    ui.say('Everything stays on this computer. Ctrl-C stops at any point; what has come in by then is kept.')
    new = _bring_in(p, ui, host)
    n = len(master_store.load(p).activities)
    if not n:
        ui.info('No sessions yet. When you have your export, run tl setup again: it carries on from here.')
        return None
    if had:
        ui.info('You have settings already (config.json), so they stay as they are.')
        run, _ = analyse_if_needed(p, new, host)
    else:
        s = _ask(p, ui)
        if s is None:
            ui.info('Nothing written. Your data is kept: run tl setup again when you like.')
            return None
        setup.write(p, s['config'])
        run = analyse(p, clock.today(p), host)
    finish_with_dashboard(p, run, host, False)
    if a.no_open or not term.confirm('Open your dashboard now? It runs until you press Ctrl-C.', default=True):
        ui.say('Any time: tl serve opens it, and tl refresh fetches what is new.')
        return None
    return cmd_serve(p, SimpleNamespace(port=8765, no_open=False), host)


def _unattended(p, a, host, given):
    if config.exists(p):
        raise DataError('Set up already: config.json is there. To change a setting: tl thresholds set, tl plan new, or the file itself.')
    s = setup.propose(master_store.load(p), clock.today(p), **given)
    if a.apply:
        setup.write(p, s['config'])
        run = analyse(p, clock.today(p), host)
        s['today'] = finish_with_dashboard(p, run, host, not (a.no_open or a.json))
    if a.json:
        return emit_json(dict(ok=True, applied=bool(a.apply), **s))
    if not a.apply:
        _show(term.reporter_for(host), s)
        host.say('Nothing written: --apply writes config.json and makes the dashboard.')


# ---------------------------------------------------------------- bringing data in
def _pick(ui, options, default=''):
    """The numbers someone chose of a list, in their order; asked again until they are of it."""
    for i, text in enumerate(options, 1):
        ui.say(textwrap.fill(text, 92, initial_indent=f'  {i}  ', subsequent_indent='     '))
    while True:
        said = input(f"  Numbers, e.g. 1,3{f' (Enter: {default})' if default else ' (Enter: none)'}: ").strip() or default
        words = said.replace(',', ' ').split()
        if all(w.isdecimal() and 1 <= int(w) <= len(options) for w in words):
            return list(dict.fromkeys(int(w) - 1 for w in words))
        ui.warn(f'{said!r}: numbers from 1 to {len(options)}.')


def _bring_in(p, ui, host):
    """Ask for the platforms, then for the data of each. Returns how many files or pulls brought something new."""
    held = len(master_store.load(p).activities)
    ui.section('1. Where is your training data?')
    if held:
        ui.info(f'{held} sessions are in already: choose more, or press Enter to go on.')
    keys = [k for k, _, _ in platforms.EXPORTS] + ['file']
    chosen = _pick(ui, [f'{platforms.label(k)}: {gives}' for k, _, gives in platforms.EXPORTS] + [platforms.FILES])
    new = 0
    for k in (keys[i] for i in chosen):
        ui.section(platforms.label(k))
        try:
            new += _from(p, k, ui, host)
        except ToolkitError as e:   # one that fails doesn't stop the others
            ui.fail(f'{e}')
            for x in e.details[:5]:
                ui.detail(f'- {x}', indent=4)
    return new


def _from(p, key, ui, host):
    way = 'file'
    if key in WAYS:
        way = WAYS[key][(_pick(ui, [text for _, text in WAYS[key]], '1') or [0])[0]][0]
    if way != 'file':
        if way == 'connect':
            cmd_connect(p, SimpleNamespace(connector=key, disconnect=False, check=False, json=False), host)
        ui.say(f'Fetching your history from {connectors.get(key).NAME}: this can take a few minutes.')
        return len(pull_and_ingest(p, config.load_optional(p), key, host))
    steps = next((s for k, s, _ in platforms.EXPORTS if k == key), 'Any FIT, TCX or GPX files, or a folder of them.')
    ui.say(textwrap.fill(steps, 92))
    new = 0
    while True:
        said = input('  Drag the file here and press Enter (Enter alone: no more, or later): ').strip()
        if not said:
            return new
        found = paths_in(said)
        if not found:
            ui.warn('No file there that tl reads.')
        for r in read_files(p, found, host):
            new += bool(r['came'])
            (ui.ok if r['came'] else ui.info if r['ok'] else ui.fail)(f"{r['name']}: {r['came'][0] if r['came'] else r['skipped'] or r['error']}")
            for note in r['notes'][:5]:
                ui.warn(note)


def paths_in(said):
    """The files meant by what was typed or dragged in: quoted or escaped paths, one or several, and for a folder that isn't an
    unzipped export, the activity files in it."""
    whole = os.path.expanduser(said.strip('"\''))
    try:
        words = [whole] if os.path.exists(whole) else [w.strip('"\'') for w in shlex.split(said, posix=False)] if os.name == 'nt' \
            else [os.path.expanduser(w) for w in shlex.split(said)]   # Windows: a backslash parts folders, and escapes nothing
    except ValueError:   # an apostrophe in a name
        words = [whole]
    out = []
    for w in (w for w in words if os.path.exists(w)):
        if os.path.isdir(w) and not sources.folder_adapter(w):
            out += sorted(os.path.join(w, n) for n in os.listdir(w) if n.lower().endswith(RECORDINGS))
        else:
            out.append(w)
    return out


# ---------------------------------------------------------------- the questions
def _number(ui, question, default, low, high):
    """A whole number, asked again until it is one in range; Enter: default."""
    while True:
        said = input(f'  {question}{f" [{default}]" if default is not None else " (Enter to skip)"}: ').strip()
        if not said:
            return None
        if said.isdecimal() and low <= int(said) <= high:
            return int(said)
        ui.warn(f'{said!r}: a whole number from {low} to {high}.')


def _show(ui, s):
    cfg, why, th = s['config'], s['why'], s['config']['thresholds']
    bw = cfg['baseline_window']
    said = lambda k: f' ({why[k]})' if k in why else ''
    ui.say(f"  Goal fitness (CTL)     {cfg['goal']['ctl']}{said('goal')}; now {s['ctl']}")
    ui.say(f"  Compared against       {bw['start']} to {bw['end']}{said('baseline_window')}")
    for k, name in (('lthr', 'Threshold heart rate'), ('resting_hr', 'Resting heart rate')):
        if th.get(k):
            ui.say(f'  {name:<22} {th[k]}{said(k)}')
    if th.get('history'):
        ui.say(f"  FTP                    {th['history'][0]['ftp_w']} W{said('ftp_w')}")
    if 'resting_hr' in th.get('estimate', []):
        ui.say('  Resting heart rate     from your daily values')
    if 'ftp_w' in th.get('estimate', []):
        ui.say('  FTP                    worked out from your best 20-minute power')


def _answers(ui, m, cfg):
    """What someone would rather have than cfg's values: propose's options."""
    th, bw = cfg['thresholds'], cfg['baseline_window']
    got = dict(goal_ctl=_number(ui, 'Goal fitness (CTL)', cfg['goal']['ctl'], 5, 250))
    if 'lthr' in th:
        got['lthr'] = _number(ui, 'Threshold heart rate, bpm', th['lthr'], 100, 220)
    if 'resting_hr' in th:
        got['resting_hr'] = _number(ui, 'Resting heart rate, bpm', th['resting_hr'], 25, 100)
    if not any(x.get('ftp_w') for x in m.thresholds):
        got['ftp_w'] = _number(ui, 'Cycling FTP in watts, if you know it', None, 50, 600)
    got['baseline'] = input(f"  Compare against, as 2026-03-01..2026-05-31 [{bw['start']}..{bw['end']}]: ").strip() or None
    return got


def _ask(p, ui):
    """The settings agreed to, or None."""
    m, today = master_store.load(p), clock.today(p)
    s = setup.propose(m, today)
    ui.section('2. A few settings')
    ui.say(f"From your {s['sessions']} sessions, {s['first']} to {s['last']}:")
    _show(ui, s)
    if term.confirm('Use these? (n to change them; you can change any of them later too)', default=True):
        return s
    ui.say('Press Enter to keep a value.')
    while True:   # all of them again after a refusal: it can be about two answers that don't go together
        try:
            s = setup.propose(m, today, **_answers(ui, m, s['config']))
            break
        except DataError as e:
            ui.warn(' '.join([str(e), *e.details[:2]]))
    _show(ui, s)
    return s if term.confirm('Use these?', default=True) else None
