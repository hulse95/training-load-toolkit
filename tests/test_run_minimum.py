"""ADR 0031: a plan for any sport but running keeps a minimum of short easy runs, for bone health."""
import unittest

from tests.test_plan_generate import STATE, ULTRA, plan
from tests.test_plan_sessions import generate, rules
from trainingload.plan import build as plan_build, periodise

NO_RUNNING = dict(STATE, hours_4wk={'bike': 6.0}, longest_30d={'bike': 2.8})


def runs(w):
    return w['sports'].get('run', {})


class Targets(unittest.TestCase):
    def test_runs_a_week_by_phase_and_none_in_race_week(self):
        p = plan(state=NO_RUNNING)
        for w in p['weeks']:
            want = 0 if w is p['weeks'][-1] else 1 if w['recovery'] else periodise.RUN_MINIMUM[w['phase']]
            self.assertEqual(runs(w).get('sessions', 0), want, (w['week'], w['phase']))
        self.assertTrue(all(runs(w).get('minimum') for w in p['weeks'][:-1]))
        self.assertEqual(set(runs(p['weeks'][0])['zones']), {'z2'})   # easy

    def test_runs_start_short_and_grow_by_at_most_10_percent(self):
        p = plan(state=NO_RUNNING)
        mins = [round(runs(w)['hours'] * 60 / runs(w)['sessions']) for w in p['weeks'] if runs(w).get('sessions')]
        self.assertEqual(mins[0], 20)
        self.assertEqual(max(mins), 30)
        self.assertTrue(all(b <= a * 1.1 + 1 for a, b in zip(mins, mins[1:])), mins)
        self.assertEqual(round(runs(plan()['weeks'][0])['hours'] * 60 / 2), 30)   # already running 45 min: 30 from the start

    def test_the_time_comes_out_of_the_main_sport(self):
        on, off = plan(state=NO_RUNNING), plan(state=NO_RUNNING, run_minimum=False)
        self.assertEqual([w['hours'] for w in on['weeks'][:3]], [w['hours'] for w in off['weeks'][:3]])
        self.assertFalse(any('run' in w['sports'] for w in off['weeks']))
        self.assertNotIn('run_minimum', {d['rule'] for d in off['decisions']})
        self.assertIn('run_minimum', {d['rule'] for d in on['decisions']})

    def test_the_ramp_cap_never_cuts_the_minimum(self):
        p = plan(state=dict(NO_RUNNING, ctl=20.0, atl=20.0), hours={'min': 12, 'max': 14}, approach='conservative')
        capped = [w for w in p['weeks'] if w['week'] in next(d['weeks'] for d in p['decisions'] if d['rule'] == 'ramp_cap')]
        self.assertTrue(capped)
        for w in capped:
            self.assertEqual(round(runs(w)['hours'] * 60) % runs(w)['sessions'], 0)
            self.assertGreaterEqual(runs(w)['hours'] * 60 / runs(w)['sessions'], 20)

    def test_a_running_race_or_a_no_run_limit_has_none(self):
        run_race = dict(ULTRA, sport='run', discipline='marathon', duration_h=3.5, end='')
        self.assertFalse(any(runs(w).get('minimum') for w in plan(event=run_race, sports=('run',))['weeks']))
        injury = dict(id='inj', name='Achilles', start='2026-12-14', end='2027-01-10', type='injury', _limits={'no': ['run']})
        p = plan(state=NO_RUNNING, evs=[ULTRA, injury])
        self.assertEqual([runs(w).get('hours', 0) for w in p['weeks'][:4]], [0.0] * 4)
        self.assertGreater(runs(p['weeks'][5])['hours'], 0)   # back once the limit ends

    def test_plan_json_key(self):
        meta = {'start': '2027-01-04', 'mode': 'generate', 'weekly_hours': {'max': 8}}
        self.assertEqual((plan_build.check_generate_keys(meta), meta['run_minimum']), ([], True))
        meta = {'start': '2027-01-04', 'mode': 'generate', 'weekly_hours': {'max': 8}, 'run_minimum': 'yes'}
        self.assertIn('run_minimum', plan_build.check_generate_keys(meta)[0])


class Placement(unittest.TestCase):
    def test_runs_are_easy_spread_out_and_not_cut(self):
        state = dict(ctl=45, atl=45, hours_4wk={'bike': 6.0}, longest_30d={'bike': 2.5})
        t, ss, decisions = generate('ultra_bike', 'bike', state=state)
        self.assertNotIn('run_spike', rules(decisions))   # growth already within the 110% rule
        by_week = {}
        for s in ss:
            if s['sport'] == 'run':
                by_week.setdefault(s['week'], []).append(s)
        hard = {s['date'] for s in ss if s.get('key') or s.get('family') == 'long'}
        for w in t['weeks']:
            got = by_week.get(w['week'], [])
            self.assertEqual(len(got), runs(w).get('sessions', 0), w['week'])
            self.assertFalse({s['date'] for s in got} & hard, w['week'])
            if len(got) == 2:
                self.assertGreater(abs((got[0]['date'] - got[1]['date']).days), 1, w['week'])
            for s in got:
                self.assertIn('Minimum running dose', s['why'])
                self.assertEqual(s['zones'], {'z2': round(s['hours'] * 60)})


if __name__ == '__main__':
    unittest.main()
