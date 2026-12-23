#!/usr/bin/env python3
"""Nothing of yours in a commit: compares what is about to leave with your own data folder, on this computer only.

  python3 tools/check_private.py --install   once per clone: git then runs it before every commit and push
  python3 tools/check_private.py --all       every tracked file as it is now
  python3 tools/check_private.py --staged | --message FILE | --push   what the hooks in tools/hooks/ call

.gitignore keeps your data files out and gitleaks looks for keys; neither sees a real date or weight typed into a test
as an example. This looks for: an event's dates (both of them, or one beside its name), an activity's number, its start
to the minute, its date beside its power, a weigh-in, a calendar title, and the email address git has for you.
It names the file, the line and the kind, never the value. Not found: a fact in other words, a rounded number, a
start on the hour or half hour (too many chance matches). Without a data folder (CI, another person's clone) there is
nothing to compare. If the data can't be read it refuses, so a commit never passes unchecked without your knowing.
Exit: 0 nothing found, 1 something found, 2 couldn't check.
"""
import os, re, subprocess, sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
from trainingload.platform import files, paths as paths_mod  # noqa: E402 - after the path is set above
from trainingload.store import master  # noqa: E402 - as above

MONTHS = {m: i for i, m in enumerate('jan feb mar apr may jun jul aug sep oct nov dec'.split(), 1)}
_ISO = re.compile(r'\b((?:19|20)\d\d)-(\d\d)-(\d\d)\b')
_CALL = re.compile(r'\b(?:D|date|datetime)\((\d{4}), ?(\d{1,2}), ?(\d{1,2})(?:, ?(\d{1,2}), ?(\d{1,2}))?')
_WORDS = re.compile(r'\b(\d{1,2}) (jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]* ((?:19|20)\d\d)\b', re.I)
_TIME = re.compile(r'\b((?:19|20)\d\d-\d\d-\d\d)[ T](\d\d:\d\d)')
_COMPACT = re.compile(r'((?:19|20)\d\d)(\d\d)(\d\d)T(\d\d)(\d\d)')


def dates(text):
    """Every date in the text as YYYY-MM-DD, however it is written."""
    out = {'-'.join(m) for m in _ISO.findall(text)}
    out |= {f'{y}-{int(m):02d}-{int(d):02d}' for y, m, d, *_ in _CALL.findall(text)}
    out |= {f'{y}-{m}-{d}' for y, m, d, *_ in _COMPACT.findall(text)}
    return out | {f'{y}-{MONTHS[m.lower()]:02d}-{int(d):02d}' for d, m, y in _WORDS.findall(text)}


def times(text):
    """Every date and time in the text as 'YYYY-MM-DD HH:MM'."""
    out = {f'{d} {t}' for d, t in _TIME.findall(text)}
    out |= {f'{y}-{int(m):02d}-{int(d):02d} {int(h):02d}:{int(n):02d}' for y, m, d, h, n in _CALL.findall(text) if h}
    return out | {f'{y}-{m}-{d} {h}:{n}' for y, m, d, h, n in _COMPACT.findall(text)}


POWER = "an activity's power on its day"


class Facts:
    """What in the data folder must not appear in the repository."""

    def __init__(self, paths, email=''):
        self.email = '' if email.endswith(('noreply.github.com', '@example.com')) else email.lower()
        self.events = [(r.get('name', '').strip().lower(), r.get('start', ''), r.get('end') or r.get('start', ''))
                       for r in files.read_user_csv(paths.events_file)[1]] if os.path.exists(paths.events_file) else []
        cal = files.read_json(paths.calendar_events_file, {}) if os.path.exists(paths.calendar_events_file) else {}
        self.titles = set(_titles(cal))
        self.ids, self.starts, self.power, self.weights = set(), set(), {}, set()
        if not os.path.exists(os.path.join(paths.master, 'activities.json')):
            return
        m = master.load(paths)
        for a in m.activities.values():
            number = str(a['uid']).split(':')[-1]
            if number.isdigit() and len(number) >= 7:
                self.ids.add(number)
            for k in ('start_local', 'start_utc'):
                at = str(a.get(k) or '').replace('T', ' ')[:16]
                if len(at) == 16 and at[-2:] not in ('00', '30'):
                    self.starts.add(at)
                for w in (a.get('np_w'), a.get('avg_power')):
                    if w and float(w) >= 100:
                        self.power.setdefault(at[:10], set()).add(str(round(float(w))))
        for r in m.daily['weight'].values():
            kg = round(float(r['weight_kg'] or 0), 1)
            if kg % 1:   # 75.0 says nothing; 75.3 may be a weigh-in
                self.weights.add(f'{kg:.1f}')

    def kinds(self, line, after=''):
        """What this line gives away (with the line after it, for an event whose dates are on two lines)."""
        out, low, days, both = [], line.lower(), dates(line), dates(line + '\n' + after)
        for name, start, end in self.events:
            if start in days and ((end != start and end in both) or (len(name) >= 4 and name in low)):
                out.append("an event's dates")
            elif end in days and len(name) >= 4 and name in low:
                out.append("an event's dates")
        numbers = set(re.findall(r'(?<![\d.])\d+(?:\.\d+)?(?![\d])', line))
        if numbers & self.ids or any(n in self.ids for n in re.findall(r'\d{7,}', line)):
            out.append("an activity's number")
        if times(line) & self.starts:
            out.append("an activity's start")
        if any(numbers & self.power.get(d, set()) for d in days):
            out.append(POWER)
        if re.search(r'weight|bodymass|\bkg\b', low) and {_kg(n) for n in numbers} & self.weights:
            out.append('a weigh-in')
        if any(t in low for t in self.titles):
            out.append('a calendar title')
        if self.email and self.email in low:
            out.append('your email address')
        return sorted(set(out))


def _kg(number):
    """A number as a weigh-in would be kept, to 0.1 kg: 75.32 and 75320.0 (grams) are both 75.3."""
    v = float(number)
    return f'{v / 1000 if v >= 10000 else v:.1f}'


def _titles(node):
    """Event titles in the calendar as last fetched: only ones long enough not to match by chance."""
    if isinstance(node, dict):
        for k, v in node.items():
            if k in ('title', 'summary') and isinstance(v, str) and len(v.strip()) >= 12 and ' ' in v.strip():
                yield v.strip().lower()
            else:
                yield from _titles(v)
    elif isinstance(node, list):
        for v in node:
            yield from _titles(v)


def git(*args):
    r = subprocess.run(['git', '-C', ROOT, *args], capture_output=True, check=True)
    return r.stdout.decode('utf-8', 'replace')


def added(diff):
    """[(file, line number, text)] for each line a `git diff -U0` adds."""
    out, name, n, header = [], '', 0, False
    for line in diff.split('\n'):
        if line.startswith('diff --git '):
            header = True
        elif header and line.startswith('+++ '):
            name = line[6:] if line.startswith('+++ b/') else line[4:]
        elif line.startswith('@@ '):
            n, header = int(re.search(r'\+(\d+)', line).group(1)), False
        elif line.startswith('+') and not header:
            out.append((name, n, line[1:]))
            n += 1
    return out


def text_lines(name, text):
    return [(name, i, line) for i, line in enumerate(text.split('\n'), 1)]


def tracked():
    out = []
    for name in git('ls-files', '-z').split('\0'):
        path = os.path.join(ROOT, name)
        if name and os.path.isfile(path):
            with open(path, 'rb') as f:
                data = f.read()
            if b'\0' not in data[:8000]:
                out += text_lines(name, data.decode('utf-8', 'replace'))
    return out


def outgoing(refs):
    """The lines and messages of every commit a push would send (git gives the pre-push hook its refs)."""
    out = []
    for ref in refs:
        sha = ref.split()[1] if len(ref.split()) == 4 else ''
        if not sha.strip('0'):
            continue   # a branch or tag being deleted
        for c in git('rev-list', sha, '--not', '--remotes').split():
            out += text_lines(f'message of {c[:7]}', git('log', '-1', '--format=%B', c))
            out += [(f'{c[:7]} {n}', i, t) for n, i, t in
                    added(git('show', '--format=', '--no-ext-diff', '--no-color', '-U0', c))]
    return out


def find(facts, lines):
    out = []
    for i, (name, n, text) in enumerate(lines):
        after = lines[i + 1][2] if i + 1 < len(lines) and lines[i + 1][:2] == (name, n + 1) else ''
        out += [(name, n, kind) for kind in facts.kinds(text, after)
                if not (name.endswith('.csv') and kind == POWER)]   # a table's many numbers match by chance
    return out


def main(argv, stdin=None):
    if argv == ['--install']:
        git('config', 'core.hooksPath', 'tools/hooks')
        print('Installed: git now checks every commit and push in this clone.')
        return 0
    try:
        paths = paths_mod.default()
        if argv == ['--all']:
            lines = tracked()
        elif argv == ['--staged']:
            lines = added(git('diff', '--cached', '--no-ext-diff', '--no-color', '-U0'))
        elif argv == ['--push']:
            lines = outgoing((stdin or sys.stdin).read().split('\n'))
        elif len(argv) == 2 and argv[0] == '--message':
            with open(argv[1], encoding='utf-8', errors='replace') as f:
                lines = text_lines('commit message', f.read())
        else:
            print(__doc__)
            return 2
        found = find(Facts(paths, git('config', '--default', '', '--get', 'user.email').strip()), lines)
    except Exception as e:  # noqa: BLE001 - whatever went wrong, unchecked is not the same as clean
        print(f"Couldn't check for your personal data, so nothing was let through: {type(e).__name__}: {e}")
        return 2
    for name, n, kind in found:
        print(f'{name}:{n}: {kind}')
    if found:
        print('\nThis matches your own data. Use made-up values instead. If it is only a coincidence, --no-verify skips '
              'the check for one commit or push.')
    return 1 if found else 0


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
