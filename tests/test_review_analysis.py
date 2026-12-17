"""Regression tests for the findings of the analysis review (December 2026)."""
import contextlib, io, json, os, unittest
from datetime import date, timedelta
from unittest import mock

from tests.helpers import CONFIG, TempRoot, activity, bundle
from trainingload.analysis import charts, compute, runs
from trainingload.cli import analyse, tl
from trainingload.domain import readiness
from trainingload.ingestion import service
from trainingload.platform import files

TODAY = date.today()


def ago(n):
    return str(TODAY - timedelta(days=n))


CFG = dict(CONFIG, chart_start=ago(100), baseline_window=dict(name='Base', start=ago(90), end=ago(60)),
           readiness_rules=dict(rhr_7d_max_bpm=55, sleep_7d_min_score=60, tsb_min=-30))
RIDES = [activity(f'garmin:{i}', ago(i * 4) + ' 07:00:00', avg_hr=140) for i in range(60)]


class Scratch(unittest.TestCase):
    """Whole runs in a scratch folder."""

    def setUp(self):
        self.t = self.enterContext(TempRoot(CFG))

    def ingest(self, acts=None, **daily):
        service.ingest(self.t.paths, self.t.write('b.json', bundle(RIDES if acts is None else acts, **daily)))

    def run_analysis(self, day=TODAY):
        with contextlib.redirect_stdout(io.StringIO()):
            return analyse.run_analysis(self.t.paths, day)

    def tl(self, *args):
        out = io.StringIO()
        with mock.patch.dict(os.environ, {'TRAININGLOAD_ROOT': self.t.dir}), contextlib.redirect_stdout(out):
            tl.main(list(args), host=mock.Mock())
        return out.getvalue()

    def csv(self, name, *lines):
        with open(os.path.join(self.t.dir, name), 'w', encoding='utf-8') as f:
            f.write('\n'.join(lines) + '\n')

    def readiness(self):
        run = runs.Run(self.run_analysis()[0])
        return readiness.assess(run.metrics, run.config, [[r['date'], float(r['resting_hr'])] for r in run.rows('rhr')])


class Runs(Scratch):
    # ---- readiness
    def test_no_recovery_data_is_not_a_green_light(self):
        self.ingest()
        self.assertEqual(self.readiness()[1:3], ('neutral', 'No recovery data'))

    def test_resting_hr_and_sleep_days_old_do_not_count(self):
        self.ingest(rhr=[dict(date=ago(6), resting_hr=70)], sleep=[dict(date=ago(6), total_min=480, sleep_score=20)])
        signals, level, *_ = self.readiness()
        self.assertEqual([s['label'] for s in signals[:2]], ['Out of date', 'Out of date'])
        self.assertEqual(level, 'neutral')

    def test_a_night_without_the_watch_does_not_hide_low_hrv(self):
        night = dict(last_night_avg=40, weekly_avg=40, baseline_low=50, baseline_high=65)
        self.ingest(hrv=[dict(night, date=ago(1)), dict(date=ago(0), last_night_avg='', weekly_avg='', status='NONE')])
        signals, level, *_ = self.readiness()
        self.assertEqual((signals[0]['label'], level), ('Below baseline', 'warning'))

    # ---- which run is current
    def test_a_run_for_a_past_day_does_not_take_over(self):
        self.ingest()
        self.tl('analyse', '--no-open')
        page = files.read_text(self.t.paths.dashboard_copy)
        self.tl('analyse', '--as-of', ago(60), '--no-open')
        self.assertEqual(json.loads(self.tl('status', '--json'))['latest_analysis']['as_of'], ago(0))
        self.assertEqual(files.read_text(self.t.paths.dashboard_copy), page)
        past = next(n for n in os.listdir(self.t.paths.runs) if n.startswith(ago(60).replace('-', '_')))
        self.assertTrue(os.path.exists(os.path.join(self.t.paths.runs, past, 'dashboard.html')))
        keep, _ = runs.prune_plan(self.t.paths, keep_last=1)   # the past one was made last
        self.assertIn('the current one', [why for _, why in keep])

    def test_a_past_day_is_current_until_a_later_one_is_analysed(self):
        self.ingest()
        self.run_analysis(TODAY - timedelta(days=60))
        newer, _ = self.run_analysis(TODAY - timedelta(days=30))
        self.run_analysis(TODAY - timedelta(days=90))
        self.assertEqual(runs.latest_run(self.t.paths), newer)

    def test_the_newest_run_is_the_last_made_whatever_the_time_zone(self):
        for name, local, utc in (('uk', '2026-12-20T09:00:00', '2026-12-20T09:00:00+00:00'),
                                 ('us', '2026-12-20T07:00:00', '2026-12-20T12:00:00+00:00')):
            folder = os.path.join(self.t.paths.runs, name)
            os.makedirs(folder)
            files.write_json(os.path.join(folder, 'run_meta.json'), dict(as_of='2026-12-20', run_at=local, run_at_utc=utc))
        self.assertEqual(os.path.basename(runs.latest_run(self.t.paths)), 'us')

    def test_a_failed_analysis_leaves_no_folder(self):
        self.ingest()
        with mock.patch.object(charts, 'draw', side_effect=RuntimeError('x')), self.assertRaises(RuntimeError):
            self.run_analysis()
        self.assertEqual(os.listdir(self.t.paths.runs), [])

    def test_prune_knows_every_file_a_run_writes(self):
        self.ingest()
        out, _ = self.run_analysis()
        files.write_text(os.path.join(out, '.DS_Store'), '')
        self.run_analysis()
        _, drop = runs.prune_plan(self.t.paths, keep_last=1)
        self.assertEqual([n for n, _ in drop], [os.path.basename(out)])

    # ---- events, races, summary
    def test_a_session_marked_not_a_race_is_not_the_race(self):
        self.csv('events.csv', 'name,start,end,type,sport', f'R,{ago(0)},{ago(0)},race,bike')
        self.csv('activity_corrections.csv', 'uid,race', 'garmin:0,no')
        self.ingest(RIDES + [activity('garmin:99', ago(0) + ' 18:00:00', hours=0.9, avg_hr=170, race=False)])
        _, res = self.run_analysis()
        self.assertEqual([uid for _, uid, _ in res.event_links], ['garmin:99'])   # the source's own "no" doesn't count

    def test_the_summary_counts_your_own_scores(self):
        self.csv('activity_corrections.csv', 'uid,tss', 'garmin:0,rpe:7', 'garmin:4,80')
        self.ingest()
        out, _ = self.run_analysis()
        self.assertIn('your own TSS 1, your RPE 1)', files.read_text(os.path.join(out, 'summary.md')))


class Races(unittest.TestCase):
    def test_a_race_withdrawn_from_is_not_next(self):
        race = lambda name, days, status: dict(name=name, type='race', priority='A', start=ago(-days), sport='', status=status,
                                               days_to_go=days)
        self.assertEqual(compute.next_race([race('withdrawn', 10, 'dns'), race('real', 40, '')])['name'], 'real')


class HrvLabel(unittest.TestCase):
    def test_above_the_band_is_called_that(self):
        m = {'as_of': ago(0), 'now': {'tsb': 0}, 'hrv_latest': {'date': ago(0), 'weekly_avg': 90, 'baseline': [50, 65]}}
        signals, level, *_ = readiness.assess(m, {'baseline_window': {'name': 'B'}}, [])
        self.assertEqual((signals[0]['label'], level), ('Above baseline', 'good'))


@unittest.skipUnless(charts.available(), 'needs matplotlib')
class Charts(Scratch):
    def test_chart_start_after_the_as_of_date(self):
        self.ingest()
        out, _ = self.run_analysis(TODAY - timedelta(days=150))
        self.assertTrue(os.path.exists(os.path.join(out, 'charts', 'pmc_recent.png')))

    def test_hrv_from_long_ago(self):
        self.ingest(hrv=[dict(date=ago(200 + i), last_night_avg=60) for i in range(5)])
        out, _ = self.run_analysis()
        self.assertFalse(os.path.exists(os.path.join(out, 'charts', 'hrv.png')))

    def test_future_events_are_not_shaded_and_big_days_fit(self):
        import matplotlib
        matplotlib.use('Agg')
        import matplotlib.dates as mdates
        import matplotlib.pyplot as plt
        self.csv('events.csv', 'name,start,end,type', f'Trip,{ago(-100)},{ago(-114)},travel')
        self.ingest([*RIDES[1:], activity('garmin:500', ago(1) + ' 07:00:00', hours=12, vendor_tss=700.0)])
        seen = []
        with mock.patch.object(plt, 'close', lambda f: seen.append([(a.get_xlim(), a.get_ylim()) for a in f.axes])):
            self.run_analysis()
        recent = seen[0]   # pmc_recent.png: fitness, form, daily TSS
        self.assertLess(recent[0][0][1], mdates.date2num(TODAY + timedelta(days=30)))
        self.assertGreater(recent[2][1][1], 700)


if __name__ == '__main__':
    unittest.main()
