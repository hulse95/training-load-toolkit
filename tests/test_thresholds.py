"""Dated thresholds (each session scored with the values in force on its day) and the versioned run format
(ADR 0009)."""
import os, unittest
from datetime import date, timedelta

from tests.helpers import CONFIG, TempRoot, activity, bundle
from trainingload.analysis import compute, runs
from trainingload.dashboard import build as dashboard
from trainingload.domain import thresholds, thresholds as thr
from trainingload.ingestion import service
from trainingload.athlete import config, config_checks, events as events_mod
from trainingload.platform import files
from trainingload.platform.errors import DataError
from trainingload.store import master

D = date


def snap(seen, eid, **v):
    return dict(v, observed_at=f'{seen}T08:00:00Z', pulled_at=f'{seen}T08:00:00Z', extract_id=eid, source='garmin')


class Series(unittest.TestCase):
    def test_source_snapshots_take_effect_from_their_date_and_backfill_before(self):
        s = thr.build([snap('2025-06-01', 'e1', ftp_w=240, lthr=165, resting_hr=48),
                       snap('2026-01-10', 'e2', ftp_w=260, ftp_date='2026-01-03', lthr=168, resting_hr=46)],
                      {}, D(2026, 6, 1))
        self.assertEqual(s['ftp_w'].on(D(2025, 1, 1))[:2], (240, 'backfill'))
        self.assertEqual(s['ftp_w'].on(D(2025, 6, 1))[:2], (240, 'source'))
        self.assertEqual(s['ftp_w'].on(D(2026, 1, 3))[:2], (260, 'source'))   # its own ftp_date, not when it was seen
        self.assertEqual(s['lthr'].on(D(2026, 1, 9))[:2], (165, 'source'))     # LTHR has no date: from when it was seen
        self.assertEqual(s['lthr'].on(D(2026, 1, 10))[:2], (168, 'source'))

    def test_config_history_beats_fixed_beats_sources(self):
        s = thr.build([snap('2025-06-01', 'e1', ftp_w=240, lthr=165, resting_hr=48)],
                      {'ftp_override_w': 250, 'history': [{'from': '2026-01-01', 'ftp_w': 270, 'lthr': 170}],
                       'ftp_history': [{'from': '2024-01-01', 'ftp_w': 230}]}, D(2026, 6, 1))
        self.assertEqual(s['ftp_w'].on(D(2023, 1, 1))[:2], (250, 'config'))   # fixed covers days history doesn't
        self.assertEqual(s['ftp_w'].on(D(2024, 6, 1))[:2], (230, 'config'))   # the older ftp_history list still works
        self.assertEqual(s['ftp_w'].on(D(2026, 2, 1))[:2], (270, 'config'))
        self.assertEqual(s['lthr'].on(D(2025, 7, 1))[:2], (165, 'source'))
        self.assertEqual(s['lthr'].on(D(2026, 2, 1))[:2], (170, 'config'))

    def test_snapshots_seen_after_as_of_are_ignored_unless_there_is_nothing_else(self):
        snaps = [snap('2025-01-01', 'e1', ftp_w=240), snap('2026-01-01', 'e2', ftp_w=260)]
        self.assertEqual(thr.build(snaps, {}, D(2025, 6, 1))['ftp_w'].on(D(2025, 6, 1))[0], 240)
        self.assertEqual(thr.build(snaps[1:], {}, D(2025, 6, 1))['ftp_w'].on(D(2025, 6, 1))[0], 260)

    def test_estimates_only_when_asked_and_then_ahead_of_sources(self):
        rides = [(D(2025, 3, 5), 300), (D(2025, 5, 20), 280)]
        snaps = [snap('2025-09-01', 'e1', ftp_w=270)]
        off = thr.build(snaps, {}, D(2025, 12, 1), rides)
        self.assertEqual(off['ftp_w'].on(D(2025, 4, 1))[:2], (270, 'backfill'))
        on = thr.build(snaps, {'estimate': ['ftp_w']}, D(2025, 12, 1), rides)
        self.assertEqual(on['ftp_w'].on(D(2025, 4, 1))[:2], (285, 'estimate'))   # 95% of 300
        # switched on, the estimate wins over a source value in force (it stays in force after its window)
        self.assertEqual(on['ftp_w'].on(D(2025, 10, 1))[:2], (266, 'estimate'))   # 95% of 280
        # before any dated value, the earliest known is back-filled: here the first estimate
        self.assertEqual(on['ftp_w'].on(D(2025, 3, 1))[:2], (285, 'backfill'))

    def test_run_ftp_estimate_uses_runs_and_its_own_window(self):
        runs_ = [(D(2025, 3, 5), 400), (D(2025, 6, 20), 380)]
        snaps = [snap('2025-02-01', 'e1', run_ftp_w=330)]
        on = thr.build(snaps, {'estimate': ['run_ftp_w']}, D(2025, 12, 1), runs=runs_)
        self.assertEqual(on['run_ftp_w'].on(D(2025, 2, 15))[:2], (330, 'source'))      # no effort yet
        self.assertEqual(on['run_ftp_w'].on(D(2025, 7, 7))[:2], (380, 'estimate'))     # 95% of 400: within 150 days
        self.assertEqual(on['run_ftp_w'].on(D(2025, 8, 4))[:2], (361, 'estimate'))     # 95% of 380: 400 aged out
        self.assertEqual(on['ftp_w'].on(D(2025, 8, 4))[0], None)                         # rides untouched
        short = thr.build(snaps, {'estimate': ['run_ftp_w'], 'estimate_window_days': {'run_ftp_w': 90}},
                          D(2025, 12, 1), runs=runs_)
        self.assertEqual(short['run_ftp_w'].on(D(2025, 6, 9))[:2], (380, 'estimate'))  # 400 aged out: last kept
        off = thr.build(snaps, {}, D(2025, 12, 1), runs=runs_)
        self.assertEqual(off['run_ftp_w'].on(D(2025, 8, 4))[:2], (330, 'source'))

    def test_critical_power_fits_the_bests_of_2_to_15_minutes(self):
        cp, wp = 350, 15000   # an athlete on the model: P(t) = CP + W'/t
        curve = {t: cp + wp / t for t in thr.CP_DURATIONS}
        got = thr.fit_cp(curve)
        self.assertAlmostEqual(got[0], cp, places=6)
        self.assertAlmostEqual(got[1], wp, places=3)
        # bests spread over several runs: the envelope is fitted
        runs_ = [(D(2025, 5, 5), {'120': 475, '900': 366.7}), (D(2025, 5, 20), {'300': 400, '600': 375}),
                 (D(2025, 5, 20), {'300': 300})]   # two on one day
        e = thr.estimate_ftp(runs_, D(2025, 6, 2), 150, 'cp')
        self.assertEqual((e[-1].value, e[-1].ref), (350, 'critical power from 2-15 min bests, 150 days'))

    def test_critical_power_rejects_all_out_short_bests_fitted_with_an_easier_long_one(self):
        self.assertIsNone(thr.fit_cp({900: 380}))                                  # one duration
        self.assertIsNone(thr.fit_cp({600: 390, 900: 380, 1200: 370}))             # nothing short
        self.assertIsNone(thr.fit_cp({120: 300, 300: 330, 600: 360, 900: 380}))    # short bests easier: W' < 0
        self.assertIsNone(thr.fit_cp({120: 520, 300: 490, 600: 470, 900: 390}))    # 15 min easy: W' too large
        e = thr.estimate_ftp([(D(2025, 5, 5), {'120': 300, '300': 330, '600': 360, '1200': 380})], D(2025, 5, 12), 150, 'cp')
        self.assertEqual(e[-1].value, 361)                                          # 95% of 380
        self.assertIn('too few all-out efforts', e[-1].ref)

    def test_a_15_to_60_minute_effort_counts_as_its_20_minute_equivalent(self):
        k = 0.06 / 1.06
        self.assertAlmostEqual(thr.equiv_20min({1200: 400}), 400)
        self.assertAlmostEqual(thr.equiv_20min({900: 400}), 400 * 0.75 ** k)          # shorter: scaled down
        self.assertAlmostEqual(thr.equiv_20min({3600: 360, 1200: 300}), 360 * 3 ** k)  # longer: scaled up
        self.assertIsNone(thr.equiv_20min({600: 450}))                                  # too short to count

    def test_calibration_an_all_out_5km_lands_near_the_rules_for_a_20_minute_test(self):
        # a synthetic athlete: an all-out 5 km (18:45 at 363 W average, fading through the race) and an easier
        # 20 minutes a month later. 95% of the race's power (close to 20 minutes) is 345 W; an hour-based FTP set
        # after it is 338 W
        race = {'120': 398.4, '300': 391.1, '600': 375.8, '900': 375.4}
        easier = {'120': 376.0, '300': 344.0, '600': 328.0, '900': 316.0, '1200': 310.6}
        e = thr.estimate_ftp([(D(2026, 7, 18), race), (D(2026, 8, 18), easier)], D(2026, 9, 7), 150, 'riegel')
        self.assertLess(abs(e[-1].value - 345) / 345, 0.03, e[-1])
        self.assertLess(abs(e[-1].value - 338) / 338, 0.05, e[-1])
        # a critical-power fit mixing the race's short bests with an easier 15 minutes is rejected (it read far low)
        self.assertIsNone(thr.fit_cp({120: 398.4, 300: 391.1, 600: 375.8, 900: 300.0}))

    def test_run_ftp_uses_the_20_minute_equivalent_by_default(self):
        runs_ = [(D(2025, 5, 5), {'120': 470, '900': 400})]
        snaps = [snap('2025-02-01', 'e1', run_ftp_w=330)]
        on = thr.build(snaps, {'estimate': ['run_ftp_w']}, D(2025, 6, 1), runs=runs_)
        self.assertEqual(on['run_ftp_w'].on(D(2025, 5, 12))[0], round(0.95 * 400 * 0.75 ** (0.06 / 1.06)))
        cp = {str(t): 350 + 15000 / t for t in thr.CP_DURATIONS}
        on = thr.build(snaps, {'estimate': ['run_ftp_w'], 'estimate_method': {'run_ftp_w': 'cp'}}, D(2025, 6, 1),
                       runs=[(D(2025, 5, 5), cp)])
        self.assertEqual(on['run_ftp_w'].on(D(2025, 5, 12))[0], 350)

    def test_heart_rate_check_reads_power_at_lthr_from_steady_runs(self):
        day = D(2026, 3, 1)
        runs_ = [(day - timedelta(days=i), 200 + 3 * (hr - 140), None, hr, 2400) for i, hr in enumerate((140, 145, 150, 155))]
        ck = thr.hr_check(runs_, 176, day)
        self.assertEqual((ck['value'], ck['runs'], ck['r2'], ck['spread_bpm']), (308, 4, 1.0, 15))
        # intervals (NP far above average), short runs and old runs don't count
        noisy = runs_[:3] + [(day, 300, 360, 170, 2400), (day, 300, None, 170, 600), (day - timedelta(days=200), 300, None, 170, 2400)]
        self.assertIsNone(thr.hr_check(noisy, 176, day)['value'])
        self.assertIn('3 steady runs', thr.hr_check(noisy, 176, day)['why'])
        flat = [(day - timedelta(days=i), 250, None, 150 + i % 2, 2400) for i in range(5)]
        self.assertIn('span only', thr.hr_check(flat, 176, day)['why'])

    def test_resting_hr_estimate_is_a_rolling_median(self):
        daily = [(D(2026, 1, i), 50 + (i % 3)) for i in range(1, 29)]
        e = thr.estimate_resting_hr(daily, D(2026, 2, 2))
        self.assertEqual((e[-1].start, e[-1].value), (D(2026, 2, 2), 51))
        self.assertEqual(thr.estimate_resting_hr(daily[:5], D(2026, 2, 2)), [])   # too few days

    def test_repeated_values_collapse(self):
        s = thr.build([snap(f'2026-0{m}-01', f'e{m}', lthr=170) for m in range(1, 6)], {}, D(2026, 6, 1))
        self.assertEqual(len([e for e in s['lthr'].entries() if e[2] == 'source']), 1)

    def test_config_validation(self):
        bad = dict(config.DEFAULTS, **{k: v for k, v in CONFIG.items()})
        bad['thresholds'] = {'history': [{'from': '2024-01-01'}], 'estimate': ['lthr']}
        problems = config_checks.validate(bad)
        self.assertTrue(any('history[0]' in p for p in problems))
        self.assertTrue(any('thresholds.estimate' in p for p in problems))
        for odd in ([['ftp_w']], [{'ftp_w': 1}]):   # a list or an object inside the list: reported, not a crash
            problems = config_checks.validate(dict(bad, thresholds={'estimate': odd}))
            self.assertTrue(any('thresholds.estimate: expected a list' in p for p in problems))


class ScoringUsesTheDay(unittest.TestCase):
    def test_an_old_ride_is_scored_with_the_ftp_of_its_day(self):
        cfg = dict(CONFIG, thresholds={'lthr': 170, 'resting_hr': 45, 'ftp_override_w': None,
                                       'history': [{'from': '2025-01-01', 'ftp_w': 200}, {'from': '2026-01-01', 'ftp_w': 250}]})
        acts = [activity('garmin:1', '2025-06-01 07:00:00', np_w=200), activity('garmin:2', '2026-03-01 07:00:00', np_w=200)]
        m, _ = master.merge(master.Master(), bundle(acts), 'e1', '2026-03-02T08:00:00Z')
        res = compute.analyse(m, cfg, D(2026, 3, 2))
        tss = {r['a']['uid']: round(r['tss']) for r in res.rows}
        self.assertEqual(tss, {'garmin:1': 100, 'garmin:2': 64})   # IF 1.0 then 0.8, one hour each
        self.assertEqual(res.metrics['thresholds']['scored_with']['ftp_w'], {'config': 2})


    def test_a_run_ftp_estimate_scores_runs_and_is_shown_beside_the_source(self):
        cfg = dict(CONFIG, thresholds={'lthr': 170, 'resting_hr': 45, 'ftp_override_w': None, 'estimate': ['run_ftp_w']})
        acts = [activity('garmin:1', '2026-01-10 07:00:00', sport='run', np_w=380, mean_max_power={'1200': 400}),
                activity('garmin:2', '2026-03-01 07:00:00', sport='run', np_w=380)]
        b = bundle(acts, thresholds=dict(lthr=170, resting_hr=45, run_ftp_w=330))
        m, _ = master.merge(master.Master(), b, 'e1', '2025-12-01T08:00:00Z')
        res = compute.analyse(m, cfg, D(2026, 3, 2))
        tss = {r['a']['uid']: round(r['tss']) for r in res.rows}
        self.assertEqual(tss['garmin:2'], 100)   # NP 380 against 95% of the 400 W 20-minute best: IF 1.0
        th = res.metrics['thresholds']
        self.assertEqual((th['run_ftp_w'], th['sources']['run_ftp_w']), (380, 'estimate'))
        c = th['compared']['run_ftp_w']
        self.assertEqual({k: c[k] for k in ('estimate', 'estimate_rule', 'source_value', 'source', 'uncertain')},
                         dict(estimate=380, estimate_rule='95% of best 20-min equivalent (15-60 min efforts, Riegel), 150 days',
                              source_value=330, source='garmin', uncertain=False))
        self.assertIsNone(c['hr_check']['value'])
        self.assertEqual(th['scored_with']['run_ftp_w'], {'backfill': 1, 'estimate': 1})   # the first run predates both


    def test_compare_shows_an_estimate_beside_the_source_without_scoring_with_it(self):
        cfg = dict(CONFIG, thresholds={'lthr': 170, 'resting_hr': 45, 'ftp_override_w': None, 'compare': ['run_ftp_w']})
        acts = [activity('garmin:1', '2026-01-10 07:00:00', sport='run', np_w=380, mean_max_power={'1200': 400}),
                activity('garmin:2', '2026-03-01 07:00:00', sport='run', np_w=380, hours=0.6)]
        b = bundle(acts, thresholds=dict(lthr=170, resting_hr=45, run_ftp_w=330))
        m, _ = master.merge(master.Master(), b, 'e1', '2025-12-01T08:00:00Z')
        res = compute.analyse(m, cfg, D(2026, 3, 2))
        th = res.metrics['thresholds']
        self.assertEqual((th['run_ftp_w'], th['sources']['run_ftp_w']), (330, 'garmin'))   # scored with the source
        self.assertEqual(th['scored_with']['run_ftp_w'], {'backfill': 1, 'source': 1})
        c = th['compared']['run_ftp_w']
        self.assertEqual((c['estimate'], c['in_use'], c['source_value']), (380, False, 330))
        # 36 minutes at NP 380 is IF 1.0 against 380: nothing flagged
        self.assertIsNone(c['likely_low'])
        note = dashboard.estimate_note(c)
        self.assertTrue(note.startswith('Garmin 330 W · own estimate 380 W'), note)
        both = config_checks.validate(dict(cfg, thresholds=dict(cfg['thresholds'], estimate=['run_ftp_w'])))
        self.assertTrue(any('also in thresholds.estimate' in x for x in both), both)

    def test_an_estimate_beaten_by_a_long_session_is_flagged_likely_too_low(self):
        low = thr.likely_low(370, [(D(2026, 12, 4), 392, 1860), (D(2026, 12, 1), 500, 600), (D(2026, 9, 1), 450, 3600)],
                             D(2026, 12, 8), thr.LOW_WINDOW_DAYS)
        self.assertEqual(low, dict(sessions=1, highest_if=1.06, latest='2026-12-04'))   # short and old ones ignored
        self.assertIsNone(thr.likely_low(380, [(D(2026, 12, 4), 392, 1860)], D(2026, 12, 8), thr.LOW_WINDOW_DAYS))
        text = thr.check_text(dict(likely_low=low))
        self.assertIn('likely too low: 1 session of 30 min or more scored up to IF 1.06', text)


class IndoorAndOutdoor(unittest.TestCase):
    """ADR 0039: an FTP estimate names the ride it rests on, indoors or outdoors."""
    def _ftp(self, acts, as_of=D(2026, 3, 31), calendar=()):   # noqa: B008 - a date never changes
        cfg = dict(CONFIG, thresholds={'lthr': 170, 'resting_hr': 45, 'ftp_override_w': None, 'estimate': ['ftp_w']},
                   calendar=list(calendar))
        m, _ = master.merge(master.Master(), bundle(acts), 'e1', '2026-03-01T08:00:00Z')
        return compute.analyse(m, cfg, as_of).metrics['thresholds']['compared']['ftp_w']

    def _ride(self, n, day, sport, best20, hr_close=150):
        return activity(f'garmin:{n}', f'{day} 07:00:00', sport=sport, hours=0.5, np_w=200, hr_close_10min=hr_close,
                        mean_max_power={'1200': best20})

    def test_the_estimate_names_its_ride(self):
        c = self._ftp([self._ride(1, '2026-03-02', 'ride', 260), self._ride(2, '2026-03-05', 'virtual_ride', 280)])
        self.assertEqual((c['estimate'], c['effort']), (266, dict(date='2026-03-05', setting='indoor')))
        self.assertNotIn('settings_apart', c)                      # neither was all-out
        self.assertIn('from an indoor ride on 2026-03-05', dashboard.estimate_note(c))
        c = self._ftp([self._ride(1, '2026-03-02', 'ride', 290), self._ride(2, '2026-03-05', 'virtual_ride', 280)])
        self.assertEqual(c['effort'], dict(date='2026-03-02', setting='outdoor'))

    def test_a_later_stronger_ride_is_not_named_before_it_counts(self):
        c = self._ftp([self._ride(1, '2026-03-02', 'ride', 260), self._ride(2, '2026-03-31', 'virtual_ride', 300)])
        self.assertEqual((c['estimate'], c['effort']['date']), (247, '2026-03-02'))   # Tuesday's ride counts from Monday

    def test_all_out_efforts_that_differ_by_setting_are_reported(self):
        c = self._ftp([self._ride(1, '2026-03-02', 'ride', 300, 172), self._ride(2, '2026-03-05', 'virtual_ride', 260, 172)])
        self.assertEqual(c['settings_apart'], dict(indoor=dict(ftp=247, date='2026-03-05'), outdoor=dict(ftp=285, date='2026-03-02')))
        self.assertIn('indoor implies 247 W (2026-03-05), outdoor implies 285 W', thr.check_text(c))
        c = self._ftp([self._ride(1, '2026-03-02', 'ride', 300, 172), self._ride(2, '2026-03-05', 'virtual_ride', 290, 172)])
        self.assertNotIn('settings_apart', c)                      # within 8%

    def test_fitness_lost_over_a_break_is_not_a_difference_between_settings(self):
        flu = dict({c: '' for c in events_mod.COLUMNS}, id='ev-1', name='Flu', start='2026-02-01', end='2026-02-21', type='illness')
        acts = [self._ride(1, '2026-01-20', 'ride', 300, 172), self._ride(2, '2026-03-05', 'virtual_ride', 260, 172)]
        self.assertIn('settings_apart', self._ftp(acts))
        c = self._ftp(acts, calendar=[flu])
        self.assertEqual((c['estimate'], c['effort']['setting']), (247, 'indoor'))
        self.assertNotIn('settings_apart', c)

    def test_of_two_rides_rounding_to_the_same_ftp_the_stronger_is_named(self):
        c = self._ftp([self._ride(1, '2026-03-02', 'ride', 260.4), self._ride(2, '2026-03-05', 'virtual_ride', 259.6)])
        self.assertEqual((c['estimate'], c['effort']), (247, dict(date='2026-03-02', setting='outdoor')))

    def test_a_ride_that_left_the_window_is_not_named(self):
        c = self._ftp([self._ride(1, '2025-11-10', 'ride', 280), self._ride(2, '2026-01-12', 'virtual_ride', 280)])
        self.assertEqual((c['estimate'], c['effort']), (266, dict(date='2026-01-12', setting='indoor')))


class AfterABreak(unittest.TestCase):
    """ADR 0027: an FTP estimate restarts after a long illness, injury or medical event, and the FTP in force is
    flagged when an all-out effort implies a lower one."""
    BREAK = [dict(start=D(2026, 10, 5), end=D(2026, 11, 6), name='Illness')]

    def test_the_estimate_from_before_a_break_is_held_until_an_all_out_effort_restarts_it(self):
        before = (D(2026, 9, 22), {'1200': 300}, True)
        easy = (D(2026, 11, 10), {'1200': 230}, False)          # a ride after the break, not all-out
        held = thr.estimate_ftp([before, easy], D(2026, 11, 16), 90, '20min', self.BREAK)
        self.assertEqual(held[-1].value, 285)                  # 95% of 300, from before the break
        self.assertLess(held[-1].start, D(2026, 11, 7))
        test = (D(2026, 11, 12), {'1200': 260}, True)          # an all-out effort after it
        e = thr.estimate_ftp([before, easy, test], D(2026, 11, 16), 90, '20min', self.BREAK)
        self.assertEqual((e[-1].start, e[-1].value), (D(2026, 11, 16), 247))   # only efforts since the break
        self.assertIn('since Illness ended 2026-11-06', e[-1].ref)
        self.assertEqual([x.value for x in thr.estimate_ftp([before, easy], D(2026, 11, 16), 90)][-1], 285)  # no break

    def _run(self, hr_close, events=(), as_of=D(2026, 11, 16)):   # noqa: B008 - a date never changes
        cfg = dict(CONFIG, thresholds={'lthr': 170, 'resting_hr': 45, 'ftp_override_w': None, 'compare': ['run_ftp_w']},
                   calendar=list(events))
        acts = [activity('garmin:1', '2026-08-01 07:00:00', sport='run', np_w=410, hours=0.35, hr_close_10min=178,
                         mean_max_power={'900': 440, '1200': 432}),
                activity('garmin:2', '2026-11-14 08:00:00', sport='run', np_w=388, hours=0.35, hr_close_10min=hr_close,
                         mean_max_power={'900': 390, '1200': 385})]
        b = bundle(acts, thresholds=dict(lthr=170, resting_hr=45, run_ftp_w=400, run_lthr=175))
        m, _ = master.merge(master.Master(), b, 'e1', '2026-08-02T08:00:00Z')
        return compute.analyse(m, cfg, as_of).metrics['thresholds']

    def test_an_all_out_effort_flags_the_ftp_in_force_as_likely_too_high(self):
        th = self._run(176.5)
        self.assertEqual(th['likely_high'], {'run_ftp_w': dict(value=400, date='2026-11-14', minutes=21,
                                                               **{'if': 0.97}, suggest=366)})
        self.assertIn('run FTP 400 W is likely too high', thr.high_text('run_ftp_w', th['likely_high']['run_ftp_w']))
        self.assertEqual(self._run(165)['likely_high'], {})   # closed below LTHR: not all-out, nothing flagged

    def test_a_break_in_the_calendar_restarts_the_compared_estimate(self):
        illness = dict({c: '' for c in events_mod.COLUMNS}, id='ev-1', name='Illness', start='2026-10-05', end='2026-11-06', type='illness')
        self.assertEqual(self._run(176.5)['compared']['run_ftp_w']['estimate'], 411)    # August's best still counts
        c = self._run(176.5, [illness])['compared']['run_ftp_w']
        self.assertEqual(c['estimate'], 366)                                          # only the hard run
        self.assertNotIn('held', c)
        c = self._run(176.5, [illness], D(2026, 11, 14))['compared']['run_ftp_w']   # the Saturday itself
        self.assertEqual(c['held']['effort'], '2026-11-14')                          # restarts on Monday
        self.assertIn('restarts it from the next Monday', thr.check_text(c))
        c = self._run(160, [illness])['compared']['run_ftp_w']
        self.assertEqual((c['estimate'], c['held']), (411, dict(name='Illness', ended='2026-11-06')))
        self.assertIn('held from before Illness', thr.check_text(c))


class RunFormat(unittest.TestCase):
    def make_run(self):
        t = TempRoot(dict(CONFIG, thresholds={'lthr': 170, 'resting_hr': 45, 'ftp_override_w': 250}))
        t.__enter__()
        self.addCleanup(t.__exit__, None, None, None)
        service.ingest(t.paths, t.write('a.json', bundle([activity(np_w=200, avg_hr=140)])))
        from trainingload.cli import analyse
        out, _ = analyse.run_analysis(t.paths, D(2026, 2, 1))
        return t, out

    def test_new_runs_carry_the_format_and_pass_the_check(self):
        _, out = self.make_run()
        self.assertEqual(files.read_json(os.path.join(out, 'run_meta.json'))['run_format'], runs.RUN_FORMAT)
        self.assertEqual(runs.check(out), runs.RUN_FORMAT)

    def test_older_runs_without_the_newer_optional_column_still_read(self):
        _, out = self.make_run()
        p = os.path.join(out, 'recent_activities.csv')
        rows = files.read_csv(p)
        cols = [c for c in runs.COLUMNS['recent_activities.csv'] if c != 'source_ids']
        files.write_csv(p, cols, [[r[c] for c in cols] for r in rows])
        meta = files.read_json(os.path.join(out, 'run_meta.json'))
        del meta['run_format']
        files.write_json(os.path.join(out, 'run_meta.json'), meta)
        self.assertEqual(runs.check(out), 1)
        self.assertTrue(dashboard.read_run(out)['recent'])

    def test_a_broken_or_newer_run_is_a_clear_error_not_a_keyerror(self):
        _, out = self.make_run()
        files.write_csv(os.path.join(out, 'daily_load.csv'), ['date', 'tss'], [])
        with self.assertRaisesRegex(DataError, 'daily_load.csv lacks ctl_fitness.*tl analyse'):
            dashboard.read_run(out)
        _, out2 = self.make_run()
        meta = files.read_json(os.path.join(out2, 'run_meta.json'))
        files.write_json(os.path.join(out2, 'run_meta.json'), dict(meta, run_format=runs.RUN_FORMAT + 1))
        with self.assertRaisesRegex(DataError, 'newer toolkit'):
            runs.check(out2)
        os.remove(os.path.join(out2, 'metrics.json'))
        with self.assertRaisesRegex(DataError, 'missing metrics.json'):
            runs.check(out2)


def merged(*steps):
    """The master after merging (bundle, observed) in this order."""
    m = master.Master()
    for i, (b, seen) in enumerate(steps):
        m, _ = master.merge(m, b, f'e{i}', seen)
    return m


class Sources(unittest.TestCase):
    def test_swim_only_and_run_only_snapshots_are_kept(self):
        for f, v in (('swim_css', 100), ('run_ftp_w', 300), ('run_threshold_pace', 270), ('run_lthr', 170)):
            self.assertEqual(len(merged((bundle([], thresholds={f: v}), '2026-02-01')).thresholds), 1, f)
        self.assertEqual(len(merged((bundle([], thresholds={'weight_kg': 70}), '2026-02-01')).thresholds), 0)

    def test_a_less_trusted_source_does_not_override(self):
        snaps = [dict(source='strava', ftp_w=180, pulled_at='2026-01-01', observed_at='2026-01-01'),
                 dict(source='garmin', ftp_w=250, pulled_at='2026-01-10', observed_at='2026-01-10'),
                 dict(source='strava', ftp_w=180, pulled_at='2026-01-20', observed_at='2026-01-20')]
        on = lambda cfg, d: compute.thresholds(snaps, dict(CONFIG, **cfg), date(2026, 2, 1)).series['ftp_w'].on(d)[0]
        mine = {'source_priority': ['garmin', 'strava']}
        self.assertEqual((on(mine, date(2026, 1, 25)), on(mine, date(2026, 1, 5))), (250, 180))
        self.assertEqual(on({}, date(2026, 1, 25)), 180)   # no preference set: the latest, as before

    def test_a_test_that_confirms_the_old_value_ends_the_hold(self):
        E = lambda d: thresholds.Entry(d, 250, 'estimate', '20min')
        gap = [dict(start=date(2026, 1, 1), end=date(2026, 1, 31), name='Illness')]
        held = lambda *days: compute.compared(thresholds.Series('ftp_w', estimate=[E(d) for d in days]), date(2026, 2, 20), breaks=gap)
        self.assertIn('held', held(date(2025, 12, 1)))
        self.assertNotIn('held', held(date(2025, 12, 1), date(2026, 2, 10)))

    def test_a_pace_never_shows_sixty_seconds(self):
        self.assertEqual(thresholds.fmt('run_threshold_pace', 299.7), '5:00/km')


if __name__ == '__main__':
    unittest.main()
