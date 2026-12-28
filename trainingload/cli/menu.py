"""tl menu: the everyday commands to pick from, and the file to double-click that opens it (tl menu --launcher)."""
import contextlib, os, re, shlex, shutil, subprocess, sys

from trainingload import connectors
from trainingload.analysis import runs
from trainingload.athlete import config
from trainingload.cli import banner, term
from trainingload.cli.serve import tl_command
from trainingload.ops import queries
from trainingload.platform import files, paths as paths_mod
from trainingload.platform.errors import DataError, ToolkitError

CHOICES = [   # label, what it does, the tl commands it runs in turn
    ('Edit in the dashboard', 'Ctrl-C comes back here', [['serve']]),
    ('Get new data, then edit', 'pull, analyse, then 1', [['refresh'], ['serve']]),
    ("Today's numbers", 'and what to do next', [['status']]),
    ('Check my data', 'what looks wrong', [['check']]),
    ('Open the read-only copy', 'nothing left running', [['open']]),
]
MADE_BY = 'Made by tl '


def cmd_menu(p, a, host):
    if a.launcher is not None:
        return host.say(f'Made {make_launcher(a.launcher or paths_mod.REPO_ROOT)}: double-click it to open the menu.')
    if not term.interactive():
        raise DataError('tl menu needs a terminal: it asks what to run. tl --help lists the commands.')
    cols = shutil.get_terminal_size((80, 24)).columns
    for line in banner.banner(version(), min(WIDTH, cols - 2)):
        host.say(line)
    while True:
        show(p, host)
        said = input(f"  {term.paint('1;36', term.mark('step'))} Choose [1]: ").strip()
        if said.lower() in ('q', 'quit', 'exit'):
            return
        try:
            todo = commands(p, said or '1')
        except ToolkitError as e:
            host.say(f'{e}')
            continue
        for argv in todo:
            host.say('\n' + term.paint('36', f"{term.mark('step')} tl {' '.join(argv)}"))
            code = run(argv)
            if code != 0:   # it has said why; what follows would build on it
                host.say(term.paint('2', f"{term.mark('warn')} Stopped (exit {code}). Back to the menu."))
                break
        host.say('')


LEVEL = {'good': '32', 'warning': '33', 'serious': '31'}
ZONE = {'Fresh': '32', 'Transition': '33', 'Productive': '36', 'Overreaching risk': '31'}
BARS = '▁▂▃▄▅▆▇█'
WIDTH = 76


def show(p, host):
    width = max(40, min(WIDTH, shutil.get_terminal_size((80, 24)).columns - 2))
    for line in panel(p, width):
        host.say(line)
    host.say('')
    for i, (label, what, _) in enumerate(CHOICES, 1):
        host.say(f"  {term.paint('1;36', str(i))}  {term.paint('1', label.ljust(27))}{term.paint('2', what)}")
    host.say(f"  {term.paint('1;36', 'q')}  {term.paint('1', 'Quit')}")
    host.say('')
    host.say(term.paint('2', '  Enter opens 1. Or type a tl command: events, plan skip tomorrow, --help'))


def version():
    """'v0.19' from pyproject.toml beside the code, or the installed package's; '' if neither says."""
    with contextlib.suppress(OSError):
        with open(os.path.join(paths_mod.REPO_ROOT, 'pyproject.toml'), encoding='utf-8') as f:
            found = re.search(r'^version = "(\d+)\.(\d+)', f.read(), re.M)
        if found:
            return f'v{found[1]}.{found[2]}'
    with contextlib.suppress(Exception):
        from importlib import metadata
        return 'v' + '.'.join(metadata.version('training-load-toolkit').split('.')[:2])
    return ''


def panel(p, width):
    """Today's numbers in a box: readiness, fitness, fatigue and form, the last two weeks' load, the next event."""
    uni = term.unicode_enabled()
    rows = [('', '')]
    try:
        run = runs.latest(p)
        s = queries.run_summary(run.folder)
    except ToolkitError:
        run, s = None, None
        rows += [(term.paint('2', 'No analysis yet: start with 2.'), 'No analysis yet: start with 2.')]
    if s:
        r = s['readiness']
        rows.append(_cells([('Today', '2'), (r['verdict'], '1;' + LEVEL.get(r['level'], '2'))]))
        rows.append(_cells([('Fitness', '2'), (f"{s['ctl']:.0f}", '1'), (f" (goal {s['goal_ctl']})", '2'),
                            ('   Fatigue ', '2'), (f"{s['atl']:.0f}", '1'), ('   Form ', '2'),
                            (f"{s['tsb']:+.0f} {s['form_zone']}", '1;' + ZONE.get(s['form_zone'], '0'))]))
        tss = [float(d['tss'] or 0) for d in run.rows('daily')[-14:]]
        if tss and uni:
            top = max(tss) or 1
            bars = ''.join('·' if not v else BARS[min(7, int(v / top * 7.999))] for v in tss)
            rows.append(_cells([('Load', '2'), (bars, '36'), (f'  last 14 days, up to {top:.0f} TSS a day', '2')]))
        nxt = next_event(run)
        if nxt:
            rows.append(_cells([('Next', '2'), (nxt[0], '1'), (f' in {nxt[1]} day' + ('s' if nxt[1] != 1 else ''), '2')]))
    rows.append(('', ''))
    title, when = ' Training load ', f" {s['as_of'] if s else ''} " if s else ''
    h, v, tl_, tr, bl, br = ('─', '│', '╭', '╮', '╰', '╯') if uni else ('-', '|', '+', '+', '+', '+')
    fill = width - 2 - len(title) - len(when) - 1
    out = [term.paint('2', tl_ + h) + term.paint('1', title) + term.paint('2', h * fill + when + tr)]
    for painted, plain in rows:
        gap = max(0, width - 4 - len(plain))
        out.append(term.paint('2', v) + ' ' + painted + ' ' * gap + ' ' + term.paint('2', v))
    out.append(term.paint('2', bl + h * (width - 2) + br))
    return out


def _cells(parts):
    """(painted, plain) of a row of (text, colour) parts."""
    parts = [(parts[0][0].ljust(9), parts[0][1]), *parts[1:]]   # the first is the row's label
    return ''.join(term.paint(c, t) for t, c in parts), ''.join(t for t, _ in parts)


def next_event(run):
    """(name, days to go) of the next event in the run, or None."""
    up = []
    for e in run.rows('events'):
        with contextlib.suppress(ValueError):
            if int(float(e.get('days_to_go') or 'x')) > 0:
                up.append((int(float(e['days_to_go'])), e['name']))
    if not up:
        return None
    days, name = min(up)
    return (name if len(name) <= 40 else name[:39] + '…'), days


def commands(p, said):
    """The tl commands an answer means: a number from the menu, or a command typed out."""
    if said.isdecimal():
        if not 1 <= int(said) <= len(CHOICES):
            raise DataError(f'No choice {said}: 1 to {len(CHOICES)}, or q.')
        todo = CHOICES[int(said) - 1][2]
        # the read-only page needn't open too, unless a pull needs the browser
        return [[*c, '--no-open'] if c == ['refresh'] and _unattended(p) else c for c in todo]
    try:
        words = shlex.split(said)
    except ValueError as e:
        raise DataError(f"Can't read that: {e}.")
    words = words[1:] if words[:1] == ['tl'] else words
    if not words or words[0] == 'menu':
        raise DataError('You are in the menu: choose a number, or type a command.')
    return [words]


def _unattended(p):
    cons = config.load_config(p).get('connectors') or {}
    return all(connectors.unattended(k, cons.get(k)) for k in cons.get('refresh') or connectors.DEFAULT_REFRESH)


def run(argv):
    """Run tl with these arguments, as its own process, and return its exit status. Ctrl-C reaches it too: it stops,
    and the menu waits for it to."""
    py, args = tl_command()
    sys.stdout.flush()
    child = subprocess.Popen([py, *args, *argv])
    while True:
        with contextlib.suppress(KeyboardInterrupt):
            return child.wait()


def make_launcher(folder):
    """A file to double-click that opens the menu in a terminal window. Returns its path."""
    folder = os.path.abspath(os.path.expanduser(folder))
    if not os.path.isdir(folder):
        raise DataError(f'No folder {folder}.')
    name, script = {'darwin': ('Training dashboard.command', _command), 'win32': ('Training dashboard.cmd', _cmd)}.get(
        sys.platform, ('Training dashboard.desktop', _desktop))
    path = os.path.join(folder, name)
    if os.path.exists(path):
        with open(path, encoding='utf-8', errors='replace') as f:
            if MADE_BY not in f.read():
                raise DataError(f'{path} exists and is not one of these launchers: move it away first.')
    py, args = tl_command()
    root = os.environ.get('TRAININGLOAD_ROOT')
    note = f'{MADE_BY}menu --launcher. Make it again if the toolkit or Python moves.'
    files.write_text(path, '\n'.join(script(note, [py, *args, 'menu'], os.path.abspath(os.path.expanduser(root)) if root else None)) + '\n')
    os.chmod(path, 0o700)
    return path


def _command(note, words, root):
    return ['#!/bin/sh', f'# {note}', 'clear', *([f'export TRAININGLOAD_ROOT={shlex.quote(root)}'] if root else []), f'exec {shlex.join(words)}']


def _cmd(note, words, root):
    """For Windows. 65001: the file is UTF-8, as a folder's name may need. The window stays open only if something went wrong."""
    literal = lambda s: s.replace('%', '%%')
    return ['@echo off', f'rem {note}', 'chcp 65001 >nul', *([f'set "TRAININGLOAD_ROOT={literal(root)}"'] if root else []),
            literal(' '.join(f'"{w}"' for w in words)), 'if errorlevel 1 pause']


def _desktop(note, words, root):
    """For a Linux desktop, which may ask once whether to allow it (Allow Launching)."""
    # quoted for Exec, whose own backslashes are then doubled, as in any value of the file
    quote = lambda s: '"' + re.sub(r'(["`$\\])', r'\\\1', s).replace('\\', '\\\\').replace('%', '%%') + '"'
    words = [*(['env', f'TRAININGLOAD_ROOT={root}'] if root else []), *words]
    return ['[Desktop Entry]', f'# {note}', 'Type=Application', 'Name=Training dashboard', 'Terminal=true', f"Exec={' '.join(map(quote, words))}"]
