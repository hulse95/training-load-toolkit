"""Adapting a plan to what was done and to readiness (ADR 0026): matching, the policy, progression, tl plan adapt."""
import contextlib, io, json, os, time, unittest
from datetime import date, timedelta
from unittest import mock

from tests.helpers import CONFIG, TempRoot, activity, bundle
from tests.test_tl import FakeHost
from trainingload.cli import analyse, tl
from trainingload.domain import matching
from trainingload.ingestion import service
from trainingload.platform import files
from trainingload.platform.errors import DataError
from trainingload.plan import adapt, build, library, revise, strength, workout
from trainingload.athlete import events

TH = {'ftp_w': 250, 'run_threshold_pace': 260}
MON = date(2027, 1, 4)


def session(day, template, hours, sport='bike', slot=1):
    """A planned session: template is a library key template, 'long', 'easy' or 'race'."""
    if template in library.KEYS:
        s = library.key_session(template, 30, 4)
    elif template == 'long':
        s = library.long_session(sport, hours)
    elif template == 'race':
        s = dict(template='race', family='race', key=True, name='RACE', steps=[(hours * 60, (0.8, 0.8), '')])
    else:
        s = library.easy(sport, hours)
    f = library.finish(sport, s, TH)
    return dict(f, date=day, slot=slot, session=f['name'], pinned=0, why='')


def week(monday=MON):
    d = lambda i: monday + timedelta(days=i)
    return [session(d(1), 'bike_threshold', 1.2), session(d(2), 'easy', 1.0), session(d(3), 'easy', 1.0),
            session(d(5), 'long', 3.0), session(d(6), 'easy', 1.5)]


def act(uid, day, hours, tss, sport='bike'):
    return dict(uid=uid, date=day, sport=sport, hours=hours, tss=tss, name=uid)


def did(sessions, upto, skip=()):
    """Activities that do every session before `upto` except those on the `skip` dates."""
    return [act(f'a{i}', s['date'], s['hours'], s['planned_tss']) for i, s in enumerate(sessions)
            if s['date'] < upto and s['date'] not in skip]


def run(sessions, acts, today, readiness='good', tsb=-10, events=(), availability=None):
    matched, extras = matching.match(sessions, acts, today)
    return matched, extras, adapt.propose(sessions, matched, extras, acts, today, readiness, tsb, list(events),
                                          availability or {}, TH)



def minutes(steps):
    """A session's minutes from its steps: zone time, or a strength session's sets and rests (ADR 0035)."""
    return strength.minutes(steps) if steps and steps[0][0] == 'exercise' else library.minutes(steps)

class Matching(unittest.TestCase):
    def test_an_activity_counts_only_on_its_own_day(self):
        plan = week()
        acts = [act('x', MON + timedelta(days=1), 2.0, 100),         # Tue threshold, done
                act('y', MON + timedelta(days=2), 0.5, 20),          # Wed's easy ride, cut short
                act('z', MON + timedelta(days=4), 3.0, 120),         # as long as Sat's ride, the day before it
                act('w', MON + timedelta(days=3), 0.5, 40, 'run')]   # a run nobody planned
        m, extras, _ = run(plan, acts, MON + timedelta(days=6))
        st = {x['session']['date'].weekday(): x['status'] for x in m}
        self.assertEqual(st, {1: 'done', 2: 'partial', 3: 'missed', 5: 'missed', 6: 'pending'})
        self.assertEqual([a['uid'] for a in extras], ['z', 'w'])
        sat = MON + timedelta(days=5)                                 # nor by a correction
        m, extras = matching.match(plan, acts, MON + timedelta(days=6), [dict(date=str(sat), slot=1, uid='z')])
        self.assertEqual([x['status'] for x in m if x['session']['date'] == sat], ['missed'])
        self.assertIn('z', [a['uid'] for a in extras])

    def test_a_scrap_of_a_ride_does_not_take_a_session_from_the_real_one(self):
        sat = MON + timedelta(days=5)
        acts = [act('shops', sat, 0.23, 5), act('real', sat, 2.8, 168)]   # Sat's 3 h
        m, extras, _ = run(week(), acts, MON + timedelta(days=6))
        self.assertEqual([x['activity']['uid'] for x in m if x['session']['date'] == sat], ['real'])
        self.assertEqual([a['uid'] for a in extras], ['shops'])
        m, _, _ = run(week(), acts[:1], MON + timedelta(days=6))   # nothing better: the session was started
        self.assertEqual([x['status'] for x in m if x['session']['date'] == sat], ['partial'])

    def test_a_week_that_clearly_left_the_plan_says_so(self):
        plan, sun = week(), MON + timedelta(days=6)
        tss = sum(s['planned_tss'] for s in plan)
        def off(acts):
            m, extras, _ = run(plan, acts, sun)
            return matching.drift(m, extras, tss, sun)
        self.assertIsNone(off(did(plan, sun)))
        self.assertIsNone(off([*did(plan, sun), act('shops', MON, 0.2, 5)]))           # a commute is no drift
        sat = plan[3]
        self.assertEqual(off([*did(plan, sun, skip=[sat['date']]), act('f', MON + timedelta(days=4), 3.0, 120)]),
                         dict(missed=1, extra=1, tss=round(sat['planned_tss'] + 120), last=sat['date']))
        self.assertEqual(off([*did(plan, sun), act('last week', MON - timedelta(days=1), 5.0, 400)]), None)

    def test_a_test_is_the_activity_that_was_one(self):
        sat = MON + timedelta(days=5)
        plan = [dict(session(sat, 'easy', 1.25), key=True, session='FTP test: 20 min all-out'),
                dict(session(sat, 'easy', 0.75, slot=2), key=False, session='Z2 45 min straight after the FTP test')]
        ramp, long = dict(act('ramp', sat, 0.47, 31), event='test'), act('long', sat, 2.54, 88)
        got = lambda acts: [(x['activity'] and x['activity']['uid'], x['status']) for x in matching.match(plan, acts, sat)[0]]
        self.assertEqual(got([ramp, long]), [('ramp', 'done'), ('long', 'done')])      # its length says nothing
        self.assertEqual(got([dict(ramp, event=None), long]), [('long', 'done'), ('ramp', 'partial')])   # nothing says so: by length
        race = dict(session(sat, 'race', 3.0), session='RACE: Club 10')
        m, _ = matching.match([race], [dict(act('r', sat, 0.5, 45), event='race'), act('home', sat, 2.9, 100)], sat)
        self.assertEqual((m[0]['activity']['uid'], m[0]['status']), ('r', 'partial'))

    def test_how_closely_an_activity_kept_to_its_session(self):
        easy = dict(session=1, hours=0.5, planned_tss=34, key=False, family='easy')
        got = lambda hours, tss, work=None, s=easy, **a: matching.judge(dict(s, session='Ride'), dict(hours=hours, tss=tss, event=None, **a), work)
        self.assertEqual(got(0.5, 34), dict(result='done', score=100, parts=dict(time=100, tss=100)))
        self.assertEqual(got(0.88, 79), dict(result='over', score=50, parts=dict(time=57, tss=43)))   # too much is as far off
        self.assertEqual(got(0.25, 17), dict(result='under', score=50, parts=dict(time=50, tss=50)))   # as half of it
        self.assertEqual([got(0.5, t)['result'] for t in (28, 29, 40, 41)], ['under', 'done', 'done', 'over'])
        self.assertEqual(got(0.5, 34, (40, 10)), dict(result='done', score=75, parts=dict(time=100, tss=100, work=25)))   # no intervals
        self.assertEqual(got(0.5, 34, (40, 55))['score'], 100)      # more of them takes nothing off
        self.assertEqual(got(0.25, None), dict(result='under', score=50, parts=dict(time=50)))        # no TSS: by time
        self.assertEqual(got(0, 0), dict(result='done', score=None, parts={}))
        test = dict(easy, key=True, family='key')
        self.assertIsNone(matching.judge(dict(test, session='FTP test'), dict(hours=0.2, tss=9, event='test'))['score'])
        self.assertEqual(matching.judge(dict(test, session='RACE', family='race'), dict(hours=0.2, tss=9, event='race'))['result'], 'done')

    def test_a_ride_that_covers_the_session_beats_a_scrap(self):
        sat = MON + timedelta(days=5)
        got = lambda planned, *hours: run([session(sat, 'easy', planned)], [act(str(h), sat, h, 30) for h in hours], sat)[0][0]['activity']['uid']
        self.assertEqual(got(0.75, 0.34, 2.54), '2.54')
        self.assertEqual(got(1.0, 0.8, 4.0), '0.8')       # nearly all of it: not the long ride beside it

    def test_one_session_does_not_take_the_ride_another_needs(self):
        plan = [session(MON, 'easy', 1.0), session(MON, 'easy', 2.0, slot=2)]
        m, extras, _ = run(plan, [act('long', MON, 2.6, 144), act('longer', MON, 2.8, 168)], MON + timedelta(days=1))
        self.assertEqual([x['activity'] and x['activity']['uid'] for x in m], ['long', 'longer'])
        self.assertEqual(extras, [])

    def test_a_session_and_a_recording_of_no_length(self):
        rest = dict(session(MON, 'easy', 1.0), hours=0, planned_tss=0)
        m, _ = matching.match([rest], [act('x', MON, 0, 0)], MON + timedelta(days=1))
        self.assertEqual(m[0]['status'], 'done')

    def test_matching_a_long_busy_plan_is_quick(self):
        d = lambda i: MON + timedelta(days=i)
        plan = [session(d(i), 'easy', 1.0, slot=n) for i in range(0, 360, 2) for n in (1, 2)]
        acts = [act(f'{i}-{n}', d(i), 0.5 + n / 4, 30) for i in range(0, 360, 2) for n in range(4)]
        start = time.process_time()
        m, _ = matching.match(plan, acts, d(360))
        self.assertTrue(all(x['activity'] for x in m))
        self.assertLess(time.process_time() - start, 5)

    def test_overrides_and_pending_today(self):
        plan = week()
        acts = [act('x', MON + timedelta(days=1), 1.2, 70)]
        m, extras = matching.match(plan, acts, MON + timedelta(days=1), [dict(date=str(MON + timedelta(days=1)), slot=1, uid='')])
        self.assertEqual(m[0]['status'], 'pending')   # today, and the override says it wasn't this activity
        self.assertEqual([a['uid'] for a in extras], ['x'])


class Policy(unittest.TestCase):
    def test_a_key_session_done_a_day_off_is_not_planned_twice(self):
        plan, tue, wed = week(), MON + timedelta(days=1), MON + timedelta(days=2)
        key = plan[0]
        as_much = lambda day: act('Hard ride', day, key['hours'], key['planned_tss'])
        for day in (MON, wed):                                            # Tuesday's, the day before or after
            _, _, changes = run(plan, [as_much(day)], MON + timedelta(days=3))
            self.assertEqual([c['action'] for c in changes if c['rule'] == 'missed_key'], ['missed'])
            self.assertIn('Hard ride', next(c['reason'] for c in changes if c['rule'] == 'missed_key'))
        _, _, changes = run(plan, [act('short', wed, 0.5, 20)], MON + timedelta(days=3))
        self.assertIn('move', [c['action'] for c in changes])             # less than it: still moved
        _, _, changes = run(plan, [as_much(MON)], tue)                    # on the day itself: easy instead
        self.assertEqual([(c['rule'], c['after']['key']) for c in changes], [('done_early', False)])
        self.assertEqual(run(plan, [act('run', MON, 1.2, 99, 'run')], tue)[2], [])

    def test_a_missed_key_session_moves_once_replacing_an_easy_one(self):
        plan = week()
        wed = MON + timedelta(days=2)
        m, _, changes = run(plan, did(plan, wed, skip=[MON + timedelta(days=1)]), wed)
        moves = [c for c in changes if c['action'] == 'move']
        self.assertEqual([(c['before']['template'], c['to_date']) for c in moves], [('bike_threshold', wed)])
        self.assertEqual([c['before']['date'] for c in changes if c['action'] == 'drop'], [wed])   # the easy ride
        after = adapt.apply(plan, changes)
        self.assertLessEqual(sum(s['hours'] for s in after), sum(s['hours'] for s in plan))   # nothing made up
        # once moved, a second look the same day changes nothing
        _, _, again = run(after, did(plan, wed, skip=[MON + timedelta(days=1)]), wed)
        self.assertFalse([c for c in again if c['action'] in ('move', 'drop', 'replace')])

    def test_a_missed_key_session_is_dropped_when_no_day_keeps_the_spacing(self):
        plan = week()
        fri = MON + timedelta(days=4)   # Sat is the long ride: Fri is next to it
        _, _, changes = run(plan, did(plan, fri, skip=[MON + timedelta(days=1)]), fri)
        self.assertEqual([(c['action'], c['rule']) for c in changes if c['before']['template'] == 'bike_threshold'],
                         [('missed', 'missed_key')])
        self.assertFalse([c for c in changes if c['action'] == 'move'])

    def test_readiness_only_ever_subtracts(self):
        plan = week()
        tue = MON + timedelta(days=1)
        for level in ('good', 'warning', 'serious'):
            _, _, changes = run(plan, did(plan, tue), tue, readiness=level)
            after = {(s['date'], s['slot']): s for s in adapt.apply(plan, changes)}
            for s in plan:
                a = after.get((s['date'], s['slot']))
                if a:
                    self.assertLessEqual(a['hours'], s['hours'] + 1e-9, level)
                    self.assertLessEqual(a['planned_tss'], s['planned_tss'] + 0.5, level)
            today = after[(tue, 1)]
            if level == 'good':
                self.assertEqual(today['template'], 'bike_threshold')
            elif level == 'warning':   # same time, below threshold
                self.assertEqual(today['template'], 'bike_sweet_spot')
                self.assertTrue(today['key'])
                self.assertFalse([z for z in ('z4', 'z5', 'z6') if today['zones'].get(z)])
                self.assertAlmostEqual(today['hours'], plan[0]['hours'], delta=0.05)
            else:
                self.assertEqual(today['template'], 'bike_recovery')
                self.assertLessEqual(today['hours'], 1.0)

    def test_cap_intensity_does_what_the_advice_says(self):
        tue = MON + timedelta(days=1)
        def after(s, level='warning'):
            _, _, ch = run([s], [], tue, readiness=level)
            return adapt.apply([s], ch)[0]
        for tid in ('bike_sweet_spot', 'bike_tempo', 'run_tempo'):   # already below threshold: as planned
            s = session(tue, tid, 1.2, sport=tid.split('_')[0])
            self.assertEqual(after(s)['session'], s['session'])
        self.assertEqual(after(session(tue, 'run_threshold', 1.0, sport='run'))['template'], 'run_tempo')   # 65 min
        by_hand = lambda name: dict(date=tue, slot=1, sport='bike', session=name, hours=1.25, planned_tss=85, key=True,
                                    family='', template='', zones={}, steps=[], pinned=0, why='')
        self.assertEqual(after(by_hand('FTP intervals 5x5'))['template'], 'bike_sweet_spot')
        self.assertEqual(after(by_hand('Sweet spot 3x12'))['session'], 'Sweet spot 3x12')
        self.assertEqual(after(by_hand('Club ride'))['template'], 'bike_endurance')   # doesn't say how hard
        self.assertEqual(after(by_hand('FTP intervals 5x5'), 'serious')['template'], 'bike_recovery')

    def test_no_strength_on_a_red_day(self):
        tue = MON + timedelta(days=1)
        gym = dict(date=tue, slot=1, sport='other', session='Strength 45 min', hours=0.75, planned_tss=25, key=False,
                   family='strength', template='strength', zones={}, steps=[], pinned=0, why='')
        self.assertEqual([c['action'] for c in run([gym], [], tue, readiness='serious')[2]], ['drop'])
        self.assertEqual(run([gym], [], tue, readiness='warning')[2], [])

    def test_a_test_on_a_day_that_isnt_green_moves_to_a_free_day(self):
        tue = MON + timedelta(days=1)
        test = dict(date=tue, slot=1, sport='bike', session='FTP test: 20 min all-out', hours=1.25, planned_tss=85, key=True,
                    family='', template='', zones={}, steps=[], pinned=0, why='')
        plan = [test, session(tue + timedelta(days=1), 'easy', 1.0), session(tue + timedelta(days=3), 'bike_threshold', 1.2)]
        event = dict(id='ev-1', name='Spring test', type='test', start=str(tue), end=None)
        for level in ('warning', 'serious'):
            _, _, ch = run(plan, [], tue, readiness=level, events=[event])
            move, = [c for c in ch if c['before']['session'].startswith('FTP test')]
            # Thu and Sat are next to the threshold session of Fri: Sun is the first free day
            self.assertEqual((move['action'], move['rule'], move['to_date']), ('move', 'readiness', tue + timedelta(days=5)), level)
            self.assertIn('Spring test, keeps its date', move['reason'])
            self.assertEqual(adapt.apply(plan, ch)[-1]['session'], test['session'])
        self.assertEqual([c for c in run(plan, [], tue)[2] if c['rule'] == 'readiness'], [])
        full = [test] + [session(tue + timedelta(days=n), 'bike_threshold', 1.2) for n in range(1, 10)]   # no free day
        change = next(c for c in run(full, [], tue, readiness='warning')[2] if c['before'] is test)
        self.assertEqual((change['action'], change['after']['template']), ('replace', 'bike_sweet_spot'))

    def test_unplanned_load_on_an_amber_day_caps_the_next_key_session(self):
        plan = week() + week(MON + timedelta(days=7))
        sun = MON + timedelta(days=6)
        acts = did(plan, sun) + [act('extra', MON + timedelta(days=4), 3.0, 200)]
        for level, want in (('warning', 'bike_sweet_spot'), ('serious', 'bike_endurance')):
            _, _, ch = run(plan, acts, sun, readiness=level)
            self.assertEqual([c['after']['template'] for c in ch if c['rule'] == 'extra_load'], [want])

    def test_a_few_commutes_change_nothing(self):
        plan = week() + week(MON + timedelta(days=7))
        sun = MON + timedelta(days=6)
        most = adapt.EXTRA_MIN * sum(s['planned_tss'] for s in week())
        for tss, want in ((most / 3 - 1, 0), (most / 3 + 1, 1)):
            acts = did(plan, sun) + [act(f'c{i}', MON + timedelta(days=i), 0.2, tss) for i in (1, 2, 3)]
            _, extras, ch = run(plan, acts, sun, readiness='warning')
            self.assertEqual(len(extras), 3)
            self.assertEqual(len([c for c in ch if c['rule'] == 'extra_load']), want)

    def test_extra_load_downgrades_the_next_key_session_only_when_tired(self):
        plan = week() + week(MON + timedelta(days=7))
        sun = MON + timedelta(days=6)
        acts = did(plan, sun) + [act('extra', MON + timedelta(days=4), 3.0, 200)]
        _, _, rested = run(plan, acts, sun, tsb=-10)
        self.assertFalse([c for c in rested if c['rule'] == 'extra_load'])
        _, _, tired = run(plan, acts, sun, tsb=-35)
        down = [c for c in tired if c['rule'] == 'extra_load']
        self.assertEqual([(c['date'], c['after']['template']) for c in down], [(MON + timedelta(days=8), 'bike_endurance')])

    def test_illness_then_a_return_ramp(self):
        plan = week() + week(MON + timedelta(days=7))
        flu = dict(type='illness', name='Flu', start=str(MON + timedelta(days=2)), end=str(MON + timedelta(days=4)))
        today = MON + timedelta(days=2)
        _, _, changes = run(plan, did(plan, today), today, events=[flu])
        dropped = sorted(c['date'] for c in changes if c['action'] == 'drop')
        self.assertEqual(dropped, [MON + timedelta(days=2), MON + timedelta(days=3)])   # nothing while ill
        ramp = {c['date']: c['after'] for c in changes if c['rule'] == 'return_ramp' and c['after']}
        sat = MON + timedelta(days=5)
        self.assertEqual((ramp[sat]['template'], ramp[sat]['hours']), ('bike_endurance', 1.5))   # day 1: half
        self.assertFalse([s for s in ramp.values() if any(s['zones'].get(z) for z in ('z3', 'z4', 'z5', 'z6'))])

    def test_a_week_without_training_starts_a_ramp(self):
        plan = week() + week(MON + timedelta(days=7))
        today = MON + timedelta(days=7)
        acts = [act('old', MON - timedelta(days=3), 1.0, 50)]
        _, _, changes = run(plan, acts, today)
        ramp = [c for c in changes if c['rule'] == 'return_ramp']
        self.assertTrue(ramp)
        self.assertIn('days without training', ramp[0]['reason'])

    def test_limits_from_events(self):
        plan = week() + [session(MON + timedelta(days=4), 'easy', 0.5, sport='run')]
        knee = dict(type='injury', name='Knee', start=str(MON), end=str(MON + timedelta(days=13)), sport='',
                    _limits={'no': ['run'], 'cap': 'z2'})
        _, _, changes = run(plan, [], MON, events=[knee])
        self.assertIn(('drop', 'run'), [(c['action'], c['before']['sport']) for c in changes])
        tue = next(c for c in changes if c['date'] == MON + timedelta(days=1))
        self.assertEqual(tue['after']['template'], 'bike_endurance')

    def test_a_run_only_trip_swaps_rides_for_shorter_runs_from_its_first_day(self):
        plan = week() + week(MON + timedelta(days=7)) + [session(MON + timedelta(days=9), 'easy', 0.75, sport='other')]
        trip = dict(type='holiday', name='USA', start=str(MON + timedelta(days=2)), end=str(MON + timedelta(days=12)),
                    sport='', _limits={'only': ['run']})
        _, _, changes = run(plan, [], MON, events=[trip])
        by = {c['date']: c for c in changes}
        self.assertNotIn(MON + timedelta(days=1), by)                      # before the trip: untouched
        self.assertNotIn(MON + timedelta(days=13), by)                     # after it: untouched
        self.assertNotIn(MON + timedelta(days=9), [c['date'] for c in changes if c['before']['sport'] == 'other'])
        wed = by[MON + timedelta(days=2)]['after']                         # 1 h ride -> 30 min run (first week)
        self.assertEqual((wed['sport'], wed['template'], round(wed['hours'] * 60)), ('run', 'run_endurance', 30))
        sat = by[MON + timedelta(days=5)]['after']                         # the long ride -> long run, capped
        self.assertEqual((sat['sport'], sat['family'], sat['hours']), ('run', 'long', 1.25))
        sat2 = by[MON + timedelta(days=12)]['after']                       # second week: the full cap
        self.assertEqual((sat2['sport'], sat2['family'], sat2['hours']), ('run', 'long', 1.5))
        thu = by[MON + timedelta(days=10)]['after']                        # 1 h ride -> 35 min run
        self.assertEqual(round(thu['hours'] * 60), 35)
        tue = by[MON + timedelta(days=8)]['after']                         # next week's key: a run key session
        self.assertEqual((tue['sport'], tue['template'], tue['key']), ('run', 'run_threshold', True))
        self.assertIn('/km', tue['structure'])
        for c in changes:                                                  # never more time or load
            self.assertLessEqual(c['after']['hours'], c['before']['hours'])
            self.assertLessEqual(c['after']['planned_tss'], c['before']['planned_tss'] + 0.5)
        # run again on the adapted plan: nothing more
        adapted = adapt.apply(plan, changes)
        self.assertEqual(run(adapted, [], MON, events=[trip])[2], [])

    def test_a_hand_written_key_session_is_read_by_its_name(self):
        s = dict(session('x', 'easy', 1.25), key=True, template='', family='easy', session='FTP test: 20 min all-out')
        self.assertEqual(adapt.family_of(s), 'test')
        self.assertEqual(adapt.family_of(dict(s, session='Sweet spot 3x10 min')), 'sweet_spot')


class Progression(unittest.TestCase):
    def test_as_much_a_day_off_is_no_miss(self):
        plan = [session(MON + timedelta(days=1), 'bike_threshold', 1.2)]
        m, extras = matching.match(plan, [act('a', MON + timedelta(days=2), 1.2, plan[0]['planned_tss'])], MON + timedelta(days=3))
        self.assertEqual(m[0]['status'], 'missed')
        self.assertEqual(adapt.progression(m, [], 3, MON + timedelta(days=3), beyond=matching.beyond(m, extras))[0], {'threshold': 4})

    def test_levels_follow_what_was_done(self):
        plan = [session(MON + timedelta(days=7 * i + 1), 'bike_threshold', 1.2) for i in range(5)]
        today = MON + timedelta(days=36)
        acts = [act('a', plan[0]['date'], 1.2, plan[0]['planned_tss']), act('b', plan[1]['date'], 1.2, plan[1]['planned_tss'])]
        # weeks 3 and 4 missed: down a step; week 5 missed again but the count restarted
        acts += [act(f'e{i}', plan[0]['date'] + timedelta(days=i), 1.0, 40, 'run') for i in range(2, 34, 3)]   # still training
        m, _ = matching.match(plan, acts, today)
        levels, steps = adapt.progression(m, acts, 3, today)
        self.assertEqual([s['level'] for s in steps], [4, 5, 5, 4, 4])
        self.assertEqual(levels, {'threshold': 4})
        # a fortnight off costs two steps
        levels, _ = adapt.progression(m[:2], acts[:2], 3, plan[1]['date'] + timedelta(days=16))
        self.assertEqual(levels, {'threshold': 3})


class EndToEnd(unittest.TestCase):
    def setUp(self):
        self.t = TempRoot(CONFIG).__enter__()
        acts = [activity(f'garmin:{i}', f'2026-11-{2 + 2 * i:02d} 08:00:00', hours=1.5 + i / 10, np_w=190, avg_hr=140)
                for i in range(13)]
        service.ingest(self.t.paths, self.t.write('a.json', bundle(acts)))
        out, _ = analyse.run_analysis(self.t.paths, date(2026, 11, 27))
        with open(self.t.paths.events_file, 'w', encoding='utf-8') as f:
            f.write('name,start,end,type,priority,sport,discipline,duration_h,limits\nFondo,2027-04-17,,race,A,bike,gran_fondo,6,\n')
        self.folder = os.path.join(self.t.paths.plans, '2026_11_27 plan')
        os.makedirs(self.folder)
        files.write_json(os.path.join(self.folder, 'plan.json'), {
            'start': '2026-11-30', 'mode': 'generate', 'analysis_run': os.path.basename(out),
            'weekly_hours': {'min': 6, 'max': 10}, 'working': {'ftp_w': 250}})
        build.build(self.t.paths, self.folder)
        self.sessions = files.read_csv(os.path.join(self.folder, 'sessions.csv'))
        self.today = date(2026, 12, 10)
        done = [activity(f'garmin:{100 + i}', f"{r['date']} 07:00:00", hours=float(r['hours']), np_w=210, avg_hr=140,
                         sport='ride' if r['sport'] == 'bike' else r['sport'])
                for i, r in enumerate(self.sessions)
                if date.fromisoformat(r['date']) < self.today and not (r['key'] == '1' and r['date'] >= '2026-12-07')]
        service.ingest(self.t.paths, self.t.write('b.json', bundle(done)))
        analyse.run_analysis(self.t.paths, self.today)

    def tearDown(self):
        self.t.__exit__(None, None, None)

    def tl(self, *args):
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf), mock.patch.dict(os.environ, {'TRAININGLOAD_ROOT': self.t.dir}), \
                mock.patch('trainingload.platform.clock.today', lambda paths=None: self.today):   # the day of its analysis
            try:
                tl.main(['plan', 'adapt', *args, '--no-open', '--json'], host=FakeHost())
            except DataError:
                pass
        return json.loads(buf.getvalue())

    def test_your_events_say_which_activity_was_the_test(self):
        i = next(i for i, r in enumerate(self.sessions) if r['date'] == '2026-12-08')
        self.sessions[i].update(session='FTP test', key='1', hours='1.25', planned_tss='80')
        files.write_dict_csv(os.path.join(self.folder, 'sessions.csv'), list(self.sessions[0]), self.sessions)
        rows = files.read_csv(self.t.paths.events_file)
        rows.append(dict(dict.fromkeys(rows[0], ''), id='ev-test', name='Test', start='2026-12-08', type='test', sport='bike'))
        files.write_dict_csv(self.t.paths.events_file, list(rows[0]), rows)
        service.ingest(self.t.paths, self.t.write('t.json', bundle([
            activity('garmin:900', '2026-12-08 09:00:00', hours=0.47, np_w=240, avg_hr=160),
            activity('garmin:901', '2026-12-08 11:00:00', hours=1.3, np_w=140, avg_hr=120)])))
        analyse.run_analysis(self.t.paths, self.today)
        x = next(x for x in self.tl()['matched'] if x['session']['session'] == 'FTP test')
        self.assertEqual((x['activity']['uid'], x['status']), ('garmin:900', 'done'))

    def test_propose_then_apply_keeps_the_old_version(self):
        before = files.read_text(os.path.join(self.folder, 'sessions.csv'))
        d = self.tl()   # the plan in force, found by date
        self.assertTrue(d['ok'], d)
        self.assertEqual((d['today'], d['folder'], d['applied']), ('2026-12-10', self.folder, None))
        self.assertEqual([c['action'] for c in d['changes'] if c['action'] != 'missed'], ['move'])
        self.assertEqual(files.read_text(os.path.join(self.folder, 'sessions.csv')), before)   # nothing written
        d = self.tl(self.folder, '--apply')
        rev = d['applied']
        self.assertEqual(files.read_text(os.path.join(rev, 'sessions.csv')), before)
        self.assertTrue(os.path.exists(os.path.join(rev, 'changes.json')))
        rows = files.read_csv(os.path.join(self.folder, 'sessions.csv'))
        moved = [r for r in rows if r['why'].startswith('Adapted 2026-12-10')]
        self.assertEqual([(r['date'], r['pinned'], r['key']) for r in moved], [('2026-12-10', '1', '1')])
        sched = files.read_csv(os.path.join(self.folder, 'plan_schedule.csv'))
        self.assertIn(moved[0]['session'], next(r['session'] for r in sched if r['date'] == '2026-12-10'))
        self.assertIn('sweet_spot', files.read_json(os.path.join(self.folder, 'progression.json'))['levels'])
        again = self.tl('--apply')
        self.assertFalse([c for c in again['changes'] if c['action'] in ('move', 'drop', 'replace')])
        self.assertIsNone(again['applied'])

    def test_sessions_keep_their_steps_through_a_change(self):
        rows = files.read_csv(os.path.join(self.folder, 'sessions.csv'))
        for r in rows:   # every generated session is stored as steps, which add up to its hours
            steps = workout.decode(r['steps'])
            self.assertTrue(steps, r)
            self.assertAlmostEqual(minutes(steps) / 60, float(r['hours']), delta=0.02)
        self.tl(self.folder, '--apply')
        after = files.read_csv(os.path.join(self.folder, 'sessions.csv'))
        moved = [r for r in after if r['why'].startswith('Adapted')]
        self.assertTrue(moved)
        for r in after:   # a moved session is fitted to its new day: its steps change with its hours
            self.assertAlmostEqual(minutes(workout.decode(r['steps'])) / 60, float(r['hours']), delta=0.02, msg=r)

    def test_a_replaced_session_stores_its_new_steps(self):
        key = next(r for r in self.sessions if r['key'] == '1' and r['date'] > '2026-12-12')
        head = files.read_csv_header(self.t.paths.events_file)   # ill that day: the sessions after it ease back in
        row = dict(name='Cold', start=key['date'], end=key['date'], type='illness')
        with open(self.t.paths.events_file, 'a', encoding='utf-8') as f:
            f.write(','.join(row.get(c, '') for c in head) + '\n')
        rep = next(c for c in self.tl(self.folder)['changes'] if c['action'] == 'replace' and c['before']['sport'] == 'run')
        before = next(r for r in self.sessions if r['date'] == rep['date'] and r['session'] == rep['before']['session'])
        self.tl(self.folder, '--apply')
        r = next(r for r in files.read_csv(os.path.join(self.folder, 'sessions.csv'))
                 if r['date'] == rep['date'] and r['why'].startswith('Adapted'))
        self.assertNotEqual(r['steps'], before['steps'])
        steps = workout.decode(r['steps'])
        self.assertAlmostEqual(library.minutes(steps) / 60, float(r['hours']), delta=0.02)
        self.assertTrue(r['structure'].startswith(library.render(r['sport'], steps, {})))   # the text is these steps

    def test_an_image_an_older_version_drew_goes_when_the_plan_is_built(self):
        png = os.path.join(self.folder, 'projected_ctl.png')
        files.write_text(png, 'of the plan as it was')
        build.build(self.t.paths, self.folder)
        self.assertFalse(os.path.exists(png))

    def test_plan_matches_corrects_a_match(self):
        sat = next(r for r in self.sessions if r['date'] == '2026-12-05')
        files.write_csv(os.path.join(self.folder, 'plan_matches.csv'), ['date', 'slot', 'uid', 'note'],
                        [[sat['date'], 1, '', 'that ride was something else']])
        d = self.tl()
        st = {m['session']['date']: m['status'] for m in d['matched']}
        self.assertEqual(st['2026-12-05'], 'missed')
        self.assertIn('2026-12-05', [a['date'] for a in d['extras']])


class ReviewFixes(unittest.TestCase):
    """v0.10.1: fixes from the v0.10 code review."""

    def test_breaks_before_the_plan_dont_lower_progression(self):
        plan = [session(MON + timedelta(days=7 * i + 1), 'bike_threshold', 1.2) for i in range(2)]
        today = MON + timedelta(days=10)
        old = [act(f'o{i}', date(2022, 1, 1) + timedelta(days=30 * i), 1.0, 50) for i in range(10)]   # month-long gaps
        acts = old + [act(f'a{i}', plan[i]['date'], 1.2, plan[i]['planned_tss']) for i in range(2)]
        acts += [act(f'e{i}', MON + timedelta(days=i), 1.0, 40, 'run') for i in range(0, 10, 2)]
        m, _ = matching.match(plan, acts, today)
        levels, steps = adapt.progression(m, acts, 3, today, since=MON)
        self.assertEqual(levels, {'threshold': 5})   # two done; no gap since the plan began
        self.assertFalse([s for s in steps if s['family'] == 'all'])

    def test_a_moved_key_session_isnt_moved_again(self):
        plan = week()
        wed = MON + timedelta(days=2)
        _, _, changes = run(plan, did(plan, wed, skip=[MON + timedelta(days=1)]), wed)
        after = [dict(s, adapted=True) if s['date'] == wed and s['template'] == 'bike_threshold' else s
                 for s in adapt.apply(plan, changes)]   # as read back: why "Adapted ..."
        thu = MON + timedelta(days=3)
        _, _, again = run(after, did(plan, wed, skip=[MON + timedelta(days=1)]), thu)   # Wed missed too
        self.assertFalse([c for c in again if c['action'] == 'move'])

    def test_a_swapped_key_run_fits_its_cap(self):
        plan = [session(MON + timedelta(days=2), 'bike_vo2', 1.5), session(MON + timedelta(days=9), 'bike_vo2', 1.5)]
        trip = dict(type='holiday', name='Trip', start=str(MON), end=str(MON + timedelta(days=13)), sport='',
                    _limits={'only': ['run']})
        _, _, changes = run(plan, [], MON, events=[trip])
        for c, cap in zip(sorted(changes, key=lambda c: c['date']), (45, 60)):   # first week 45 min, then 1 h
            a = c['after']
            self.assertEqual(a['sport'], 'run')
            self.assertLessEqual(round(a['hours'] * 60), cap, a['session'])
            self.assertLessEqual(library.minutes(a['steps']), cap, a['session'])


def event(name, start, end=None, type='race', limits='', **kw):
    return dict(dict(id=name, name=name, start=str(start), end=str(end or start), type=type, priority='', sport='',
                     discipline='', duration_h=None, status='', _limits=events.parse_limits(limits)[0]), **kw)


def day(i):
    return MON + timedelta(days=i)


def stored(s, **kw):
    """A session as read back from sessions.csv."""
    return revise.normalise(dict(dict(week='1', day='Mon', slot=str(s['slot']), date=str(s['date']), sport=s['sport'],
                                      session=s['session'], hours=str(s['hours']), planned_tss=str(s['planned_tss']),
                                      key=str(int(s['key'])), template=s['template'], steps=workout.encode(s['steps']),
                                      why=s['why']), **kw), MON, {})


def off(hours=0, sport='any'):
    return dict(max_h=hours, sport=sport, slots=2)


class Limits(unittest.TestCase):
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
