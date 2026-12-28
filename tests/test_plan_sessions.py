"""The plan generator, phase 2 (ADR 0025): the session library, placement on days, and the guardrails."""
import contextlib, io, json, os, re, tempfile, unittest
from datetime import date, timedelta
from unittest import mock

from tests.helpers import CONFIG, TempRoot, activity, bundle
from tests.test_tl import FakeHost
from trainingload.cli import analyse, tl
from trainingload.dashboard import build as dashboard
from trainingload.ingestion import service
from trainingload.platform import files
from trainingload.platform.errors import DataError
from trainingload.plan import build, demand, guard, library, periodise, place, projection
from tests.test_plan_adapt import MON
from tests.test_plan_generate import ULTRA
from trainingload.athlete import events

TH = {'ftp_w': 250, 'lthr': 165, 'run_threshold_pace': 270}
WEEKDAYS = {'Mon': 0, 'Tue': 1.5, 'Wed': 1.5, 'Thu': 1.5, 'Fri': 1.0, 'Sat': 6, 'Sun': 4}


def generate(discipline, sport, hours=None, start=date(2026, 12, 14), event_day='2027-05-15', state=None, evs=(),
             availability=None, approach='balanced', sports=None):
    event = dict(id='goal', name='Goal', start=event_day, end='', type='race', priority='A', sport=sport,
                 discipline=discipline, duration_h=None)
    prof = demand.profile(event)
    state = state or dict(ctl=45, atl=45, hours_4wk={sport: 6.0}, longest_30d={sport: 2.5 if sport == 'bike' else 1.4})
    avail = {k: dict(max_h=v, sport='any', slots=2) for k, v in (availability or WEEKDAYS).items()}
    events = [event, *evs]
    wh = hours or {'min': 5, 'max': 10}
    t = periodise.targets(start, event, prof, approach, wh, sports or [sport], state, avail, 'Sat', events)
    ss, d1 = place.plan_weeks(t, prof, event, events, avail, TH, approach, 3, 'Sat', (), state)
    ss, d2 = guard.check(ss, t, state, wh, events, TH)
    return t, ss, d1 + d2


def rules(decisions):
    return {d['rule'] for d in decisions}


class Library(unittest.TestCase):
    def test_a_key_session_is_scaled_to_the_minutes_asked_for(self):
        for target in (16, 24, 40, 60):
            s = library.key_session('bike_threshold', target, 5)
            work = library.zone_minutes('bike', s['steps']).get('z4', 0)
            self.assertTrue(16 <= work <= 60, (target, work))
            self.assertLessEqual(abs(work - target), 10, (target, work, s['name']))
        # a higher level means longer intervals for the same work
        self.assertLess(library.KEYS['bike_vo2']['ladder'][0], library.KEYS['bike_vo2']['ladder'][9])
        self.assertIn('5x4 min', library.key_session('bike_vo2', 20, 5)['name'])

    def test_planned_tss_comes_from_the_structure(self):
        s = library.finish('bike', dict(library.easy('bike', 2.0)), TH)
        self.assertEqual(s['planned_tss'], round(2 * 0.65 ** 2 * 100))   # IF 0.65 for two hours
        k = library.finish('bike', library.key_session('bike_threshold', 30, 5), TH)
        by_hand = sum(m / 60 * library.fraction('bike', t) ** 2 * 100 for m, t, _ in library.flat(k['steps']))
        self.assertEqual(k['planned_tss'], round(by_hand))
        self.assertAlmostEqual(k['hours'] * 60, sum(k['zones'].values()), places=0)

    def test_structure_in_the_athletes_units(self):
        s = library.finish('bike', library.key_session('bike_threshold', 24, 3), TH)
        self.assertIn('238-255 W', s['structure'])          # 95-102% of 250 W
        r = library.finish('run', library.key_session('run_threshold', 24, 3), TH)
        self.assertIn('4:27-4:38/km', r['structure'])       # 97-101% of threshold speed at 4:30/km
        hr_only = library.render('bike', [(20, 'z2', '')], {'lthr': 165})
        self.assertEqual(hr_only, '20m Z2 (134-147 bpm)')
        bare = library.render('run', [(8, (0.97, 1.01), '')], {})
        self.assertEqual(bare, '8m 97-101% threshold pace')

    def test_every_discipline_has_its_key_sessions(self):
        for disc, p in demand.PROFILES.items():
            zones = {z for dist in p['dist'].values() for z, f in dist.items() if f and z in ('z3', 'z4', 'z5')}
            for z in zones:
                self.assertIsNotNone(library.key_template(p['sport'], z, disc), (disc, z))


class Placement(unittest.TestCase):
    def test_guardrails_hold_for_every_discipline(self):
        for disc, p in demand.PROFILES.items():
            with self.subTest(disc):
                hours = {'min': 4, 'max': 9 if p['sport'] == 'run' else 11}
                t, ss, _ = generate(disc, p['sport'], hours)
                self._check(t, ss, hours)

    def _check(self, t, ss, hours):
        by_date = {}
        for s in ss:
            by_date.setdefault(s['date'], []).append(s)
        # no hard sessions on consecutive days, except back-to-back long days by design and races
        hard = sorted(d for d, x in by_date.items() if any(guard._hard(s) for s in x))
        for a, b in zip(hard, hard[1:]):
            if (b - a).days == 1:
                pair = by_date[a] + by_date[b]
                self.assertTrue(any(s['template'] == 'race' or s['template'].endswith('_b2b') for s in pair),
                                [s['name'] for s in pair])
        # weekly hours within the cap, and each day within its availability
        weeks = {}
        for s in ss:
            if s['template'] != 'race':
                weeks[s['week']] = weeks.get(s['week'], 0) + s['hours']
        self.assertLessEqual(max(weeks.values()), hours['max'] + 0.5)   # sessions are rounded to 5-15 min
        for d, x in by_date.items():
            if all(s['template'] != 'race' for s in x):
                self.assertLessEqual(sum(s['hours'] for s in x), WEEKDAYS[periodise.DAYS[d.weekday()]] + 0.01, d)
        # nothing after the goal race; the day before it is short
        race = min(s['date'] for s in ss if s['template'] == 'race')
        self.assertFalse([s for s in ss if s['date'] > race and s['template'] != 'race'])
        # no run over 110% of the longest in the 30 days before it
        runs = [(s['date'], s['hours']) for s in ss if s['sport'] == 'run' and s['template'] != 'race']
        for d, h in runs:
            window = [x for e, x in runs if d - timedelta(days=30) <= e < d] + \
                ([1.4] if (d - ss[0]['date']).days < 30 else [])
            self.assertLessEqual(h, 1.1 * max(window) + 0.02, d)

    def test_the_taper_cuts_volume_by_41_to_60_percent(self):
        for disc in ('marathon', 'gran_fondo', 'ultra_bike'):
            t, ss, decisions = generate(disc, demand.PROFILES[disc]['sport'])
            self.assertNotIn('taper', rules(decisions), disc)

    def test_ultra_specific_sessions(self):
        t, ss, _ = generate('ultra_bike', 'bike', {'min': 6, 'max': 12})
        templates = [s['template'] for s in ss]
        for name in ('bike_long_overnight', 'bike_long_kit', 'bike_long_b2b', 'bike_long_durability', 'bike_ftp_test'):
            self.assertIn(name, templates)
        self.assertEqual(templates.count('bike_long_overnight'), 1)
        overnight = next(s for s in ss if s['template'] == 'bike_long_overnight')
        self.assertEqual(overnight['phase'], 'Specific')

    def test_marathon_sessions(self):
        t, ss, _ = generate('marathon', 'run', {'min': 4, 'max': 7})
        names = ' '.join(s['name'] for s in ss)
        self.assertIn('at marathon pace in the last third', names)
        self.assertIn('strides', names)
        self.assertIn('Threshold test', names)
        race = next(s for s in ss if s['template'] == 'race')
        before = [s for s in ss if s['date'] == race['date'] - timedelta(days=1)]
        self.assertEqual([s['template'] for s in before], ['run_opener'])

    def test_limits_and_availability(self):
        surgery = dict(id='s', name='Surgery', start='2026-12-10', end='2026-12-20', type='medical', sport='',
                       _limits={'no': ['run'], 'cleared': '2027-01-04'})
        t, ss, decisions = generate('gran_fondo', 'bike', sports=['bike', 'run'], evs=[surgery])
        early = [s for s in ss if s['date'] < date(2027, 1, 4)]
        self.assertFalse([s for s in early if s['sport'] == 'run'])
        self.assertFalse([s for s in early if any(s['zones'].get(z) for z in ('z3', 'z4', 'z5', 'z6'))])
        self.assertTrue([s for s in ss if s['sport'] == 'run' and s['date'] >= date(2027, 1, 4)])
        self.assertFalse([s for s in ss if s['date'].weekday() == 0])   # Mondays are off

    def test_b_race_week(self):
        b = dict(id='b', name='Spring B', start='2027-03-20', type='race', priority='B', sport='bike', discipline='road_race')
        t, ss, _ = generate('gran_fondo', 'bike', evs=[b])
        wk = [s for s in ss if date(2027, 3, 15) <= s['date'] <= date(2027, 3, 21)]
        self.assertIn('RACE: Spring B', [s['name'] for s in wk])
        self.assertFalse([s for s in wk if s['family'] == 'long'])   # the race is the long session
        self.assertEqual([s['template'] for s in wk if s['date'] == date(2027, 3, 19)], ['bike_opener'])

    def test_short_weeks_have_fewer_key_sessions(self):
        t, ss, _ = generate('road_race', 'bike', {'min': 3, 'max': 4})
        for wk in {s['week'] for s in ss}:
            keys = [s for s in ss if s['week'] == wk and s.get('key') and s['template'] not in ('race',)]
            self.assertLessEqual(len(keys), 1, wk)


class ShortWeekdays(unittest.TestCase):
    def test_an_hour_on_weekdays_keeps_its_hard_sessions_to_the_end(self):
        hour = {'Mon': 0, 'Tue': 1, 'Wed': 1, 'Thu': 1, 'Fri': 0, 'Sat': 3, 'Sun': 3}
        t, ss, dec = generate('time_trial', 'bike', availability=hour, start=date(2026, 12, 7), event_day='2027-05-01')
        self.assertFalse([d for d in dec if d['rule'] == 'key_dropped' and "doesn't fit" in d['message']])
        load = [w['week'] for w in t['weeks'] if not w['recovery'] and w['phase'] in ('Build', 'Specific', 'Peak')]
        self.assertTrue(load)
        for wk in load:
            self.assertTrue([s for s in ss if s['week'] == wk and s['key'] and s['template'] in library.KEYS], f'week {wk} has no hard session')
        self.assertTrue(all(s['hours'] <= 1 + 1e-9 for s in ss if s['date'].weekday() < 5))


class RunJumps(unittest.TestCase):
    D0 = date(2026, 12, 14)

    def jumps(self, planned, done=()):
        ss = [dict(date=self.D0 + timedelta(days=i), sport='run', template='', hours=h) for i, h in planned]
        return [j['message'] for j in guard.run_jumps(ss, [(self.D0 - timedelta(days=i), h) for i, h in done], self.D0, self.D0 + timedelta(days=13))]

    def test_what_you_are_used_to_raises_nothing(self):
        steady = [(i, 0.75) for i in range(1, 29, 2)]
        self.assertEqual(self.jumps([(0, 0.75), (2, 0.75), (4, 0.75), (7, 0.8), (9, 0.75), (11, 0.85)], steady), [])
        self.assertEqual(self.jumps([(1, 0.4), (3, 0.5)]), [])   # a first few short runs

    def test_a_long_run_and_a_big_week_are_raised_once_each(self):
        got = self.jumps([(1, 0.8), (2, 1.0), (4, 1.0), (6, 1.5)], [(3, 0.8), (10, 0.4)])
        self.assertEqual([m.split(':')[0] for m in got], ['Week of 14 Dec', 'Wed 16 Dec', 'Sun 20 Dec'])
        self.assertIn('4.3 h of running, after about 0.3 h a week', got[0])

    def test_a_run_done_today_is_not_counted_twice_and_a_race_is_not_raised(self):
        self.assertEqual(self.jumps([(0, 1.4)], [(0, 1.4)]), [])
        race = [dict(date=self.D0, sport='run', template='race', hours=4)]
        self.assertEqual(guard.run_jumps(race, [], self.D0, self.D0), [])


class AfterTheReview(unittest.TestCase):
    """The code review of 2026-12-21: a trip's own days, the long session after the ramp cap, key sessions that fit
    the week, every day of a goal event, and openers and tests that fit their day."""

    def test_a_trip_over_part_of_a_week_limits_its_own_days(self):
        trip = dict(id='t', name='Trip', start='2027-01-16', end='2027-01-24', type='travel', sport='',
                    _limits=events.parse_limits('only:run')[0])   # Sat to the next Sun: 2 days of its first week
        _, ss, _ = generate('gran_fondo', 'bike', start=date(2027, 1, 4), event_day='2027-04-17', evs=[trip],
                            sports=['bike', 'run'])
        away = [s for s in ss if date(2027, 1, 16) <= s['date'] <= date(2027, 1, 24)]
        self.assertFalse([s for s in away if s['sport'] == 'bike'])

    def test_the_long_session_is_held_to_its_share_of_a_week_the_ramp_cap_cut(self):
        state = dict(ctl=0, atl=0, hours_4wk={'bike': 6.0}, longest_30d={'bike': 3.0})
        t, _, _ = generate('ultra_bike', 'bike', state=state, hours={'min': 6, 'max': 12})
        for w in t['weeks']:
            sp = w['sports']['bike']
            self.assertLessEqual(sp['long_h'], 0.65 * sp['hours'] + 0.01, w['week'])

    def test_a_key_session_at_a_high_level_still_fits_the_minutes_of_the_week(self):
        plan = place._Plan(demand.profile(dict(id='g', name='G', start='2027-05-15', end='', type='race', priority='A',
                                               sport='bike', discipline='gran_fondo', duration_h=None)),
                           TH, 3, 'Sat', 3, date(2027, 5, 15), levels={'sweet_spot': 10})
        w = dict(week=10, phase='Build', recovery=False, start='2027-02-15',
                 sports={'bike': dict(hours=6, long_h=2, zones={'z3': 20})})
        days = place.week_days(date(2027, 2, 15), {}, {}, date(2027, 5, 15))
        week = place.Week(w, days, [], plan, {}, [], False)
        keys = week.build_keys([('z3', 'bike_sweet_spot', 20)], [1])
        self.assertLessEqual(place._work(keys[0][1]), 25)   # not 1x40 for 20 minutes asked

    def test_every_day_of_a_goal_event_that_runs_past_sunday_is_planned(self):
        event = dict(id='goal', name='Tour', start='2027-02-27', end='2027-03-02', type='race', priority='A',
                     sport='bike', discipline='road_race', duration_h=12)
        prof = demand.profile(event)
        state = dict(ctl=50, atl=50, hours_4wk={'bike': 8}, longest_30d={'bike': 3.5})
        t = periodise.targets(date(2027, 1, 4), event, prof, 'balanced', {'min': 6, 'max': 10}, ['bike'], state, {},
                              'Sat', [event])
        ss, _ = place.plan_weeks(t, prof, event, [event], {}, TH, 'balanced', 3, 'Sat', (), state)
        self.assertEqual([str(s['date']) for s in ss if s['template'] == 'race'],
                         ['2027-02-27', '2027-02-28', '2027-03-01', '2027-03-02'])
        self.assertEqual(t['weeks'][-1]['hours'], 0)   # its last days: the event and nothing else

    def test_the_race_week_of_an_event_past_sunday_has_no_strength_or_minimum_runs(self):
        from trainingload.plan import strength as sm
        event = dict(id='goal', name='Tour', start='2027-02-27', end='2027-03-02', type='race', priority='A',
                     sport='bike', discipline='road_race', duration_h=12)
        st = dict(sessions='auto', equipment='gym', profile=sm.profile_for('road_race'), maxes={})
        t = periodise.targets(date(2027, 1, 4), event, demand.profile(event), 'balanced', {'min': 6, 'max': 10},
                              ['bike'], dict(ctl=50, atl=50, hours_4wk={'bike': 8}, longest_30d={'bike': 3.5, 'run': 0.5}),
                              {}, 'Sat', [event], strength=st)
        race = next(w for w in t['weeks'] if w['start'] == '2027-02-22')
        self.assertNotIn('strength', race['sports'])
        self.assertFalse(race['sports'].get('run', {}).get('sessions'))

    def test_a_rebuild_carries_on_the_strength_stage(self):
        from trainingload.plan import strength as sm
        goal = dict(id='g', name='Fondo', start='2027-05-15', end='', type='race', priority='A', sport='bike',
                    discipline='gran_fondo', duration_h=6)
        st = dict(sessions='auto', equipment='gym', profile=sm.profile_for('gran_fondo'), maxes={})
        state = dict(ctl=50, atl=50, hours_4wk={'bike': 8}, longest_30d={'bike': 3.5})
        start, rf = date(2027, 1, 4), date(2027, 2, 15)

        def stages(s0):
            t = periodise.targets(s0, goal, demand.profile(goal), 'balanced', {'min': 6, 'max': 10}, ['bike'], state,
                                  {}, 'Sat', [goal], strength=st, origin=start)
            return {w['start']: (w['sports']['strength']['stage'], w['sports']['strength']['stage_week'])
                    for w in t['weeks'] if 'strength' in w['sports']}
        whole, rebuilt = stages(start), stages(rf)
        self.assertEqual({k: v for k, v in whole.items() if k >= str(rf)}, rebuilt)

    def test_openers_and_a_test_fit_their_day(self):
        self.assertLessEqual(library.minutes(library.test_session('bike')['steps']), 60)
        self.assertLessEqual(library.minutes(library.test_session('run')['steps']), 60)
        self.assertEqual(library.minutes(library.opener('bike', 30)['steps']), 30)
        self.assertIsNone(library.opener('bike', 15))


class SessionsCsv(unittest.TestCase):
    def test_two_sessions_a_day_with_slots(self):
        rows = [dict(week='1', day='Tue', slot='1', session='Ride', hours='1', planned_tss='50', sport='bike'),
                dict(week='1', day='Tue', slot='2', session='Run', hours='0.5', planned_tss='30', sport='run')]
        sched = projection.project(projection.parse_sessions(rows), date(2027, 1, 4), 40, 40)
        tue = sched[1]
        self.assertEqual((tue[4], tue[5], tue[6], tue[9]), ('Ride + Run', 1.5, 80, ''))
        with self.assertRaisesRegex(DataError, 'line 3: week 1 Tue already has a session .line 2.. .*slot 2'):
            projection.parse_sessions([rows[0], dict(rows[1], slot='1')])


def tt_plan(skipped=(), pinned=(), set_weeks=None, max_key=3, hours=None):
    """A time-trial plan with days free all week: three key sessions a week, and a plain long ride on Saturday."""
    event = dict(id='goal', name='Goal', start='2027-04-17', end='', type='race', priority='A', sport='bike',
                 discipline='time_trial', duration_h=None)
    prof, start = demand.profile(event), date(2026, 12, 14)
    state = dict(ctl=60, atl=60, hours_4wk={'bike': 9.0}, longest_30d={'bike': 2.5})
    wh = hours or {'min': 9, 'max': 12}
    t = periodise.targets(start, event, prof, 'balanced', wh, ['bike'], state, {}, 'Sat', [event], run_minimum=False, set_weeks=set_weeks)
    ss, d = place.plan_weeks(t, prof, event, [event], {}, TH, 'balanced', max_key, 'Sat', pinned, state, skipped=skipped)
    ss, d2 = guard.check(ss, t, state, wh, [event], TH)
    return t, ss, d + d2


def out_of(s, **kw):
    """A placed session as plan.json's skipped has it, read by build.read_skipped."""
    return dict(dict(date=s['date'], sport=s['sport'], hours=s['hours'], zones=s['zones'], key=bool(s.get('key')),
                     long=s['family'] == 'long', strength=False), **kw)


class YourWeeks(unittest.TestCase):
    """Work inside the long ride, weeks the athlete set and sessions taken out (ADR 0066)."""
    def week(self, ss, n):
        return [s for s in ss if s['week'] == n]

    def test_a_key_session_with_no_day_of_its_own_goes_inside_the_long_ride(self):
        t, ss, _ = tt_plan()
        long = [s for s in ss if '_long_' in s['template']]
        self.assertGreater(len(long), 3)
        plain = {(s['date'], s['hours']) for s in tt_plan(max_key=2)[1] if s['family'] == 'long'}
        for s in long:
            wk = self.week(ss, s['week'])
            self.assertEqual(sum(1 for x in wk if x.get('key') and x['family'] != 'long'), 2)   # Tue, Thu and in the ride
            self.assertTrue(s['key'])
            self.assertIn((s['date'], s['hours']), plain)   # no longer than without
            self.assertGreaterEqual(s['steps'][0][0], library.LONG_WORK_LEAD)
            self.assertEqual((s['steps'][0][1], s['steps'][-1][1]), ('z2', 'z2'))
            work = sum(m for z, m in s['zones'].items() if z in ('z3', 'z4'))
            self.assertTrue(10 <= work <= 60, (s['name'], work))
            self.assertLessEqual(s['zones'].get('z4', 0), 30)
        off = {w['week'] for w in t['weeks'] if w['recovery'] or w['phase'] == 'Taper'}
        self.assertFalse(off & {s['week'] for s in long})
        self.assertFalse([s for s in tt_plan(max_key=2)[1] if '_long_' in s['template']])   # two were asked for: two

    def test_work_in_a_long_ride_raises_the_level_a_rebuild_starts_from(self):
        row = dict.fromkeys(build.SESSION_COLUMNS, '')
        rows = [list(dict(row, week='1', key='1', template=x).values()) for x in ('bike_long_sweet_spot', 'bike_long_durability')]
        self.assertEqual(build._levels([], rows, 3), {'sweet_spot': 4})

    def test_a_long_ride_too_short_for_the_work_takes_none(self):
        self.assertIsNone(library.long_with_work('bike', 1.0, 'bike_threshold', 40, 5))
        s = library.long_with_work('bike', 4.0, 'bike_threshold', 60, 5)   # room for more, but threshold stops at 30 min
        self.assertEqual(library.zone_minutes('bike', s['steps'])['z4'], 30)
        for h in (1.5, 2.0, 2.5, 4.0):
            for tid in ('bike_threshold', 'bike_sweet_spot', 'bike_tempo'):
                for level in range(1, 11):
                    s = library.long_with_work('bike', h, tid, 45, level)
                    if s:
                        self.assertAlmostEqual(library.minutes(s['steps']), h * 60, places=3)
                        self.assertGreaterEqual(s['steps'][2][0], library.LONG_WORK_TAIL)

    def test_a_skipped_session_stays_out_and_its_hours_go_nowhere_else(self):
        _, ss, _ = tt_plan()
        wk = self.week(ss, 6)
        easy = next(s for s in wk if s['family'] == 'endurance')
        key = next(s for s in wk if s.get('key') and s['family'] != 'long')
        long = next(s for s in wk if s['family'] == 'long')
        for s in (easy, key, long):
            again = self.week(tt_plan(skipped=[out_of(s)])[1], 6)
            self.assertFalse([x for x in again if x['date'] == s['date']], s['name'])
            self.assertAlmostEqual(sum(x['hours'] for x in again), sum(x['hours'] for x in wk) - s['hours'], delta=0.3)
        self.assertLess(sum(1 for x in self.week(tt_plan(skipped=[out_of(key)])[1], 6) if x.get('key')), sum(1 for x in wk if x.get('key')))
        self.assertFalse([x for x in self.week(tt_plan(skipped=[out_of(long)])[1], 6) if x['family'] == 'long'])

    def test_a_week_you_set_has_its_hours_and_the_others_build_on_as_before(self):
        t0, _, _ = tt_plan()
        mon = t0['weeks'][5]['start']
        t, ss, d = tt_plan(set_weeks={mon: {'hours': 5, 'easy': True}})
        self.assertAlmostEqual(sum(s['hours'] for s in self.week(ss, 6)), 5, delta=0.3)
        self.assertLessEqual(sum(1 for s in self.week(ss, 6) if s.get('key')), 1)
        self.assertIn('week_set', {x['rule'] for x in t['decisions']})
        rec = next(w['week'] for w in t0['weeks'][1:] if w['recovery'])   # sized from the week before it, unless you set that
        t, _, _ = tt_plan(set_weeks={t0['weeks'][rec - 2]['start']: {'hours': 3}})
        self.assertAlmostEqual(t['weeks'][rec - 1]['hours'], t0['weeks'][rec - 1]['hours'], delta=0.2 * t0['weeks'][rec - 1]['hours'])
        t, ss, d = tt_plan(set_weeks={mon: {'hours': 14}})   # more than the plan's most: your choice, no warning
        self.assertFalse([x for x in d if x['rule'] == 'weekly_hours' and x['week'] == 6])
        rec = next(w for w in t0['weeks'] if w['recovery'])
        t, _, _ = tt_plan(set_weeks={rec['start']: {'easy': False}})
        self.assertGreater(t['weeks'][rec['week'] - 1]['hours'], 1.2 * rec['hours'])

    def test_a_skip_in_a_week_you_set_keeps_the_weeks_hours(self):
        t0, ss, _ = tt_plan()
        s = next(s for s in self.week(ss, 6) if s['family'] == 'endurance')
        _, ss, _ = tt_plan(set_weeks={t0['weeks'][5]['start']: {'hours': 7}}, skipped=[out_of(s)])
        self.assertAlmostEqual(sum(x['hours'] for x in self.week(ss, 6)), 7, delta=0.3)
        self.assertFalse([x for x in self.week(ss, 6) if x['date'] == s['date']])

    def test_no_benchmark_test_near_one_you_set(self):
        _, ss, _ = tt_plan()
        test = next(s for s in ss if s['family'] == 'test')
        mine = dict(test, date=test['date'] - timedelta(days=10), slot=1, template='pinned', name='FTP ramp test (Zwift)', family='pinned')
        _, ss, _ = tt_plan(pinned=[mine])
        self.assertFalse([s for s in ss if s['family'] == 'test'])
        _, ss, _ = tt_plan(pinned=[dict(mine, name='Contest ride')])
        self.assertTrue([s for s in ss if s['family'] == 'test'])


class StandIn(unittest.TestCase):
    """A trip that allows only another sport: that sport fills in, easy and within what the athlete is used to (ADR 0067)."""
    def plan(self, recent=0.5, longest=0.5, type='travel', limits='only:run', sport='bike', pinned=(), set_weeks=None, run_minimum=True):
        goal = dict(id='goal', name='Goal', start='2027-04-17', end='', type='race', priority='A', sport=sport,
                    discipline='time_trial' if sport == 'bike' else '10k', duration_h=None)
        evs = [goal, event('Trip', '2026-12-21', '2027-01-03', type=type, limits=limits)]
        prof, wh = demand.profile(goal), {'min': 7, 'max': 12}
        state = dict(ctl=60, atl=60, hours_4wk={'bike': 7.0, 'run': recent}, longest_30d={'bike': 2.5, 'run': longest})
        t = periodise.targets(START, goal, prof, 'balanced', wh, [sport], state, {}, 'Sat', evs, run_minimum=run_minimum,
                              set_weeks=set_weeks)
        ss, d = place.plan_weeks(t, prof, goal, evs, {}, TH, 'balanced', 3, 'Sat', pinned, state)
        ss, d2 = guard.check(ss, t, state, wh, evs, TH)
        return t, {n: [s for s in ss if s['week'] == n] for n in range(1, 6)}, t['decisions'] + d + d2

    def test_easy_runs_stand_in_for_the_rides(self):
        t, wk, d = self.plan()
        self.assertEqual([len(wk[n]) for n in (2, 3)], [3, 3])
        for s in wk[2] + wk[3]:
            self.assertEqual((s['sport'], set(s['zones'])), ('run', {'z2'}))
            self.assertIn('Trip allows only run', s['why'])
            self.assertLessEqual(s['hours'], 0.61)   # 110% of the longest, a week at a time
        self.assertNotIn('run_spike', rules(d))      # so the guard has nothing to cut
        days = [s['date'] for s in wk[2]]
        self.assertTrue(all((b - a).days > 1 for a, b in zip(days, days[1:])))
        self.assertIn('stand_in', rules(d))
        self.assertTrue([s for s in wk[4] if s['sport'] == 'bike'])   # home again

    def test_no_more_running_than_the_athlete_is_used_to(self):
        for recent, longest, most in ((3, 1.2, 3.9), (0, 0, 1.1), (1.5, 0.75, 1.96)):
            _, wk, _ = self.plan(recent, longest, run_minimum=False)
            for n in (2, 3):
                self.assertTrue(0.9 <= sum(s['hours'] for s in wk[n]) <= most + 0.05, (recent, [s['hours'] for s in wk[n]]))

    def test_only_a_trip_and_never_more_than_the_hours_lost(self):
        for kw in (dict(type='injury'), dict(type='medical'), dict(limits='only:swim'), dict(limits='no:bike')):
            _, wk, d = self.plan(**kw)
            self.assertNotIn('stand_in', rules(d), kw)
        _, wk, _ = self.plan(3, 1.2, set_weeks={'2026-12-21': {'hours': 1.5}})
        self.assertLessEqual(sum(s['hours'] for s in wk[2]), 1.55)

    def test_runs_you_set_count(self):
        mine = [dict(date=date(2026, 12, d), slot=1, sport='run', name='My run', hours=0.5, planned_tss=30, key=False,
                     template='pinned', family='pinned', structure='', zones={'z2': 30}, steps=[], why='') for d in (22, 24)]
        _, wk, _ = self.plan(pinned=mine)
        self.assertEqual(len(wk[2]), 3)

    def test_rides_stand_in_for_a_runner(self):
        _, wk, _ = self.plan(sport='run', limits='only:bike', longest=1)
        self.assertEqual({s['sport'] for s in wk[2]}, {'bike'})
        self.assertGreater(len(wk[2]), 2)


class EndToEnd(unittest.TestCase):
    def setUp(self):
        self.t = TempRoot(CONFIG).__enter__()
        acts = [activity(f'garmin:{i}', f'2026-11-{10 + 2 * i:02d} 08:00:00', hours=2.0 + i / 10, np_w=190, avg_hr=140)
                for i in range(10)]
        service.ingest(self.t.paths, self.t.write('a.json', bundle(acts)))
        self.run_dir, _ = analyse.run_analysis(self.t.paths, date(2026, 12, 2))
        with open(self.t.paths.events_file, 'w', encoding='utf-8') as f:
            f.write('name,start,end,type,priority,sport,discipline,duration_h,limits\n'
                    'Fondo,2027-03-20,,race,A,bike,gran_fondo,6,\n')
        self.folder = os.path.join(self.t.paths.plans, '2026_12_02 plan')
        os.makedirs(self.folder)
        files.write_json(os.path.join(self.folder, 'plan.json'), {
            'start': '2026-12-07', 'mode': 'generate', 'weekly_hours': {'min': 5, 'max': 9}, 'working': {'ftp_w': 260}})

    def tearDown(self):
        self.t.__exit__(None, None, None)

    def tl_plan(self):
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf), mock.patch.dict(os.environ, {'TRAININGLOAD_ROOT': self.t.dir}):
            try:
                tl.main(['plan', self.folder, '--no-open', '--json'], host=FakeHost())
            except DataError:
                pass   # reported on stdout first
        return json.loads(buf.getvalue())

    def test_sessions_schedule_and_dashboard(self):
        d = self.tl_plan()
        self.assertTrue(d['ok'], d)
        rows = files.read_csv(os.path.join(self.folder, 'sessions.csv'))
        self.assertEqual(list(rows[0])[:8], ['week', 'phase', 'day', 'slot', 'date', 'sport', 'session', 'hours'])
        sched = files.read_csv(os.path.join(self.folder, 'plan_schedule.csv'))
        self.assertEqual(sched[0]['date'], '2026-12-07')
        self.assertEqual(sum(float(r['planned_tss']) for r in sched), sum(float(r['planned_tss']) for r in rows))
        meta = files.read_json(os.path.join(self.folder, 'plan_meta.json'))
        self.assertEqual(meta['mode'], 'generate')
        key = next(r for r in rows if r['key'] == '1' and r['template'] != 'race')
        self.assertIn(' W', key['structure'])
        self.assertTrue(d['sessions'] and d['summary']['sessions'] == len(rows))
        page = dashboard.build(self.t.paths, self.run_dir)   # the dashboard shows a generated plan as any plan
        data = json.loads(re.search(r'const DATA = (\{.*?\});\n', files.read_text(page)).group(1))
        self.assertEqual(len(data['plan']), len(sched))
        self.assertTrue(any(r['session'].startswith('Long ride') for r in data['plan']))

    def test_pinned_rows_survive_a_rebuild(self):
        self.tl_plan()
        path = os.path.join(self.folder, 'sessions.csv')
        rows = files.read_csv(path)
        i = next(n for n, r in enumerate(rows) if r['week'] == '3' and r['key'] == '1')
        rows[i] = dict(rows[i], session='Club ride', hours='2.0', planned_tss='120', pinned='1', key='1', template='pinned')
        files.write_csv(path, list(rows[0]), [list(r.values()) for r in rows])
        self.tl_plan()
        again = files.read_csv(path)
        kept = [r for r in again if r['pinned'] == '1']
        self.assertEqual([(r['date'], r['session'], r['hours']) for r in kept], [(rows[i]['date'], 'Club ride', '2.0')])
        same_day = [r for r in again if r['date'] == rows[i]['date'] and not r['template'].startswith('strength')]
        self.assertEqual(len(same_day), 1)   # strength may follow it (ADR 0035): hard days hard
        neighbours = [r for r in again if r['key'] == '1' and abs((date.fromisoformat(r['date']) -
                                                                   date.fromisoformat(rows[i]['date'])).days) == 1]
        self.assertFalse(neighbours)   # the pinned key session is a hard day: no key session next to it

    def test_a_hand_written_sessions_csv_is_not_replaced(self):
        files.write_csv(os.path.join(self.folder, 'sessions.csv'), ['week', 'phase', 'day', 'session', 'hours', 'planned_tss'],
                        [[1, 'Base', 'Tue', 'Z2', 1.5, 75]])
        d = self.tl_plan()
        self.assertFalse(d['ok'])
        self.assertIn('written by hand', d['error'])
        self.assertEqual(len(files.read_csv(os.path.join(self.folder, 'sessions.csv'))), 1)


START = date(2026, 12, 14)


def event(name, start, end=None, type='race', limits='', **kw):
    return dict(dict(id=name, name=name, start=str(start), end=str(end or start), type=type, priority='', sport='',
                     discipline='', duration_h=None, status='', _limits=events.parse_limits(limits)[0]), **kw)


class Inputs(unittest.TestCase):
    def test_the_goal(self):
        gone = event('Gone', '2027-03-01', priority='A', status='dns')
        self.assertEqual(build.pick_event([gone, ULTRA], None, START)['name'], '600k')
        with self.assertRaisesRegex(DataError, 'withdrawn'):
            build.pick_event([gone], 'Gone', START)
        with self.assertRaisesRegex(DataError, 'cycling and running'):
            demand.require_supported(event('Tri', '2027-06-01', sport='multi'))
        demand.require_supported(ULTRA)

    def test_sessions_csv_is_checked(self):
        row = dict(week='1', day='Tue', session='x', hours='1', planned_tss='50')
        for bad, why in ((dict(hours='-1'), 'negative'), (dict(planned_tss='nan'), 'negative'),
                         (dict(date='2027-01-07'), "isn't Tue of week 1"), (dict(date='7/1/27'), 'YYYY-MM-DD')):
            with self.assertRaisesRegex(DataError, why):
                projection.parse_sessions([dict(row, **bad)], start=MON)
        projection.parse_sessions([dict(row, date='2027-01-05')], start=MON)

    def test_a_byte_order_mark(self):
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, 'sessions.csv')
            with open(path, 'w', encoding='utf-8-sig') as f:
                f.write('week,day\n1,Mon\n')
            self.assertEqual((files.read_csv(path)[0]['week'], files.read_csv_header(path)), ('1', ['week', 'day']))
