"""Conventions checked on every run (tools/check_architecture.py rules 9 to 14): the network boundary, reasons for
opt-outs, one clock, the data folder chosen only by the entry points, writes only through platform/files, and run files
read only through analysis.runs. And the living docs' references to files."""
import glob, importlib.util, os, re, tempfile, unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
LIVING_DOCS = ['README.md', 'docs/RUNBOOK.md', 'docs/SCHEMA.md', 'CLAUDE.md', 'docs/AGENT_TASKS.md', 'docs/ARCHITECTURE.md', 'docs/adr/README.md']
# CHANGELOG.md and the ADRs are records of their time: a path they name may since have moved, and that is fine
USER_FILES = {'scripts/config.json'}   # where the athlete's own settings once were (ADR 0048); never in the repo


def checker(root):
    spec = importlib.util.spec_from_file_location('check_architecture', os.path.join(ROOT, 'tools', 'check_architecture.py'))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    mod.ROOT = root
    return mod


def plant(root, files):
    for rel, text in files.items():
        path = os.path.join(root, rel)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, 'w', encoding='utf-8') as f:
            f.write(text)


class Rules(unittest.TestCase):
    def test_network_only_in_connectors_servers_only_in_web(self):
        with tempfile.TemporaryDirectory() as d:
            plant(d, {'trainingload/__init__.py': '',
                      'trainingload/connectors/__init__.py': '',
                      'trainingload/connectors/fetch.py': 'import urllib.request\nurllib.request.urlopen\n',
                      'trainingload/web/__init__.py': '',
                      'trainingload/web/server.py': 'from http.server import HTTPServer\nHTTPServer\n',
                      'trainingload/platform/__init__.py': '',
                      'trainingload/platform/leak.py': 'from urllib import request\nimport socket\nrequest, socket\n',
                      'trainingload/platform/serve.py': 'import socketserver\nsocketserver\n'})
            problems, _ = checker(d).check()
        net = sorted(p for p in problems if p.startswith('network'))
        self.assertEqual(len(net), 3, problems)
        self.assertTrue(all('trainingload.platform' in p for p in net))
        self.assertTrue(any('urllib.request' in p for p in net) and any('socket ' in p for p in net))

    def test_an_opt_out_needs_a_reason(self):
        with tempfile.TemporaryDirectory() as d:
            plant(d, {'trainingload/__init__.py': '',
                      'trainingload/platform/__init__.py': '',
                      'trainingload/platform/a.py': ('import os  # noqa: F401\n'
                                                     'import re  # noqa: F401 - re-exported for callers\n'
                                                     '# the parser is guarded above\n'
                                                     'x = 1  # nosec B314\n'
                                                     'y = None  # type: ignore[assignment]\n'
                                                     'z = None  # type: ignore[assignment]  # None means Windows\n')})
            problems, _ = checker(d).check()
        bare = [p for p in problems if p.startswith('opt-out')]
        self.assertEqual([re.search(r':(\d+) ', p).group(1) for p in bare], ['1', '5'], problems)


    def test_a_function_has_a_size_limit(self):
        with tempfile.TemporaryDirectory() as d:
            body = lambda n: 'def f():\n' + '    x = 1\n' * (n - 1)
            plant(d, {'trainingload/__init__.py': '',
                      'trainingload/platform/__init__.py': '',
                      'trainingload/platform/fits.py': body(120),
                      'trainingload/platform/long.py': body(121)})
            problems, _ = checker(d).check()
        size = [p for p in problems if p.startswith('size')]
        self.assertEqual(len(size), 1, problems)
        self.assertIn('trainingload.platform.long.f is 121 lines', size[0])

    def test_only_the_clock_module_reads_the_clock(self):
        with tempfile.TemporaryDirectory() as d:
            plant(d, {'trainingload/__init__.py': '',
                      'trainingload/platform/__init__.py': '',
                      'trainingload/platform/clock.py': 'from datetime import date\ndate.today()\n',
                      'trainingload/platform/a.py': ('import datetime, time\nfrom datetime import date\n'
                                                     'date.today()\ndatetime.datetime.now()\ntime.time()\n'
                                                     'date.fromisoformat("2026-01-01")\n')})
            problems, _ = checker(d).check()
        clock = [p for p in problems if p.startswith('clock')]
        self.assertEqual(len(clock), 2, problems)   # date.today and datetime.now; time.time (a duration) is allowed
        self.assertTrue(all('platform.a ' in p for p in clock))

    def test_only_the_entry_points_choose_the_data_folder(self):
        with tempfile.TemporaryDirectory() as d:
            plant(d, {'trainingload/__init__.py': '',
                      'trainingload/platform/__init__.py': '',
                      'trainingload/platform/paths.py': 'def default():\n    return None\n',
                      'trainingload/cli/__init__.py': '',
                      'trainingload/cli/main.py': 'from trainingload.platform import paths as paths_mod\npaths_mod.default()\n',
                      'trainingload/ops/__init__.py': '',
                      'trainingload/ops/a.py': 'from trainingload.platform import paths\npaths.default()\n',
                      'trainingload/ops/b.py': 'from trainingload.platform.paths import default as here\nhere()\n'})
            problems, _ = checker(d).check()
        root = sorted(p for p in problems if p.startswith('root'))
        self.assertEqual(len(root), 2, problems)
        self.assertTrue('ops.a ' in root[0] and 'ops.b ' in root[1])


    def test_only_platform_files_opens_a_file_to_write(self):
        with tempfile.TemporaryDirectory() as d:
            plant(d, {'trainingload/__init__.py': '',
                      'trainingload/platform/__init__.py': '',
                      'trainingload/platform/files.py': 'open("x", "w")\n',
                      'trainingload/sources/__init__.py': '',
                      'trainingload/sources/trim.py': 'open("x", "wb")\n',
                      'trainingload/ops/__init__.py': '',
                      'trainingload/ops/a.py': ('import os\nopen("x")\nopen("x", "rb")\nopen("x", "w")\n'
                                                'open("x", mode="a")\nopen("x", "r+")\nos.open("x", 0)\n'
                                                'shutil.copy2("a", "b")\nshutil.rmtree("a")\n')})
            problems, _ = checker(d).check()
        w = [p for p in problems if p.startswith('writes')]
        self.assertEqual([re.search(r'line (\d+)', p).group(1) for p in w], ['4', '5', '6', '7', '8'], problems)


    def test_only_analysis_names_a_runs_files(self):
        with tempfile.TemporaryDirectory() as d:
            plant(d, {'trainingload/__init__.py': '',
                      'trainingload/analysis/__init__.py': '',
                      'trainingload/analysis/runs.py': 'import os\nos.path.join("r", "metrics.json")\n',
                      'trainingload/platform/__init__.py': '',
                      'trainingload/platform/paths.py': 'import os\nos.path.join("root", "events.csv")\n',
                      'trainingload/ops/__init__.py': '',
                      'trainingload/ops/a.py': ('import os\nos.path.join("run", "metrics.json")\n'
                                                'os.path.join("run", "daily_load.csv")\nos.path.join("plan", "sessions.csv")\n')})
            problems, _ = checker(d).check()
        r = [p for p in problems if p.startswith('runs')]
        self.assertEqual([re.search(r'line (\d+)', p).group(1) for p in r], ['2', '3'], problems)


class Docs(unittest.TestCase):
    def test_the_agents_index_lists_every_section(self):
        """CLAUDE.md names the sections of docs/AGENT_TASKS.md: one missing from it would never be read."""
        with open(os.path.join(ROOT, 'CLAUDE.md'), encoding='utf-8') as f:
            index = re.findall(r'^\| [^|]+ \| `([a-z-]+)` \| ', f.read(), re.M)
        with open(os.path.join(ROOT, 'docs/AGENT_TASKS.md'), encoding='utf-8') as f:
            sections = re.findall(r'^## (.+)$', f.read(), re.M)
        self.assertEqual(index, sections)
        self.assertEqual(len(set(index)), len(index))

    def test_living_docs_name_files_that_exist(self):
        bad = []
        for doc in LIVING_DOCS:
            with open(os.path.join(ROOT, doc), encoding='utf-8') as f:
                text = f.read()
            base = os.path.dirname(os.path.join(ROOT, doc))
            for m in re.finditer(r'\]\(([^)#\s]+)(?:#[^)]*)?\)', text):   # markdown links
                target = m.group(1)
                if target.startswith(('http://', 'https://', 'mailto:')) or target.startswith('../../'):
                    continue   # ../../releases and the like: GitHub's own pages
                if not os.path.exists(os.path.normpath(os.path.join(base, target))):
                    bad.append(f'{doc}: link {target}')
            for m in re.finditer(r'`((?:trainingload|docs|tests|tools|scripts|examples|\.github)/[^`\s*<>{}]+)`', text):
                target = m.group(1).rstrip('/.,:;')
                if re.search(r'\.\w+\(|::|NNNN', target) or re.search(r'/[a-z_]+\.[A-Z]', target):
                    continue   # module.attribute, a test id or a template, not a path
                if target in USER_FILES:
                    continue
                if not os.path.exists(os.path.join(ROOT, target)) and not glob.glob(os.path.join(ROOT, target)):
                    bad.append(f'{doc}: path {target}')
        self.assertEqual(bad, [])


if __name__ == '__main__':
    unittest.main()
