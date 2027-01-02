"""The alcohol log (ADR 0116): kept, previewed and undone like any change, said beside a recovery signal that is off, and never
scored or shown where it wasn't asked for."""
import contextlib, io, json, os, tempfile, unittest, zipfile
from datetime import date, timedelta

from tests import test_dashboard_in_chrome as chrome
from tests.helpers import CONFIG, TempRoot
from trainingload.assist import catalogue
from trainingload.athlete import alcohol
from trainingload.cli import tl
from trainingload.domain import alcohol as rule
from trainingload.ingestion import backup
from trainingload.ops import commands, export, undo
from trainingload.platform import changelog
from trainingload.platform.errors import DataError

TODAY = date(2027, 3, 20)


class Log(unittest.TestCase):
    def setUp(self):
        self.t = TempRoot(CONFIG)
        self.t.__enter__()
        self.addCleanup(self.t.__exit__, None, None, None)
        self.p = self.t.paths

    def call(self, op, apply=True, **q):
        return commands.call(self.p, 'alcohol.' + op, dict(q, apply=apply), today=TODAY)

    def days(self):
        got, problems = alcohol.read(self.p)
        self.assertEqual(problems, [])
        return {e['date']: (e['alcohol'], e['drinks']) for e in got}

    def test_days_are_previewed_logged_changed_and_removed(self):
        shown = self.call('set', apply=False, date='2027-03-12', end='2027-03-14', alcohol='yes')
        self.assertFalse(os.path.exists(self.p.alcohol_file))
        self.assertEqual(self.call('set', date='2027-03-12', end='2027-03-14', alcohol='yes')['changes'], shown['changes'])
        self.call('set', date='yesterday', drinks='0')                    # none, said as a number
        r = self.call('set', date='2027-03-13', alcohol='yes', drinks=2.5)
        self.assertEqual((r['changes'][0]['before']['drinks'], r['changes'][0]['after']['drinks']), ('', '2.5'))
        self.assertEqual(self.days(), {'2027-03-12': ('yes', ''), '2027-03-13': ('yes', '2.5'), '2027-03-14': ('yes', ''), '2027-03-19': ('no', '')})
        again = self.call('set', date='2027-03-13', drinks='2.5')
        self.assertEqual((again['changes'], again['applied']), ([], False))
        self.call('remove', date='2027-03-12', end='2027-03-19')          # the days between that aren't logged are no matter
        self.assertFalse(os.path.exists(self.p.alcohol_file))

    def test_what_is_wrong_is_said_and_nothing_written(self):
        for q in (dict(date='2027-03-10'), dict(date='2027-03-10', alcohol='some'), dict(date='2027-03-10', drinks='two'), dict(date='2027-03-10', drinks=-1),
                  dict(date='2027-03-10', drinks='nan'), dict(date='2027-03-10', alcohol='no', drinks=2), dict(date='2027-03-10', drinks=51), dict(alcohol='yes'),
                  dict(date='2027-03-21', alcohol='yes'), dict(date='2027-03-19', end='2027-03-21', alcohol='yes'),
                  dict(date='2027-03-10', end='2027-03-09', alcohol='yes'), dict(date='2027-01-01', end='2027-03-01', alcohol='yes')):
            with self.subTest(q), self.assertRaises(DataError):
                self.call('set', **q)
        with self.assertRaises(DataError):
            self.call('remove', date='2027-03-10')
        self.assertFalse(os.path.exists(self.p.alcohol_file))

    def test_a_file_edited_by_hand_loses_nothing(self):
        with open(self.p.alcohol_file, 'w', encoding='utf-8') as f:
            f.write('date,alcohol,drinks\n2027-03-02,Yes,\n,,\n2027-03-02,no,\nsoon,yes,\n2027-03-01,,3\n')
        got, problems = alcohol.read(self.p)
        self.assertEqual(([(e['date'], e['alcohol']) for e in got], len(problems)), ([('2027-03-01', 'yes'), ('2027-03-02', 'yes')], 2))
        with self.assertRaises(DataError):                                # writing would drop the lines it can't read
            self.call('set', date='2027-03-10', alcohol='yes')

    def test_undo_brings_it_back_without_showing_what_was_logged(self):
        self.call('set', date='2027-03-10', drinks=7)
        self.call('remove', date='2027-03-10')
        r = undo.undo(self.p)
        self.assertNotRegex(json.dumps(r), '2027-03-10|yes')              # an assistant may ask for this preview
        self.assertTrue(undo.undo(self.p, apply=True)['applied'])
        self.assertEqual(self.days(), {'2027-03-10': ('yes', '7')})
        self.assertNotRegex(json.dumps(changelog.read(self.p)), '2027-03-10|yes')

    def test_it_is_in_a_backup_and_a_full_export_but_not_in_one_to_share(self):
        self.call('set', date='2027-03-10', alcohol='yes')
        self.assertIn(self.p.alcohol_file, [f for f, _ in backup.own_files(self.p)])
        for tables_only in (False, True):
            out = tempfile.TemporaryDirectory(prefix='trainingload-test-')
            self.addCleanup(out.cleanup)
            with zipfile.ZipFile(export.export(self.p, out.name, tables_only=tables_only)['path']) as z:
                self.assertEqual('your-files/alcohol.csv' in z.namelist(), not tables_only)
                self.assertEqual(any(b'2027-03-10' in z.read(n) for n in z.namelist()), not tables_only)

    def test_no_assistant_tool_reads_or_changes_it(self):
        self.assertNotIn('alcohol', json.dumps([(t.name, t.description) for t in catalogue.TOOLS]).lower())

    def test_the_command_lists_and_previews(self):
        def run(*argv):
            out = io.StringIO()
            with contextlib.redirect_stdout(out), contextlib.redirect_stderr(io.StringIO()):
                tl.main(['alcohol', *argv, '--no-open', '--json'], paths=self.p) if 'paths' in tl.main.__code__.co_varnames else tl.main(['alcohol', *argv, '--no-open', '--json'])
            return json.loads(out.getvalue())
        os.environ['TRAININGLOAD_ROOT'], was = self.p.root, os.environ.get('TRAININGLOAD_ROOT')
        self.addCleanup(lambda: os.environ.pop('TRAININGLOAD_ROOT') if was is None else os.environ.update(TRAININGLOAD_ROOT=was))
        r = run('set', '2026-02-03', '--to', '2026-02-04', '--none')
        self.assertEqual(([c['after']['alcohol'] for c in r['changes']], r['applied']), (['no', 'no'], False))
        self.assertEqual(run('set', '2026-02-03')['changes'][0]['after']['alcohol'], 'yes')
        self.assertEqual(run('set', '2026-02-03', '--drinks', '0')['changes'][0]['after']['alcohol'], 'no')
        self.assertEqual(run(), dict(ok=True, alcohol=[], problems=[]))


class Beside(unittest.TestCase):
    """The line beside the day's readiness."""
    def say(self, ago, key='HRV 7-day', level='warning', none=()):
        day = lambda n: str(TODAY - timedelta(days=n))
        log = [dict(date=day(n), alcohol='yes', drinks='') for n in ago] + [dict(date=day(n), alcohol='no', drinks='') for n in none]
        return rule.beside([dict(key=key, level=level), dict(key='Form (TSB)', level='serious')], log, TODAY)

    def test_only_beside_a_recovery_signal_that_is_off(self):
        for key in rule.SIGNALS:
            self.assertIn('on 1 of the 7 days', self.say([2], key))
        self.assertIsNone(self.say([2], level='good'))                    # form alone is not about the night
        self.assertIsNone(self.say([2], level='neutral'))
        self.assertIsNone(self.say([], none=[1, 2]))

    def test_it_counts_the_evenings_before_the_mornings_averaged(self):
        self.assertIsNone(self.say([0, 8]))                               # this evening hasn't shown yet; the other has left the average
        self.assertIn('on 2 of the 7 days before today (5 not logged)', self.say([1, 7]))
        self.assertIn('on 1 of the 7 days before today. ', self.say([1], none=range(2, 8)))

    def test_its_signals_are_the_ones_readiness_gives(self):
        from trainingload.domain import readiness
        m = dict(as_of=str(TODAY), now=dict(tsb=0), hrv_latest=dict(date=str(TODAY), weekly_avg=40, baseline=[50, 60]),
                 rhr=dict(last_7d_avg=60, recent_avg=50, baseline_avg=50), sleep=dict(last_7d_hours=5, last_7d_score=40, need_hours=8, latest=dict(date=str(TODAY))))
        sig = readiness.assess(m, dict(baseline_window=dict(name='Spring'), readiness_rules=dict(sleep_7d_min_score=60)), [[str(TODAY), 60]])[0]
        self.assertEqual([s['key'] for s in sig if s['level'] == 'warning'], list(rule.SIGNALS))


class OnThePage(chrome.Page):
    """In headless Chrome: the log, its form, and the line in Today."""
    LOOK = """$('#tab-health').click(); const s=$('#sec-alcohol'), out={hidden:s.hidden,note:$('#alc-note')?.textContent??null,days:$$('#alc-list .act').length,first:$('#alc-list .act')?.textContent,add:$$('#alc-acts button').length,more:$$('#alc-more button').length};"""

    def filled(self, d):
        day = date.fromisoformat(d['as_of'])
        d['alcohol'] = dict(list=[dict(date=str(day - timedelta(days=n)), alcohol='yes' if n < 3 else 'no', drinks='2' if n == 1 else '') for n in range(20, 0, -1)], problems=0, note='You logged it.')

    def test_the_log_and_the_line(self):
        got = self.run_js(self.LOOK + """$('#alc-more button').click(); out.all=$$('#alc-list .act').length; $$('#alc-list button').find(b=>b.textContent==='Edit').click();
            out.form=[$('#tl-dlg [name=alcohol]').value,$('#tl-dlg [name=drinks]').value,$$('#tl-dlg [name=date]').length]; button('Preview').click(); await wait(50); out.sent=__sent[0]; return out""", self.filled, live=True)
        self.assertEqual((got['hidden'], got['note'], got['days'], got['all'], got['add']), (False, 'You logged it.', 14, 20, 1))
        self.assertIn('2 drinks', got['first'])
        self.assertEqual(got['form'], ['yes', '2', 0])
        self.assertEqual((got['sent']['alcohol'], got['sent']['drinks'], got['sent']['apply'], len(got['sent']['date'])), ('yes', '2', False, 10))

    def test_the_file_is_read_only_and_empty_says_nothing(self):
        got = self.run_js(self.LOOK + 'out.buttons=$$("#alc-list button").length; return out', self.filled)
        self.assertEqual((got['days'], got['add'], got['buttons'], got['more']), (14, 0, 0, 1))
        got = self.run_js(self.LOOK + 'return out', lambda d: d.update(alcohol=dict(list=[], problems=0, note=None)))
        self.assertEqual((got['hidden'], got['note']), (True, None))


for _name in [n for n in dir(chrome.Page) if n.startswith('test_')]:   # the page's own tests run in their own file
    setattr(OnThePage, _name, None)
del _name

if __name__ == '__main__':
    unittest.main()
