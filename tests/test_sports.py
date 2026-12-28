"""Scoring beyond cycling (ADR 0013): per-sport thresholds and TSS methods, the swim group, an optional FTP."""
import os, re, unittest
from datetime import date
from unittest import mock

from tests.helpers import CONFIG, TempRoot, activity, bundle
from tests.test_tl import FakeHost
from trainingload.analysis import compute
from trainingload.cli import analyse
from trainingload.cli import status as status_cli
from trainingload.domain import load, schema, thresholds as thr
from trainingload.ingestion import service
from trainingload.athlete import config, config_checks
from trainingload.platform.errors import ConfigError
from trainingload.sources import garmin
from trainingload.store import master

BASE = dict(ftp_w=250, lthr=165, resting_hr=45)


def run(**kw):
    """A flat 1-hour run: 12 km (5:00/km), HR 150, Garmin running power."""
    return activity(**dict(dict(sport='run', distance_m=12000, avg_hr=150, np_w=280), **kw))


class RunScoring(unittest.TestCase):
    def test_power_then_pace_then_hr_then_flat(self):
        th = dict(BASE, run_ftp_w=280, run_threshold_pace=300, run_lthr=175)
        s = load.tss_for(run(), 'run', th)
        self.assertEqual((s.method, s.uses), ('np', ('run_ftp_w',)))
        self.assertAlmostEqual(s.tss, 100.0)                       # 1 h at run FTP
        s = load.tss_for(run(), 'run', dict(th, run_ftp_w=None))
        self.assertEqual((s.method, s.uses), ('pace', ('run_threshold_pace',)))
        self.assertAlmostEqual(s.tss, 100.0)                       # 1 h at threshold pace
        self.assertAlmostEqual(load.tss_for(run(), 'run', dict(th, run_ftp_w=None, run_threshold_pace=240)).if_, 0.8)
        s = load.tss_for(run(), 'run', dict(BASE, run_lthr=175))
        self.assertEqual((s.method, s.uses), ('hr', ('run_lthr', 'resting_hr')))
        self.assertAlmostEqual(s.tss, 100 * ((150 - 45) / (175 - 45)) ** 2)
        self.assertEqual(load.tss_for(run(avg_hr=None, np_w=None), 'run', BASE)[:2], (60.0, 'est'))

    def test_cycling_ftp_never_scores_a_run(self):
        s = load.tss_for(run(), 'run', BASE)   # running power, but only a cycling FTP known
        self.assertEqual((s.method, s.uses), ('hr', ('lthr', 'resting_hr')))

    def test_pace_is_not_used_on_hills_or_trails(self):
        th = dict(BASE, run_threshold_pace=300, run_lthr=175)
        self.assertEqual(load.tss_for(run(np_w=None, elev_gain_m=400), 'run', th).method, 'hr')   # 33 m/km
        self.assertEqual(load.tss_for(run(np_w=None, elev_gain_m=120), 'run', th).method, 'pace')  # 10 m/km
        trail = activity(sport='trail_run', distance_m=12000, avg_hr=150)
        self.assertEqual(load.tss_for(trail, 'run', th).method, 'hr')

    def test_bike_scoring_is_unchanged(self):
        ride = activity(np_w=200, avg_hr=150)
        self.assertAlmostEqual(load.tss_for(ride, 'bike', dict(BASE, ftp_w=200, run_lthr=175)).tss, 100.0)
        self.assertEqual(load.tss_for(ride, 'bike', dict(BASE, ftp_w=None)).method, 'hr')   # no FTP: HR


class SourceTssWithTheWrongFtp(unittest.TestCase):
    """ADR 0040: the source's TSS rests on the FTP it held. NP / IF shows which, and one far from ours isn't used."""
    def score(self, ftp=250, **kw):
        a = dict(activity(hours=10, np_w=150, vendor_tss=42, intensity_factor=0.2, avg_hr=120), **kw)   # FTP 750
        return load.tss_for(a, 'bike', dict(BASE, ftp_w=ftp))

    def test_a_source_ftp_a_third_off_is_replaced_by_ours(self):
        s = self.score()
        self.assertEqual((s.method, round(s.tss), round(s.if_, 2)), ('np', 360, 0.6))
        high = self.score(vendor_tss=600, intensity_factor=150 / 180)     # the source's 180 W is too low
        self.assertEqual((high.method, round(high.tss)), ('np', 360))

    def test_the_source_stands_when_it_is_close_or_ours_is_no_better(self):
        self.assertEqual(self.score(vendor_tss=332, intensity_factor=150 / 260)[:2], (332, 'power'))   # 260 W, 250 W
        self.assertEqual(self.score(ftp=None).method, 'power')                    # no FTP of ours to compare with
        self.assertEqual(self.score(intensity_factor=None).method, 'power')       # the source's FTP isn't known
        # ours would make ten hours an IF of 1.2: ours is the wrong one
        self.assertEqual(self.score(ftp=125, vendor_tss=332, intensity_factor=150 / 260).method, 'power')

    def test_not_judged_against_a_backfilled_ftp_and_the_table_shows_the_if_used(self):
        acts = [activity('garmin:1', '2026-01-05 07:00:00', hours=10, np_w=150, vendor_tss=42, intensity_factor=0.2),
                activity('garmin:2', '2026-02-05 07:00:00', hours=10, np_w=150, vendor_tss=42, intensity_factor=0.2)]
        with TempRoot(dict(CONFIG, thresholds={'lthr': 165, 'resting_hr': 45, 'history': [{'from': '2026-02-01', 'ftp_w': 250}]})) as t:
            service.ingest(t.paths, t.write('a.json', bundle(acts)))
            res = compute.analyse(master.load(t.paths), config.load(t.paths), date(2026, 2, 28))
        self.assertEqual([(r['method'], round(r['if_'], 2)) for r in res.rows], [('power', 0.2), ('np', 0.6)])
        self.assertEqual(res.metrics['source_tss_set_aside'], dict(sessions=1, first='2026-02-05', last='2026-02-05'))


class SourceTssAgainstAnFtpYouSet(unittest.TestCase):
    """ADR 0052: against an FTP the athlete set, the source's TSS on any other FTP is scored again on theirs."""
    def score(self, src_ftp, ftp=254, own=True):
        a = activity(hours=2, np_w=200, vendor_tss=round(2 * (200 / src_ftp) ** 2 * 100, 1),
                     intensity_factor=round(200 / src_ftp, 2))
        return load.tss_for(a, 'bike', dict(BASE, ftp_w=ftp), ftp_own=own)

    def test_a_source_ftp_a_few_percent_off_yours_is_replaced(self):
        s = self.score(272)                                    # 7% off: under ADR 0040's third
        self.assertEqual((s.method, round(s.tss, 1), round(s.if_, 2)), ('np', 124.0, 0.79))
        self.assertEqual(self.score(272, own=False).method, 'power')   # an estimate or a source's FTP: a third, as before

    def test_the_source_stands_within_the_rounding_of_its_if_or_when_yours_is_doubtful(self):
        self.assertEqual(self.score(254).method, 'power')
        self.assertEqual(self.score(258).method, 'power')      # IF 0.78 either way
        self.assertEqual(self.score(272, ftp=180).method, 'power')   # IF 1.11 for two hours on yours

    def test_only_an_ftp_you_set_is_judged_closely(self):
        acts = [activity('garmin:1', '2026-01-05 07:00:00', hours=2, np_w=200, vendor_tss=108.1, intensity_factor=0.74),
                activity('garmin:2', '2026-02-05 07:00:00', hours=2, np_w=200, vendor_tss=108.1, intensity_factor=0.74)]
        cfg = dict(CONFIG, thresholds={'lthr': 165, 'resting_hr': 45, 'history': [{'from': '2026-02-01', 'ftp_w': 254}]})
        with TempRoot(cfg) as t:
            service.ingest(t.paths, t.write('a.json', bundle(acts, thresholds={'ftp_w': 250, 'ftp_date': '2025-12-01'})))
            res = compute.analyse(master.load(t.paths), config.load(t.paths), date(2026, 2, 28))
        # January: the source's own 250 W is in force, close to the 270 W behind its TSS; February: your 254 W
        self.assertEqual([(r['method'], round(r['tss'], 1)) for r in res.rows], [('power', 108.1), ('np', 124.0)])


class Swimming(unittest.TestCase):
    def test_swims_are_their_own_group_and_score_from_css(self):
        self.assertEqual(schema.sport_group('swim'), 'swim')
        self.assertEqual(schema.sport_group('open_water_swim'), 'swim')
        swim = activity(sport='swim', distance_m=3000, avg_hr=130)   # 1 h at 2:00/100m
        s = load.tss_for(swim, 'swim', dict(BASE, swim_css=100))   # CSS 1:40/100m: IF 0.833
        self.assertEqual(s.method, 'pace')
        self.assertAlmostEqual(s.tss, 100 * (100 / 120) ** 3)
        self.assertEqual(load.tss_for(activity(sport='swim', distance_m=3000), 'swim', BASE)[:2], (40.0, 'est'))

    def test_an_impossibly_fast_swim_uses_total_time_then_heart_rate_or_the_flat_rate(self):
        css = dict(BASE, swim_css=120)                    # 2:00/100m
        score = lambda **kw: load.tss_for(dict(activity(sport='swim', distance_m=1000), **kw), 'swim', css)
        ok = score(moving_s=1080, duration_s=1500)        # 1:48/100m, IF 1.11: fast, and believable
        self.assertEqual((ok.method, round(ok.if_, 2)), ('pace', 1.11))
        s = score(moving_s=500, duration_s=1200)          # moving 0:50/100m can't be right; total is 2:00/100m
        self.assertEqual((s.method, round(s.tss, 1), round(s.if_, 2)), ('pace', 33.3, 1.0))
        s = score(moving_s=500, duration_s=700)           # total 1:10/100m is too fast as well
        self.assertEqual((s.method, round(s.tss, 1)), ('est', 7.8))   # the rejected moving time isn't used here either
        hr = score(moving_s=500, duration_s=700, avg_hr=130)
        self.assertEqual((hr.method, hr.tss), ('hr', load.hr_tss(700 / 3600, 130, css['resting_hr'], css['lthr'])))
        self.assertEqual(score(moving_s=500, duration_s=None).method, 'est')


class Config(unittest.TestCase):
    def test_paces_as_min_sec_or_seconds(self):
        self.assertEqual((thr.seconds('4:30'), thr.seconds('4:30/km'), thr.seconds(270), thr.seconds('1:45 /100m')),
                         (270.0, 270.0, 270.0, 105.0))
        self.assertIsNone(thr.seconds('fast'))
        self.assertEqual((thr.fmt('run_threshold_pace', 270.0), thr.fmt('swim_css', 105.0)), ('4:30/km', '1:45/100m'))
        s = thr.build([], {'run_threshold_pace': '4:40', 'history': [{'from': '2026-03-01', 'run_threshold_pace': '4:20'}],
                           'lthr': 170, 'resting_hr': 45}, date(2026, 6, 1))
        self.assertEqual(s['run_threshold_pace'].on(date(2026, 2, 1))[0], 280.0)
        self.assertEqual(s['run_threshold_pace'].on(date(2026, 4, 1))[0], 260.0)

    def test_validation(self):
        good = dict(CONFIG, thresholds=dict(CONFIG['thresholds'], run_lthr=176, run_threshold_pace='4:30', swim_css=105,
                                            history=[{'from': '2026-01-01', 'run_threshold_pace': '4:25/km'}]),
                    sport_groups={'aqua_jog': 'swim'})
        self.assertEqual(config_checks.validate({**config.DEFAULTS, **good}), [])
        bad = dict(CONFIG, thresholds=dict(CONFIG['thresholds'], run_threshold_pace='fast',
                                           history=[{'from': '2026-01-01', 'swim_css': '1:75'}]))
        problems = ' | '.join(config_checks.validate({**config.DEFAULTS, **bad}))
        self.assertIn('thresholds.run_threshold_pace: expected a pace like "4:30"', problems)
        self.assertIn('thresholds.history[0].swim_css: expected a pace like "1:45"', problems)

    def test_config_and_domain_agree_on_the_fields(self):
        self.assertEqual(config_checks.THRESHOLD_FIELDS, thr.FIELDS)
        self.assertEqual(set(config_checks.PACE_FIELDS), set(thr.PACES))


class Garmin(unittest.TestCase):
    PROFILE = dict(lthr_cycling=165, resting_hr=45, ftp_w=250, lthr_running=176, run_ftp_w=310, run_ftp_date='2026-05-01')

    def test_running_thresholds_from_the_profile(self):
        th = garmin.thresholds(dict(self.PROFILE, lactate_threshold_speed=0.35))
        self.assertEqual((th['run_lthr'], th['run_ftp_w'], th['run_ftp_date']), (176, 310, '2026-05-01'))
        self.assertAlmostEqual(th['run_threshold_pace'], 285.7)        # 3.5 m/s: 4:46/km
        self.assertEqual(th['vendor']['lactate_threshold_speed'], 0.35)  # the raw value is kept

    def test_threshold_speed_in_either_unit_and_implausible_values_dropped(self):
        self.assertAlmostEqual(garmin.run_threshold_pace(3.5), 285.7)
        for bad in (None, 0, -1, 0.05, 25, 'x'):
            self.assertIsNone(garmin.run_threshold_pace(bad), bad)
        self.assertIsNone(garmin.thresholds(dict(self.PROFILE, lactate_threshold_speed=None))['run_threshold_pace'])


class Analysis(unittest.TestCase):
    CFG = dict(CONFIG, thresholds={'lthr': 165, 'resting_hr': 45})

    def ingest(self, t, acts, thresholds=None):
        service.ingest(t.paths, t.write('a.json', bundle(acts, thresholds=thresholds)))

    def test_ftp_is_optional_and_a_snapshot_scores_runs(self):
        acts = [activity('garmin:1', np_w=200, avg_hr=150),
                run(uid='garmin:2', start='2026-01-06 07:00:00'), run(uid='garmin:3', start='2026-01-07 07:00:00', np_w=None),
                activity('garmin:4', '2026-01-08 07:00:00', sport='swim', distance_m=3000)]
        with TempRoot(self.CFG) as t:
            self.ingest(t, acts, {'lthr': 165, 'resting_hr': 45, 'run_lthr': 176, 'run_threshold_pace': 300})
            res = compute.analyse(master.load(t.paths), config.load(t.paths), date(2026, 2, 1))
        by = {r['a']['uid']: r for r in res.rows}
        self.assertIsNone(res.th.ftp)
        self.assertEqual([by[f'garmin:{i}']['method'] for i in range(1, 5)], ['hr', 'pace', 'pace', 'est'])
        self.assertEqual(by['garmin:2']['basis'], {'run_threshold_pace': 'backfill'})   # pulled after these runs
        m = res.metrics
        self.assertEqual((m['thresholds']['run_lthr'], m['thresholds']['run_threshold_pace']), (176, 300))
        self.assertEqual(m['thresholds']['scored_with']['run_threshold_pace'], {'backfill': 2})
        self.assertEqual(m['thresholds']['runs_on_general_lthr'], 0)
        self.assertEqual(m['tss_method_counts']['pace'], 2)

    def test_lthr_and_resting_hr_are_still_required(self):
        with TempRoot(dict(CONFIG, thresholds={'resting_hr': 45})) as t:
            self.ingest(t, [activity()])
            with self.assertRaisesRegex(ConfigError, "lthr"):
                compute.analyse(master.load(t.paths), config.load(t.paths), date(2026, 2, 1))

    def test_status_notes_runs_scored_with_the_cycling_lthr(self):
        with TempRoot(self.CFG) as t:
            self.ingest(t, [run(), run(uid='garmin:2', start='2026-01-06 07:00:00')])
            out, _ = analyse.run_analysis(t.paths, date(2026, 2, 1))
            with open(os.path.join(out, 'summary.md'), encoding='utf-8') as f:
                self.assertIn('from HR 2', f.read())
            with mock.patch.dict(os.environ, {'TRAININGLOAD_ROOT': t.dir}):
                health = status_cli.status_data(t.paths, FakeHost())['health']
        [note] = [h for h in health if 'general (cycling) LTHR' in h['message']]
        self.assertTrue(note['message'].startswith('2 runs'))
        self.assertIn('run_lthr', note['fix'])


if __name__ == '__main__':
    unittest.main()


# ---------------------------------------------------------------- step 2: outputs per sport
from trainingload.dashboard import build as dash_build, page as page_source
from trainingload.domain import readiness
from trainingload.platform import files


class OutputsPerSport(unittest.TestCase):
    CFG = dict(CONFIG, thresholds={'lthr': 165, 'resting_hr': 45, 'ftp_override_w': 250})

    def acts(self):
        mmp_bike, mmp_run = {'5': 900, '60': 500, '1200': 280}, {'5': 1200, '60': 600, '1200': 420}
        return [activity('garmin:1', '2026-01-05 07:00:00', hours=1.5, np_w=220, avg_hr=140, distance_m=45000, mean_max_power=mmp_bike),
                # flat road run, 40 min, 8 km: 200 m/min at HR 150
                activity('garmin:2', '2026-01-06 07:00:00', sport='run', hours=40 / 60, moving_s=2400, distance_m=8000,
                         avg_hr=150, mean_max_power=mmp_run),
                activity('garmin:3', '2026-01-07 07:00:00', sport='run', hours=40 / 60, moving_s=2400, distance_m=8000,
                         avg_hr=150, elev_gain_m=300),                                     # hilly: no EF
                activity('garmin:4', '2026-01-08 07:00:00', sport='trail_run', hours=1, distance_m=10000, avg_hr=150),
                activity('garmin:5', '2026-01-09 07:00:00', sport='treadmill_run', hours=1, distance_m=12000, avg_hr=150),
                activity('garmin:6', '2026-01-10 07:00:00', sport='run', hours=0.4, distance_m=5000, avg_hr=150),  # short
                activity('garmin:7', '2026-01-11 07:00:00', sport='swim', hours=1, distance_m=3000, avg_hr=120)]

    def analyse(self, t):
        service.ingest(t.paths, t.write('a.json', bundle(self.acts())))
        return compute.analyse(master.load(t.paths), config.load(t.paths), date(2026, 1, 31))

    def test_efficiency_per_sport(self):
        with TempRoot(self.CFG) as t:
            res = self.analyse(t)
        self.assertEqual([round(v, 3) for _, v, _ in res.ef['bike']], [round(220 / 140, 3)])
        self.assertEqual([(str(x), round(v, 3)) for x, v, _ in res.ef['run']], [('2026-01-06', round(200 / 150, 3))])
        self.assertEqual(res.metrics['ef']['run']['unit'], 'm/min per bpm')

    def test_indoor_and_outdoor_rides_have_their_own_efficiency_baseline(self):
        """ADR 0039: riding indoors all winter must not move the outdoor baseline, or read as a change in fitness."""
        ride = lambda n, day, sport, np_w: activity(f'garmin:{n}', f'{day} 07:00:00', sport=sport, hours=1.5, np_w=np_w, avg_hr=100)
        acts = [ride(1, '2026-01-05', 'ride', 150), ride(2, '2026-01-06', 'ride', 160), ride(3, '2026-01-07', 'virtual_ride', 120),
                ride(4, '2026-02-20', 'indoor_ride', 130)]
        cfg = dict(self.CFG, baseline_window={'name': 'Base', 'start': '2026-01-01', 'end': '2026-01-31'})
        with TempRoot(cfg) as t:
            service.ingest(t.paths, t.write('a.json', bundle(acts)))
            out, _ = analyse.run_analysis(t.paths, date(2026, 2, 28))
            m = files.read_json(os.path.join(out, 'metrics.json'))
            rows = files.read_csv(os.path.join(out, 'ef.csv'))
            summary = files.read_text(os.path.join(out, 'summary.md'))
            series = dash_build.read_run(out)['ef']
        self.assertEqual(m['ef']['bike']['by_setting'], {
            'outdoor': dict(sessions=2, baseline_median=1.55, baseline_sessions=2, recent=[]),
            'indoor': dict(sessions=2, baseline_median=1.2, baseline_sessions=1, recent=[['2026-02-20', 1.3]])})
        self.assertEqual([r['setting'] for r in rows], ['outdoor', 'outdoor', 'indoor', 'indoor'])
        self.assertEqual([r[3] for r in series], ['outdoor', 'outdoor', 'indoor', 'indoor'])
        # the page keeps the setting when it reads the rows; without it the card shows one mixed series
        self.assertRegex(page_source.template(), r"const ef = DATA\.ef\.map\(.*r\[3\]")
        self.assertIn('EF 1.55 outdoor (2 rides), 1.2 indoor (1 ride)', summary)
        self.assertIn('| EF on recent steady indoor rides (W per bpm) | 1.3 (02-20) |', summary)

    def test_power_curves_are_kept_apart(self):
        with TempRoot(self.CFG) as t:
            res = self.analyse(t)
        self.assertEqual(res.pc['bike']['All-time'][1200], 280)    # the run's 420 W never enters the cycling curve
        self.assertEqual(res.pc['run']['All-time'][1200], 420)
        self.assertEqual(res.metrics['power_curve']['All-time']['20min'], 280)
        self.assertEqual(set(res.metrics['power_curve_by_sport']), {'bike', 'run'})

    def test_volume_per_sport(self):
        with TempRoot(self.CFG) as t:
            res = self.analyse(t)
            out, _ = analyse.run_analysis(t.paths, date(2026, 1, 31))
            week = files.read_csv(os.path.join(out, 'weekly_summary.csv'))[0]
            ef_rows = files.read_csv(os.path.join(out, 'ef.csv'))
            pc_rows = files.read_csv(os.path.join(out, 'power_curve.csv'))
        wk = res.weekly[date(2026, 1, 5)]
        self.assertAlmostEqual(wk['h']['run'], 40 / 60 * 2 + 1 + 1 + 0.4)
        self.assertEqual((week['bike_hours'], week['bike_km'], week['swim_hours'], week['swim_km']), ('1.5', '45', '1.0', '3'))
        self.assertEqual(week['run_km'], str(round(8 + 8 + 10 + 12 + 5)))
        self.assertEqual(sorted(r['sport'] for r in ef_rows), ['bike', 'run'])
        self.assertEqual({r['sport'] for r in pc_rows}, {'bike', 'run'})
        self.assertEqual([s['group'] for s in res.metrics['sports']], ['run', 'bike', 'swim'])

    def test_dashboard_reads_new_and_old_runs(self):
        with TempRoot(self.CFG) as t:
            service.ingest(t.paths, t.write('a.json', bundle(self.acts())))
            out, _ = analyse.run_analysis(t.paths, date(2026, 1, 31))
            s = dash_build.read_run(out)
            self.assertEqual(set(s['weekly'][0][6]), {'bike', 'run', 'swim'})
            self.assertEqual({p['sport'] for p in s['pc']}, {'bike', 'run'})
            # a run written before Analysis 3.8: no per-sport columns, no sport on EF or power curve rows
            for f in ('daily_load.csv', 'weekly_summary.csv', 'ef.csv', 'power_curve.csv'):
                rows = files.read_csv(os.path.join(out, f))
                keep = [c for c in rows[0] if c in ('date', 'tss', 'ctl_fitness', 'atl_fatigue', 'tsb_form', 'hours',
                                                    'bike_hours', 'week_start', 'activities', 'bike_km', 'ctl_end_of_week',
                                                    'ef', 'window', '5s', '1min', '5min', '20min', '60min')]
                rows = [r for r in rows if r.get('sport', 'bike') == 'bike']
                files.write_csv(os.path.join(out, f), keep, [[r[c] for c in keep] for r in rows])
            s = dash_build.read_run(out)
            self.assertEqual(s['weekly'][0][6], {'bike': [1.5, 45.0], 'other': [4.7, None]})   # 6.2 h total
            self.assertEqual({p['sport'] for p in s['pc']}, {'bike'})
            self.assertTrue(os.path.exists(dash_build.build(t.paths, out)))

    def test_readiness_advice_names_no_sport(self):
        for _title, advice in readiness.VERDICTS.values():
            self.assertNotRegex(advice, r'(?i)\b(ride|rides|bike)\b')


# ---------------------------------------------------------------- step 3: plans for any sport
from trainingload.plan import build as plan_build, projection
from trainingload.platform.errors import DataError


class Plans(unittest.TestCase):
    def test_working_thresholds_for_any_sport(self):
        self.assertEqual(thr.working({'working_ftp': 250}), ({'ftp_w': 250}, []))
        self.assertEqual(thr.working({'working_ftp': '250 W'}), ({'ftp_w': 250.0}, []))   # older hand-written form
        self.assertEqual(thr.working({'working': {'run_threshold_pace': '4:15', 'run_lthr': 172}}),
                         ({'run_threshold_pace': 255.0, 'run_lthr': 172}, []))
        self.assertEqual(thr.working({'working': {'ftp_w': 260}, 'working_ftp': 250})[0], {'ftp_w': 260})
        _, problems = thr.working({'working': {'vo2max': 60, 'run_threshold_pace': 'quick', 'ftp_w': -1}})
        self.assertEqual(len(problems), 3)
        self.assertIn('not a threshold field', problems[0])

    def plan_folder(self, t, meta, sessions):
        folder = os.path.join(t.paths.plans, '2026_02_01 plan')
        os.makedirs(folder)
        files.write_json(os.path.join(folder, 'plan.json'), meta)
        cols = list(sessions[0])
        files.write_csv(os.path.join(folder, 'sessions.csv'), cols, [[s[c] for c in cols] for s in sessions])
        return folder

    def test_a_multisport_plan(self):
        sessions = [dict(week='1', phase='Base', day='Tue', session='Intervals', hours='1', planned_tss='70', sport='run'),
                    dict(week='1', phase='Base', day='Wed', session='CSS set', hours='1', planned_tss='50', sport='swim'),
                    dict(week='1', phase='Base', day='Sat', session='Long ride', hours='3', planned_tss='150', sport='')]
        with TempRoot(CONFIG) as t:
            service.ingest(t.paths, t.write('a.json', bundle([activity(avg_hr=150)])))
            out, _ = analyse.run_analysis(t.paths, date(2026, 2, 1))
            folder = self.plan_folder(t, {'start': '2026-02-02', 'analysis_run': os.path.basename(out), 'sport': 'bike',
                                          'working': {'ftp_w': 250, 'run_threshold_pace': '4:15'}}, sessions)
            plan_build.build(t.paths, folder)
            rows = files.read_csv(os.path.join(folder, 'plan_schedule.csv'))
            self.assertEqual(list(rows[0])[-1], 'sport')
            self.assertEqual([(r['day'], r['sport']) for r in rows if r['session'] != 'Rest'],
                             [('Tue', 'run'), ('Wed', 'swim'), ('Sat', 'bike')])   # blank: the plan's sport
            _, info = dash_build.read_plan(folder, date(2026, 2, 3), 80)
            self.assertEqual(info['working'], {'ftp_w': 250, 'run_threshold_pace': 255.0})
            self.assertEqual((info['working_ftp'], info['sport']), (250, 'bike'))
            self.assertTrue(os.path.exists(dash_build.build(t.paths, out)))

    def test_the_days_between_the_run_and_the_plan_are_rest(self):
        """A plan starting days after the run's as-of date starts from CTL/ATL decayed through the days between
        (no training recorded), not from the as-of values."""
        with TempRoot(CONFIG) as t:
            service.ingest(t.paths, t.write('a.json', bundle([activity(avg_hr=150)])))
            out, _ = analyse.run_analysis(t.paths, date(2026, 1, 28))   # a Wednesday
            last = files.read_csv(os.path.join(out, 'daily_load.csv'))[-1]
            self.assertEqual(last['date'], '2026-01-28')
            folder = self.plan_folder(t, {'start': '2026-02-02', 'analysis_run': os.path.basename(out)},
                                      [dict(week='1', phase='Base', day='Mon', session='Z2', hours='1', planned_tss='50')])
            rows, info = plan_build.build(t.paths, folder)
            ctl, atl = float(last['ctl_fitness']), float(last['atl_fatigue'])
            for _ in range(4):   # Thu 29 Jan - Sun 1 Feb
                ctl, atl, _ = load.step(ctl, atl, 0)
            self.assertAlmostEqual(info['start_ctl'], ctl, places=6)
            self.assertEqual(info['gap_days'], 4)
            ctl1, _, tsb1 = load.step(ctl, atl, 50)
            self.assertEqual((rows[0][7], rows[0][8]), (round(ctl1, 1), round(tsb1, 1)))

    def test_bad_sports_and_working_values_are_reported(self):
        with TempRoot(CONFIG) as t:
            service.ingest(t.paths, t.write('a.json', bundle([activity(avg_hr=150)])))
            analyse.run_analysis(t.paths, date(2026, 2, 1))
            folder = self.plan_folder(t, {'start': '2026-02-02', 'sport': 'kayak', 'working': {'run_threshold_pace': 'x'}},
                                      [dict(week='1', phase='B', day='Tue', session='S', hours='1', planned_tss='50')])
            with self.assertRaises(DataError) as e:
                plan_build.build(t.paths, folder)
            self.assertIn('sport: expected one of', ' '.join(e.exception.details))
            self.assertIn('working.run_threshold_pace', ' '.join(e.exception.details))
        with self.assertRaisesRegex(DataError, 'line 2: sport must be one of'):
            projection.parse_sessions([dict(week='1', day='Tue', session='S', hours='1', planned_tss='5', sport='kayak')])

    def test_an_older_plan_still_reads(self):
        with TempRoot(CONFIG) as t:
            folder = os.path.join(t.paths.plans, 'p')
            os.makedirs(folder)
            files.write_json(os.path.join(folder, 'plan.json'), {'start': '2026-02-02', 'working_ftp': 255})
            cols = projection.COLUMNS[:-1]   # no sport column: written before Dashboard 1.9
            files.write_csv(os.path.join(folder, 'plan_schedule.csv'), cols,
                            [[1, 'Base', '2026-02-02', 'Mon', 'Z2', 1, 50, 40.0, 0.0]])
            _, info = dash_build.read_plan(folder, date(2026, 2, 3), 80)
            self.assertEqual((info['working_ftp'], info['working']), (255, {'ftp_w': 255}))


# ---------------------------------------------------------------- display units
class DisplayUnits(unittest.TestCase):
    def test_moving_time_is_reported_for_pace_and_older_runs_still_open(self):
        with TempRoot(CONFIG) as t:
            service.ingest(t.paths, t.write('a.json', bundle([activity(sport='run', distance_m=10000, duration_s=3300,
                                                                       moving_s=3000, avg_hr=150)])))
            out, _ = analyse.run_analysis(t.paths, date(2026, 2, 1))
            [row] = files.read_csv(os.path.join(out, 'recent_activities.csv'))
            self.assertEqual((row['hours'], row['moving_hours']), ('0.92', '0.833'))   # pace 5:00/km in motion
            rows = files.read_csv(os.path.join(out, 'recent_activities.csv'))   # as written before Analysis 3.9
            cols = [c for c in rows[0] if c != 'moving_hours']
            files.write_csv(os.path.join(out, 'recent_activities.csv'), cols, [[r[c] for c in cols] for r in rows])
            self.assertTrue(os.path.exists(dash_build.build(t.paths, out)))

    def test_the_settings_cover_distance_elevation_and_paces(self):
        page = page_source.template()
        for setting in ('distance:', 'elevation:', 'run_pace:', 'swim_pace:', "'All imperial'", 'id="sec-units"'):
            self.assertIn(setting, page)
        # the pace unit is written once, in the conversion; nowhere else hard-codes it
        self.assertEqual(len(re.findall(r"[`'\"]/km[`'\"]", page)), 1)
