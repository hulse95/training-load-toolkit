"""Conventions checked on every run: the network boundary and reasons for opt-outs (tools/check_architecture.py
rules 9 and 10), and the living docs' references to files."""
import glob, importlib.util, os, re, tempfile, unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
LIVING_DOCS = ['README.md', 'RUNBOOK.md', 'SCHEMA.md', 'CLAUDE.md', 'docs/ARCHITECTURE.md', 'docs/adr/README.md']
# CHANGELOG.md and the ADRs are records of their time: a path they name may since have moved, and that is fine
USER_FILES = {'scripts/config.json'}   # the athlete's own, copied from config.example.json; never in the repo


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
        with open(path, 'w') as f:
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


class Docs(unittest.TestCase):
    def test_living_docs_name_files_that_exist(self):
        bad = []
        for doc in LIVING_DOCS:
            with open(os.path.join(ROOT, doc)) as f:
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
