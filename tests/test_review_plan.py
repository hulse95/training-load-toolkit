"""Regression tests for the findings of the plan review (December 2026)."""
import os, tempfile, unittest
from datetime import date, timedelta

from tests.test_plan_adapt import MON, TH, act, run, session, week
from tests.test_plan_generate import STATE, ULTRA
from trainingload.plan import adapt, build, demand, guard, library, periodise, place, projection, revise, workout
from trainingload.athlete import events
from trainingload.platform import files
from trainingload.platform.errors import DataError

START = date(2026, 12, 14)


def event(name, start, end=None, type='race', limits='', **kw):
    return dict(dict(id=name, name=name, start=str(start), end=str(end or start), type=type, priority='', sport='',
                     discipline='', duration_h=None, status='', _limits=events.parse_limits(limits)[0]), **kw)


def day(i):
    return MON + timedelta(days=i)


def generate(evs=(), start=START, availability=None, pinned=(), strength=False):
    """(targets, sessions) of a plan for the ULTRA event."""
    evs, prof, hours = [ULTRA, *evs], demand.profile(ULTRA), {'max': 12, 'min': 6}
    st = dict(profile='bike_ultra', equipment='gym', sessions='auto', maxes=[]) if strength else None
    t = periodise.targets(start, ULTRA, prof, 'balanced', hours, ['bike'], STATE, availability, 'Sat', evs, strength=st)
    s, _ = place.plan_weeks(t, prof, ULTRA, evs, availability or {}, TH, 'balanced', 3, 'Sat', pinned, STATE, strength=st)
    return t, guard.check(s, t, STATE, hours, evs, TH)[0]


def stored(s, **kw):
    """A session as read back from sessions.csv."""
    return revise.normalise(dict(dict(week='1', day='Mon', slot=str(s['slot']), date=str(s['date']), sport=s['sport'],
                                      session=s['session'], hours=str(s['hours']), planned_tss=str(s['planned_tss']),
                                      key=str(int(s['key'])), template=s['template'], steps=workout.encode(s['steps']),
                                      why=s['why']), **kw), MON, {})


def off(hours=0, sport='any'):
    return dict(max_h=hours, sport=sport, slots=2)


class Adapt(unittest.TestCase):
    def changes(self, sessions, acts=(), today=MON, **kw):
        return run(sessions, list(acts), today, **kw)[2]

    def test_a_new_limit_reaches_sessions_adapted_before(self):
        s = stored(session(day(3), 'easy', 1.0, 'run'), why='Adapted 2027-01-04: x')
        c, = self.changes([s], events=[event('inj', day(0), day(9), 'injury', 'no:run')])
        self.assertEqual(c['action'], 'drop')

    def test_max_h_shortens(self):
        c = self.changes(week(), events=[event('camp', day(0), day(6), 'camp', 'max_h:1')])
        after = {x['date']: x['after'] for x in c}
        self.assertEqual({d: s['hours'] <= 1.0 for d, s in after.items()}, {day(1): True, day(5): True, day(6): True})
        self.assertTrue(after[day(1)]['key'])   # a shorter session of the same kind

    def test_max_h_is_for_the_whole_day(self):
        two = [session(day(1), 'easy', 0.75), session(day(1), 'easy', 0.75, 'run', slot=2)]
        c, = self.changes(two, events=[event('camp', day(0), day(6), 'camp', 'max_h:1')])
        self.assertEqual((c['slot'], c['action']), (2, 'replace'))
        self.assertLessEqual(c['after']['hours'], 0.25)

    def test_caps_read_the_steps(self):
        vo2 = stored(session(day(1), 'bike_vo2', 1.2))
        tempo = library.finish('bike', library.long_session('bike', 3, 'tempo', 40), TH)
        tempo = stored(dict(tempo, date=day(3), slot=1, session=tempo['name'], why=''))
        capped = lambda cap: {c['date'] for c in self.changes([vo2, tempo], events=[
            event('inj', day(0), day(9), 'injury', 'cap:' + cap)])}
        self.assertEqual((capped('z5'), capped('z4'), capped('z2')), (set(), {day(1)}, {day(1), day(3)}))

    def test_a_missed_key_session_moves_only_to_a_day_that_allows_it(self):
        moved = lambda **kw: [c['to_date'] for c in self.changes(week(), today=day(2), **kw) if c['action'] == 'move']
        self.assertEqual(moved(), [day(2)])
        self.assertEqual(moved(events=[event('flu', day(2), day(4), 'illness')]), [])
        self.assertEqual(moved(events=[event('trip', day(2), day(9), 'travel', 'only:run')]), [])
        self.assertEqual(moved(availability={d: off(3, 'run') for d in ('Wed', 'Thu', 'Fri')}), [])

    def test_every_key_session_can_be_eased(self):
        for tid, t in library.KEYS.items():
            for level in range(1, 11):
                f = library.finish(t['sport'], library.key_session(tid, 30, level), TH)
                s = dict(f, date=MON, slot=1, session=f['name'], pinned=0, why='')
                with self.subTest(s['session']):
                    if not adapt.over_cap(s, 'z3'):   # below threshold already: an amber day leaves it (ADR 0046)
                        self.assertEqual(self.changes([s], readiness='warning'), [])
                        continue
                    c, = self.changes([s], readiness='warning')
                    self.assertFalse(adapt.over_cap(c['after'], 'z3'))
                    self.assertLessEqual(c['after']['hours'], s['hours'])
                    self.assertLessEqual(c['after']['planned_tss'], s['planned_tss'] + 0.5)

    def test_the_return_counts_from_the_end_of_the_illness(self):
        acts = [act(f'r{i}', day(i), 0.5, 20) for i in (3, 4, 5)]
        c = [x for x in self.changes(week() + week(day(7)), acts, day(6), events=[event('flu', day(-3), day(0), 'illness')])
             if x['rule'] == 'return_ramp']
        self.assertEqual([x['date'] for x in c], [day(6)])   # day 6 of 7; the week after is as planned
        self.assertIn('day 6 of 7', c[0]['reason'])

    def test_a_gradual_return_follows_a_trips_limits(self):
        c = self.changes(week(), [act('z', day(-9), 1, 50)], events=[event('trip', day(2), day(12), 'travel', 'only:run')])
        self.assertEqual({x['after']['sport'] for x in c if x['after'] and x['date'] >= day(2)}, {'run'})
        self.assertEqual(len({(x['date'], x['slot']) for x in c}), len(c))   # one change a session
        self.assertEqual(next(x for x in c if x['date'] == day(5))['before']['hours'], 3.0)   # from what was planned

    def test_a_recovery_session_is_not_eased_into_endurance(self):
        f = library.finish('bike', library.easy('bike', 0.75, 'z1'), TH)
        s = dict(f, date=MON, slot=1, session=f['name'], pinned=0, why='')
        c, = self.changes([s], [act('z', day(-9), 1, 50)])
        self.assertEqual(set(c['after']['zones']), {'z1'})


class Generate(unittest.TestCase):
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


    def test_a_race_without_a_priority_is_a_c_race(self):
        t, s = generate([event('Local', '2027-02-14', sport='bike')])
        race, = [x for x in s if x['date'] == date(2027, 2, 14)]
        self.assertEqual((race['template'], race['priority']), ('race', 'C'))
        self.assertTrue(any('no priority, so a C race' in d['message'] for d in t['decisions']))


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


if __name__ == '__main__':
    unittest.main()
