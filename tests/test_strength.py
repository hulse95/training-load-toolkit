"""Strength sessions (ADR 0035): the exercise library, prescriptions and their load, limits, placement in a generated
plan, maxes, and strength through tl plan add/edit and adapt."""
import os, unittest
from datetime import date, timedelta

from tests.helpers import CONFIG, TempRoot, activity, bundle
from trainingload.cli import analyse
from trainingload.ingestion import service
from trainingload.ops import commands, plan as op_plan, strength as op_strength
from trainingload.athlete import config, events as events_mod
from trainingload.platform import files
from trainingload.platform.errors import ConfigError, DataError
from trainingload.plan import build, revise, strength, workout

GOAL = '2027-04-17'


class Library(unittest.TestCase):
    def test_every_reference_resolves_and_easier_chains_end(self):
        for k, ex in strength.EXERCISES.items():
            self.assertEqual(ex['id'], k)
            self.assertIn(ex['equipment'], strength.EQUIPMENT)
            self.assertIn(ex['load'], ('max', 'added', 'bodyweight', 'time'))
            for rel in ('easier', 'harder'):
                self.assertTrue(ex[rel] is None or ex[rel] in strength.EXERCISES, (k, rel))
            seen, x = set(), k
            while x:
                self.assertNotIn(x, seen, f'{k}: an easier version leads back to itself')
                seen.add(x)
                x = strength.EXERCISES[x]['easier']
        for pick, ids in strength.PICK.items():
            self.assertTrue(ids and all(i in strength.EXERCISES for i in ids), pick)
        for name, prof in strength.PROFILES.items():
            for pick, role in prof['slots']:
                self.assertIn(pick, strength.PICK, name)
                self.assertIn(role, ('main', 'support', 'trunk'))
            self.assertTrue(prof['plyo'] is None or prof['plyo'] in strength.PICK)

    def test_the_athletes_own_routine_is_in_it(self):
        for k in ('single_leg_rdl', 'bulgarian_split_squat', 'back_squat'):
            self.assertIn(k, strength.EXERCISES)

    def test_profiles_follow_the_goal(self):
        self.assertEqual(strength.profile_for('time_trial'), 'bike')
        self.assertEqual(strength.profile_for('ultra_bike'), 'bike_ultra')
        self.assertEqual(strength.profile_for('marathon'), 'run')
        self.assertEqual(strength.profile_for('trail'), 'run_trail')
        run = strength.session('run', 'power', equipment='gym')
        self.assertIn('pogo_jumps', [s[1]['e'] for s in run['steps']])   # plyometrics from the power stage
        self.assertIn('seated_calf_raise', [s[1]['e'] for s in run['steps']])
        trail = strength.session('run_trail', 'max', equipment='dumbbells')
        self.assertIn('step_down', [s[1]['e'] for s in trail['steps']])
        ultra = strength.session('bike_ultra', 'max', equipment='gym')
        self.assertIn('back_extension', [s[1]['e'] for s in ultra['steps']])


class Prescription(unittest.TestCase):
    def test_time_and_tss_of_a_known_prescription(self):
        steps = [('exercise', dict(e='back_squat', sets=3, reps=5, rpe=8, rest=120))]
        # 3 x 5 reps x 4 s = 60 s of work and 3 x 120 s of rest = 7 min, after an 8-minute warm-up: 15 min
        self.assertEqual(strength.minutes(steps), 15)
        # warm-up 8 min at RPE 4 (IF 0.55) + 7 min at RPE 8 (IF 0.80): 4.03 + 7.47 TSS
        self.assertEqual(strength.planned_tss(steps), 12)

    def test_a_heavy_session_scores_more_than_the_flat_rate_and_a_light_one_less(self):
        heavy = strength.session('bike', 'max', 2, equipment='gym')
        light = strength.session('bike', 'adapt', 0, equipment='dumbbells')
        self.assertTrue(35 <= heavy['planned_tss'] <= 50, heavy['planned_tss'])
        self.assertLess(light['planned_tss'], heavy['planned_tss'])
        self.assertTrue(0.5 <= heavy['hours'] <= 1.0)

    def test_recovery_weeks_halve_the_sets_and_keep_the_load(self):
        load = strength.session('bike', 'max', 2, equipment='gym')['steps'][0][1]
        rec = strength.session('bike', 'max', 2, recovery=True, equipment='gym')['steps'][0][1]
        self.assertEqual(rec['sets'], (load['sets'] + 1) // 2)
        self.assertEqual((rec['pct'], rec['reps']), (load['pct'], load['reps']))

    def test_the_structure_shows_kilograms_against_a_max(self):
        maxes = [{'from': '2026-11-01', 'back_squat': 100}]
        s = strength.session('bike', 'max', 2, equipment='gym', maxes=maxes, day=date(2026, 12, 1))
        self.assertIn('Back squat 4x5 @ ≈82.5 kg (82%, 2 RIR)', s['structure'])
        self.assertIn('Romanian deadlift 4x5 (2 RIR)', s['structure'])   # no max: reps in reserve alone
        self.assertEqual(workout.decode(workout.encode(s['steps'])), s['steps'])

    def test_maxes_are_dated_and_estimated_from_a_set(self):
        maxes = [{'from': '2026-10-01', 'back_squat': 90}, {'from': '2026-12-01', 'back_squat': 100}]
        self.assertEqual(strength.max_on(maxes, 'back_squat', date(2026, 11, 1)), (90.0, '2026-10-01'))
        self.assertEqual(strength.max_on(maxes, 'back_squat', date(2026, 12, 5))[0], 100.0)
        self.assertAlmostEqual(strength.estimate_max(8, 80), 101.33, places=2)
        self.assertTrue(strength.stale(maxes, 'back_squat', date(2027, 3, 1)))
        self.assertFalse(strength.stale(maxes, 'back_squat', date(2027, 1, 1)))

    def test_limits_and_equipment(self):
        bw = strength.session('bike', 'max', 2, equipment='gym', limit='bodyweight')
        for _, d in bw['steps']:
            ex = strength.EXERCISES[d['e']]
            self.assertEqual(ex['equipment'], 'bodyweight', d)
            self.assertFalse({'spinal', 'strain'} & set(ex['flags']))
            self.assertNotIn('pct', d)
            if 'reps' in d and ex['pattern'] != 'plyo':
                self.assertGreaterEqual(d['reps'], strength.BODYWEIGHT_REPS)
        self.assertIsNone(strength.session('bike', 'max', limit='none'))
        home = strength.session('bike', 'max', equipment='dumbbells')
        self.assertTrue(all(strength.EXERCISES[d['e']]['equipment'] != 'gym' for _, d in home['steps']))
        self.assertNotIn('box_jump', [d['e'] for _, d in strength.session('bike', 'power', limit='bodyweight')['steps']])
        fit = strength.custom(['back_squat', 'single_leg_rdl'], 'max', 'gym', 'bodyweight', most_min=25)
        self.assertLessEqual(strength.minutes(fit['steps']), 25)
        self.assertEqual(fit['steps'][0][1]['e'], 'bodyweight_squat')

    def test_event_limits_parse_and_merge(self):
        self.assertEqual(events_mod.parse_limits('strength:bodyweight equipment:dumbbells')[0],
                         {'strength': 'bodyweight', 'equipment': 'dumbbells'})
        self.assertEqual(events_mod.parse_limits('no:strength strength:bodyweight')[0], {'strength': 'none'})
        self.assertTrue(events_mod.parse_limits('equipment:barbell')[1])


def _events(t, rows):
    with open(t.paths.events_file, 'w', encoding='utf-8') as f:
        f.write('name,start,end,type,priority,sport,discipline,duration_h,limits\n' + ''.join(r + '\n' for r in rows))


class Plan(unittest.TestCase):
    def setUp(self):
        self.t = TempRoot(CONFIG).__enter__()
        acts = [activity(f'garmin:{i}', f'2026-11-{2 + 2 * i:02d} 08:00:00', hours=1.5 + i / 10, np_w=190, avg_hr=140)
                for i in range(13)]
        service.ingest(self.t.paths, self.t.write('a.json', bundle(acts)))
        analyse.run_analysis(self.t.paths, date(2026, 11, 27))
        self.folder = os.path.join(self.t.paths.plans, '2026_11_30 plan')
        os.makedirs(self.folder)

    def tearDown(self):
        self.t.__exit__(None, None, None)

    def build(self, events, **plan):
        _events(self.t, events)
        files.write_json(os.path.join(self.folder, 'plan.json'), dict({
            'start': '2026-11-30', 'mode': 'generate', 'weekly_hours': {'min': 6, 'max': 10}, 'working': {'ftp_w': 250}},
            **plan))
        _, s = build.build(self.t.paths, self.folder)
        rows = files.read_csv(os.path.join(self.folder, 'sessions.csv'))
        return rows, s

    def test_strength_is_placed_by_the_rules(self):
        rows, s = self.build([f'Fondo,{GOAL},,race,A,bike,gran_fondo,,',
                              'Surgery,2026-11-25,2026-12-13,medical,,,,,strength:bodyweight',
                              'Flu,2027-01-11,2027-01-13,illness,,,,,no:strength'],
                             strength={'equipment': 'gym'})
        st = [r for r in rows if r['template'].startswith('strength')]
        self.assertTrue(st)
        days = sorted(date.fromisoformat(r['date']) for r in st)
        self.assertFalse([d for a, d in zip(days, days[1:]) if (d - a).days < 2], 'strength on consecutive days')
        hard = {date.fromisoformat(r['date']) for r in rows if r['key'] == '1' or 'long' in r['template']}
        self.assertFalse([d for d in days if d + timedelta(days=1) in hard], 'strength the day before a hard session')
        self.assertTrue(all(d <= date.fromisoformat(GOAL) - timedelta(days=strength.NO_STRENGTH_DAYS) for d in days))
        by_week = {}
        for r in st:
            by_week[r['week']] = by_week.get(r['week'], 0) + 1
        self.assertTrue(all(n <= 2 for n in by_week.values()))
        for r in st:   # loads, sets and reps are on the calendar, and its TSS is its own
            self.assertTrue(r['structure'] and 'x' in r['structure'], r)
            self.assertEqual(int(float(r['planned_tss'])), strength.planned_tss(workout.decode(r['steps'])))
            self.assertEqual(r['sport'], 'other')
        surgery = [r for r in st if r['date'] <= '2026-12-13']
        self.assertTrue(surgery)
        for r in surgery:   # bodyweight only while the limit holds
            for _, d in workout.decode(r['steps']):
                self.assertEqual(strength.EXERCISES[d['e']]['equipment'], 'bodyweight', r)
        self.assertFalse([r for r in st if '2027-01-11' <= r['date'] <= '2027-01-17'])   # no:strength that week
        heavy = [r for r in st if r['date'] > '2026-12-31']
        self.assertTrue(any('Back squat' in r['structure'] for r in heavy))   # the gym is there
        self.assertTrue(s['strength'] and s['strength']['profile'] == 'bike')

    def test_off_and_a_count(self):
        rows, _ = self.build([f'Fondo,{GOAL},,race,A,bike,gran_fondo,,'], strength=False)
        self.assertFalse([r for r in rows if r['template'].startswith('strength')])
        rows, _ = self.build([f'Fondo,{GOAL},,race,A,bike,gran_fondo,,'], strength={'sessions': 1})
        weeks = {}
        for r in rows:
            if r['template'].startswith('strength'):
                weeks[r['week']] = weeks.get(r['week'], 0) + 1
        self.assertTrue(weeks and all(n == 1 for n in weeks.values()))
        with self.assertRaises(DataError):
            self.build([f'Fondo,{GOAL},,race,A,bike,gran_fondo,,'], strength={'sessions': 3})

    def test_a_test_can_be_the_goal(self):
        _events(self.t, [f'FTP test,{GOAL},,test,,bike,,,'])
        evs, _ = events_mod.read(self.t.paths)
        files.write_json(os.path.join(self.folder, 'plan.json'), {
            'start': '2026-11-30', 'mode': 'generate', 'weekly_hours': {'max': 8}, 'goal': {'event_id': evs[0]['id']}})
        _, s = build.build(self.t.paths, self.folder)
        self.assertEqual(s['profile']['discipline'], 'time_trial')
        rows = files.read_csv(os.path.join(self.folder, 'sessions.csv'))
        self.assertTrue(any(r['session'].startswith('TEST: FTP test') for r in rows))

    def test_maxes_are_recorded_and_used(self):
        r = op_strength.set_(self.t.paths, date(2026, 11, 28), {'back_squat': '8x80', 'single_leg_rdl': 30})
        self.assertFalse(r['applied'])
        self.assertEqual(config.strength_history(self.t.paths), [])
        op_strength.set_(self.t.paths, date(2026, 11, 28), {'back_squat': '8x80', 'single_leg_rdl': 30}, apply=True)
        self.assertEqual(config.strength_history(self.t.paths),
                         [{'from': '2026-11-28', 'back_squat': 101.5, 'single_leg_rdl': 30}])
        for bad in ({'kayak': 10}, {'side_plank': 20}, {'back_squat': '20x50'}, {'back_squat': 'heavy'}, {'back_squat': 900}):
            with self.assertRaises(ConfigError, msg=bad):
                op_strength.set_(self.t.paths, date(2026, 11, 28), bad)
        rows, _ = self.build([f'Fondo,{GOAL},,race,A,bike,gran_fondo,,'], strength={'equipment': 'gym'})
        self.assertTrue(any('Back squat' in r['structure'] and 'kg' in r['structure'] for r in rows))
        r = commands.call(self.t.paths, 'strength.set', {'maxes': {'back_squat': None}, 'from': '2026-11-28'},
                          today=date(2026, 12, 10))
        self.assertEqual(r['op'], 'strength.set')

    def test_add_and_edit_with_exercises(self):
        rows, _ = self.build([f'Fondo,{GOAL},,race,A,bike,gran_fondo,,',
                              'Trip,2026-12-21,2026-12-27,travel,,,,,equipment:bodyweight'], strength=False)
        today = date(2026, 12, 10)
        r = op_plan.add(self.t.paths, date(2026, 12, 16), None, None, None, exercises=['back_squat', 'single_leg_rdl'],
                        stage='max', apply=True, today=today)
        after = r['changes'][0]['after']
        self.assertEqual(after['sport'], 'other')
        added = [x for x in files.read_csv(os.path.join(self.folder, 'sessions.csv')) if x['date'] == '2026-12-16'
                 and x['sport'] == 'other']
        self.assertEqual(len(added), 1)
        self.assertIn('Back squat', added[0]['structure'])
        self.assertEqual([d['e'] for _, d in workout.decode(added[0]['steps'])], ['back_squat', 'single_leg_rdl'])
        # on the trip there are no weights: the back squat becomes its bodyweight version
        on_trip = next(x for x in rows if '2026-12-21' <= x['date'] <= '2026-12-27')
        r = op_plan.edit(self.t.paths, [date.fromisoformat(on_trip['date'])], exercises=['back_squat'], today=today)
        self.assertIn('bodyweight squat', r['changes'][0]['after']['session'])
        with self.assertRaises(DataError):
            op_plan.add(self.t.paths, date(2026, 12, 17), None, None, None, exercises=['kayak'], today=today)

    def test_adapt_respects_a_strength_limit_added_later(self):
        rows, _ = self.build([f'Fondo,{GOAL},,race,A,bike,gran_fondo,,'], strength={'equipment': 'gym'})
        heavy = next(r for r in rows if r['template'] == 'strength_max' and 'Back squat' in r['structure'])
        nope = next(r for r in rows if r['template'].startswith('strength') and r['date'] > heavy['date']
                    and r['week'] != heavy['week'])
        _events(self.t, [f'Fondo,{GOAL},,race,A,bike,gran_fondo,,',
                         f"Back,{heavy['date']},{heavy['date']},injury,,,,,strength:bodyweight",
                         f"Elbow,{nope['date']},{nope['date']},injury,,,,,no:strength"])
        out = revise.propose(self.t.paths, self.folder)
        mine = [c for c in out['changes'] if c['date'] in (heavy['date'], nope['date'])]
        acts = {c['date']: c['action'] for c in mine}
        self.assertEqual(acts.get(nope['date']), 'drop')
        rep = next(c for c in mine if c['date'] == heavy['date'])
        self.assertEqual(rep['action'], 'replace')
        self.assertNotIn('Back squat', rep['after']['session'])
        self.assertLessEqual(rep['after']['planned_tss'], rep['before']['planned_tss'])

    def test_plan_new_takes_strength_and_equipment(self):
        _events(self.t, [f'Fondo,{GOAL},,race,A,bike,gran_fondo,,'])
        today = date(2026, 12, 10)
        op_plan.new(self.t.paths, 8, start=date(2026, 12, 14), strength='off', apply=True, today=today)
        folder = os.path.join(self.t.paths.plans, '2026_12_14 plan')
        self.assertIs(files.read_json(os.path.join(folder, 'plan.json'))['strength'], False)
        self.assertFalse([r for r in files.read_csv(os.path.join(folder, 'sessions.csv')) if r['template'].startswith('strength')])
        r = commands.call(self.t.paths, 'plan.new', {'hours_max': 8, 'start': '2026-12-21', 'strength': '1',
                                                     'equipment': 'gym'}, today=today)
        self.assertTrue(r['weeks'])
        with self.assertRaises(DataError):
            commands.call(self.t.paths, 'plan.new', {'hours_max': 8, 'strength': '3'}, today=today)
        with self.assertRaises(DataError):
            op_plan.new(self.t.paths, 8, start=date(2026, 12, 21), equipment='barbell', today=today)
