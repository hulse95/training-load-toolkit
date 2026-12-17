"""cli/term.py: the same rendered strings as Ultraroute's term.fixtures.json (the grammar it was ported from), and
plain output when nothing is a terminal."""
import contextlib, io, os, subprocess, sys, unittest
from unittest import mock

from trainingload.cli import run, term

UNICODE = {'NO_COLOR': '', 'NO_UNICODE': '', 'TERM': 'xterm-256color'}
ASCII = dict(UNICODE, NO_UNICODE='1')


class Formats(unittest.TestCase):
    def test_duration(self):
        for sec, kw, out in [(0, {}, '0s'), (15, {}, '15s'), (59, {}, '59s'), (123, {}, '2m 03s'), (3599, {}, '59m 59s'),
                             (3900, {}, '1h 05m'), (3900, dict(seconds=True), '1h 05m 00s'),
                             (3903, dict(seconds=True), '1h 05m 03s'), (7323, dict(seconds=True), '2h 02m 03s'),
                             (None, {}, '?'), (-1, {}, '?'), (2.5, {}, '3s')]:   # 2.5 rounds up, as in JavaScript
            self.assertEqual(term.format_duration(sec, **kw), out)

    def test_meter(self):
        cases = [
            (UNICODE, dict(label='stage 2/4', pct=62, elapsed=3903, eta=1440, width=20),
             'stage 2/4 · ▕████████████░░░░░░░░▏ 62% · ~24m 00s left · 1h 05m 03s elapsed'),
            (UNICODE, dict(label='stage 2/4', pct=62, elapsed=3903, width=20),
             'stage 2/4 · ▕████████████░░░░░░░░▏ 62% · 1h 05m 03s elapsed'),
            (ASCII, dict(label='stage 2/4', pct=62, elapsed=3903, eta=1440, width=20),
             'stage 2/4 · [############--------] 62% · ~24m 00s left · 1h 05m 03s elapsed'),
            (ASCII, dict(label='stage 2/4', pct=62, elapsed=3903, eta=1440, ascii=False, width=20),
             'stage 2/4 · ▕████████████░░░░░░░░▏ 62% · ~24m 00s left · 1h 05m 03s elapsed'),
            (UNICODE, dict(pct=100, width=4), '▕████▏ 100%'),
            (UNICODE, dict(pct=0, width=4), '▕░░░░▏ 0%'),
            (ASCII, dict(pct=140, ascii=True, width=4), '[####] 100%'),
            (ASCII, dict(pct=-3, ascii=True, width=4), '[----] 0%'),
            (ASCII, dict(label='stage 1/4', pct=5, eta=6000, eta_rough=True, ascii=True, width=8),
             'stage 1/4 · [--------] 5% · ~1h 40m left (rough)'),
            (UNICODE, dict(label='ingest', done=3, total=7, elapsed=42), 'ingest [3/7] · 42s elapsed'),
            (UNICODE, dict(label='scoring', done=3, total=7), 'scoring [3/7]'),
            (UNICODE, dict(label='waiting for /status', elapsed=128), 'waiting for /status · 2m 08s elapsed'),
            (UNICODE, {}, ''),
        ]
        for env, kw, out in cases:
            with mock.patch.dict(os.environ, env):
                self.assertEqual(term.format_meter(**kw), out, kw)
                if 'eta' not in kw:
                    self.assertNotIn('left', term.format_meter(**kw))   # nothing to project from: no time left

    def test_marks(self):
        with mock.patch.dict(os.environ, UNICODE):
            self.assertEqual([term.mark(k, color=False) for k in ('ok', 'warn', 'fail', 'step')], ['✓', '!', '✗', '▸'])
            self.assertEqual(term.mark('ok', color=True), '\x1b[32m✓\x1b[0m')
        with mock.patch.dict(os.environ, ASCII):
            self.assertEqual([term.mark(k, color=False) for k in ('ok', 'warn', 'fail', 'step')], ['+', '!', 'x', '>'])

    def test_throttle(self):
        self.assertTrue(term.should_emit(None, 0, None, 0, False))
        self.assertFalse(term.should_emit(10, 15, 0, 1, False))
        self.assertTrue(term.should_emit(10, 20, 0, 1, False))   # 10 points on
        self.assertTrue(term.should_emit(10, 11, 0, 3, False))   # or 3 s on
        self.assertFalse(term.should_emit(None, 0, 0, 0.1, True))


class Reporter(unittest.TestCase):
    def rep(self):
        out = io.StringIO()   # not a terminal: no colour, no live line
        return term.Reporter(stream=out), out

    def test_plain_when_not_a_terminal(self):
        with mock.patch.dict(os.environ, UNICODE):
            r, out = self.rep()
            r.section('Data')
            r.table([['garmin', 12, '2026-02-01']], head=['source', 'activities', 'latest'], align=['left', 'right'])
            r.checklist([dict(name='HRV', level='warn', detail='low', fix='rest'), dict(name='RHR', level='ok', detail='ok')])
            r.footer('Readiness: Green light', facts=[('fitness', 'CTL 50'), ('skip', None)], next='tl refresh')
        text = out.getvalue()
        self.assertNotIn('\x1b', text)
        self.assertEqual(text.splitlines()[1:5], ['Data', '  source  activities  latest',
                                                  '  ──────  ──────────  ──────────', '  garmin          12  2026-02-01'])
        self.assertIn('  ! HRV  low\n      ▸ rest\n  ✓ RHR  ok\n', text)
        self.assertTrue(text.rstrip().endswith('✓ Readiness: Green light\n  fitness  CTL 50\n  next     tl refresh'))
        self.assertNotIn('skip', text)

    def test_progress_logs_now_and_then_without_a_terminal(self):
        r, out = self.rep()
        with r.progress('reading export') as quick:
            for i in range(1, 101):
                quick(i, 100)
        self.assertEqual(out.getvalue(), '')   # a quick job prints no progress
        with r.progress('reading export') as prog:
            prog.QUIET_S = 0
            for i in range(1, 101):
                prog(i, 100)
        lines = out.getvalue().splitlines()
        self.assertEqual([l.split(' · ')[0].strip() for l in lines],   # one per 10 points, not one per file
                         [f'reading export [{n}/100]' for n in range(1, 100, 10)])

    def test_reporter_for_a_plain_host(self):
        said = []
        host = type('H', (), {'say': lambda self, m: said.append(m)})()
        term.reporter_for(host).ok('done')
        self.assertEqual(said, [f"{term.mark('ok', color=False)} done"])

    def test_live_line_goes_away(self):
        out = io.StringIO()
        line = term.StatusLine(out, live=True)
        line.start(lambda: 'working')
        line.print_above(lambda: out.write('event\n'))
        line.stop()
        self.assertIn('event\n', out.getvalue())
        self.assertTrue(out.getvalue().endswith('\r\x1b[2K'))   # nothing left on the line afterwards

    def test_confirm_needs_a_terminal(self):
        with mock.patch.object(term, '_isatty', return_value=False):
            self.assertFalse(term.interactive())
            with self.assertRaises(RuntimeError):
                term.confirm('Delete?')
        with mock.patch.object(term, '_isatty', return_value=True):
            self.assertTrue(term.confirm('Delete?', read=lambda q: 'y'))
            self.assertFalse(term.confirm('Delete?', read=lambda q: ''))


class Terminal(unittest.TestCase):
    def test_ctrl_d_is_not_a_yes_and_not_a_crash(self):
        with mock.patch.object(term, '_isatty', lambda s: True):
            self.assertFalse(term.confirm('Apply?', default=True, read=mock.Mock(side_effect=EOFError)))
        with contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit) as e:
            run(mock.Mock(side_effect=EOFError))
        self.assertEqual(e.exception.code, 130)

    def test_an_encoding_without_the_marks_still_works(self):
        code = ("import sys; from trainingload.cli import run, term\n"
                "def main(argv):\n    r = term.Reporter(sys.stdout); r.ok('Caf\\u00e9 \\u2192 \\u5c71'); r.rule()\nrun(main)")
        env = {k: v for k, v in os.environ.items() if k not in ('NO_UNICODE', 'NO_COLOR')}
        for enc in ('cp1252', 'ascii'):
            r = subprocess.run([sys.executable, '-c', code], env=dict(env, PYTHONIOENCODING=enc, TERM='xterm'), check=False,
                               capture_output=True, cwd=os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
            self.assertEqual((r.returncode, r.stdout[:6]), (0, b'+ Caf' + ('é'.encode(enc, 'replace'))), r.stderr)


if __name__ == '__main__':
    unittest.main()
