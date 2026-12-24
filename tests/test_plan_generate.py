"""The plan generator, phase 1 (ADR 0024): event demand profiles, phases and weekly targets, guardrails, inputs."""
import contextlib, io, json, os, unittest
from unittest import mock
from datetime import date, timedelta

from tests.helpers import CONFIG, TempRoot, activity, bundle
from tests.test_tl import FakeHost
from trainingload.analysis import charts
from trainingload.cli import analyse, tl
from trainingload.domain import load
from trainingload.ingestion import service
from trainingload.athlete import events
from trainingload.platform import files
from trainingload.platform.errors import DataError
from trainingload.plan import build as plan_build, demand, guard, library, periodise, place
from tests.test_plan_adapt import TH

ULTRA = dict(id='ultra', name='600k', start='2027-05-15', end='2027-05-16', type='race', priority='A', sport='bike',
             discipline='ultra_bike', duration_h=30.0)
STATE = dict(ctl=53.0, atl=60.0, hours_4wk={'bike': 6.0, 'run': 0.5}, longest_30d={'bike': 2.8, 'run': 0.75})


def plan(event=ULTRA, start=date(2026, 12, 14), approach='balanced', hours=None, sports=('bike',), state=STATE,
         availability=None, long_day='Sat', evs=None, run_minimum=True):
    return periodise.targets(start, event, demand.profile(event), approach, hours or {'max': 12, 'min': 6}, list(sports),
                             state, availability, long_day, evs if evs is not None else [event], run_minimum=run_minimum)


def rules(p):
    return {d['rule']: d for d in p['decisions']}


class Layout(unittest.TestCase):
    def test_phases_count_back_from_the_event(self):
        weeks = periodise.layout(date(2026, 12, 14), date(2027, 5, 15), 2, 3)   # 22 weeks
        self.assertEqual(len(weeks), 22)
        phases = [w['phase'] for w in weeks]
        self.assertEqual((phases.count('Taper'), phases.count('Specific'), phases.count('Build'), phases.count('Base')),
                         (2, 6, 8, 6))
        self.assertEqual([w['week'] for w in weeks if w['recovery']], [4, 8, 12, 16])   # 3:1, never right before the taper

    def test_a_short_runway_loses_base_then_build_never_the_taper(self):
        phases = [w['phase'] for w in periodise.layout(date(2027, 4, 5), date(2027, 5, 15), 2, 3)]
        self.assertEqual(phases, ['Specific'] * 4 + ['Taper'] * 2)
        self.assertEqual([w['phase'] for w in periodise.layout(date(2027, 5, 10), date(2027, 5, 15), 2, 3)], ['Taper'])

    def test_bad_dates(self):
        with self.assertRaisesRegex(DataError, 'use a Monday'):
            periodise.layout(date(2026, 12, 15), date(2027, 5, 15), 2, 3)
        with self.assertRaisesRegex(DataError, 'before the plan starts'):
            periodise.layout(date(2027, 6, 7), date(2027, 5, 15), 2, 3)


class Targets(unittest.TestCase):
    def test_zone_minutes_long_session_and_taper(self):
        p = plan()
        w1, taper = p['weeks'][0], p['weeks'][-2:]
        self.assertEqual(sum(w1['sports']['bike']['zones'].values()), round(w1['sports']['bike']['hours'] * 60))   # zones add up
        self.assertGreater(w1['sports']['bike']['long_h'], STATE['longest_30d']['bike'])         # the long ride grows
        peak = max(w['hours'] for w in p['weeks'])
        self.assertTrue(0.4 * peak <= taper[-1]['hours'] <= 0.6 * peak)   # Bosquet: volume cut 41-60%...
        self.assertGreater(taper[0]['sports']['bike']['zones'].get('z4', 0), 0)   # ...intensity kept
        self.assertEqual(taper[-1]['sports']['bike']['long_h'], 0)          # the race week's long ride is the race

    def test_the_ramp_cap_holds_ctl_growth(self):
        p = plan(approach='conservative', hours={'max': 15, 'min': 12}, state=dict(STATE, ctl=30, atl=30))
        ctl = 30
        for w in p['weeks']:
            if w['phase'] != 'Taper' and not w['recovery']:
                self.assertLessEqual(w['ctl_end'] - ctl, 3.0 + 0.11, w)
            ctl = w['ctl_end']
        self.assertIn('ramp_cap', rules(p))
        self.assertIn('feasibility', rules(p))   # it says the 15 h peak wasn't reached, rather than breaking the cap

    def test_a_run_never_exceeds_110_percent_of_the_30_day_longest(self):
        mara = dict(id='m', name='Marathon', start='2027-04-25', type='race', priority='A', sport='run', discipline='marathon')
        p = plan(mara, start=date(2027, 1, 4), approach='aggressive', hours={'max': 9}, sports=('run',),
                 state=dict(ctl=30, atl=30, hours_4wk={'run': 3}, longest_30d={'run': 1.0}), long_day='Sun')
        longs = [1.0] * 4 + [w['sports']['run']['long_h'] for w in p['weeks']]
        for i in range(4, len(longs)):
            self.assertLessEqual(longs[i], 1.1 * max(longs[i - 4:i]) + 1e-6, (i, longs))
        self.assertIn('run_spike', rules(p))

    def test_limits_until_cleared(self):
        surgery = dict(id='s', name='Surgery', start='2026-12-01', end='2026-12-20', type='medical', sport='',
                       _limits={'no': ['run'], 'cleared': '2027-01-04'})
        p = plan(sports=('bike', 'run'), evs=[ULTRA, surgery])
        for w in p['weeks'][:3]:   # to 3 Jan: no running, cycling at Z2 and below
            self.assertEqual(w['sports']['run']['hours'], 0)
            self.assertFalse(any(w['sports']['bike']['zones'].get(z) for z in ('z3', 'z4', 'z5', 'z6')), w)
        self.assertGreater(p['weeks'][4]['sports']['run']['hours'], 0)   # cleared
        self.assertEqual(rules(p)['limit']['weeks'], [1, 2, 3])

    def test_availability_and_b_races(self):
        b = dict(id='b', name='Spring 200', start='2027-03-20', type='race', priority='B', sport='bike')
        a2 = dict(id='a2', name='Other A', start='2027-04-10', type='race', priority='A', sport='bike')
        p = plan(availability={d: 1.0 for d in periodise.DAYS[:5]} | {'Sat': 3.0, 'Sun': 2.0}, evs=[ULTRA, b, a2])
        self.assertTrue(all(w['hours'] <= 10.0 + 1e-9 for w in p['weeks']))
        self.assertTrue(all(w['sports']['bike']['long_h'] <= 3.0 for w in p['weeks']))
        r = rules(p)
        self.assertIn('availability', r)
        self.assertEqual(r['b_race']['weeks'], [14])
        self.assertIn('also an A race', r['two_a_races']['message'])

    def test_unknown_approach(self):
        with self.assertRaisesRegex(DataError, 'approach'):
            plan(approach='heroic')


class Demand(unittest.TestCase):
    def test_every_discipline_has_a_profile(self):
        self.assertEqual(set(events.DISCIPLINES), set(demand.PROFILES))
        for name, p in demand.PROFILES.items():
            for phase, dist in p['dist'].items():
                self.assertAlmostEqual(sum(dist.values()), 1.0, places=6, msg=(name, phase))

    def test_a_race_without_a_discipline(self):
        self.assertEqual(demand.discipline_for(dict(sport='run', duration_h=3.5))[0], 'marathon')
        self.assertEqual(demand.discipline_for(dict(sport='bike', duration_h=30))[0], 'ultra_bike')
        for km, want in ((5, '5k'), (10, '10k'), (21.1, 'half'), (42.2, 'marathon'), (80, 'ultra_run')):
            self.assertEqual(demand.discipline_for(dict(sport='run', distance_km=km, duration_h=1.3)), (want, f'guessed from sport run and {km:g} km'))
        self.assertEqual(demand.discipline_for(dict(sport='bike', distance_km=400))[0], 'ultra_bike')
        self.assertEqual(demand.discipline_for(dict(sport='bike', distance_km=90, duration_h=3))[0], 'road_race')   # a ride: its time
        self.assertEqual(demand.discipline_for(dict(sport='bike'))[0], 'gran_fondo')
        p = demand.profile(dict(ULTRA, duration_h=None))
        self.assertEqual((p['duration_h'], p['long_target_h']), (24.0, 10.0))

    def test_zones_in_watts_pace_and_heart_rate(self):
        bike = demand.zone_table('bike', {'ftp_w': 250, 'lthr': 170})
        self.assertEqual((bike['z2']['watts'], bike['z6']['watts'], bike['z1']['hr']), ((138, 188), (300, None), (None, 138)))
        run = demand.zone_table('run', {'run_threshold_pace': 270})   # 4:30/km
        self.assertEqual(run['z4']['pace_s_per_km'], (284, 265))      # 4:44 to 4:25 per km
        self.assertNotIn('watts', run['z4'])


class Inputs(unittest.TestCase):
    def test_limits_and_discipline_in_events_csv(self):
        evs, problems = events.check([
            dict(name='Op', start='2026-12-01', type='medical', limits='no:run; cap:z2 max_h:1.5 cleared:2027-01-04'),
            dict(name='Race', start='2027-05-15', type='race', discipline='Ultra_Bike', duration_h='30'),
            dict(name='Bad', start='2027-01-01', type='injury', limits='no:kayak'),
            dict(name='Odd', start='2027-01-01', type='race', limits='cap:z2', discipline='enduro')])
        self.assertEqual(evs[0]['_limits'], {'no': ['run'], 'cap': 'z2', 'max_h': 1.5, 'cleared': '2027-01-04'})
        self.assertEqual((evs[1]['discipline'], evs[1]['duration_h']), ('ultra_bike', 30.0))
        self.assertEqual(len(problems), 3, problems)
        self.assertIn("'no:kayak' is not a limit", problems[0])
        self.assertTrue(any('only on illness, injury, medical, travel, holiday, camp, block rows' in p for p in problems))
        self.assertTrue(any('discipline: one of' in p for p in problems))

    def test_a_trip_can_say_what_is_possible_while_away(self):
        evs, problems = events.check([dict(name='Trip', start='2027-01-31', end='2027-02-15', type='holiday',
                                           limits='only:run max_h:1.5')])
        self.assertEqual((problems, evs[0]['_limits']), ([], {'only': ['run'], 'max_h': 1.5}))
        _, bad = events.check([dict(name='X', start='2027-01-31', type='travel', limits='only:kayak')])
        self.assertIn("'only:kayak' is not a limit", bad[0])
        # by day: from the trip's first day; by week: only weeks it covers on 4 days or more
        self.assertEqual(periodise.limits_on(date(2027, 1, 30), evs), ({}, []))
        lim, names = periodise.limits_on(date(2027, 1, 31), evs)
        self.assertEqual((lim['only'], lim['no'], lim['max_h'], names), ({'run'}, {'bike', 'swim'}, 1.5, ['Trip']))
        self.assertEqual(periodise.limits_in(date(2027, 1, 25), evs), ({}, []))      # Sunday only
        self.assertEqual(periodise.limits_in(date(2027, 2, 1), evs)[0]['no'], {'bike', 'swim'})
        self.assertEqual(periodise.limits_in(date(2027, 2, 15), evs), ({}, []))        # Monday only

    def test_no_training_while_ill_whatever_the_limits_say(self):
        for limits in ('', 'no:run', 'cap:z2'):
            evs, _ = events.check([dict(name='Flu', start='2027-01-04', end='2027-01-08', type='illness', limits=limits)])
            for lim, _ in (periodise.limits_on(date(2027, 1, 6), evs), periodise.limits_in(date(2027, 1, 4), evs)):
                self.assertTrue({'bike', 'run', 'swim', 'other'} <= lim['no'], limits)
                self.assertEqual(lim['strength'], 'none')
            self.assertEqual(periodise.limits_on(date(2027, 1, 9), evs), ({}, []))
        cold, _ = events.check([dict(name='Cold', start='2027-01-04', end='2027-01-05', type='illness')])
        self.assertEqual(periodise.limits_in(date(2027, 1, 4), cold), ({}, []))   # two days don't empty the week...
        self.assertIn('bike', periodise.limits_on(date(2027, 1, 5), cold)[0]['no'])   # ...only themselves

    def test_a_plan_that_loses_fitness_or_starts_low_says_so(self):
        falls = plan(hours={'max': 4, 'min': 3}, state=dict(STATE, ctl=90, atl=90))
        self.assertEqual(rules(falls)['fitness_falls']['severity'], 'warn')
        self.assertNotIn('fitness_falls', rules(plan()))
        low = dict(STATE, hours_4wk={'bike': 1.0})
        self.assertIn('starts at 1.0 h a week', rules(plan(hours={'max': 8}, state=low))['slow_start']['message'])
        self.assertNotIn('slow_start', rules(plan(hours={'max': 8, 'min': 5}, state=low)))
        self.assertNotIn('slow_start', rules(plan(hours={'max': 8})))

    def test_availability_csv(self):
        a = periodise.parse_availability([dict(day_or_date='sat', max_h='6'), dict(day_or_date='2027-01-09', max_h='0', slots='1')])
        self.assertEqual((a['Sat']['max_h'], a['Sat']['slots'], a['2027-01-09']['max_h'], a['2027-01-09']['slots']), (6.0, 2, 0.0, 1))
        with self.assertRaisesRegex(DataError, 'line 2: day_or_date'):
            periodise.parse_availability([dict(day_or_date='weekend', max_h='6')])
        with self.assertRaisesRegex(DataError, 'line 2: max_h'):
            periodise.parse_availability([dict(day_or_date='Mon', max_h='lots')])

    def test_plan_json_for_generate(self):
        meta = {'start': '2027-01-04', 'mode': 'generate', 'approach': 'heroic', 'weekly_hours': {'min': 9, 'max': 6},
                'long_day': 'Weekend', 'sports': ['bike', 'kayak']}
        problems = plan_build.check_generate_keys(meta)
        self.assertEqual(len(problems), 4, problems)
        meta = {'start': '2027-01-04', 'mode': 'generate'}
        self.assertIn('weekly_hours: required', plan_build.check_generate_keys(meta)[0])
        meta = {'start': '2027-01-04'}
        self.assertEqual((plan_build.check_generate_keys(meta), meta['mode'], meta['approach']), ([], 'manual', 'balanced'))


class EndToEnd(unittest.TestCase):
    def test_tl_plan_generates_targets_from_events_and_availability(self):
        with TempRoot(CONFIG) as t:
            acts = [activity(f'garmin:{i}', f'2026-11-{10 + 2 * i:02d} 08:00:00', hours=2.0 + i / 10, np_w=190, avg_hr=140)
                    for i in range(10)]
            service.ingest(t.paths, t.write('a.json', bundle(acts)))
            out, _ = analyse.run_analysis(t.paths, date(2026, 12, 2))   # a Wednesday
            with open(t.paths.events_file, 'w') as f:
                f.write('name,start,end,type,priority,sport,discipline,duration_h,limits\n'
                        '600k,2027-05-15,2027-05-16,race,A,bike,ultra_bike,30,\n'
                        'Surgery,2026-11-25,2026-12-10,medical,,,,,no:run cleared:2026-12-21\n')
            folder = os.path.join(t.paths.plans, '2026_12_02 plan')
            os.makedirs(folder)
            files.write_json(os.path.join(folder, 'plan.json'), {
                'start': '2026-12-07', 'mode': 'generate', 'analysis_run': os.path.basename(out), 'sports': ['bike', 'run'],
                'weekly_hours': {'min': 5, 'max': 11}, 'long_day': 'Sat', 'working': {'ftp_w': 260}})
            files.write_csv(os.path.join(folder, 'availability.csv'), ['day_or_date', 'max_h'], [['Sat', 6], ['Sun', 4]])
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf), mock.patch.dict(os.environ, {'TRAININGLOAD_ROOT': t.dir}):
                tl.main(['plan', folder, '--no-open', '--json'], host=FakeHost())
            d = json.loads(buf.getvalue())
            self.assertTrue(d['ok'])
            self.assertEqual((d['plan_version'], d['mode'], d['event']['name']), (plan_build.PLAN_VERSION, 'generate', '600k'))
            self.assertEqual(d['gap_days'], 4)
            self.assertEqual(d['zones']['bike']['z2']['watts'], [143, 195])   # from the plan's working FTP
            self.assertEqual([p['phase'] for p in d['phases']], ['Base', 'Build', 'Specific', 'Taper'])
            self.assertTrue(any(x['rule'] == 'limit' for x in d['decisions']))
            rows = files.read_csv(os.path.join(folder, 'plan_targets.csv'))
            self.assertEqual(list(rows[0])[:7], ['week', 'start', 'phase', 'recovery', 'sport', 'hours', 'long_h'])
            self.assertEqual([r['hours'] for r in rows if r['sport'] == 'run'][:2], ['0.0', '0.0'])   # not cleared yet
            self.assertEqual(os.path.exists(os.path.join(folder, 'projected_ctl.png')), charts.available())
            saved = files.read_json(os.path.join(folder, 'plan_decisions.json'))
            self.assertEqual(saved['state']['longest_30d']['bike'], 2.9)
            self.assertAlmostEqual(saved['state']['ctl'], round(_decayed(out, 4), 1), places=1)


def _decayed(run, days):
    last = files.read_csv(os.path.join(run, 'daily_load.csv'))[-1]
    ctl, atl = float(last['ctl_fitness']), float(last['atl_fatigue'])
    for _ in range(days):
        ctl, atl, _ = load.step(ctl, atl, 0)
    return ctl


class Example(unittest.TestCase):
    def test_the_generate_example_is_valid(self):
        here = os.path.join(os.path.dirname(__file__), '..', 'examples', 'plan-generate')
        meta = plan_build.read_plan_json(here)
        self.assertEqual((meta['mode'], meta['approach']), ('generate', 'balanced'))
        avail = plan_build.read_availability(here)
        self.assertEqual([avail[k]['max_h'] for k in ('Mon', 'Sat', '2027-02-14')], [0.0, 6.0, 0.0])


class ReviewFixes(unittest.TestCase):
    def test_a_month_without_running_doesnt_remove_the_long_run_for_good(self):
        mara = dict(id='m', name='Marathon', start='2027-06-27', type='race', priority='A', sport='run', discipline='marathon')
        knee = dict(id='k', name='Knee', start='2027-02-01', end='2027-02-28', type='injury', sport='', _limits={'no': ['run']})
        p = plan(mara, start=date(2027, 1, 4), hours={'max': 8}, sports=('run',), long_day='Sun', evs=[mara, knee],
                 state=dict(ctl=30, atl=30, hours_4wk={'run': 3}, longest_30d={'run': 1.0}))
        longs = [w['sports']['run']['long_h'] for w in p['weeks']]
        self.assertEqual(longs[4:8], [0, 0, 0, 0])            # the injury
        self.assertTrue(all(x > 0 for x in longs[8:-1]), longs)   # rebuilt after it


START = date(2026, 12, 14)


def event(name, start, end=None, type='race', limits='', **kw):
    return dict(dict(id=name, name=name, start=str(start), end=str(end or start), type=type, priority='', sport='',
                     discipline='', duration_h=None, status='', _limits=events.parse_limits(limits)[0]), **kw)


def generate(evs=(), start=START, availability=None, pinned=(), strength=False):
    """(targets, sessions) of a plan for the ULTRA event."""
    evs, prof, hours = [ULTRA, *evs], demand.profile(ULTRA), {'max': 12, 'min': 6}
    st = dict(profile='bike_ultra', equipment='gym', sessions='auto', maxes=[]) if strength else None
    t = periodise.targets(start, ULTRA, prof, 'balanced', hours, ['bike'], STATE, availability, 'Sat', evs, strength=st)
    s, _ = place.plan_weeks(t, prof, ULTRA, evs, availability or {}, TH, 'balanced', 3, 'Sat', pinned, STATE, strength=st)
    return t, guard.check(s, t, STATE, hours, evs, TH)[0]


def off(hours=0, sport='any'):
    return dict(max_h=hours, sport=sport, slots=2)


class WeeksAndLimits(unittest.TestCase):
    def test_cap_z1(self):
        _, s = generate([event('ill', START, START + timedelta(days=13), 'medical', 'cap:z1')])
        self.assertEqual({z for x in s if x['week'] <= 2 for z in x['zones']}, {'z1'})

    def test_vo2_rests_as_long_as_it_works(self):
        s = library.key_session('bike_vo2', 25, 8)
        self.assertEqual([x[0] for x in s['steps'][1][2]], [5, 5])
        self.assertIn('1m30s', library.render('bike', [(1.5, 'z1', '')], TH))

    def test_a_week_lost_to_a_limit_does_not_shrink_the_taper(self):
        usual, _ = generate()
        t, _ = generate([event('inj', '2027-04-26', '2027-05-02', 'injury', 'no:bike')])
        self.assertGreater(t['weeks'][-2]['hours'], 0.8 * usual['weeks'][-2]['hours'])

    def test_a_recovery_week_after_a_long_layoff_keeps_to_the_ramp_cap(self):
        t, _ = generate([event('inj', '2027-01-18', '2027-04-04', 'injury', 'no:bike')])
        ctl = STATE['ctl']
        for w in t['weeks']:
            self.assertLessEqual(w['ctl_end'] - ctl, 5.0 + 0.11, w['week'])
            ctl = w['ctl_end']

    def test_the_long_session_moves_when_the_long_day_is_off(self):
        _, s = generate(availability={'Sat': off()})
        longs = [x for x in s if x['family'] == 'long']
        self.assertGreater(len(longs), 10)
        self.assertNotIn(5, {x['date'].weekday() for x in longs})

    def test_a_plan_shorter_than_its_taper_is_its_last_weeks(self):
        t, s = generate(start=date(2027, 5, 10))
        self.assertEqual(t['weeks'][0]['sports']['bike']['long_h'], 0)
        self.assertFalse([x for x in s if x['family'] == 'long'])

    def test_no_day_is_rounded_over_its_hours(self):
        _, s = generate(availability={d: off(0.9) for d in ('Mon', 'Wed', 'Fri')})
        for d in {x['date'] for x in s if x['date'].weekday() in (0, 2, 4)}:
            self.assertLessEqual(sum(x['hours'] for x in s if x['date'] == d), 0.9 + 0.01)

    def test_pinned_sessions_count(self):
        _, s = generate(strength=True)
        wk = [x for x in s if x['week'] == 3]
        kind = lambda x: 'long' if '_long' in x['template'] else 'strength' if x['template'].startswith('strength') else x['sport']
        count = lambda ss, k: sum(1 for x in ss if x['week'] == 3 and kind(x) == k)
        for k in ('long', 'strength', 'run'):
            pin = dict(next(x for x in wk if kind(x) == k), family='pinned')
            _, again = generate(strength=True, pinned=[pin])
            self.assertEqual(count(again, k), count(s, k), k)

    def test_no_two_sessions_share_a_slot(self):
        few = {d: off() for d in ('Mon', 'Wed', 'Fri', 'Sun')}
        _, s = generate(availability=few, strength=True)
        for pin in [x for x in s if x['slot'] == 2][:6]:
            _, again = generate(availability=few, strength=True, pinned=[dict(pin, family='pinned')])
            keys = [(x['date'], x['slot']) for x in again]
            self.assertEqual(len(keys), len(set(keys)))

    def test_a_pinned_race_is_not_planned_twice(self):
        b = event('B', '2027-02-14', priority='B', sport='bike')
        _, s = generate([b])
        race = next(x for x in s if x['date'] == date(2027, 2, 14))
        _, again = generate([b], pinned=[dict(race, family='pinned')])
        self.assertEqual(sum(x['date'] == race['date'] for x in again), 1)

    def test_a_second_a_race_is_in_the_plan(self):
        _, s = generate([event('A2', '2027-02-13', priority='A', sport='bike')])
        self.assertEqual([x['template'] for x in s if x['date'] == date(2027, 2, 13)], ['race'])


    def test_the_week_of_a_midweek_goal_is_light(self):
        """A test on a Friday had the hours of a week with a race on Sunday, in four days."""
        def last_weeks(day, hours, availability=None):
            ev = event('T', day, type='test', sport='bike', priority='A', duration_h=0.75)
            prof, state = demand.profile(ev), dict(ctl=60, atl=60, hours_4wk={'bike': hours - 2}, longest_30d={'bike': 2.5})
            t = periodise.targets(date(2027, 1, 4), ev, prof, 'balanced', {'min': 8, 'max': hours}, ['bike'], state, availability,
                                  run_minimum=False)
            s, _ = place.plan_weeks(t, prof, ev, [ev], availability or {}, TH, 'balanced', 3, 'Sat')
            return t['weeks'], [x for x in s if day - timedelta(days=7) < x['date'] < day]
        for day, hours in ((date(2027, 4, 30), 15), (date(2027, 4, 30), 10), (date(2027, 5, 2), 8)):
            weeks, s = last_weeks(day, hours)
            mine = [x for x in s if x['week'] == weeks[-1]['week']]
            self.assertAlmostEqual(weeks[-1]['hours'], weeks[-2]['hours'] / 2 * min(1, day.weekday() / 5), delta=0.1)
            self.assertLessEqual(max(x['hours'] for x in mine), 1.51)
            key, = [x for x in mine if x['key']]      # one hard session, short, well before it
            self.assertGreaterEqual((day - key['date']).days, 3)
            self.assertLessEqual(sum(key['zones'].get(z, 0) for z in ('z3', 'z4', 'z5')), 31)
        _, s = last_weeks(date(2027, 4, 30), 15, {'Mon': off(), 'Tue': off()})      # only two days before it free: none
        self.assertFalse([x for x in s if x['key'] and x['date'] >= date(2027, 4, 26)])
        weeks, s = last_weeks(date(2027, 4, 27), 15)      # a Tuesday: the taper starts the week before
        self.assertEqual([w['phase'] for w in weeks[-3:]], ['Specific', 'Taper', 'Taper'])
        self.assertLess(weeks[-2]['hours'], 0.7 * weeks[-3]['hours'])

    def test_a_race_without_a_priority_is_a_c_race(self):
        t, s = generate([event('Local', '2027-02-14', sport='bike')])
        race, = [x for x in s if x['date'] == date(2027, 2, 14)]
        self.assertEqual((race['template'], race['priority']), ('race', 'C'))
        self.assertTrue(any('no priority, so a C race' in d['message'] for d in t['decisions']))
