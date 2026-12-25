"""What a new threshold does to the sessions already done, said before it is written (ADR 0093)."""
import contextlib, io, unittest
from datetime import date
from unittest import mock

from tests import test_dashboard_in_chrome as chrome
from tests.helpers import CONFIG, TempRoot, activity, bundle
from trainingload.analysis import runs
from trainingload.cli import analyse
from trainingload.cli.change import show_change
from trainingload.ingestion import service
from trainingload.ops import commands, pending, thresholds
from trainingload.platform import files

TODAY = date(2026, 12, 10)
RUNS = [f'garmin:{i}' for i in range(8)]


class ThresholdPreview(unittest.TestCase):
    def setUp(self):   # eight runs scored by pace, one a week; a run threshold pace recorded from the seventh's day
        cfg = dict(CONFIG, thresholds={**CONFIG['thresholds'], 'history': [{'from': '2026-11-13', 'run_threshold_pace': '4:00'}]})
        self.t = TempRoot(cfg).__enter__()
        self.addCleanup(self.t.__exit__, None, None, None)
        self.p = self.t.paths
        days = ['2026-10-02', '2026-10-09', '2026-10-16', '2026-10-23', '2026-10-30', '2026-11-06', '2026-11-13', '2026-11-20']
        acts = [activity(u, f'{x} 08:00:00', sport='run', hours=1.0, np_w=None, avg_hr=None, distance_m=12000)
                for u, x in zip(RUNS, days)]
        service.ingest(self.p, self.t.write('a.json', bundle(acts)))
        clock = mock.patch('trainingload.platform.clock.today', lambda *a, **k: TODAY)
        clock.start()
        self.addCleanup(clock.stop)

    def call(self, start, apply=False, **values):
        return commands.call(self.p, 'thresholds.set', {'from': start, 'apply': apply, **values}, today=TODAY)

    def analysed(self):
        run = runs.Run(analyse.run_analysis(self.p, TODAY)[0])
        return ({r['uid']: float(r['tss']) for r in run.rows('activities')},
                {r['date']: float(r['ctl_fitness']) for r in run.rows('daily')})

    def test_it_says_what_the_analysis_then_does_older_sessions_included(self):
        (was, fit_was), before = self.analysed(), files.read_text(self.p.config_file)
        r = self.call('2026-11-13', run_threshold_pace='4:20')
        self.assertEqual(files.read_text(self.p.config_file), before)
        self.call('2026-11-13', run_threshold_pace='4:20', apply=True)
        now, fit_now = self.analysed()
        x, e = r['rescored'], r['effect']
        self.assertEqual((x['sessions'], x['by_sport'], x['earlier'], x['first'], x['last']),
                         (sum(was[u] != now[u] for u in was), {'run': 8}, 6, '2026-10-02', '2026-11-20'))
        self.assertAlmostEqual(x['tss_before'], sum(was.values()), delta=1)
        self.assertAlmostEqual(x['tss_after'], sum(now.values()), delta=1)
        self.assertGreater(x['tss_after'], x['tss_before'])
        for day, a, b in ((e['day'], e['before'], e['after']), (str(TODAY), e['now_before'], e['now_after'])):
            self.assertAlmostEqual(a, fit_was[day], delta=0.11)
            self.assertAlmostEqual(b, fit_now[day], delta=0.11)
        self.assertIn('6 sessions from before 2026-11-13 would change too', r['warnings'][0])
        self.assertIn('4:00/km from 2026-10-02', r['warnings'][0])
        self.assertRegex(r['summary'], r'run_threshold_pace \d:\d\d/km')   # the page shows it in the unit chosen

    def test_recording_the_old_value_first_keeps_them_as_the_warning_says(self):
        self.call('2026-10-02', run_threshold_pace='4:00', apply=True)
        r = self.call('2026-11-13', run_threshold_pace='4:20')
        self.assertEqual((r['rescored']['sessions'], r['rescored']['earlier'], r['warnings']), (2, 0, []))

    def test_none_changed_is_said_too(self):
        r = self.call('2026-12-10', run_threshold_pace='4:20')
        self.assertEqual((r['rescored'], r.get('effect'), r['warnings']), ({'sessions': 0}, None, []))
        self.assertIn('No session already done', thresholds.rescored_text(r))

    def test_the_terminal_and_a_kept_change_say_it(self):
        r = self.call('2026-11-13', run_threshold_pace='4:20')
        said = []
        show_change(mock.Mock(say=said.append), r)
        self.assertTrue(any('8 sessions scored differently (2026-10-02 to 2026-11-20)' in s for s in said), said)
        self.assertTrue(any('Fitness (CTL) on' in s and 'Today:' in s for s in said), said)
        kept = pending.Pending(self.p).propose('thresholds.set', {'from': '2026-11-13', 'run_threshold_pace': '4:20'}, today=TODAY)
        self.assertEqual(kept['rescored']['sessions'], 8)   # an assistant's proposal

    def test_a_problem_elsewhere_does_not_stop_the_change(self):
        with open(self.p.events_file, 'w', encoding='utf-8') as f:
            f.write('name,start,end,type\nRace,not a day,,race\n')
        with contextlib.redirect_stderr(io.StringIO()):
            r = self.call('2026-11-13', run_threshold_pace='4:20')
        self.assertTrue(r['changes'])
        self.assertIn('could not be worked out', r['warnings'][0])



class Page(chrome.Page):
    """The same in the dashboard's dialog."""
    def test_the_preview_shows_the_sessions_and_the_fitness(self):
        got = self.run_js("""const show=async(more)=>{window.fetch=async()=>({json:async()=>({ok:true,result:{op:'thresholds.set',summary:'S',
              warnings:[],changes:[{before:null,after:{from:'2026-11-13',ftp_w:250}}],applied:false,...more}})});
              menu('Record a threshold'); $('#tl-dlg [name=ftp_w]').value='250'; button('Preview').click(); await wait(100);
              const out=$('#tl-dlg').textContent; $('#tl-dlg').close(); return out};
            return [await show({rescored:{sessions:0}}), await show({rescored:{sessions:8,first:'2026-10-02',last:'2026-11-20',tss_before:1200,tss_after:1300},
              effect:{day:'2026-11-06',before:40.2,after:44.1,now_before:30,now_after:30.4}})]""", live=True)
        self.assertIn('No session already done', got[0])
        self.assertRegex(got[1], '8 sessions scored differently .* to .*1200 → 1300 TSS.*Fitness .*Today: ')


# the browser page's own tests run in their own module
for _name in [n for n in dir(chrome.Page) if n.startswith('test_')]:
    setattr(Page, _name, None)


if __name__ == '__main__':
    unittest.main()
