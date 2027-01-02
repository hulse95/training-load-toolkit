#!/usr/bin/env python3
"""Architecture fitness functions: the rules in docs/ARCHITECTURE.md, checked on every commit (CI) and locally:

  python3 tools/check_architecture.py

Rules
  1. Layers: each package imports only the packages its row in ALLOWED lists (plus itself).
  2. No import cycles between modules.
  3. Completeness: every package under trainingload/ has a row in ALLOWED (a new one must be placed deliberately).
  4. Purity: PURE modules do no I/O: no os/io/shutil/subprocess/socket/urllib imports, no open(), no clock reads.
  5. Output: only trainingload.cli prints or exits; everything else returns values or raises ToolkitError.
  6. Ownership: only trainingload.store touches the raw-data paths; only trainingload.athlete.config reads the
     config file (and the clock its time zone).
  7. No sys.path manipulation inside the package (only the scripts/ entry points bootstrap the path).
  8. Hygiene: no unused imports in trainingload/, tests/, tools/ or scripts/ (mark a deliberate re-export
     with a noqa F401 comment).
  9. Network: only trainingload.connectors may make outbound connections (urllib.request, http.client, socket,
     ssl, ...), so what leaves the computer goes through the connectors and nowhere else; only trainingload.web and
     trainingload.cli.oauth may run a local server (http.server, socketserver).
 10. Opt-outs say why: every "# noqa", "# nosec" and "# type: ignore" has a reason after its codes, or a comment
     on the line above.
 11. Clock: only trainingload.platform.clock reads the date or time of day (date.today, datetime.now, ...). It
     gives the athlete's date in config.json -> timezone; everything else takes `today` from its caller.
 12. Data folder: only the entry points (trainingload.cli) choose it (paths.default()); everything else is given a
     Paths, so the same code can serve another folder (a test's, or another athlete's).
 13. Writes: only trainingload.platform.files opens a file to write (open() with w, a, x or +, os.open) or copies one
     (shutil.copy, copy2, copyfile); everything else calls files.atomic_write, write_json, write_csv, write_text, append_line
     or copy, so a write is never left
     half-done and the file is readable by its owner only.
 14. Analysis runs: only trainingload.analysis names a run's files (os.path.join(run, 'metrics.json') and the like);
     everything else reads a run through analysis.runs.Run, so the run format has one owner.
 15. Size: no function is longer than MAX_FUNCTION_LINES, so a long one is split into named steps while it is still easy.

Waivers: add (rule, module, reason, expiry YYYY-MM-DD) to WAIVERS. An expired waiver fails the check.
Standard library only.
"""
import ast, os, re, sys
from datetime import date

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PKG = 'trainingload'

# package -> internal packages it may import (inward direction: cli -> use cases -> store/sources -> domain -> platform)
ALLOWED = {
    'platform': set(),
    'domain': set(),
    'athlete': {'platform'},   # the athlete's own files: settings, events, corrections, reviews (ADR 0047)
    'sources': {'domain', 'platform'},
    'store': {'domain', 'platform'},
    'connectors': {'domain', 'platform'},
    'ingestion': {'sources', 'store', 'athlete', 'domain', 'platform'},
    'analysis': {'athlete', 'domain', 'platform'},
    'dashboard': {'analysis', 'athlete', 'domain', 'platform'},
    'plan': {'analysis', 'athlete', 'domain', 'platform'},
    'ops': {'analysis', 'dashboard', 'plan', 'ingestion', 'athlete', 'domain', 'platform', 'fittools'},   # ADR 0028: every change, for any
    #   front-end; ingestion since ADR 0036 (a session added by hand is ingested as an extract)
    'web': {'ops', 'platform', 'fittools'},   # ADR 0028: tl serve, a front-end like cli; the FIT tools' page (ADR 0051)
    'assist': {'ops', 'platform'},   # ADR 0029: tools for AI assistants (MCP and others), a front-end like cli
    'fittools': {'domain', 'platform'},   # ADR 0051: tools for the athlete's own FIT files; front-ends and ops (ADR 0051) import it
    'cli': {'connectors', 'ingestion', 'analysis', 'dashboard', 'plan', 'ops', 'web', 'assist', 'store', 'sources',
            'athlete', 'domain', 'platform', 'fittools'},
}
PURE = ('trainingload.domain', 'trainingload.athlete.race_details', 'trainingload.analysis.compute',
        'trainingload.plan.projection', 'trainingload.plan.demand', 'trainingload.plan.periodise',
        'trainingload.plan.library', 'trainingload.plan.place', 'trainingload.plan.guard', 'trainingload.plan.adapt',
        'trainingload.plan.workout', 'trainingload.plan.strength',
        'trainingload.fittools.profile', 'trainingload.fittools.model', 'trainingload.fittools.codec',
        'trainingload.fittools.validate', 'trainingload.fittools.info', 'trainingload.fittools.edit',
        'trainingload.fittools.summary', 'trainingload.fittools.edits', 'trainingload.fittools.tools',
        'trainingload.fittools.structure', 'trainingload.fittools.compare', 'trainingload.fittools.formats',
        'trainingload.fittools.service', 'trainingload.fittools.from_gpx')
IO_MODULES = {'os', 'io', 'shutil', 'subprocess', 'socket', 'urllib', 'http', 'glob', 'pathlib', 'tempfile'}
CLOCK_CALLS = {('datetime', 'now'), ('date', 'today'), ('time', 'time')}
CLOCK_READS = {('datetime', 'now'), ('date', 'today'), ('datetime', 'today'), ('datetime', 'utcnow')}   # rule 11
CLOCK_OWNER = 'trainingload.platform.clock'
ROOT_CHOOSERS = ('trainingload.cli',)   # rule 12
WRITE_OWNERS = ('trainingload.platform.files',)   # rule 13
RUN_FILES = {'metrics.json', 'run_meta.json', 'config_used.json', 'daily_load.csv', 'weekly_summary.csv', 'ef.csv',
             'hrv.csv', 'rhr.csv', 'sleep.csv', 'recent_activities.csv', 'power_curve.csv', 'activities.csv',
             'events.csv', 'event_activities.csv', 'data_checks.csv'}   # rule 14
RUN_OWNERS = ('trainingload.analysis',)
# the same names for other files: the project's events.csv and event_activities.csv (platform.paths), a Strava
# export's activities.csv (sources, connectors.inbox)
RUN_NAME_ELSEWHERE = ('trainingload.platform.paths', 'trainingload.sources', 'trainingload.connectors')
# the adapters' trim() writes a cut-down copy into ingest's private scratch folder, which is moved into place whole;
# changing adapter code would also change its code_version and convert every extract again (ADR 0032)
COPIES = {('shutil', 'copy'), ('shutil', 'copy2'), ('shutil', 'copyfile')}
WRITE_EXEMPT = ('trainingload.sources',)
RAW_ATTRS = {'raw', 'extracts', 'master', 'manifest'}
# the clock reads one setting, the time zone, and the trips' zones: every layer needs the date, so it can't depend on
# athlete.config or athlete.events
OWNERS = {'raw': 'trainingload.store', 'config_file': ('trainingload.athlete.config', 'trainingload.platform.clock'),
          'config_file_before': 'trainingload.athlete.config',
          'events_file': ('trainingload.athlete.events', 'trainingload.platform.clock'),
          'event_links_file': 'trainingload.athlete.event_links',
          'routes': ('trainingload.athlete.routes', 'trainingload.ingestion.backup'),
          'activity_corrections_file': 'trainingload.athlete.activity_corrections',
          'data_reviews_file': 'trainingload.athlete.data_reviews',
          'availability_file': 'trainingload.athlete.availability',
          'calendar_events_file': 'trainingload.athlete.personal_calendar',
          'calendar_choices_file': 'trainingload.athlete.personal_calendar',
          'dashboard_layout_file': 'trainingload.athlete.dashboard_layout',
          'injuries_file': 'trainingload.athlete.injuries',
          'alcohol_file': 'trainingload.athlete.alcohol',
          'lab_tests_file': 'trainingload.athlete.lab_tests'}
# rule 9: outbound network modules, and where they may be imported; local servers, and where
OUTBOUND = {'urllib.request', 'http.client', 'socket', 'ssl', 'smtplib', 'ftplib', 'imaplib', 'poplib', 'xmlrpc.client',
            'requests', 'httpx', 'urllib3', 'aiohttp'}
USER_FILES = ('config_file', 'config_file_before', 'events_file', 'event_links_file', 'activity_corrections_file', 'data_reviews_file',
              'calendar_events_file', 'calendar_choices_file', 'dashboard_layout_file', 'injuries_file', 'lab_tests_file', 'alcohol_file')
OUTBOUND_OWNERS = ('trainingload.connectors',)
SERVERS = {'http.server', 'socketserver', 'xmlrpc.server'}
SERVER_OWNERS = ('trainingload.web', 'trainingload.cli.oauth')
MAX_FUNCTION_LINES = 120   # rule 15
WAIVERS: list[tuple[str, str, str, str]] = []   # e.g. ('purity', 'trainingload.domain.x', 'reason', '2027-03-31')


def modules():
    for dirpath, _, names in os.walk(os.path.join(ROOT, PKG)):
        for n in sorted(names):
            if n.endswith('.py'):
                rel = os.path.relpath(os.path.join(dirpath, n), ROOT)[:-3].replace(os.sep, '.')
                yield (rel[:-9] if rel.endswith('.__init__') else rel), os.path.join(dirpath, n)


def package_of(mod):
    parts = mod.split('.')
    return parts[1] if len(parts) > 1 else None


def internal_imports(tree, mod):
    out = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            out |= {a.name for a in node.names if a.name.startswith(PKG + '.')}
        elif isinstance(node, ast.ImportFrom) and node.module and node.module.startswith(PKG):
            for a in node.names:   # "from trainingload.x import y": y may be a module or a name in x
                out.add(f'{node.module}.{a.name}')
    return out


def resolve(name, known):
    while name and name not in known:
        name = name.rpartition('.')[0]
    return name or None


def waived(rule, mod, problems):
    for r, m, reason, expiry in WAIVERS:
        if r == rule and mod.startswith(m):
            if date.fromisoformat(expiry) < date.today():
                problems.append(f'waiver expired {expiry}: {rule} for {m} ({reason})')
                return False
            return True
    return False


def check():
    problems, graph = [], {}
    mods = dict(modules())
    known = set(mods)
    for mod, path in mods.items():
        with open(path, encoding='utf-8') as f:
            tree = ast.parse(f.read(), path)
        pkg = package_of(mod)
        if pkg and pkg not in ALLOWED:
            problems.append(f'completeness: package trainingload.{pkg} has no row in ALLOWED')
            continue
        deps = {resolve(n, known) for n in internal_imports(tree, mod)} - {None, mod}
        graph[mod] = deps
        for dep in deps:
            dp = package_of(dep)
            if pkg and dp and dp != pkg and dp not in ALLOWED[pkg] and not waived('layers', mod, problems):
                problems.append(f'layers: {mod} imports {dep} ({pkg} may import: {sorted(ALLOWED[pkg]) or "nothing"})')
            if pkg is None and dep != PKG and not waived('layers', mod, problems):
                problems.append(f'layers: the package root {mod} must not import {dep}')

        problems += [f'size: {mod}.{name} is {n} lines long (line {line}); split it into named steps of at most '
                     f'{MAX_FUNCTION_LINES}' for name, line, n in long_functions(tree) if not waived('size', mod, problems)]
        pure = mod.startswith(PURE)
        path_aliases, default_aliases = paths_aliases(tree)
        for node in ast.walk(tree):
            if isinstance(node, (ast.Import, ast.ImportFrom)):
                for name in imported_modules(node):
                    if name in OUTBOUND and not mod.startswith(OUTBOUND_OWNERS) and not waived('network', mod, problems):
                        problems.append(f'network: {mod} imports {name} (line {node.lineno}); outbound connections '
                                        f'belong in {", ".join(OUTBOUND_OWNERS)}')
                    if name in SERVERS and not mod.startswith(SERVER_OWNERS) and not waived('network', mod, problems):
                        problems.append(f'network: {mod} imports {name} (line {node.lineno}); a local server belongs '
                                        f'in {", ".join(SERVER_OWNERS)}')
            if pure and isinstance(node, (ast.Import, ast.ImportFrom)):
                names = [a.name for a in node.names] if isinstance(node, ast.Import) else [node.module or '']
                bad = [n for n in names if n.split('.')[0] in IO_MODULES]
                if bad and not waived('purity', mod, problems):
                    problems.append(f'purity: {mod} imports {bad} (line {node.lineno})')
            if isinstance(node, ast.Call):
                f = node.func
                name = f.id if isinstance(f, ast.Name) else None
                attr = (f.value.id if isinstance(f, ast.Attribute) and isinstance(f.value, ast.Name) else None,
                        f.attr if isinstance(f, ast.Attribute) else None)
                if pure and (name == 'open' or attr in CLOCK_CALLS) and not waived('purity', mod, problems):
                    problems.append(f'purity: {mod} calls {name or ".".join(attr)} (line {node.lineno})')
                read = clock_read(f)
                if read and mod != CLOCK_OWNER and not waived('clock', mod, problems):
                    problems.append(f'clock: {mod} calls {read} (line {node.lineno}); use platform.clock.today(paths) '
                                    f'or .now(), or take `today` from the caller')
                if writes(node, name, attr) and not mod.startswith(WRITE_OWNERS + WRITE_EXEMPT) \
                        and not waived('writes', mod, problems):
                    problems.append(f'writes: {mod} opens a file to write (line {node.lineno}); use '
                                    f'platform.files.atomic_write (or write_json, write_csv, write_text, append_line, copy)')
                joins = isinstance(f, ast.Attribute) and f.attr == 'join' and isinstance(f.value, ast.Attribute) \
                    and f.value.attr == 'path'
                if joins and not mod.startswith(RUN_OWNERS + RUN_NAME_ELSEWHERE) \
                        and any(isinstance(x, ast.Constant) and x.value in RUN_FILES for x in node.args) \
                        and not waived('runs', mod, problems):
                    problems.append(f'runs: {mod} opens a run file by name (line {node.lineno}); read it through '
                                    f'analysis.runs.Run')
                chooses = (attr[0] in path_aliases and attr[1] == 'default') or (name and name in default_aliases)
                if chooses and not mod.startswith(ROOT_CHOOSERS) and not waived('root', mod, problems):
                    problems.append(f'root: {mod} calls paths.default() (line {node.lineno}); only '
                                    f'{", ".join(ROOT_CHOOSERS)} chooses the data folder: take a Paths instead')
                if pkg != 'cli' and (name in ('print', 'exit', 'quit') or attr == ('sys', 'exit')) \
                        and not waived('output', mod, problems):
                    problems.append(f'output: {mod} calls {name or "sys.exit"} (line {node.lineno}); return or raise instead')
            if pkg != 'cli' and isinstance(node, ast.Raise) and node.exc is not None:
                e = node.exc.func if isinstance(node.exc, ast.Call) else node.exc
                if isinstance(e, ast.Name) and e.id == 'SystemExit' and not waived('output', mod, problems):
                    problems.append(f'output: {mod} raises SystemExit (line {node.lineno}); raise ToolkitError')
            if isinstance(node, ast.Attribute) and isinstance(node.value, ast.Name) and node.value.id in ('paths', 'p') \
                    and (node.attr in RAW_ATTRS or node.attr in USER_FILES):
                owner = OWNERS[node.attr if node.attr in USER_FILES else 'raw']
                if not mod.startswith(owner) and not mod.startswith('trainingload.platform.paths') \
                        and not waived('ownership', mod, problems):
                    problems.append(f'ownership: {mod} uses paths.{node.attr} (line {node.lineno}); only '
                                    f'{owner if isinstance(owner, str) else " and ".join(owner)} may')
            if isinstance(node, ast.Attribute) and node.attr == 'path' and isinstance(node.value, ast.Name) \
                    and node.value.id == 'sys':
                problems.append(f'bootstrap: {mod} touches sys.path (line {node.lineno})')

    problems += [f'cycle: {" -> ".join(c)}' for c in cycles(graph)]
    problems += [f'hygiene: {p}:{line} imports {name} but never uses it' for p, line, name in unused_imports()]
    problems += [f'opt-out: {p}:{line} has "{kind}" with no reason (say why after it, or on the line above)'
                 for p, line, kind in bare_opt_outs()]
    return problems, len(mods)


def long_functions(tree):
    """[(name, line, length)] of the functions over the limit, docstring and comments included."""
    sizes = [(n.name, n.lineno, (n.end_lineno or n.lineno) - n.lineno + 1) for n in ast.walk(tree)
             if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))]
    return [x for x in sizes if x[2] > MAX_FUNCTION_LINES]


def writes(call, name, attr):
    """Whether this call opens a file to write, or copies over one: open(..., 'w'/'a'/'x'/'+...'), os.open(...),
    shutil.copy2(...)."""
    if attr == ('os', 'open') or attr in COPIES:
        return True
    if name != 'open':
        return False
    mode = call.args[1] if len(call.args) > 1 else next((k.value for k in call.keywords if k.arg == 'mode'), None)
    return isinstance(mode, ast.Constant) and isinstance(mode.value, str) and bool(set(mode.value) & set('wax+'))


def clock_read(func):
    """'date.today' etc. if this call reads the clock (datetime.now() or datetime.datetime.now()), else None."""
    if not isinstance(func, ast.Attribute):
        return None
    v = func.value
    owner = v.id if isinstance(v, ast.Name) else v.attr if isinstance(v, ast.Attribute) else None
    return f'{owner}.{func.attr}' if (owner, func.attr) in CLOCK_READS else None


def paths_aliases(tree):
    """Names this module binds to trainingload.platform.paths, and to its default() function."""
    mods, funcs = set(), set()
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom) and node.module == 'trainingload.platform':
            mods |= {a.asname or a.name for a in node.names if a.name == 'paths'}
        elif isinstance(node, ast.ImportFrom) and node.module == 'trainingload.platform.paths':
            funcs |= {a.asname or a.name for a in node.names if a.name == 'default'}
        elif isinstance(node, ast.Import):
            mods |= {a.asname for a in node.names if a.name == 'trainingload.platform.paths' and a.asname}
    return mods, funcs


HYGIENE_DIRS = ('trainingload', 'tests', 'tools', 'scripts')
OPT_OUT = re.compile(r'#\s*(noqa|nosec|type:\s*ignore)\b(?:\[[^\]]*\]|:?\s*[A-Z]+[0-9]+(?:\s*,\s*[A-Z]+[0-9]+)*)?(.*)$')


def imported_modules(node):
    """The modules an import statement names: 'from http import client' counts as http.client."""
    if isinstance(node, ast.Import):
        return [a.name for a in node.names]
    base = node.module or ''
    return [base] + [f'{base}.{a.name}' for a in node.names]


def bare_opt_outs():
    """[(path, line, kind)] for a noqa, nosec or type: ignore comment with no reason after it or above it."""
    out = []
    for top in HYGIENE_DIRS:
        for dirpath, _, names in os.walk(os.path.join(ROOT, top)):
            for n in sorted(names):
                if not n.endswith('.py'):
                    continue
                path = os.path.join(dirpath, n)
                with open(path, encoding='utf-8') as f:
                    lines = f.read().splitlines()
                for i, line in enumerate(lines):
                    m = OPT_OUT.search(line)
                    if not m or line.lstrip().startswith(('#', '"', "'")) or 'OPT_OUT' in line:
                        continue   # documentation of the syntax, not an opt-out
                    reason = re.sub(r'^[\s:()#\-–—]+', '', m.group(2))
                    above = lines[i - 1].strip() if i else ''
                    if not re.search(r'[a-z]{3}', reason) and not above.startswith('#'):
                        out.append((os.path.relpath(path, ROOT), i + 1, m.group(1)))
    return out


def unused_imports():
    """[(path, line, name)] for imported names never used in their module."""
    out = []
    for top in HYGIENE_DIRS:
        for dirpath, _, names in os.walk(os.path.join(ROOT, top)):
            for n in sorted(names):
                if not n.endswith('.py'):
                    continue
                path = os.path.join(dirpath, n)
                with open(path, encoding='utf-8') as f:
                    src = f.read()
                tree, lines = ast.parse(src, path), src.splitlines()
                imported = {}
                for node in ast.walk(tree):
                    if isinstance(node, (ast.Import, ast.ImportFrom)):
                        for a in node.names:
                            name = (a.asname or a.name).split('.')[0] if isinstance(node, ast.Import) else (a.asname or a.name)
                            imported[name] = node.lineno
                used = {x.id for x in ast.walk(tree) if isinstance(x, ast.Name)}
                for name, line in imported.items():
                    if name not in used and 'noqa' not in lines[line - 1]:
                        out.append((os.path.relpath(path, ROOT), line, name))
    return out


def cycles(graph):
    """Every strongly connected component with more than one module (Tarjan)."""
    index, low, stack, on, out, n = {}, {}, [], set(), [], [0]

    def visit(v):
        index[v] = low[v] = n[0]; n[0] += 1
        stack.append(v); on.add(v)
        for w in graph.get(v, ()):
            if w not in index:
                visit(w); low[v] = min(low[v], low[w])
            elif w in on:
                low[v] = min(low[v], index[w])
        if low[v] == index[v]:
            comp = []
            while True:
                w = stack.pop(); on.discard(w); comp.append(w)
                if w == v:
                    break
            if len(comp) > 1:
                out.append(sorted(comp) + [sorted(comp)[0]])
    for v in sorted(graph):
        if v not in index:
            visit(v)
    return out


if __name__ == '__main__':
    problems, n = check()
    for p in problems:
        print(p)
    print(f'{n} modules checked: ' + ('OK' if not problems else f'{len(problems)} problem(s)'))
    sys.exit(1 if problems else 0)
