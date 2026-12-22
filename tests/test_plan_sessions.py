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
        self.assertIn('4:38-4:27/km', r['structure'])       # 97-101% of threshold speed at 4:30/km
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


class EndToEnd(unittest.TestCase):
    def setUp(self):
        self.t = TempRoot(CONFIG).__enter__()
        acts = [activity(f'garmin:{i}', f'2026-11-{10 + 2 * i:02d} 08:00:00', hours=2.0 + i / 10, np_w=190, avg_hr=140)
                for i in range(10)]
        service.ingest(self.t.paths, self.t.write('a.json', bundle(acts)))
        self.run_dir, _ = analyse.run_analysis(self.t.paths, date(2026, 12, 2))
        with open(self.t.paths.events_file, 'w') as f:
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
