"""Each interval of a planned workout found in its recording (ADR 0078), on synthetic recordings."""
import os, unittest
from datetime import date

from tests.helpers import CONFIG, TempRoot
from tests.test_zones import pull
from trainingload.analysis import runs
from trainingload.cli import analyse
from trainingload.domain import intervals
from trainingload.ingestion import samples, service
from trainingload.ops import queries
from trainingload.plan import workout
from trainingload.platform import files
from trainingload.platform.errors import ToolkitError

TEMPO = [(15, 'z2', ''), ('repeat', 3, [(10, (0.8, 0.9), ''), (2, 'z1', '')]), (10, 'z1', '')]   # 200-225 W on 250


def recording(*parts, hr=140):
    """[(watts, seconds)] -> channels."""
    w = [v for watts, n in parts for v in [watts] * n]
    return dict(time_s=list(range(len(w))), power_w=w, hr_bpm=[hr] * len(w))


def results(m):
    return [e['result'] for e in m['efforts']]


class Found(unittest.TestCase):
    def measure(self, *parts, steps=TEMPO):
        return intervals.measure('bike', steps, recording(*parts), 'power', 250)

    def test_each_effort_is_found_where_it_was_done(self):
        # a longer warm-up than planned, a stretched rest, and one effort too hard
        m = self.measure((150, 1300), (212, 600), (100, 260), (215, 600), (100, 90), (245, 600), (110, 300))
        for e, at in zip(m['efforts'], (1300, 2160, 2850)):
            self.assertAlmostEqual(e['at'], at, delta=6)
        self.assertEqual((results(m), m['clear']), (['on', 'on', 'over'], True))
        self.assertEqual([(e['lo'], e['hi'], e['seconds'], e['hr']) for e in m['efforts']], [(200, 225, 600, 140)] * 3)
        self.assertAlmostEqual(m['efforts'][0]['avg'], 212, delta=1)
        self.assertGreater(m['efforts'][0]['in_s'], 590)

    def test_easier_cut_short_and_left_out_are_told_apart(self):
        m = self.measure((150, 900), (185, 600), (100, 120), (212, 330), (100, 900))
        self.assertEqual(results(m), ['under', 'short', 'missed'])
        self.assertEqual((m['efforts'][2]['at'], m['efforts'][2]['avg'], m['efforts'][2]['in_s']), (None, None, 0))

    def test_one_cut_short_is_not_placed_over_the_one_before(self):
        for on in (330, 400, 480):
            m = self.measure((150, 900), (185, 600), (100, 120), (212, on), (100, 900))
            self.assertAlmostEqual(m['efforts'][0]['at'], 900, delta=6)
            self.assertAlmostEqual(m['efforts'][1]['at'], 1620, delta=6)

    def test_a_steady_ride_has_no_clear_intervals(self):
        self.assertFalse(self.measure((170, 4000))['clear'])

    def test_a_sprint_does_not_draw_an_effort_to_it(self):
        m = self.measure((150, 900), (212, 600), (100, 120), (212, 600), (100, 120), (212, 600), (100, 60), (900, 60), (100, 300))
        self.assertAlmostEqual(m['efforts'][2]['at'], 2340, delta=6)
        self.assertEqual(results(m), ['on'] * 3)

    def test_more_than_planned_are_found_wherever_they_were(self):
        warm, on, rest, cool = (150, 900), (212, 600), (100, 120), (100, 600)
        before = self.measure((170, 600), (240, 600), rest, on, rest, on, rest, on, cool)          # straight from the warm-up
        self.assertEqual((before['extra'], len(before['efforts']), results(before)), (1, 4, ['over', 'on', 'on', 'on']))
        self.assertAlmostEqual(before['efforts'][0]['at'], 600, delta=6)
        two = self.measure(warm, on, rest, on, rest, on, rest, (205, 600), rest, (205, 600), cool)
        self.assertEqual((two['extra'], len(two['efforts'])), (2, 5))
        starts = [e['at'] for e in two['efforts']]
        self.assertEqual(starts, sorted(starts))
        early = self.measure((170, 600), (240, 600), rest, (240, 600), rest, (240, 600), rest, on, rest, on, cool)
        early2 = self.measure((170, 600), on, rest, on, rest, (240, 600), rest, (240, 600), rest, (240, 600), cool)
        self.assertEqual((early['extra'], early2['extra']), (2, 2))
        short = [(15, 'z2', ''), ('repeat', 4, [(1, 'z5', ''), (1, 'z1', '')]), (10, 'z1', '')]
        middle = self.measure(warm, (290, 60), (100, 60), (290, 60), (100, 60), (268, 60), (100, 60), (290, 60), (100, 60), (290, 60), cool,
                              steps=short)
        self.assertEqual((middle['extra'], len(middle['efforts'])), (1, 5))

    def test_what_is_not_one_more_is_not_counted(self):
        warm, on, rest, cool = (150, 900), (212, 600), (100, 120), (100, 600)
        planned = warm, on, rest, on, rest, on
        for name, after in dict(half_of_one=(rest, (212, 300), cool), hard_but_cut_short=(rest, (250, 400), cool), too_easy=(rest, (180, 600), cool), much_later=((100, 1500), on, cool),
                                nothing=(cool,)).items():
            self.assertEqual(self.measure(*planned, *after)['extra'], 0, name)
        self.assertEqual(self.measure(warm, on, rest, on, cool)['extra'], 0)                       # one left out
        unclear = self.measure((206, 1500), (212, 600), (200, 120), (212, 600), (200, 120), (212, 600), (120, 120), (196, 600), (120, 900))
        self.assertEqual((unclear['clear'], unclear['extra']), (False, 0))
        long = [(15, 'z2', ''), ('repeat', 4, [(1, 'z5', ''), (1, 'z1', '')]), (10, 'z1', '')]    # each ran three minutes, not one
        self.assertEqual(self.measure(warm, *[(290, 180), (100, 60)] * 4, cool, steps=long)['extra'], 0)

    def test_nothing_to_find_or_to_find_it_in(self):
        self.assertIsNone(self.measure((150, 3600), steps=[(60, 'z2', '')]))
        self.assertIsNone(self.measure((212, 300)))                                          # shorter than one effort
        self.assertIsNone(intervals.measure('bike', TEMPO, dict(time_s=[0, 1], hr_bpm=[1, 1]), 'power', 250))

    def test_a_percent_of_ftp_is_a_zone_by_heart_rate(self):
        by_power, by_hr = intervals.efforts('bike', TEMPO, 'power'), intervals.efforts('bike', TEMPO, 'hr')
        self.assertEqual((by_power[0]['lo'], by_power[0]['hi'], by_power[0]['rest']), (0.8, 0.9, 120))
        self.assertNotEqual(by_hr[0]['lo'], 0.8)
        self.assertEqual(len(by_hr), 3)

    def test_a_run_is_measured_by_its_speed(self):
        v = [2.5] * 900 + ([3.6] * 600 + [2.0] * 120) * 3 + [2.4] * 600
        m = intervals.measure('run', [(15, 'z2', ''), ('repeat', 3, [(10, (0.85, 0.92), ''), (2, 'z1', '')])],
                              dict(time_s=list(range(len(v))), speed_mps=v), 'speed', 4.0)
        self.assertEqual((results(m), m['efforts'][0]['hr']), (['on'] * 3, None))
        self.assertAlmostEqual(m['efforts'][1]['avg'], 3.6, delta=0.02)

    def test_a_long_recording_is_searched_in_coarser_steps(self):
        steps = [('repeat', 40, [(1, 'z5', ''), (1, 'z1', '')])]
        m = self.measure((120, 9000), *[(285, 60), (100, 60)] * 40, (120, 9000), steps=steps)
        self.assertEqual(len(m['efforts']), 40)
        self.assertAlmostEqual(m['efforts'][0]['at'], 9000, delta=15)


class FromThePlan(unittest.TestCase):
    def setUp(self):
        self.t = TempRoot(dict(CONFIG, timezone='UTC', thresholds=dict(CONFIG['thresholds'], ftp_override_w=250))).__enter__()
        self.addCleanup(self.t.__exit__)
        self.p = self.t.paths
        r = recording((150, 900), (212, 600), (100, 120), (212, 600), (100, 120), (212, 600), (100, 300))
        ride = dict(time=r['time_s'], watts=r['power_w'], heartrate=r['hr_bpm'])
        service.ingest(self.p, self.t.write('a.json', pull({1: ride})), keep=True)
        samples.sync(self.p)
        self.today = date(2026, 1, 21)
        analyse.run_analysis(self.p, self.today)
        folder = os.path.join(self.p.plans, '2026_01_19 plan')
        os.makedirs(folder)
        files.write_json(os.path.join(folder, 'plan.json'), dict(start='2026-01-19', end='2026-01-25'))
        files.write_csv(os.path.join(folder, 'plan_schedule.csv'), ['week', 'start'], [[1, '2026-01-19']])
        cols = ['date', 'slot', 'sport', 'session', 'hours', 'planned_tss', 'steps']
        rows = [['2026-01-20', '1', 'bike', 'Tempo', '1', '60', workout.encode(TEMPO)], ['2026-01-20', '2', 'bike', 'Easy', '1', '40', '']]
        files.write_csv(os.path.join(folder, 'sessions.csv'), cols, rows)

    def test_the_session_and_its_recording_are_read_together(self):
        uid = runs.latest(self.p).rows('activities')[0]['uid']
        got = queries.intervals(self.p, uid, '2026-01-20', 1, self.today)
        self.assertEqual(len(got['intervals']['efforts']), 3, got)
        self.assertEqual(got['intervals']['basis'], 'power')
        easy = queries.intervals(self.p, uid, '2026-01-20', 2, self.today)
        self.assertEqual((easy['intervals'], 'no steps' in easy['why']), (None, True))
        self.assertIsNone(queries.intervals(self.p, uid, '2026-01-22', 1, self.today)['intervals'])
        with self.assertRaises(ToolkitError):
            queries.intervals(self.p, 'garmin:99', '2026-01-20', 1, self.today)


if __name__ == '__main__':
    unittest.main()
