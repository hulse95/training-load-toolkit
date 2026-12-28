"""events.csv and event_activities.csv (athlete/events.py), matching races to sessions (analysis/compute.py), the
run's event tables, tl events and its health notes."""
import contextlib, io, json, os, unittest
from datetime import date, timedelta
from unittest import mock

from tests.helpers import CONFIG, TempRoot, activity, bundle, hold_today
from trainingload.analysis import compute
from trainingload.cli import analyse, tl
from trainingload.dashboard import build as dashboard
from trainingload.ingestion import service
from trainingload.athlete import config, event_links, events
from trainingload.platform import files
from trainingload.platform.errors import ConfigError, DataError
from trainingload.sources import garmin, strava_api
from trainingload.store import master
from trainingload.ops import commands, events as op_events

CFG = {**CONFIG, 'thresholds': {**CONFIG['thresholds'], 'ftp_override_w': 250}}
HEAD = 'name,start,end,type,priority,sport,distance_km,elevation_m,target,result,status,notes\n'


def read(path):
    with open(path, encoding='utf-8') as f:
        return f.read()


def write(root, text, bom=False):
    with open(root.paths.events_file, 'w', encoding='utf-8-sig' if bom else 'utf-8', newline='') as f:
        f.write(text)


class Reading(unittest.TestCase):
    def test_a_good_file_is_normalised(self):
        with TempRoot() as r:
            write(r, HEAD + 'Mountain 100,2026-08-28,2026-08-29,Race,a,Run,1171,10000,sub 40 h,,,\n'
                  'Camp,2026-06-01,2026-06-08,camp,,,,,,,,\n', bom=True)   # Excel's BOM, mixed case (no commas: 1,171 could be 1.171)
            evs, problems = events.read(r.paths)
            self.assertEqual(problems, [])
            race = evs[0]
            self.assertEqual((race['type'], race['priority'], race['sport'], race['distance_km'], race['elevation_m']),
                             ('race', 'A', 'run', 1171.0, 10000.0))
            self.assertEqual(evs[1]['end'], '2026-06-08')

    def test_end_defaults_to_start_and_extra_columns_and_comments_are_kept_out_of_the_way(self):
        with TempRoot() as r:
            write(r, 'name,start,type,my notes\nFTP test,2026-07-05,test,felt good\n#Old race,2026-01-01,race,\n,,,\n')
            evs, problems = events.read(r.paths)
            self.assertEqual(problems, [])
            self.assertEqual(len(evs), 1)
            self.assertEqual((evs[0]['end'], evs[0]['my notes']), ('2026-07-05', 'felt good'))

    def test_every_problem_is_reported_with_its_line(self):
        with TempRoot() as r:
            write(r, HEAD + 'Bad date,24/07/2026,,race,,,,,,,,\n'
                  ',2026-07-01,,race,D,,,,,,,\n'
                  'Backwards,2026-07-10,2026-07-01,camp,,,,,,,,\n'
                  'Odd,2026-07-01,,party,,ski,far,,,,maybe,\n')
            _, problems = events.read(r.paths)
            text = '\n'.join(problems)
            for want in ('line 2 (Bad date): start: expected a date', 'line 3: name: required', 'priority: A, B, C',
                         'line 4 (Backwards): end 2026-07-01 is before start', 'type: one of', 'sport: one of',
                         'distance_km: expected a number', 'status: finished, dnf, dns'):
                self.assertIn(want, text)
            with self.assertRaises(ConfigError):
                config.load(r.paths)

    def test_a_missing_header_is_one_clear_problem(self):
        with TempRoot() as r:
            write(r, 'Mountain 100,2026-08-28,race\n')
            _, problems = events.read(r.paths)
            self.assertEqual(len(problems), 1)
            self.assertIn('the first line must name the columns', problems[0])

    def test_no_file_is_fine(self):
        with TempRoot() as r:
            self.assertEqual(events.read(r.paths), ([], []))
            self.assertEqual(config.load(r.paths)['calendar'], [])


class ConfigIntegration(unittest.TestCase):
    LEGACY = {**CONFIG, 'events': [{'name': 'Flu', 'start': '2026-02-02', 'end': '2026-02-06', 'kind': 'medical'}],
              'markers': [{'name': 'Spring race', 'date': '2026-03-01'}]}

    def test_events_csv_and_legacy_config_merge_without_repeats(self):
        with TempRoot(self.LEGACY) as r:
            write(r, HEAD + 'Spring race,2026-03-01,,race,B,run,,,,,,\nCamp,2026-06-01,2026-06-08,camp,,,,,,,,\n')
            cfg = config.load(r.paths)
            names = [(e['name'], e['type']) for e in cfg['calendar']]
            self.assertEqual(names, [('Flu', 'medical'), ('Spring race', 'race'), ('Camp', 'camp')])   # the csv's race wins
            self.assertEqual(cfg['events'], [dict(name='Flu', start='2026-02-02', end='2026-02-06', kind='medical'),
                                             dict(name='Camp', start='2026-06-01', end='2026-06-08', kind='block')])
            self.assertEqual(cfg['markers'], [dict(name='Spring race', date='2026-03-01')])

    def test_a_broken_events_csv_does_not_hide_the_rest_of_the_config(self):
        with TempRoot(self.LEGACY) as r:
            write(r, HEAD + 'Bad,soon,,race,,,,,,,,\n')
            cfg = config.load_optional(r.paths)
            self.assertEqual(cfg['goal']['ctl'], 80)
            self.assertEqual([e['name'] for e in cfg['calendar']], ['Flu', 'Spring race'])

    def test_import_copies_legacy_entries_once_and_leaves_config_alone(self):
        with TempRoot(self.LEGACY) as r:
            before = read(r.paths.config_file)
            added = events.import_legacy(r.paths, config.load_config(r.paths))
            self.assertEqual([e['name'] for e in added], ['Flu', 'Spring race'])
            self.assertEqual(events.import_legacy(r.paths, config.load_config(r.paths)), [])
            evs, problems = events.read(r.paths)
            self.assertEqual((len(evs), problems), (2, []))
            self.assertEqual(evs[1]['type'], 'other')   # a marker: the user says whether it was a race
            self.assertEqual(read(r.paths.config_file), before)
            self.assertEqual(events.not_imported(r.paths, config.load(r.paths)), [])

    def test_import_creates_an_empty_file_with_headers(self):
        with TempRoot() as r:
            self.assertEqual(events.import_legacy(r.paths, config.load_config(r.paths)), [])
            with open(r.paths.events_file, encoding='utf-8-sig') as f:
                self.assertEqual(f.read().strip(), 'id,' + HEAD.strip() + ',discipline,duration_h,limits,timezone,expected_temp_c,'
                                 'website,start_time,place')


def ev(**kw):
    return events.check([dict({'type': 'race'}, **kw)])[0][0]


class RaceMatching(unittest.TestCase):
    def analyse(self, acts, cal, as_of=date(2026, 3, 31), links=()):
        m, _ = master.merge(master.Master(), bundle(acts), 'e1', '2026-03-01T08:00:00Z')
        cfg = config.with_calendar({**config.DEFAULTS, **CFG}, cal, links)
        return compute.analyse(m, cfg, as_of)

    def sessions(self, res, name):
        eid = next(e['id'] for e in res.events if e['name'] == name)
        return [(u, how) for i, u, how in res.event_links if i == eid]

    def test_the_longest_session_and_its_split_parts_count_but_not_a_warm_up(self):
        acts = [activity('garmin:1', '2026-03-14 06:00:00', sport='trail_run', hours=14, avg_hr=140, distance_m=100000),
                activity('garmin:2', '2026-03-14 20:30:00', sport='trail_run', hours=6, avg_hr=135, distance_m=40000),
                activity('garmin:3', '2026-03-14 05:30:00', sport='run', hours=0.25, avg_hr=120, distance_m=2500),
                activity('garmin:4', '2026-03-14 05:00:00', sport='walk', hours=8),
                activity('garmin:5', '2026-03-01 07:00:00', sport='run', hours=1, avg_hr=140)]   # history before it
        res = self.analyse(acts, [ev(name='Ultra', start='2026-03-14', end='2026-03-15')])
        e = res.events[0]
        self.assertEqual((e['act_n'], e['act_hours'], e['act_km']), (2, 20.0, 140.0))
        self.assertEqual(self.sessions(res, 'Ultra'), [('garmin:1', 'longest'), ('garmin:2', 'part')])
        self.assertGreater(e['act_tss'], 500)
        self.assertIsNotNone(e['ctl_before'])

    def test_sessions_tagged_as_races_win_and_untagged_tagged_ones_are_suggested(self):
        acts = [activity('garmin:1', '2026-03-14 09:00:00', sport='run', hours=0.7, avg_hr=170, race=True),
                activity('garmin:2', '2026-03-14 16:00:00', sport='run', hours=1.5, avg_hr=130),
                activity('garmin:3', '2026-03-21 09:00:00', sport='ride', hours=3, avg_hr=150, race=True, name='Gran fondo')]
        res = self.analyse(acts, [ev(name='Parkrun PB', start='2026-03-14', sport='run', priority='C')])
        self.assertEqual(self.sessions(res, 'Parkrun PB'), [('garmin:1', 'race_tag')])
        self.assertEqual([(s['date'], s['name']) for s in res.race_suggestions], [('2026-03-21', 'Gran fondo')])
        self.assertEqual(res.metrics['races']['suggestions'][0]['uid'], 'garmin:3')

    def test_sport_filter_multisport_dns_and_the_future(self):
        acts = [activity('garmin:1', '2026-03-14 07:00:00', sport='open_water_swim', hours=0.5),
                activity('garmin:2', '2026-03-14 07:40:00', sport='ride', hours=2.5, avg_hr=140),
                activity('garmin:3', '2026-03-14 10:15:00', sport='run', hours=1.5, avg_hr=150),
                activity('garmin:4', '2026-03-20 07:00:00', sport='run', hours=1, avg_hr=140)]
        res = self.analyse(acts, [ev(name='Tri', start='2026-03-14', sport='multi', priority='A'),
                                  ev(name='Bike only', start='2026-03-14', sport='bike'),
                                  ev(name='Sick', start='2026-03-20', sport='run', status='dns'),
                                  ev(name='Next', start='2026-05-01', priority='A'),
                                  ev(name='Soon', start='2026-04-10', priority='B')])
        by = {e['name']: e for e in res.events}
        self.assertEqual(by['Tri']['act_n'], 3)
        self.assertEqual(self.sessions(res, 'Bike only'), [('garmin:2', 'longest')])
        self.assertEqual({how for _, how in self.sessions(res, 'Tri')}, {'multi'})
        self.assertEqual(by['Sick']['act_n'], 0)
        self.assertNotIn('act_n', by['Next'])
        self.assertEqual(by['Next']['days_to_go'], 31)
        self.assertEqual(res.metrics['races']['next']['name'], 'Soon')
        self.assertEqual(res.metrics['races']['next_a']['name'], 'Next')

    def test_a_race_with_no_session_says_so(self):
        res = self.analyse([activity('garmin:1', '2026-03-01 07:00:00', hours=1, avg_hr=140)],
                           [ev(name='Missed', start='2026-03-10', sport='run')])
        self.assertEqual(res.events[0]['act_n'], 0)
        self.assertIsNone(res.events[0]['act_tss'])

    def test_links_decide_an_events_sessions(self):
        # the whole-leg recording and a segment of it: linking the leg makes it the race, the segment isn't counted
        acts = [activity('garmin:1', '2026-03-14 07:00:00', sport='ride', hours=29, avg_hr=120, distance_m=554000),
                activity('garmin:2', '2026-03-14 16:00:00', sport='ride', hours=5, avg_hr=125, race=True),
                activity('garmin:3', '2026-03-16 07:00:00', sport='ride', hours=1, avg_hr=140, race=True),
                activity('garmin:4', '2026-03-01 07:00:00', sport='ride', hours=1, avg_hr=140)]
        race = ev(name='Unknown', start='2026-03-14', end='2026-03-15', sport='bike')
        auto = self.analyse(acts, [race])
        self.assertEqual(self.sessions(auto, 'Unknown'), [('garmin:1', 'race_tag')])   # the segment is left out (ADR 0041); its tag stays
        test = ev(name='Ramp test', start='2026-03-16', type='test')
        links = [dict(event_id=race['id'], uid='garmin:1'), dict(event_id=test['id'], uid='garmin:3'),
                 dict(event_id=race['id'], uid='garmin:99')]
        res = self.analyse(acts, [race, test], links=links)
        self.assertEqual(self.sessions(res, 'Unknown'), [('garmin:1', 'linked')])
        self.assertEqual(res.events[0]['act_hours'], 29.0)
        self.assertEqual(self.sessions(res, 'Ramp test'), [('garmin:3', 'linked')])   # any event type can have sessions
        self.assertEqual(res.race_suggestions, [])   # garmin:3 is linked, so it isn't suggested
        self.assertEqual(len(res.link_problems), 1)
        self.assertIn('garmin:99', res.metrics['races']['link_problems'][0])

    def test_a_link_to_a_merged_duplicate_finds_the_session(self):
        a = activity('garmin:1', '2026-03-14 07:00:00', sport='run', hours=3, avg_hr=150)
        a['merged_from'] = ['strava:7']
        race = ev(name='Marathon', start='2026-03-14', sport='run')
        res = self.analyse([a], [race], links=[dict(event_id=race['id'], uid='strava:7')])
        self.assertEqual(self.sessions(res, 'Marathon'), [('garmin:1', 'linked')])   # keyed by the master's uid


class Benchmarks(unittest.TestCase):
    """Test events (type test) measured alike, so a test at the start of each block shows what changed."""
    analyse = RaceMatching.analyse

    def test_each_test_is_measured_and_compared_with_the_last(self):
        race = {'120': 400.0, '300': 390.0, '600': 375.0, '900': 370.0}
        acts = [activity('garmin:1', '2026-01-10 09:00:00', sport='run', hours=1200 / 3600, distance_m=5000,
                         avg_power_w=360, np_w=366, avg_hr=158, hr_close_10min=165.0, mean_max_power=race),
                activity('garmin:2', '2026-01-10 12:00:00', sport='ride', hours=2),          # same day, other sport
                activity('garmin:3', '2026-03-07 09:00:00', sport='run', hours=1100 / 3600, distance_m=5050,
                         avg_power_w=370, mean_max_power={k: v * 1.03 for k, v in race.items()})]
        cal = [ev(name='Parkrun test', start='2026-01-10', type='test', sport='run'),
               ev(name='Parkrun test 2', start='2026-03-07', type='test', sport='run'),
               ev(name='Skipped', start='2026-03-14', type='test', sport='run')]
        res = self.analyse(acts, cal)
        b = res.metrics['benchmarks']
        self.assertEqual([x['name'] for x in b], ['Parkrun test', 'Parkrun test 2', 'Skipped'])
        first, second, skipped = b
        self.assertEqual((first['uid'], first['pace_s_per_km'], first['hr_close_10min']), ('garmin:1', 240, 165.0))
        self.assertEqual(first['implied_ftp_w'], round(0.95 * 370 * 0.75 ** (0.06 / 1.06)))
        self.assertIsNone(first['change'])
        self.assertAlmostEqual(second['change'], 0.03, delta=0.002)   # implied FTPs are whole watts
        self.assertFalse(skipped['found'])

    def test_closing_heart_rate_is_the_last_10_minutes_of_the_effort(self):
        from trainingload.domain import metrics
        hr = [150] * 900 + [180] * 600                                              # a 25-minute test
        self.assertEqual(metrics.closing_hr(hr), 180)
        self.assertIsNone(metrics.closing_hr([170] * 600))                          # under 15 minutes
        self.assertIsNone(metrics.closing_hr([150] * 3600))                         # long, no power: maybe a cool-down
        # an FTP test inside a ride: 10 min easy, 20 min hard (the last 10 at 172 bpm), 15 min spin home
        w = [150] * 600 + [300] * 1200 + [120] * 900
        hr2 = [120] * 600 + [160] * 600 + [172] * 600 + [125] * 900
        self.assertEqual(metrics.closing_hr(hr2, w), 172)
        a = metrics.derive_activity(dict(streams=dict(heartrate=hr2, watts=w)))
        self.assertEqual(a['hr_close_10min'], 172)
        # by the samples' time: 1 s samples with a 3 s gap held, still aligned with power
        t = list(range(0, 1500)) + list(range(1503, 2700))
        a = metrics.derive_activity(dict(streams=dict(time=t, heartrate=hr2[:len(t)], watts=w[:len(t)])))
        self.assertAlmostEqual(a['hr_close_10min'], 172, delta=1)

    def test_a_benchmark_without_power_or_heart_rate_still_says_what_it_was(self):
        from trainingload.analysis import report
        lines = report.bench_lines([dict(found=True, sport='swim', name='CSS test', date='2026-11-02', hours=0.5, km=1.5)])
        self.assertEqual(lines, ['- **Benchmark (swim):** CSS test, 2026-11-02: 30:00 for 1.5 km.'])

    def test_a_ramp_test_implies_75_percent_of_its_best_minute(self):
        ramp = {'60': 340.0, '300': 290.0, '1200': 180.0}   # its best 20 minutes are mostly the easy start
        acts = [activity('garmin:1', '2026-01-10 09:00:00', hours=0.5, mean_max_power=ramp, name='Zwift - FTP Ramp Test'),
                activity('garmin:2', '2026-02-10 09:00:00', hours=0.5, mean_max_power=ramp),
                activity('garmin:3', '2026-03-10 09:00:00', hours=1, mean_max_power={'60': 400.0, '1200': 270.0})]
        cal = [ev(name='FTP test', start='2026-01-10', type='test', sport='bike'),
               ev(name='FTP ramp test', start='2026-02-10', type='test', sport='bike'),
               ev(name='FTP test 20 min', start='2026-03-10', type='test', sport='bike')]
        got = [(b['protocol'], b['implied_ftp_w']) for b in self.analyse(acts, cal).metrics['benchmarks']]
        self.assertEqual(got, [('ramp', 255), ('ramp', 255), ('20min', 256)])   # the session's name, the event's

    def test_a_test_is_the_hardest_session_that_day_not_the_longest(self):
        race = {'120': 400.0, '300': 390.0, '600': 375.0, '900': 370.0}
        acts = [activity('garmin:1', '2026-01-10 08:30:00', sport='run', hours=0.45, avg_hr=130, distance_m=5000),
                activity('garmin:2', '2026-01-10 09:00:00', sport='run', hours=1250 / 3600, moving_s=1200,
                         distance_m=5000, mean_max_power=race),
                activity('garmin:3', '2026-01-10 09:30:00', sport='run', hours=0.2, avg_hr=120)]
        res = self.analyse(acts, [ev(name='Parkrun test', start='2026-01-10', type='test', sport='run')])
        b = res.metrics['benchmarks'][0]
        self.assertEqual(b['uid'], 'garmin:2')
        self.assertEqual((b['hours'], b['pace_s_per_km']), (round(1200 / 3600, 3), 240))   # moving time
        self.assertEqual([u for e, u, how in res.event_links if how == 'hardest'], ['garmin:2'])


class Ids(unittest.TestCase):
    def test_a_row_without_an_id_gets_a_stable_one_written_once_and_kept_through_a_rename(self):
        with TempRoot() as r:
            write(r, HEAD + 'Mountain 100,2026-08-28,,race,A,run,,,,,,\n')
            first = events.read(r.paths)[0][0]['id']
            self.assertEqual(first, events.read(r.paths)[0][0]['id'])
            self.assertTrue(first.startswith('ev-'))
            self.assertEqual(events.assign_ids(r.paths), 1)
            self.assertEqual(events.assign_ids(r.paths), 0)
            text = read(r.paths.events_file)
            self.assertIn(first + ',Mountain 100', text)
            write(r, text.replace('Mountain 100', 'Mountain 100 miler').replace('2026-08-28', '2026-08-29'))
            self.assertEqual(events.read(r.paths)[0][0]['id'], first)

    def test_writing_ids_leaves_the_rest_of_the_file_as_written(self):
        with TempRoot() as r:
            text = ('name,start,type,my notes\n'                       # no id column, a column of their own
                    'Spring race,2026-05-01,race,keep me\n'
                    '# Old race,2025-05-01,race,commented out\n'
                    '\n'
                    'Camp,2026-02-01,camp,\n')                         # not in date order
            write(r, text)
            self.assertEqual(events.assign_ids(r.paths), 2)
            out = read(r.paths.events_file).replace('\r\n', '\n').lstrip('\ufeff')
            lines = out.split('\n')
            self.assertEqual(lines[0], 'id,name,start,type,my notes')
            self.assertTrue(lines[1].endswith(',Spring race,2026-05-01,race,keep me'))
            self.assertEqual(lines[2], ',# Old race,2025-05-01,race,commented out')   # kept, not dropped
            self.assertTrue(lines[4].endswith(',Camp,2026-02-01,camp,'))              # order kept
            ids = [e['id'] for e in events.read(r.paths)[0]]
            self.assertTrue(all(i.startswith('ev-') for i in ids))
            self.assertEqual(events.assign_ids(r.paths), 0)

    def test_chosen_ids_must_be_unique_and_plain_and_same_named_rows_get_distinct_ones(self):
        with TempRoot() as r:
            write(r, 'id,name,start,type\ntcr,TCR,2026-07-26,race\nTCR,Other,2026-08-01,race\nbad id!,X,2026-01-01,race\n')
            _, problems = events.read(r.paths)
            self.assertTrue(any("'TCR' is used twice" in x for x in problems))
            self.assertTrue(any('id: letters, digits' in x for x in problems))
            write(r, 'name,start,type\nParkrun,2026-03-14,race\nParkrun,2026-03-14,race\n')
            ids = [e['id'] for e in events.read(r.paths)[0]]
            self.assertEqual(len(set(ids)), 2)
            self.assertTrue(ids[1].endswith('-2'))

    def test_legacy_config_entries_keep_their_id_when_imported(self):
        cfg = {**CONFIG, 'markers': [{'name': 'Spring race', 'date': '2026-03-01'}]}
        with TempRoot(cfg) as r:
            before = events.from_config(config.load_config(r.paths))[0]['id']
            events.import_legacy(r.paths, config.load_config(r.paths))
            self.assertEqual(events.read(r.paths)[0][0]['id'], before)


class Links(unittest.TestCase):
    def test_reading_checks_each_row_and_drops_repeats_and_links_to_unknown_events(self):
        with TempRoot() as r:
            write(r, 'id,name,start,type\ntcr,TCR,2026-07-26,race\n')
            with open(r.paths.event_links_file, 'w', encoding='utf-8') as f:
                f.write('event_id,uid,note\ntcr,garmin:1,\nTCR,garmin:1,again\ntcr,not a uid,\nnope,garmin:2,\n')
            cfg = config.load(r.paths)
            self.assertEqual(cfg['event_links'], [dict(event_id='tcr', uid='garmin:1', note='')])
            text = '\n'.join(cfg['event_link_problems'])
            self.assertIn("uid 'not a uid'", text)
            self.assertIn("linked to 'nope'", text)

    def test_link_and_unlink_keep_one_row_per_pair(self):
        with TempRoot() as r:
            self.assertEqual(event_links.link(r.paths, 'tcr', ['garmin:1', 'garmin:2', 'garmin:1']), ['garmin:1', 'garmin:2'])
            self.assertEqual(event_links.link(r.paths, 'tcr', ['garmin:2', 'garmin:3']), ['garmin:3'])
            self.assertEqual(event_links.unlink(r.paths, 'TCR', ['garmin:2']), ['garmin:2'])
            self.assertEqual([ln['uid'] for ln in event_links.read_links(r.paths)[0]], ['garmin:1', 'garmin:3'])
            self.assertEqual(event_links.unlink(r.paths, 'tcr'), ['garmin:1', 'garmin:3'])
            self.assertEqual(event_links.read_links(r.paths), ([], []))


class SourceRaceTags(unittest.TestCase):
    def test_garmin_event_type_and_strava_workout_type(self):
        g = dict(activityId=1, startTimeLocal='2026-03-14 07:00:00', activityType={'typeKey': 'running'}, duration=3600)
        self.assertTrue(garmin.activity(dict(g, eventType={'typeKey': 'race'}))['race'])
        self.assertIs(garmin.activity(dict(g, eventType={'typeKey': 'uncategorized'}))['race'], False)   # or no longer one
        self.assertNotIn('race', garmin.activity(g))
        s = dict(id=1, start_date_local='2026-03-14T07:00:00Z', sport_type='Run', elapsed_time=3600)
        self.assertTrue(strava_api.activity(dict(s, workout_type=1))['race'])
        self.assertIs(strava_api.activity(dict(s, workout_type=3))['race'], False)
        self.assertNotIn('race', strava_api.activity(s))


class ExpectedTemperature(unittest.TestCase):
    def test_degrees_celsius_or_blank(self):
        row = dict(name='Fondo', start='2027-07-04', type='race')
        for given, want in (('31.5', 31.5), ('', None), ('-5', -5.0), ('0', 0.0)):
            got, problems = events.check([dict(row, expected_temp_c=given)])
            self.assertEqual((got[0]['expected_temp_c'], problems), (want, []))
        for wrong in ('88', '-60', 'hot'):
            self.assertRegex(events.check([dict(row, expected_temp_c=wrong)])[1][0], 'expected_temp_c')


class Command(unittest.TestCase):
    def run_tl(self, root, argv):
        out, said = io.StringIO(), []
        host = mock.Mock(say=said.append)
        with mock.patch.dict(os.environ, {'TRAININGLOAD_ROOT': root.dir}), contextlib.redirect_stdout(out):
            tl.main(argv, host=host)
        return out.getvalue(), '\n'.join(said)

    def test_list_import_and_health(self):
        legacy = {**CFG, 'markers': [{'name': 'Old race', 'date': '2026-03-01'}]}
        with TempRoot(legacy) as r:
            _, said = self.run_tl(r, ['events'])
            self.assertIn('No events.csv yet', said)
            self.assertIn('Old race (config.json)', said)
            out, _ = self.run_tl(r, ['status', '--json'])
            self.assertIn('tl events import', [h['fix'] for h in json.loads(out)['health']])
            _, said = self.run_tl(r, ['events', 'import'])
            self.assertIn('Copied 1 event(s)', said)
            self.assertIn('change the races to type race', said)
            out, _ = self.run_tl(r, ['status', '--json'])
            self.assertIn('delete "events" and "markers" from config.json', [h['fix'] for h in json.loads(out)['health']])
            write(r, HEAD + 'Old race,2026-03-01,,race,Z,,,,,,,\n')
            out, _ = self.run_tl(r, ['events', '--json'])
            self.assertIn('priority: A, B, C', json.loads(out)['problems'][0])
            out, _ = self.run_tl(r, ['status', '--json'])
            warn = [h for h in json.loads(out)['health'] if h['about'] == 'events' and h['level'] == 'warn']
            self.assertEqual(len(warn), 1)

    def test_an_events_activities_are_set_as_a_whole_and_undone(self):
        with TempRoot(CFG) as r:
            service.ingest(r.paths, r.write('a.json', bundle([
                activity(f'garmin:{n}', f'2026-05-0{n} 07:00:00', sport='ride', hours=2, avg_hr=140) for n in (1, 2, 3)])))
            write(r, HEAD + 'Sportive,2026-05-01,,race,B,bike,,,,,,\nCamp,2026-05-02,2026-05-03,camp,,,,,,,,\n')
            events.assign_ids(r.paths)
            race, camp = (e['id'] for e in events.read(r.paths)[0])
            put = lambda apply, *uids: commands.call(r.paths, 'events.activities', dict(id=race, uids=list(uids), apply=apply))
            pairs = lambda: [(x['event_id'], x['uid']) for x in event_links.read_links(r.paths)[0]]
            event_links.link(r.paths, camp, ['garmin:3'])
            self.assertEqual([c['uid'] for c in put(False, 'garmin:1', 'garmin:2')['changes']], ['garmin:1', 'garmin:2'])
            self.assertEqual(pairs(), [(camp, 'garmin:3')])   # shown, not written
            put(True, 'garmin:1', 'garmin:2')
            r2 = put(True, 'garmin:2')
            self.assertEqual([(c['uid'], c['after']) for c in r2['changes']], [('garmin:1', None)])
            self.assertEqual(set(pairs()), {(camp, 'garmin:3'), (race, 'garmin:2')})
            self.assertFalse(put(True, 'garmin:2')['applied'])
            commands.call(r.paths, 'changes.undo', dict(apply=True))
            self.assertEqual(set(pairs()), {(camp, 'garmin:3'), (race, 'garmin:1'), (race, 'garmin:2')})
            self.assertIn('by the analysis again', put(True)['summary'])
            self.assertEqual(pairs(), [(camp, 'garmin:3')])   # another event's stay
            with self.assertRaisesRegex(DataError, 'Not in your data: garmin:9'):
                put(False, 'garmin:9')
            with self.assertRaisesRegex(DataError, 'a list'):
                commands.call(r.paths, 'events.activities', dict(id=race, uids='garmin:1'))

    def test_a_link_to_a_merged_duplicate_is_the_same_session(self):
        with TempRoot(CFG) as r:
            write(r, HEAD + 'Sportive,2026-05-01,,race,B,bike,,,,,,\n')
            events.assign_ids(r.paths)
            race = events.read(r.paths)[0][0]['id']
            event_links.link(r.paths, race, ['strava:7'])
            acts = {'garmin:1': dict(uid='garmin:1', name='Ride', merged_from=['strava:7'])}
            with mock.patch.object(service, 'activities', return_value=(acts, {})):
                self.assertEqual(op_events.activities(r.paths, race, ['garmin:1'])['changes'], [])

    def test_link_and_unlink_commands_and_the_runs_tables(self):
        with TempRoot(CFG) as r:
            service.ingest(r.paths, r.write('a.json', bundle([
                activity('garmin:1', '2026-03-14 07:00:00', sport='ride', hours=6, avg_hr=140, race=True),
                activity('garmin:2', '2026-03-14 15:00:00', sport='ride', hours=2, avg_hr=135),
                activity('garmin:3', '2026-03-01 07:00:00', sport='ride', hours=1, avg_hr=140)])))
            write(r, HEAD + 'Sportive,2026-03-14,,race,B,bike,,,,,,\n')
            _, said = self.run_tl(r, ['events'])
            self.assertIn('Gave every event', said)
            eid = events.read(r.paths)[0][0]['id']
            self.assertIn(eid, said)
            with self.assertRaisesRegex(DataError, 'Not in your data: garmin:9'):
                self.run_tl(r, ['events', 'link', eid, 'garmin:9'])
            with self.assertRaisesRegex(DataError, 'No event has the id'):
                self.run_tl(r, ['events', 'link', 'nope', 'garmin:1'])
            _, said = self.run_tl(r, ['events', 'link', eid, 'garmin:1', 'garmin:2'])   # shown, not written
            self.assertIn('Link garmin:1, garmin:2 to Sportive', said)
            self.assertFalse(os.path.exists(r.paths.event_links_file))
            _, said = self.run_tl(r, ['events', 'link', eid, 'garmin:1', 'garmin:2', '--apply', '--no-open'])
            self.assertIn('Linked garmin:1, garmin:2 to Sportive', said)
            out, _ = analyse.run_analysis(r.paths, date(2026, 3, 31))
            pairs = files.read_csv(os.path.join(out, 'event_activities.csv'))
            self.assertEqual([(p['event_id'], p['uid'], p['matched_by']) for p in pairs],
                             [(eid, 'garmin:1', 'linked'), (eid, 'garmin:2', 'linked')])
            acts = {a['uid']: a for a in files.read_csv(os.path.join(out, 'activities.csv'))}
            self.assertEqual((len(acts), acts['garmin:1']['race']), (3, 'true'))
            page = dashboard.read_events(out, {})
            self.assertEqual([s['uid'] for s in page[0]['sessions']], ['garmin:1', 'garmin:2'])
            self.assertTrue(page[0]['sessions'][0]['links'][0]['url'].startswith('https://connect.garmin.com/'))
            _, said = self.run_tl(r, ['events', 'unlink', eid, '--apply', '--no-open'])
            self.assertIn('matches its sessions itself again', said)
            out, _ = analyse.run_analysis(r.paths, date(2026, 3, 31))
            pairs = files.read_csv(os.path.join(out, 'event_activities.csv'))
            self.assertEqual([(p['uid'], p['matched_by']) for p in pairs], [('garmin:1', 'race_tag')])


TODAY = date.today()


def setUpModule():
    hold_today(TODAY)


def ago(n):
    return str(TODAY - timedelta(days=n))


class WithdrawnRaces(unittest.TestCase):
    def test_a_race_withdrawn_from_is_not_next(self):
        race = lambda name, days, status: dict(name=name, type='race', priority='A', start=ago(-days), sport='', status=status,
                                               days_to_go=days)
        self.assertEqual(compute.next_race([race('withdrawn', 10, 'dns'), race('real', 40, '')])['name'], 'real')


COLUMNS = 'id,name,start,end,type,limits\n'


def put(path, text, encoding='utf-8'):
    with open(path, 'wb') as f:
        f.write(text.encode(encoding))


class EventsFile(unittest.TestCase):
    def test_a_date_without_zeros_is_normalised(self):
        with TempRoot() as t:
            put(t.paths.events_file, COLUMNS + ',Race,2026-7-4,2026-7-5,race,\n,Test,2026-12-01,,test,\n'
                                            ',Knee,2026-8-1,,injury,cleared:2026-9-1\n')
            evs = events.load(t.paths, {})
            self.assertEqual([(e['name'], e['start'], e['end']) for e in evs],
                             [('Race', '2026-07-04', '2026-07-05'), ('Knee', '2026-08-01', '2026-08-01'),
                              ('Test', '2026-12-01', '2026-12-01')])
            self.assertEqual(evs[1]['_limits']['cleared'], '2026-09-01')

    def test_a_name_that_would_be_a_comment_is_refused(self):
        with TempRoot() as t:
            put(t.paths.events_file, COLUMNS + 'ev-1,Race,2026-07-04,,race,\n')
            with self.assertRaises(DataError) as cm:
                op_events.add(t.paths, dict(name='#1 goal', start='2026-08-01', type='race'))
            self.assertIn('#', cm.exception.details[0])
            with self.assertRaises(DataError) as cm:
                op_events.edit(t.paths, 'ev-1', dict(name='#1 goal'))
            self.assertIn('#', cm.exception.details[0])
            with self.assertRaises(DataError):
                op_events.add(t.paths, {})


if __name__ == '__main__':
    unittest.main()
