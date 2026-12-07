"""Dated thresholds (each session scored with the values in force on its day) and the versioned run format
(ADR 0009)."""
import os, unittest
from datetime import date

from tests.helpers import CONFIG, TempRoot, activity, bundle
from trainingload.analysis import compute, runs
from trainingload.dashboard import build as dashboard
from trainingload.domain import thresholds as thr
from trainingload.ingestion import service
from trainingload.platform import config, files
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

    def test_estimates_only_when_asked_and_only_where_nothing_better_applies(self):
        rides = [(D(2025, 3, 5), 300), (D(2025, 5, 20), 280)]
        snaps = [snap('2025-09-01', 'e1', ftp_w=270)]
        off = thr.build(snaps, {}, D(2025, 12, 1), rides)
        self.assertEqual(off['ftp_w'].on(D(2025, 4, 1))[:2], (270, 'backfill'))
        on = thr.build(snaps, {'estimate': ['ftp_w']}, D(2025, 12, 1), rides)
        self.assertEqual(on['ftp_w'].on(D(2025, 4, 1))[:2], (285, 'estimate'))   # 95% of 300
        self.assertEqual(on['ftp_w'].on(D(2025, 10, 1))[:2], (270, 'source'))     # a source value wins once in force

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
        problems = config.validate(bad)
        self.assertTrue(any('history[0]' in p for p in problems))
        self.assertTrue(any('thresholds.estimate' in p for p in problems))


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


if __name__ == '__main__':
    unittest.main()
