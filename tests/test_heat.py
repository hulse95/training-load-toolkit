"""What heat costs, measured from the athlete's own sessions (ADR 0089)."""
import csv, math, os, random, unittest
from datetime import date, datetime, timedelta

from tests.helpers import CONFIG, TempRoot, activity, bundle
from trainingload.cli import analyse
from trainingload.domain import heat
from trainingload.ingestion import service


def sessions(cost, n=120, noise=0.02, tie=False):
    """n sessions, one each third day, fitness rising, `cost` % lost per degree above 18; tie: the hot ones are long too, and long ones cost."""
    r, out = random.Random(4), []
    for i in range(n):
        c = 5 + 25 * r.random()
        h = 1.5 + (4 if tie and c > 18 else 0) + r.random()
        v = (1.4 + 0.3 * i / n) * math.exp(-cost / 100 * max(0, c - 18) - (0.06 * math.log(h) if tie else 0) + r.gauss(0, noise))
        out.append((i * 3, v, c, h))
    return out


class Fit(unittest.TestCase):
    def test_the_cost_is_found_while_fitness_changes(self):
        got = heat.fit(sessions(0.6))
        self.assertAlmostEqual(got['pct_per_c'], 0.6, delta=2.5 * got['error'])
        self.assertLess(got['error'], 0.15)
        self.assertGreaterEqual(got['hot'], heat.HOT_LEAST)

    def test_long_hot_days_are_not_taken_for_heat(self):
        self.assertIsNone(heat.fit(sessions(0, tie=True)))
        self.assertAlmostEqual(heat.fit(sessions(0.6, tie=True, noise=0.01))['pct_per_c'], 0.6, delta=0.2)

    def test_nothing_is_said_without_enough_to_go_on(self):
        self.assertIsNone(heat.fit([]))
        self.assertIsNone(heat.fit(sessions(0)))                                        # no cost
        self.assertIsNone(heat.fit(sessions(-0.6)))                                     # better in the heat: something else
        self.assertIsNone(heat.fit(sessions(5)))                                        # more than heat can do
        self.assertIsNone(heat.fit(sessions(0.6, n=30)))                                # too few warm ones
        self.assertIsNone(heat.fit([(d, v, 15, h) for d, v, _, h in sessions(0.6)]))    # never warm
        self.assertIsNotNone(heat.fit([(d, v, c, 2.0) for d, v, c, _ in sessions(0.6)]))   # all as long as each other

    def test_adjusting_leaves_a_cool_day_alone(self):
        e = dict(pct_per_c=0.6)
        self.assertEqual(heat.adjusted(1.5, 18, e), 1.5)
        self.assertAlmostEqual(heat.adjusted(1.5, 28, e), 1.5 * math.exp(0.06))


class Analysis(unittest.TestCase):
    def run_it(self, cost, indoor=False):
        acts = []
        for i, (day, v, c, h) in enumerate(sessions(cost)):
            at = datetime(2025, 1, 6, 7) + timedelta(days=day)
            acts.append(activity(f'garmin:{i + 1}', str(at), sport='virtual_ride' if indoor else 'ride', hours=h, avg_hr=140, np_w=round(140 * v, 1),
                                 avg_power_w=round(140 * v), **({} if i == 0 else dict(avg_temp_c=round(c, 1)))))
        with TempRoot(dict(CONFIG, baseline_window=dict(name='Base', start='2025-01-05', end='2025-12-30'))) as t:
            service.ingest(t.paths, t.write('a.json', bundle(acts)))
            out, res = analyse.run_analysis(t.paths, date(2026, 1, 5))
            with open(os.path.join(out, 'ef.csv')) as f:
                return res.metrics['ef']['bike'], list(csv.DictReader(f))

    def test_the_run_has_the_cost_and_each_session_in_the_cool(self):
        ef, rows = self.run_it(0.6)
        self.assertAlmostEqual(ef['heat']['pct_per_c'], 0.6, delta=0.25)
        self.assertGreater(ef['heat']['baseline_median'], ef['baseline_median'])
        self.assertEqual((rows[0]['avg_temp_c'], rows[0]['ef_cool']), ('', ''))         # no temperature: as measured
        for r in rows[1:]:
            (self.assertGreater if float(r['avg_temp_c']) > 18.5 else self.assertGreaterEqual)(float(r['ef_cool']), float(r['ef']))

    def test_no_cost_and_indoor_rides_are_left_as_measured(self):
        for ef, rows in (self.run_it(0), self.run_it(0.6, indoor=True)):
            self.assertIsNone(ef['heat'])
            self.assertEqual({r['ef_cool'] for r in rows}, {''})


if __name__ == '__main__':
    unittest.main()
