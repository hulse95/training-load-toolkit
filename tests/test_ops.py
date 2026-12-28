"""The operations layer (ADR 0028): events, thresholds and plan changes are proposed, then applied, and say what
must run next."""
import contextlib, io, json, os, shutil, unittest
from datetime import date, timedelta
from unittest import mock

from tests.helpers import CONFIG, TempRoot, activity, bundle
from tests.test_tl import FakeHost
from trainingload.cli import analyse, tl
from trainingload.ingestion import service
from trainingload.ops import commands, dates, events as op_events, plan as op_plan, thresholds as op_thresholds
from trainingload.athlete import config, event_links, events as events_mod
from trainingload.platform import files
from trainingload.platform.errors import ConfigError, DataError
from trainingload.plan import build, library, revise


def write_text(path, text):
    with open(path, 'w', encoding='utf-8') as f:
        f.write(text)

EVENTS = ('name,start,end,type,priority,sport,my_column\n'
          'Spring race,2027-04-17,,race,A,bike,kept\n'
          '# Old idea,2027-01-01,,race,,,\n'
          '\n'
          'Ski week,2027-02-06,2027-02-13,holiday,,,\n')


class Dates(unittest.TestCase):
    def test_words_and_weekdays(self):
        sun = date(2026, 12, 13)
        self.assertEqual(dates.parse('today', sun), sun)
        self.assertEqual(dates.parse('Tomorrow', sun), date(2026, 12, 14))
        self.assertEqual(dates.parse('sun', sun), sun)                       # today included
        self.assertEqual(dates.parse('thu', sun), date(2026, 12, 17))
        self.assertEqual(dates.parse('thursday', sun), date(2026, 12, 17))
        self.assertEqual(dates.parse('2027-01-04', sun), date(2027, 1, 4))
        with self.assertRaises(DataError):
            dates.parse('someday', sun)


class Events(unittest.TestCase):
    def setUp(self):
        self.t = TempRoot(CONFIG).__enter__()
        write_text(self.t.paths.events_file, EVENTS)

    def tearDown(self):
        self.t.__exit__(None, None, None)

    def test_add_proposes_then_appends_leaving_the_rest_as_written(self):
        fields = dict(name='Trip', start='2027-03-01', end='2027-03-08', type='travel', limits='only:run')
        r = op_events.add(self.t.paths, fields)
        self.assertFalse(r['applied'])
        self.assertEqual(files.read_text(self.t.paths.events_file), EVENTS)   # nothing written
        self.assertEqual(r['follow_up'], [])
        r = op_events.add(self.t.paths, fields, apply=True)
        self.assertEqual(r['follow_up'], ['analyse'])
        text = files.read_text(self.t.paths.events_file)
        self.assertIn('# Old idea', text)
        self.assertIn('kept', text)
        evs, problems = events_mod.read(self.t.paths)
        self.assertEqual(problems, [])
        trip = events_mod.find(evs, r['event']['id'])
        self.assertEqual((trip['end'], trip['limits']), ('2027-03-08', 'only:run'))
        self.assertTrue(all(e['id'] for e in evs))

    def test_add_refuses_a_bad_or_repeated_event(self):
        with self.assertRaises(DataError) as e:
            op_events.add(self.t.paths, dict(name='X', start='2027-13-01', type='race'))
        self.assertIn('start', e.exception.details[0])
        with self.assertRaises(DataError):
            op_events.add(self.t.paths, dict(name='Spring race', start='2027-04-17', type='race'))
        with self.assertRaises(DataError):
            op_events.add(self.t.paths, dict(name='Cold', start='2027-01-05', type='race', limits='only:run'))

    def test_edit_changes_one_row_and_never_the_id(self):
        evs, _ = events_mod.read(self.t.paths)
        race = next(e for e in evs if e['name'] == 'Spring race')
        r = op_events.edit(self.t.paths, race['id'], dict(start='2027-04-24', result='5:01:10'), apply=True)
        self.assertEqual(set(r['changes'][0]['fields']), {'start', 'end', 'result'})   # a one-day event moves whole
        evs, problems = events_mod.read(self.t.paths)
        self.assertEqual(problems, [])
        moved = events_mod.find(evs, race['id'])   # the id was written before the edit, so it stays
        self.assertEqual((moved['start'], moved['end'], moved['result'], moved['my_column']),
                         ('2027-04-24', '2027-04-24', '5:01:10', 'kept'))
        with self.assertRaises(DataError):
            op_events.edit(self.t.paths, race['id'], dict(id='new-id'))
        self.assertIn('Nothing to change', op_events.edit(self.t.paths, race['id'], dict(result='5:01:10'))['summary'])

    def test_remove_deletes_one_row_and_its_links(self):
        evs, _ = events_mod.read(self.t.paths)
        race = next(e for e in evs if e['name'] == 'Spring race')
        event_links.link(self.t.paths, race['id'], ['garmin:1', 'garmin:2'])
        os.makedirs(os.path.join(self.t.paths.plans, '2027_01_04 plan'))
        files.write_json(os.path.join(self.t.paths.plans, '2027_01_04 plan', 'plan.json'), {'goal': {'event_id': race['id']}})
        r = op_events.remove(self.t.paths, race['id'])
        self.assertFalse(r['applied'])
        self.assertTrue(events_mod.find(events_mod.read(self.t.paths)[0], race['id']))
        self.assertTrue(any('garmin:1' in w for w in r['warnings']) and any('2027_01_04 plan' in w for w in r['warnings']))
        r = commands.call(self.t.paths, 'events.remove', {'id': race['id'], 'apply': True}, today=date(2026, 12, 14))
        self.assertTrue(r['applied'])
        evs, problems = events_mod.read(self.t.paths)
        self.assertEqual(problems, [])
        self.assertIsNone(events_mod.find(evs, race['id']))
        self.assertEqual(len(evs), 1)
        self.assertEqual(event_links.read_links(self.t.paths)[0], [])
        text = files.read_text(self.t.paths.events_file)
        self.assertIn('# Old idea', text)   # the rest stays as written
        with self.assertRaises(DataError) as e:
            op_events.remove(self.t.paths, race['id'])
        self.assertEqual(e.exception.code, 'not_found')


class Thresholds(unittest.TestCase):
    def setUp(self):
        self.t = TempRoot(CONFIG).__enter__()

    def tearDown(self):
        self.t.__exit__(None, None, None)

    def test_set_adds_updates_and_clears_a_dated_entry(self):
        before = files.read_text(self.t.paths.config_file)
        r = op_thresholds.set_(self.t.paths, '2026-12-19', {'ftp_w': 262})
        self.assertFalse(r['applied'])
        self.assertEqual(files.read_text(self.t.paths.config_file), before)
        op_thresholds.set_(self.t.paths, '2026-12-19', {'ftp_w': 262}, apply=True)
        self.assertEqual(files.read_text(self.t.paths.config_file + '.bak'), before)   # the previous file is kept
        op_thresholds.set_(self.t.paths, '2026-12-01', {'run_threshold_pace': '4:20'}, apply=True)
        r = op_thresholds.set_(self.t.paths, '2026-12-19', {'ftp_w': 265, 'lthr': 172}, apply=True)
        self.assertEqual(r['changes'][0]['before'], {'from': '2026-12-19', 'ftp_w': 262})
        cfg = config.load_config(self.t.paths)   # still valid
        self.assertEqual(cfg['thresholds']['history'], [{'from': '2026-12-01', 'run_threshold_pace': '4:20'},
                                                        {'from': '2026-12-19', 'ftp_w': 265, 'lthr': 172}])
        op_thresholds.set_(self.t.paths, '2026-12-01', {'run_threshold_pace': None}, apply=True)
        self.assertEqual([e['from'] for e in config.load_config(self.t.paths)['thresholds']['history']], ['2026-12-19'])

    def test_impossible_values_are_refused(self):
        for values in ({'ftp_w': -5}, {'ftp_w': 0}, {'run_threshold_pace': '0:30'}, {'lthr': 55, 'resting_hr': 55}):
            with self.assertRaises(ConfigError, msg=values):
                op_thresholds.set_(self.t.paths, '2026-12-19', values, apply=True)
        self.assertFalse(os.path.exists(self.t.paths.config_file + '.bak'))

    def test_a_bad_value_writes_nothing(self):
        with self.assertRaises(ConfigError):
            op_thresholds.set_(self.t.paths, '2026-12-19', {'run_threshold_pace': 'fast'}, apply=True)
        self.assertFalse(os.path.exists(self.t.paths.config_file + '.bak'))

    def test_layout_round_trips(self):
        cfg = {'_comment': 'x', 'thresholds': {'estimate': ['ftp_w'], 'history': [{'from': '2026-12-19', 'ftp_w': 262}]},
               'connectors': {'refresh': ['garmin']}}
        self.assertEqual(json.loads(config._dump(cfg)), cfg)
        self.assertIn('{"from": "2026-12-19", "ftp_w": 262}', config._dump(cfg))


def your_time_check(day):
    """What is wrong with a your-time row on this date, or None."""
    from trainingload.athlete import availability
    return availability.check(dict(date=day, max_h=0))[1]


class Plan(unittest.TestCase):
    def setUp(self):
        self.t = TempRoot(CONFIG).__enter__()
        acts = [activity(f'garmin:{i}', f'2026-11-{2 + 2 * i:02d} 08:00:00', hours=1.5 + i / 10, np_w=190, avg_hr=140)
                for i in range(13)]
        service.ingest(self.t.paths, self.t.write('a.json', bundle(acts)))
        analyse.run_analysis(self.t.paths, date(2026, 11, 27))
        write_text(self.t.paths.events_file,
                         'name,start,end,type,priority,sport,discipline,duration_h,limits\n'
                         'Fondo,2027-04-17,,race,A,bike,gran_fondo,6,\n'
                         'Trip,2026-12-19,2026-12-27,travel,,,,,only:run\n')
        self.folder = os.path.join(self.t.paths.plans, '2026_11_30 plan')
        os.makedirs(self.folder)
        files.write_json(os.path.join(self.folder, 'plan.json'), {
            'start': '2026-11-30', 'mode': 'generate', 'weekly_hours': {'min': 6, 'max': 10}, 'working': {'ftp_w': 250}})
        build.build(self.t.paths, self.folder)
        self.today = date(2026, 12, 10)
        self.rows = lambda: files.read_csv(os.path.join(self.folder, 'sessions.csv'))

    def tearDown(self):
        self.t.__exit__(None, None, None)

    def first(self, key):
        rows = self.rows()
        return next(r for r in rows if '2026-12-10' < r['date'] < '2026-12-18' and r['key'] == key
                    and sum(x['date'] == r['date'] for x in rows) == 1)

    def test_move_proposes_then_writes_a_revision(self):
        s = self.first('0')
        day = date.fromisoformat(s['date'])
        before = files.read_text(os.path.join(self.folder, 'sessions.csv'))
        r = op_plan.move(self.t.paths, day, date(2026, 12, 21), today=self.today)
        self.assertFalse(r['applied'])
        self.assertIn('rules out bike', ' '.join(r['warnings']))   # the trip is running only
        self.assertEqual(files.read_text(os.path.join(self.folder, 'sessions.csv')), before)
        r = op_plan.move(self.t.paths, day, date(2026, 12, 18), note='work', apply=True, today=self.today)
        self.assertEqual(files.read_text(os.path.join(r['revision'], 'sessions.csv')), before)
        moved = [x for x in self.rows() if x['why'].startswith('Changed 2026-12-10')]
        self.assertEqual([(x['date'], x['session'], x['pinned']) for x in moved], [('2026-12-18', s['session'], '1')])
        self.assertIn('work', moved[0]['why'])
        self.assertFalse([x for x in self.rows() if x['date'] == s['date'] and x['session'] == s['session']])
        self.assertEqual(r['follow_up'], ['dashboard'])

    def test_skip_and_its_limits(self):
        s = self.first('0')
        n = len(self.rows())
        op_plan.skip(self.t.paths, date.fromisoformat(s['date']), apply=True, today=self.today)
        self.assertEqual(len(self.rows()), n - 1)
        with self.assertRaises(DataError):   # a past session already counts as missed
            op_plan.skip(self.t.paths, date(2026, 12, 1), today=self.today)
        with self.assertRaises(DataError):
            op_plan.move(self.t.paths, date(2026, 12, 12), date(2026, 12, 9), today=self.today)

    def test_add_proposes_then_writes_a_pinned_row_after_the_days_sessions(self):
        path = os.path.join(self.folder, 'sessions.csv')
        before = files.read_text(path)
        day = date(2026, 12, 16)
        n_day = sum(r['date'] == '2026-12-16' for r in self.rows())
        r = commands.call(self.t.paths, 'plan.add', {'date': '2026-12-16', 'sport': 'run', 'session': 'Easy run 40 min',
                                                     'hours': 0.7, 'planned_tss': 35}, today=self.today)
        self.assertFalse(r['applied'])
        self.assertEqual(files.read_text(path), before)
        self.assertEqual(r['changes'][0]['before'], None)
        r = op_plan.add(self.t.paths, day, 'run', 'Easy run 40 min', 0.7, planned_tss=35, note='more volume',
                        apply=True, today=self.today)
        self.assertEqual(files.read_text(os.path.join(r['revision'], 'sessions.csv')), before)
        added = [x for x in self.rows() if x['session'] == 'Easy run 40 min']
        self.assertEqual([(x['date'], x['sport'], x['slot'], x['planned_tss'], x['pinned']) for x in added],
                         [('2026-12-16', 'run', str(n_day + 1), '35', '1')])
        self.assertTrue(added[0]['why'].startswith('Changed 2026-12-10: added by you: more volume'))
        self.assertTrue(added[0]['phase'])   # the week's phase, so the plan still reads as one
        sched = files.read_csv(os.path.join(self.folder, 'plan_schedule.csv'))
        self.assertIn('Easy run 40 min', ' + '.join(x['session'] for x in sched if x['date'] == '2026-12-16'))

    def test_add_estimates_an_easy_load_and_refuses_what_cannot_be(self):
        r = op_plan.add(self.t.paths, date(2026, 12, 17), 'bike', 'Spin', 1.0, today=self.today)
        self.assertEqual(r['changes'][0]['after']['planned_tss'], library.planned_tss('bike', [(60, 'z2', '')]))
        self.assertIn('estimated', ' '.join(r['warnings']))
        for args in ((date(2026, 12, 9), 'bike', 'Spin', 1.0),        # passed
                     (date(2027, 12, 1), 'bike', 'Spin', 1.0),        # after the plan
                     (date(2026, 12, 17), 'kayak', 'Paddle', 1.0),    # not a plan sport
                     (date(2026, 12, 17), 'bike', ' ', 1.0),          # no name
                     (date(2026, 12, 17), 'bike', 'Spin', 0)):        # no time
            with self.assertRaises(DataError, msg=args):
                op_plan.add(self.t.paths, *args, today=self.today)
        r = op_plan.add(self.t.paths, date(2026, 12, 21), 'bike', 'Ride', 1.0, today=self.today)
        self.assertIn('rules out bike', ' '.join(r['warnings']))   # the trip is running only

    def test_edit_changes_sessions_in_place_in_one_revision(self):
        path = os.path.join(self.folder, 'sessions.csv')
        before = files.read_text(path)
        singles = [r for r in self.rows() if r['date'] > '2026-12-10' and sum(x['date'] == r['date'] for x in self.rows()) == 1]
        a, b = singles[0], singles[1]
        days = [date.fromisoformat(a['date']), date.fromisoformat(b['date'])]
        r = op_plan.edit(self.t.paths, days, session='Single-leg RDL 4x10', hours=0.75, today=self.today)
        self.assertFalse(r['applied'])
        self.assertEqual(files.read_text(path), before)
        self.assertEqual(len(r['changes']), 2)
        r = op_plan.edit(self.t.paths, days, session='Single-leg RDL 4x10', hours=0.75, note='my routine', apply=True,
                         today=self.today)
        self.assertEqual(files.read_text(os.path.join(r['revision'], 'sessions.csv')), before)
        self.assertEqual(len(os.listdir(os.path.join(self.folder, 'revisions'))), 1)   # one revision for both
        rows = self.rows()
        self.assertEqual(len(rows), len(files.read_csv(os.path.join(r['revision'], 'sessions.csv'))))
        for old in (a, b):
            new = [x for x in rows if x['date'] == old['date']]
            self.assertEqual([(x['session'], x['hours'], x['sport'], float(x['planned_tss']), x['pinned']) for x in new],
                             [('Single-leg RDL 4x10', '0.75', old['sport'], round(float(old['planned_tss']) * 0.75 / float(old['hours'])), '1')])
            self.assertTrue(new[0]['why'].startswith('Changed 2026-12-10: edited by you: my routine'))
        with self.assertRaises(DataError):   # already that
            op_plan.edit(self.t.paths, days, session='Single-leg RDL 4x10', today=self.today)

    def test_undo_puts_back_the_last_change_and_can_itself_be_undone(self):
        path = os.path.join(self.folder, 'sessions.csv')
        with self.assertRaises(DataError) as e:   # nothing has changed the plan yet
            op_plan.undo(self.t.paths, today=self.today)
        self.assertEqual(e.exception.code, 'not_found')
        original = files.read_text(path)
        s = self.first('0')
        op_plan.skip(self.t.paths, date.fromisoformat(s['date']), apply=True, today=self.today)
        skipped = files.read_text(path)
        op_plan.add(self.t.paths, date(2026, 12, 16), 'run', 'Easy run', 0.5, apply=True, today=self.today)
        r = op_plan.undo(self.t.paths, today=self.today)
        self.assertFalse(r['applied'])
        self.assertEqual([(c['before']['session'], c['after']) for c in r['changes']], [('Easy run', None)])
        self.assertTrue(r['revisions'][0]['summary'].startswith('Added Easy run'))
        r = commands.call(self.t.paths, 'plan.undo', {'apply': True}, today=self.today)
        self.assertEqual(files.read_text(path), skipped)
        self.assertEqual(r['revisions'][0]['name'], r['revision'])
        r = op_plan.undo(self.t.paths, apply=True, today=self.today)   # undo the undo: the run is back
        self.assertIn('redoing', r['summary'])
        self.assertTrue(any(x['session'] == 'Easy run' for x in self.rows()))
        first = op_plan.revisions(self.t.paths, today=self.today)[1][-1]['name']   # before the skip: both go
        r = op_plan.undo(self.t.paths, to=first, apply=True, today=self.today)
        self.assertTrue(r['warnings'] and 'later change' in r['warnings'][0])
        self.assertEqual(files.read_text(path), original)
        with self.assertRaises(DataError):
            op_plan.undo(self.t.paths, to='2020-01-01_1', today=self.today)

    def test_settings_rebuild_from_today_and_keep_the_past(self):
        path = os.path.join(self.folder, 'sessions.csv')
        before = files.read_text(path)
        past = [r for r in self.rows() if r['date'] < '2026-12-10']
        r = op_plan.set_settings(self.t.paths, {'weekly_hours': {'max': 6}, 'long_day': 'Sun'}, today=self.today)
        self.assertFalse(r['applied'])
        self.assertEqual(files.read_text(path), before)
        self.assertTrue(r['changes'])
        self.assertTrue(all((c['before'] or c['after'])['date'] >= '2026-12-10' for c in r['changes']))
        self.assertLess(sum(w['hours'] for w in r['weeks']), sum(w['hours_before'] for w in r['weeks']))
        r = commands.call(self.t.paths, 'plan.settings', {'weekly_hours': {'max': 6}, 'long_day': 'Sun', 'apply': True},
                          today=self.today)
        self.assertTrue(r['applied'])
        meta = files.read_json(os.path.join(self.folder, 'plan.json'))
        self.assertEqual((meta['weekly_hours'], meta['long_day']), ({'min': 6, 'max': 6}, 'Sun'))
        rows = self.rows()
        self.assertEqual([(x['date'], x['session'], x['hours']) for x in rows if x['date'] < '2026-12-10'],
                         [(x['date'], x['session'], x['hours']) for x in past])   # the past stays as planned
        self.assertTrue(any('_long' in x['template'] and date.fromisoformat(x['date']).weekday() == 6
                            for x in rows if x['date'] > '2026-12-28'))
        with self.assertRaises(DataError):
            op_plan.set_settings(self.t.paths, {'approach': 'reckless'}, today=self.today)
        with self.assertRaises(DataError):
            op_plan.set_settings(self.t.paths, {'colour': 'red'}, today=self.today)
        op_plan.undo(self.t.paths, apply=True, today=self.today)   # undo puts the settings back too
        self.assertNotIn('long_day', files.read_json(os.path.join(self.folder, 'plan.json')))
        self.assertEqual(files.read_text(path), before)

    def test_availability_days_off_and_dates(self):
        r = op_plan.set_availability(self.t.paths, {'mon': dict(max_h=0), '2026-12-16': dict(max_h=0)}, apply=True,
                                     today=self.today)
        self.assertTrue(r['applied'])
        rows = self.rows()
        self.assertFalse([x for x in rows if x['date'] >= '2026-12-10' and (
            x['date'] == '2026-12-16' or date.fromisoformat(x['date']).weekday() == 0)])
        avail = files.read_csv(os.path.join(self.folder, 'availability.csv'))
        self.assertEqual({(a['day_or_date'], a['max_h']) for a in avail}, {('Mon', '0'), ('2026-12-16', '0')})
        r = commands.call(self.t.paths, 'plan.availability', {'days': {'Mon': None, '2026-12-16': None}, 'apply': True},
                          today=self.today)
        self.assertFalse(os.path.exists(os.path.join(self.folder, 'availability.csv')))
        self.assertEqual(r['availability'], [])
        with self.assertRaises(DataError):   # passed
            op_plan.set_availability(self.t.paths, {'2026-12-01': dict(max_h=0)}, today=self.today)
        with self.assertRaises(DataError):
            op_plan.set_availability(self.t.paths, {'someday': dict(max_h=1)}, today=self.today)
        with self.assertRaises(DataError):
            op_plan.set_availability(self.t.paths, {'tue': dict(max_h=1, sport='kayak')}, today=self.today)

    def test_edit_refuses_what_cannot_be(self):
        s = self.first('0')
        day = date.fromisoformat(s['date'])
        for kw in ({}, {'hours': 0}, {'sport': 'kayak'}, {'session': ' '}, {'planned_tss': -1}):
            with self.assertRaises(DataError, msg=kw):
                op_plan.edit(self.t.paths, [day], today=self.today, **kw)
        with self.assertRaises(DataError):   # passed
            op_plan.edit(self.t.paths, [date(2026, 12, 1)], hours=1, today=self.today)
        r = commands.call(self.t.paths, 'plan.edit', {'dates': [s['date']], 'key': True}, today=self.today)
        self.assertTrue(r['changes'][0]['after']['key'])
        with self.assertRaises(DataError):
            commands.call(self.t.paths, 'plan.edit', {'date': s['date'], 'key': 'yes'}, today=self.today)

    def test_cli_edit_previews_without_writing(self):
        s = self.first('0')
        path = os.path.join(self.folder, 'sessions.csv')
        before = files.read_text(path)
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf), mock.patch.dict(os.environ, {'TRAININGLOAD_ROOT': self.t.dir}), \
                mock.patch('trainingload.platform.clock.today', return_value=self.today):
            tl.main(['plan', 'edit', s['date'], '--tss', '33', '--not-key', '--no-open', '--json'], host=FakeHost())
        d = json.loads(buf.getvalue())
        self.assertTrue(d['ok'] and not d['applied'])
        self.assertEqual((d['changes'][0]['after']['planned_tss'], d['changes'][0]['after']['key']), (33, False))
        self.assertEqual(files.read_text(path), before)

    def plan_json(self):
        return files.read_json(os.path.join(self.folder, 'plan.json'))

    def rebuilt(self):
        """The sessions after a rebuild for a setting that says what the plan already does."""
        op_plan.set_settings(self.t.paths, {'approach': 'balanced', 'max_key_sessions': 3}, apply=True, today=self.today)
        return self.rows()

    def test_what_you_skip_stays_out_of_every_rebuild_until_you_undo_or_add(self):
        self.rebuilt()
        s = next(r for r in self.rows() if r['date'] > '2026-12-28' and r['sport'] == 'bike' and r['key'] == '0' and '_long' not in r['template'])
        day, week = date.fromisoformat(s['date']), s['week']
        hours = lambda rows: sum(float(r['hours']) for r in rows if r['week'] == week)
        full = hours(self.rows())
        on = lambda rows: [r for r in rows if r['date'] == s['date'] and r['sport'] == 'bike']
        r = op_plan.skip(self.t.paths, day, slot=int(s['slot']), today=self.today)
        self.assertNotIn('skipped', self.plan_json())   # a preview writes nothing
        op_plan.skip(self.t.paths, day, slot=int(s['slot']), apply=True, today=self.today)
        self.assertEqual([(g['date'], g['sport'], g['hours']) for g in self.plan_json()['skipped']], [(s['date'], 'bike', float(s['hours']))])
        rows = self.rebuilt()
        self.assertEqual(on(rows), [])
        self.assertAlmostEqual(hours(rows), full - float(s['hours']), delta=0.3)
        r = op_plan.set_week(self.t.paths, {day: None}, today=self.today)   # the week as the plan has it: it comes back
        self.assertTrue([c for c in r['changes'] if c.get('after') and c['after']['date'] == s['date']])
        op_plan.add(self.t.paths, day, 'bike', 'Easy spin', 0.75, apply=True, today=self.today)
        self.assertNotIn('skipped', self.plan_json())
        self.assertEqual([x['session'] for x in on(self.rebuilt())], ['Easy spin'])

    def test_an_undone_skip_comes_back_with_a_rebuild(self):
        self.rebuilt()
        s = self.first('0')
        op_plan.skip(self.t.paths, date.fromisoformat(s['date']), apply=True, today=self.today)
        r = op_plan.undo(self.t.paths, apply=True, today=self.today)
        self.assertNotIn('Its settings change too', r['summary'])
        self.assertNotIn('skipped', self.plan_json())

    def test_a_session_made_shorter_or_easier_leaves_its_time_free(self):
        self.rebuilt()
        s = next(r for r in self.rows() if r['date'] > '2026-12-28' and '_long' in r['template'])
        day, h = date.fromisoformat(s['date']), float(s['hours'])
        op_plan.edit(self.t.paths, [day], session='Long ride, short', hours=h - 1, slot=int(s['slot']), apply=True, today=self.today)
        self.assertEqual([(g['hours'], g['long']) for g in self.plan_json()['skipped']], [(1.0, False)])
        op_plan.edit(self.t.paths, [day], hours=h, slot=int(s['slot']), apply=True, today=self.today)
        self.assertNotIn('skipped', self.plan_json())   # as long as it was
        op_plan.edit(self.t.paths, [day], session='Easy spin', hours=h, slot=int(s['slot']), apply=True, today=self.today)
        self.assertEqual([(g['hours'], g['long']) for g in self.plan_json()['skipped']], [(0.0, True)])
        week = [r for r in self.rebuilt() if r['week'] == s['week']]
        self.assertFalse([r for r in week if '_long' in r['template']])   # no second long ride that week

    def test_a_session_moved_to_another_week_leaves_its_place_empty(self):
        self.rebuilt()
        s = next(r for r in self.rows() if r['date'] > '2026-12-28' and '_long' in r['template'])   # a Saturday
        day = date.fromisoformat(s['date'])
        op_plan.move(self.t.paths, day, day + timedelta(days=1), slot=int(s['slot']), apply=True, today=self.today)
        self.assertNotIn('skipped', self.plan_json())   # the same week: its hours count there
        op_plan.move(self.t.paths, day + timedelta(days=1), day + timedelta(days=2), apply=True, today=self.today)
        self.assertEqual([(g['date'], g['long']) for g in self.plan_json()['skipped']], [(str(day + timedelta(days=1)), True)])

    def test_a_week_you_set_is_kept_by_later_rebuilds(self):
        self.rebuilt()
        q = {'weeks': {'2027-01-13': {'hours': 4, 'easy': True}}}   # a Wednesday: its week
        before = files.read_text(os.path.join(self.folder, 'plan.json'))
        r = commands.call(self.t.paths, 'plan.week', q, today=self.today)
        self.assertEqual((r['op'], r['applied']), ('plan.week', False))
        self.assertEqual(files.read_text(os.path.join(self.folder, 'plan.json')), before)
        w = next(w for w in r['weeks'] if w['start'] == '2027-01-11')
        self.assertAlmostEqual(w['hours'], 4, delta=0.3)
        self.assertLess(w['hours'], w['hours_before'])
        commands.call(self.t.paths, 'plan.week', dict(q, apply=True), today=self.today)
        self.assertEqual(self.plan_json()['weeks'], {'2027-01-11': {'hours': 4, 'easy': True}})
        hours = lambda rows: sum(float(x['hours']) for x in rows if '2027-01-11' <= x['date'] <= '2027-01-17')
        self.assertAlmostEqual(hours(self.rebuilt()), 4, delta=0.3)
        op_plan.rebuild(self.t.paths, apply=True, today=self.today)
        self.assertAlmostEqual(hours(self.rows()), 4, delta=0.3)
        self.assertEqual(op_plan.settings(self.t.paths, today=self.today)[1]['weeks'], {'2027-01-11': {'hours': 4, 'easy': True}})
        r = commands.call(self.t.paths, 'plan.week', {'weeks': {'2027-01-11': None}, 'apply': True}, today=self.today)
        self.assertNotIn('weeks', self.plan_json())
        self.assertGreater(hours(self.rows()), 5)

    def test_a_week_that_cannot_be_set_is_refused(self):
        call = lambda weeks: commands.call(self.t.paths, 'plan.week', {'weeks': weeks}, today=self.today)
        for weeks in ({}, {'2026-12-01': {'hours': 5}}, {'2027-08-02': {'hours': 5}}, {'2027-01-11': {'hours': -1}},
                      {'2027-01-11': {'hours': 'lots'}}, {'2027-01-11': {'easy': 'yes'}}, {'2027-01-11': {'tss': 200}},
                      {'2027-01-11': 5}, {'2027-01-11': {'hours': 5}, '2027-01-12': {'hours': 6}}, {'soon': {'hours': 5}}):
            with self.assertRaises(DataError, msg=weeks):
                call(weeks)

    def test_a_move_before_the_plan_starts_is_refused_and_a_bad_build_leaves_the_plan_as_it_was(self):
        with self.assertRaises(DataError):
            op_plan.move(self.t.paths, date(2026, 12, 1), date(2026, 11, 29), today=date(2026, 11, 20))
        s = self.first('0')
        path = os.path.join(self.folder, 'sessions.csv')
        before = files.read_text(path)
        with mock.patch.object(build, 'schedule', side_effect=DataError('broken')), self.assertRaises(DataError):
            op_plan.move(self.t.paths, date.fromisoformat(s['date']), date(2026, 12, 18), apply=True, today=self.today)
        self.assertEqual(files.read_text(path), before)
        self.assertFalse(os.path.exists(os.path.join(self.folder, 'revisions')))

    def test_new_previews_without_writing_then_makes_the_folder(self):
        r = op_plan.new(self.t.paths, 8, hours_min=5, start=date(2026, 12, 14), today=self.today)
        target = os.path.join(self.t.paths.plans, '2026_12_14 plan')
        self.assertFalse(os.path.exists(target))
        self.assertEqual(r['event']['name'], 'Fondo')
        self.assertTrue(r['weeks'] and r['sessions'])
        self.assertIn('2026_11_30 plan ends on Sun 13 Dec', ' '.join(r['warnings']))
        with self.assertRaises(DataError):
            op_plan.new(self.t.paths, 8, start=date(2026, 12, 15), today=self.today)   # not a Monday
        op_plan.new(self.t.paths, 8, hours_min=5, start=date(2026, 12, 14), apply=True, today=self.today)
        self.assertTrue(os.path.exists(os.path.join(target, 'sessions.csv')))
        self.assertEqual(files.read_json(os.path.join(target, 'plan.json'))['goal']['event_id'], r['event']['id'])
        with self.assertRaises(DataError):   # the folder exists now
            op_plan.new(self.t.paths, 8, start=date(2026, 12, 14), apply=True, today=self.today)

    def test_new_for_an_ftp_goal_adds_its_test_only_when_applied(self):
        events_before = files.read_text(self.t.paths.events_file)
        goal = op_plan.goal_event('ftp', date(2027, 3, 26), '300')
        avail = op_plan.week_availability(1.5, 4, ['mon'])
        r = op_plan.new(self.t.paths, goal=goal, availability=avail, name='Spring FTP!', max_key=2,
                        start=date(2026, 12, 14), today=self.today)
        self.assertEqual(files.read_text(self.t.paths.events_file), events_before)   # a preview writes nothing
        self.assertEqual((r['event']['name'], r['event']['added']), ('FTP test: 300 W goal', True))
        self.assertIn("Adds test 'FTP test: 300 W goal' on 2027-03-26", ' '.join(r['warnings']))
        self.assertEqual(r['availability'], dict(Mon=0, Tue=1.5, Wed=1.5, Thu=1.5, Fri=1.5, Sat=4, Sun=4))
        self.assertIn('up to 14 h a week', r['summary'])   # the hours a week: the days' sum
        self.assertTrue(all(w['ctl_end'] is not None for w in r['weeks']))
        self.assertFalse(os.path.exists(os.path.join(self.t.paths.plans, '2026_12_14 Spring FTP')))
        r = op_plan.new(self.t.paths, goal=goal, availability=avail, name='Spring FTP!', max_key=2,
                        start=date(2026, 12, 14), today=self.today, apply=True)
        folder = os.path.join(self.t.paths.plans, '2026_12_14 Spring FTP')
        meta = files.read_json(os.path.join(folder, 'plan.json'))
        added = next(e for e in events_mod.read(self.t.paths)[0] if e['name'] == 'FTP test: 300 W goal')
        self.assertEqual((meta['name'], meta['max_key_sessions'], meta['goal']['event_id']), ('Spring FTP!', 2, added['id']))
        self.assertEqual((added['type'], added['priority'], added['sport'], added['target']), ('test', 'A', 'bike', '300 W'))
        self.assertEqual({x['day_or_date']: x['max_h'] for x in files.read_csv(os.path.join(folder, 'availability.csv'))}['Mon'], '0')
        sessions = files.read_csv(os.path.join(folder, 'sessions.csv'))
        self.assertFalse([x for x in sessions if date.fromisoformat(x['date']).weekday() == 0])   # Monday is a rest day
        self.assertTrue(any(x['date'] == '2027-03-26' and x['template'] == 'test' for x in sessions)
                        or any(x['date'] == '2027-03-26' for x in sessions))
        self.assertEqual(r['written'], [folder, self.t.paths.events_file, self.folder])
        # the Plan page lists both plans: the one in force and this one, which starts later
        from trainingload.dashboard import plan_files
        listed = plan_files.overview(self.t.paths.plans, self.today, self.folder, events_mod.read(self.t.paths)[0])
        self.assertEqual([(p['folder'], p['status'], p['name']) for p in listed],
                         [('2026_12_14 Spring FTP', 'next', 'Spring FTP!'), ('2026_11_30 plan', 'current', None)])
        self.assertEqual(listed[0]['goal']['target'], '300 W')
        self.assertEqual(listed[0]['phases'][0]['start'], '2026-12-14')
        self.assertEqual(listed[0]['settings']['max_key_sessions'], 2)
        self.assertEqual((listed[1]['until'], listed[1]['ended'], listed[1]['replaced_by']),
                         (None, '2026-12-13', '2026_12_14 Spring FTP'))   # the new one took over: the old one ended

    def test_one_plan_at_a_time_a_new_plan_ends_the_one_it_takes_over_from(self):
        r = op_plan.new(self.t.paths, 8, hours_min=5, start=date(2026, 12, 14), today=self.today)
        self.assertIn('2026_11_30 plan ends on Sun 13 Dec', ' '.join(r['warnings']))
        self.assertGreater(max(x['date'] for x in self.rows()), '2026-12-13')   # a preview writes nothing
        r = op_plan.new(self.t.paths, 8, hours_min=5, start=date(2026, 12, 14), today=self.today, apply=True)
        self.assertEqual(r['ends'], '2026_11_30 plan')
        self.assertEqual(max(x['date'] for x in self.rows()), '2026-12-13')
        self.assertLessEqual(max(x['date'] for x in files.read_csv(os.path.join(self.folder, 'plan_schedule.csv'))), '2026-12-13')
        pj = files.read_json(os.path.join(self.folder, 'plan.json'))
        self.assertEqual((pj['ended'], pj['replaced_by']), ('2026-12-13', '2026_12_14 plan'))
        self.assertTrue(all(x['start'] <= '2026-12-13' for x in files.read_csv(os.path.join(self.folder, 'plan_targets.csv'))))
        with self.assertRaisesRegex(DataError, 'one after another'):   # a plan can't start under one already made
            op_plan.new(self.t.paths, 8, start=date(2026, 12, 14), name='again', today=self.today)
        with self.assertRaisesRegex(DataError, 'runs into 2026_12_14 plan'):   # nor can an undo bring the days back
            op_plan.undo(self.t.paths, folder=self.folder, today=self.today)
        with self.assertRaisesRegex(DataError, 'ended on 2026-12-13'):        # an ended plan is kept as it was
            op_plan.rebuild(self.t.paths, folder=self.folder, today=self.today)
        self.assertIn('Nothing to end', op_plan.end(self.t.paths, today=self.today)['summary'])

    def test_a_later_plan_starts_from_what_the_plan_before_it_leads_to(self):
        start = date(2027, 2, 15)
        r = op_plan.new(self.t.paths, 8, hours_min=5, start=start, name='Later', today=self.today)
        sched = {x['date']: float(x['projected_ctl']) for x in files.read_csv(os.path.join(self.folder, 'plan_schedule.csv'))}
        self.assertAlmostEqual(r['start_ctl'], sched['2027-02-14'], delta=1)   # not the few points that ten weeks of rest would leave
        self.assertIn('where your plan before it leads', ' '.join(r['warnings']))
        longest = max(float(x['hours']) for x in self.rows() if x['sport'] == 'bike' and '2027-01-16' <= x['date'] < str(start))
        r = op_plan.new(self.t.paths, 8, hours_min=5, start=start, name='Later', today=self.today, apply=True)
        state = files.read_json(os.path.join(r['folder'], 'plan_decisions.json'))['state']
        self.assertEqual(state['longest_30d']['bike'], longest)
        self.assertGreater(state['hours_4wk']['bike'], 3)
        meta = files.read_json(os.path.join(r['folder'], 'plan_meta.json'))
        self.assertEqual(meta['gap_days'], 2)   # between the analysis and the first plan, which no plan holds

    def test_days_no_plan_holds_before_a_later_plan_are_rest(self):
        op_plan.end(self.t.paths, on=date(2026, 12, 20), today=self.today, apply=True)
        r = op_plan.new(self.t.paths, 8, hours_min=5, start=date(2027, 2, 15), name='Later', today=self.today, apply=True)
        self.assertLess(r['start_ctl'], 15)
        self.assertGreater(files.read_json(os.path.join(r['folder'], 'plan_meta.json'))['gap_days'], 50)

    def test_end_takes_out_a_plans_days_after_the_day_given(self):
        self.assertRaisesRegex(DataError, '--on', op_plan.end, self.t.paths, today=self.today)   # no later plan: say when
        r = op_plan.end(self.t.paths, on=date(2026, 12, 31), today=self.today)
        n = sum(1 for x in self.rows() if x['date'] > '2026-12-31')
        self.assertEqual((len(r['changes']), r['applied']), (n, False))
        self.assertGreater(n, 0)
        r = op_plan.end(self.t.paths, on=date(2026, 12, 31), today=self.today, apply=True)
        self.assertEqual(max(x['date'] for x in self.rows()), '2026-12-31')
        self.assertIsNone(files.read_json(os.path.join(self.folder, 'plan.json')).get('replaced_by'))
        op_plan.undo(self.t.paths, today=self.today, apply=True)   # no later plan: it can come back
        self.assertEqual(sum(1 for x in self.rows() if x['date'] > '2026-12-31'), n)
        self.assertNotIn('ended', files.read_json(os.path.join(self.folder, 'plan.json')))

    def test_rebuild_starts_this_week_from_the_fitness_trained_and_keeps_the_weeks_before(self):
        before = self.rows()
        r = op_plan.rebuild(self.t.paths, today=self.today)    # Thu 10 Dec: rebuilt from Mon 7 Dec, week 2
        self.assertEqual((r['op'], r['applied'], r['folder']), ('plan.rebuild', False, self.folder))
        f = r['fitness']
        self.assertEqual((f['day'], f['goal']), ('2027-04-17', 'Fondo'))
        self.assertEqual(self.rows(), before)
        r = op_plan.rebuild(self.t.paths, today=self.today, apply=True)
        self.assertTrue(r['applied'])
        self.assertEqual(files.read_json(os.path.join(self.folder, 'plan.json'))['rebuilt_from'], '2026-12-07')
        after = self.rows()
        brief = lambda rows: [(x['date'], x['session'], x['hours']) for x in rows if x['date'] < '2026-12-10']
        self.assertEqual(brief(after), brief(before))           # what is before today stays
        self.assertTrue(all(x['week'] == '2' for x in after if '2026-12-07' <= x['date'] <= '2026-12-13'))
        dec = files.read_json(os.path.join(self.folder, 'plan_decisions.json'))
        # the fitness trained: the analysis ends 27 Nov, so 9 rest days to 6 Dec, not week 1 as it was planned
        ctl, atl = build.starting_state(self.t.paths, build.read_plan_json(self.folder), date(2026, 12, 7))[5:]
        self.assertEqual((dec['rebuilt_from'], dec['state']['ctl']), ('2026-12-07', round(ctl, 1)))
        self.assertEqual(dec['phases'][0]['start'], '2026-11-30')   # week 1 keeps its targets and phase
        self.assertEqual({x['week'] for x in files.read_csv(os.path.join(self.folder, 'plan_targets.csv'))
                          if x['start'] == '2026-11-30'}, {'1'})
        op_plan.undo(self.t.paths, today=self.today, apply=True)   # and it can be undone
        self.assertNotIn('rebuilt_from', files.read_json(os.path.join(self.folder, 'plan.json')))
        hand = os.path.join(self.t.paths.plans, '2026_10_05 old')
        os.makedirs(hand)
        files.write_json(os.path.join(hand, 'plan.json'), {'start': '2026-10-05'})
        with self.assertRaisesRegex(DataError, 'written by hand'):
            op_plan.rebuild(self.t.paths, folder=hand, today=self.today)

    def test_undo_to_an_older_version_puts_back_the_days_of_every_change_after_it(self):
        from trainingload.athlete import availability as your_time
        from trainingload.ops import availability as op_av
        op_av.set_days(self.t.paths, {'2026-12-16': dict(max_h=0)}, today=self.today, apply=True)
        op_av.set_days(self.t.paths, {'2026-12-17': dict(max_h=0)}, today=self.today, apply=True)
        older = op_plan.revisions(self.t.paths, today=self.today)[1][1]['name']   # before the first
        r = op_plan.undo(self.t.paths, to=older, today=self.today)
        self.assertEqual(sorted(r['your_time']), ['2026-12-16', '2026-12-17'])   # the preview says so
        self.assertIn('2 day(s) of your time', r['summary'])
        r = op_plan.undo(self.t.paths, to=older, today=self.today, apply=True)
        self.assertEqual(your_time.read(self.t.paths)[0], {})
        self.assertIn(self.t.paths.availability_file, r['written'])

    def test_undo_of_a_move_is_not_stopped_by_a_problem_in_your_time(self):
        s = self.first('0')
        day = date.fromisoformat(s['date'])
        op_plan.move(self.t.paths, day, day + timedelta(days=1), today=self.today, apply=True)
        write_text(self.t.paths.availability_file, 'date,max_h\n2026-13-40,0\n')
        self.assertTrue(op_plan.undo(self.t.paths, today=self.today, apply=True)['applied'])

    def test_a_revision_kept_with_a_copy_of_the_whole_file_still_puts_it_back(self):
        from trainingload.athlete import availability as your_time
        from trainingload.ops import availability as op_av
        op_av.set_days(self.t.paths, {'2026-12-16': dict(max_h=0)}, today=self.today, apply=True)
        rev = op_plan.revisions(self.t.paths, today=self.today)[1][0]
        path = os.path.join(self.folder, 'revisions', rev['name'])
        os.remove(os.path.join(path, 'your_time.json'))   # as 0.19's first Your time kept it: the file before
        files.write_text(os.path.join(path, 'your_time.csv'), 'date,max_h,sport,slots,notes\n')
        op_plan.undo(self.t.paths, today=self.today, apply=True)
        self.assertEqual(your_time.read(self.t.paths)[0], {})

    def test_a_rebuild_that_fails_while_writing_leaves_the_plan_as_it_was(self):
        names = ('sessions.csv', 'plan.json', 'plan_targets.csv')
        before = {f: files.read_text(os.path.join(self.folder, f)) for f in names}
        copy, n = files.copy, [0]

        def full(src, dst):
            if 'tl-plan-' in str(src) and os.path.dirname(str(dst)) == self.folder:   # the second file in: a full disk
                n[0] += 1
                if n[0] == 2:
                    raise OSError(28, 'No space left on device')
            return copy(src, dst)
        with mock.patch.object(files, 'copy', full), self.assertRaises(OSError):
            op_plan.set_settings(self.t.paths, {'weekly_hours': {'max': 6}}, today=self.today, apply=True)
        self.assertEqual({f: files.read_text(os.path.join(self.folder, f)) for f in names}, before)
        self.assertEqual(op_plan.revisions(self.t.paths, today=self.today)[1], [])   # no revision of a change not made

    def test_an_apply_writes_only_a_preview_that_warned_the_same(self):
        from trainingload.ops import pending
        r = dict(summary='s', changes=[1], warnings=['a'])
        self.assertNotEqual(pending.fingerprint(r), pending.fingerprint(dict(r, warnings=['b'])))
        self.assertNotEqual(pending.fingerprint(r), pending.fingerprint(dict(r, ends='2026_11_30 plan')))
        self.assertEqual(pending.fingerprint(r), pending.fingerprint(dict(r, folder='x')))

    def test_a_rebuild_carries_on_the_plans_progression(self):
        targets = lambda: {r['week']: (r['phase'], r['recovery'])
                           for r in files.read_csv(os.path.join(self.folder, 'plan_targets.csv'))}
        level = lambda r: int(r['why'].rsplit('level ', 1)[1].rstrip('.'))
        before, weeks = self.rows(), targets()
        op_plan.rebuild(self.t.paths, today=date(2027, 1, 14), apply=True)   # week 7, after the test in week 5
        after = self.rows()
        self.assertEqual(targets(), weeks)   # the recovery weeks stay where they were: no six load weeks in a row
        self.assertEqual(sum(r['template'] == 'bike_ftp_test' for r in after),
                         sum(r['template'] == 'bike_ftp_test' for r in before))   # no second test
        reached = {}
        for r in before:
            if r['key'] == '1' and r['date'] < '2027-01-11' and 'level ' in r['why']:
                reached[r['template']] = level(r)
        new = next(r for r in after if r['date'] >= '2027-01-14' and r['template'] == 'bike_sweet_spot')
        self.assertGreater(level(new), reached['bike_sweet_spot'] - 2)   # carried on, not back to the start

    def test_your_time_marks_days_and_rebuilds_the_plan_that_holds_them(self):
        from trainingload.athlete import availability as your_time
        from trainingload.ops import availability as op_av
        days = {'2026-12-16': dict(max_h=0, notes='work dinner'), '2026-12-17': dict(max_h=1, sport='run')}
        before = self.rows()
        r = op_av.set_days(self.t.paths, days, today=self.today)
        self.assertFalse(os.path.exists(self.t.paths.availability_file))   # a preview writes nothing
        self.assertEqual(self.rows(), before)
        self.assertEqual([c['date'] for c in r['changes']], ['2026-12-16', '2026-12-17'])
        self.assertEqual(r['plans'][0]['folder'], '2026_11_30 plan')
        r = op_av.set_days(self.t.paths, days, today=self.today, apply=True)
        self.assertEqual(your_time.read(self.t.paths)[0]['2026-12-16']['notes'], 'work dinner')
        on = lambda d: [x for x in self.rows() if x['date'] == d]
        self.assertFalse([x for x in on('2026-12-16') if float(x['hours'] or 0)])       # a day off
        self.assertLessEqual(sum(float(x['hours'] or 0) for x in on('2026-12-17')), 1)  # an hour, running only
        self.assertTrue(all(x['sport'] == 'run' for x in on('2026-12-17') if float(x['hours'] or 0)))
        keep = lambda rows: [(x['date'], x['session']) for x in rows if x['date'] < '2026-12-14']
        self.assertEqual(keep(self.rows()), keep(before))   # the weeks before the days marked stay
        self.assertIn('Nothing changes', op_av.set_days(self.t.paths, days, today=self.today)['summary'])
        op_plan.undo(self.t.paths, today=self.today, apply=True)   # the plan's undo puts the days back too
        self.assertFalse(os.path.exists(self.t.paths.availability_file))
        for bad in ({'2026-12-01': dict(max_h=0)}, {'2026-12-20': dict(max_h=30)}, {'2026-12-20': dict(max_h=1, sport='ski')}, {}):
            with self.subTest(bad=bad), self.assertRaises(DataError):
                op_av.set_days(self.t.paths, bad, today=self.today)

    def test_marking_a_day_keeps_the_fitness_the_plan_was_built_on(self):
        from trainingload.ops import availability as op_av
        mark = lambda: op_av.set_days(self.t.paths, {'2027-02-03': dict(max_h=0)}, today=self.today)['sessions']
        was = mark()
        # a long ride the plan wasn't built with, in a newer analysis: a fresh start would plan from it; a marked day doesn't
        service.ingest(self.t.paths, self.t.write('b.json', bundle([activity('garmin:99', '2026-11-28 08:00:00', hours=5,
                                                                             np_w=230, avg_hr=150)])))
        analyse.run_analysis(self.t.paths, date(2026, 12, 9))
        self.assertEqual(mark(), was)

    def test_a_new_plan_takes_the_days_marked_in_the_builder(self):
        from trainingload.athlete import availability as your_time
        days = {'2026-12-16': dict(max_h=0, notes='away')}
        op_plan.new(self.t.paths, 8, start=date(2026, 12, 14), today=self.today, dates=days)
        self.assertFalse(os.path.exists(self.t.paths.availability_file))
        op_plan.new(self.t.paths, 8, start=date(2026, 12, 14), today=self.today, dates=days, apply=True)
        self.assertEqual(your_time.read(self.t.paths)[0]['2026-12-16']['max_h'], 0)
        rows = files.read_csv(os.path.join(self.t.paths.plans, '2026_12_14 plan', 'sessions.csv'))
        self.assertFalse([x for x in rows if x['date'] == '2026-12-16' and float(x['hours'] or 0)])

    def test_undo_puts_back_only_the_days_its_change_marked(self):
        from trainingload.athlete import availability as your_time
        from trainingload.ops import availability as op_av
        op_av.set_days(self.t.paths, {'2026-12-16': dict(max_h=0)}, today=self.today, apply=True)
        op_av.set_days(self.t.paths, {'2028-06-01': dict(max_h=0, notes='later')}, today=self.today, apply=True)   # no plan
        op_plan.undo(self.t.paths, today=self.today, apply=True)
        self.assertEqual(sorted(your_time.read(self.t.paths)[0]), ['2028-06-01'])   # the later mark stays
        op_plan.undo(self.t.paths, today=self.today, apply=True)                     # the undo undone: the day again
        self.assertEqual(sorted(your_time.read(self.t.paths)[0]), ['2026-12-16', '2028-06-01'])

    def test_marking_days_in_two_plans_writes_all_or_nothing(self):
        from trainingload.ops import availability as op_av, plan_settings
        before, revs = self.rows(), revise.revisions(self.folder)
        real, calls = plan_settings._regenerate, []

        def flaky(*a, **k):
            calls.append(a[6])
            if a[6] and calls.count(True) == 2:
                raise DataError('the second plan fails')
            return real(*a, **k)
        with mock.patch.object(op_av, '_holders', lambda *a: [(self.folder, ['2026-12-16']), (self.folder, ['2026-12-17'])]), \
                mock.patch.object(plan_settings, '_regenerate', flaky), self.assertRaisesRegex(DataError, 'second plan'):
            op_av.set_days(self.t.paths, {'2026-12-16': dict(max_h=0), '2026-12-17': dict(max_h=0)}, today=self.today, apply=True)
        self.assertEqual(self.rows(), before)          # the first plan, already rebuilt, is put back
        self.assertEqual(revise.revisions(self.folder), revs)
        self.assertFalse(os.path.exists(self.t.paths.availability_file))

    def test_a_marked_day_keeps_the_plans_fitness_after_a_session_is_changed(self):
        from trainingload.ops import availability as op_av
        mark = lambda: op_av.set_days(self.t.paths, {'2027-02-03': dict(max_h=0)}, today=self.today)['sessions']
        was = mark()
        service.ingest(self.t.paths, self.t.write('b.json', bundle([activity('garmin:99', '2026-11-28 08:00:00', hours=5,
                                                                             np_w=230, avg_hr=150)])))
        analyse.run_analysis(self.t.paths, date(2026, 12, 9))
        s = self.first('0')
        op_plan.skip(self.t.paths, date.fromisoformat(s['date']), today=self.today, apply=True)   # projected on the newer run
        days = lambda diff: sorted({(c['before'] or c['after'])['date'] for c in diff} - {s['date']})   # bar the day skipped
        self.assertEqual(days(mark()), days(was))

    def test_a_session_put_on_a_day_marked_is_warned_about(self):
        from trainingload.ops import availability as op_av
        s = self.first('0')
        op_av.set_days(self.t.paths, {'2026-12-18': dict(max_h=0)}, today=self.today, apply=True)
        r = op_plan.move(self.t.paths, date.fromisoformat(s['date']), date(2026, 12, 18), today=self.today)
        self.assertIn('day off in your availability', ' '.join(r['warnings']))

    def test_a_new_plan_leaves_out_days_marked_in_the_builder_that_have_passed(self):
        r = op_plan.new(self.t.paths, 8, start=date(2026, 12, 14), today=self.today,
                        dates={'2026-12-01': dict(max_h=0), '2026-12-16': dict(max_h=0)})
        self.assertFalse([x for x in r['sessions'] if x['date'] == '2026-12-16' and x['hours']])

    def test_settings_are_for_the_next_plan_before_any_has_started(self):
        name, st, _ = op_plan.settings(self.t.paths, today=date(2026, 11, 20))
        self.assertEqual((name, st['weekly_hours']), ('2026_11_30 plan', {'min': 6, 'max': 10}))

    def test_a_broken_plan_json_in_an_old_plan_does_not_stop_the_dashboard(self):
        from trainingload.dashboard import plan_files
        old = os.path.join(self.t.paths.plans, '2026_01_05 old')
        shutil.copytree(self.folder, old)
        write_text(os.path.join(old, 'plan.json'), '{"mode": "generate",}')   # a stray comma from a hand edit
        listed = plan_files.overview(self.t.paths.plans, self.today, self.folder, [])
        self.assertEqual([p['folder'] for p in listed], ['2026_11_30 plan', '2026_01_05 old'])

    def test_a_broken_plan_json_in_the_plan_in_force_does_not_stop_the_actions(self):
        from trainingload.dashboard import actions
        write_text(os.path.join(self.folder, 'plan.json'), '{"mode": "gener')   # cut short by a crash
        actions.calendar(self.t.paths, [], self.today)   # what tl status, tl actions and the dashboard ask

    def test_end_leaves_plans_in_the_past_alone(self):
        old = os.path.join(self.t.paths.plans, '2026_11_02 old')
        shutil.copytree(self.folder, old)   # an older plan that ran into this one (before plans ran one at a time)
        r = op_plan.end(self.t.paths, on=date(2026, 12, 31), today=self.today)
        self.assertEqual(r['folder'], self.folder)
        self.assertRaisesRegex(DataError, '--on', op_plan.end, self.t.paths, today=self.today)

    def test_a_hand_written_plans_sessions_on_marked_days_are_flagged(self):
        from trainingload.ops import availability as op_av
        s = [dict(date=date(2026, 12, 16), session='Long ride', hours=3.0, sport='bike'),
             dict(date=date(2026, 12, 17), session='Easy ride', hours=1.0, sport='bike'),
             dict(date=date(2026, 12, 18), session='Run', hours=0.5, sport='run')]
        after = {'2026-12-16': dict(max_h=2, sport='any'), '2026-12-17': dict(max_h=2, sport='run'), '2026-12-18': dict(max_h=0)}
        got = op_av.clashes(s, after, ['2026-12-16', '2026-12-17', '2026-12-18'])
        self.assertEqual(len(got), 3)
        two = [dict(date=date(2026, 12, 20), session=n, hours=1.0, sport='run') for n in ('Run', 'Run again')]
        self.assertIn("it's 2 h and you have 1.5", op_av.clashes(two, {'2026-12-20': dict(max_h=1.5)}, ['2026-12-20'])[0])
        self.assertIn('one session', op_av.clashes(two, {'2026-12-20': dict(max_h=3, slots=1)}, ['2026-12-20'])[0])
        self.assertIsNotNone(your_time_check('20270114'))
        self.assertIn("it's 3 h and you have 2", got[0])
        self.assertIn('run only', got[1])
        self.assertIn("can't train", got[2])
        from trainingload.athlete import availability as your_time
        from trainingload.domain import schema
        self.assertEqual(your_time.SPORTS, schema.GROUPS)

    def test_a_change_to_a_session_goes_to_the_plan_that_holds_its_day(self):
        op_plan.new(self.t.paths, 8, hours_min=5, start=date(2026, 12, 14), apply=True, today=self.today)
        later = os.path.join(self.t.paths.plans, '2026_12_14 plan')
        rows = files.read_csv(os.path.join(later, 'sessions.csv'))
        s = next(r for r in rows if r['date'] >= '2026-12-15' and r['template'] != 'race'
                 and sum(x['date'] == r['date'] for x in rows) == 1)
        day = date.fromisoformat(s['date'])
        r = op_plan.skip(self.t.paths, day, today=self.today)
        self.assertEqual(r['folder'], later)   # not the plan in force today, which has its own session that day
        r = op_plan.edit(self.t.paths, [day], hours=0.5, today=self.today)
        self.assertEqual(r['folder'], later)
        with self.assertRaises(DataError):     # into the plan in force today: it would vanish from the calendar
            op_plan.move(self.t.paths, day, date(2026, 12, 12), today=self.today)
        with self.assertRaises(DataError):     # two plans in one change
            op_plan.edit(self.t.paths, [date(2026, 12, 12), day], hours=0.5, today=self.today)
        self.assertEqual(op_plan.skip(self.t.paths, date.fromisoformat(self.first('0')['date']), today=self.today)['folder'],
                         self.folder)          # a day before it stays with the plan in force

    def test_new_refuses_answers_it_cannot_plan_from(self):
        new = lambda **k: op_plan.new(self.t.paths, **dict(dict(start=date(2026, 12, 14), today=self.today), **k))
        for bad in (lambda: op_plan.week_availability(1, None),            # weekdays but no weekend
                    lambda: op_plan.week_availability(0, 0),               # every day off
                    lambda: op_plan.week_availability(1, 2, ['funday']),
                    lambda: op_plan.goal_event('ftp', date(2027, 3, 1), '2000'),
                    lambda: op_plan.goal_event('pace', date(2027, 3, 1), 'fast'),
                    lambda: op_plan.goal_event('ftp', None, '300'),        # no date
                    lambda: op_plan.goal_event('swim', date(2027, 3, 1)),
                    lambda: new(availability=op_plan.week_availability(1, 3, ['sat'])),   # the long day is a rest day
                    lambda: new(hours_max=5, hours_min=8),
                    lambda: new(hours_max=8, max_key=7),
                    lambda: new(hours_max=8, event_id=events_mod.read(self.t.paths)[0][1]['id'])):   # a trip
            with self.subTest(), self.assertRaises(DataError):
                bad()
        self.assertEqual(op_plan.folder_name(date(2026, 12, 14), ' A/B: "race" '), '2026_12_14 A B race')
        self.assertEqual(op_plan.folder_name(date(2026, 12, 14), None), '2026_12_14 plan')

    def test_a_new_plan_that_fails_to_build_takes_its_goal_back(self):
        before = [e['name'] for e in events_mod.read(self.t.paths)[0]]
        goal = op_plan.goal_event('fitness', date(2027, 3, 28), sport='bike')
        with mock.patch.object(build, 'build', side_effect=DataError('broken')), self.assertRaises(DataError):
            op_plan.new(self.t.paths, 8, goal=goal, start=date(2026, 12, 14), today=self.today, apply=True)
        self.assertEqual([e['name'] for e in events_mod.read(self.t.paths)[0]], before)
        self.assertFalse(os.path.exists(os.path.join(self.t.paths.plans, '2026_12_14 plan')))

    def test_the_plan_builder_answers_through_the_operation_and_the_command_line(self):
        r = commands.call(self.t.paths, 'plan.new', dict(
            goal='race', race=dict(name='Hill climb', start='2027-03-20', sport='bike', distance_km=5, target='12:00'),
            weekday_h=1, weekend_h=3, rest_days=['Fri'], days=dict(Wed=0.5), long_day='Sun', start='2026-12-14',
            max_key='2', approach='moderate'), today=self.today)
        self.assertEqual((r['event']['name'], r['event']['added']), ('Hill climb', True))
        self.assertEqual((r['availability']['Fri'], r['availability']['Wed'], r['availability']['Sun']), (0, 0.5, 3))
        r = commands.call(self.t.paths, 'plan.new', dict(goal='fitness', end='2027-03-28', weekday_h=1, weekend_h=2,
                                                          start='2026-12-14'), today=self.today)
        self.assertEqual(r['event']['name'], 'Fitness check')
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf), mock.patch.dict(os.environ, {'TRAININGLOAD_ROOT': self.t.dir}), \
                mock.patch('trainingload.platform.clock.today', return_value=self.today):
            tl.main(['plan', 'new', '--goal', 'pace=4:05', '--end', '2027-03-28', '--weekday-hours', '1', '--weekend-hours',
                     '2', '--rest-days', 'mon,fri', '--sports', 'run', '--name', 'Run faster', '--start', '2026-12-14',
                     '--no-open', '--json'], host=FakeHost())
        d = json.loads(buf.getvalue())
        self.assertTrue(d['ok'] and not d['applied'], d)
        self.assertEqual((d['event']['name'], d['name']), ('Threshold pace test: 4:05/km goal', 'Run faster'))
        self.assertEqual(d['availability']['Fri'], 0)
        for argv in (['--end', '2027-03-28', '--hours', '8'], ['--weekday-hours', '1'],
                     ['--goal', 'ftp=300', '--end', '2027-03-28', '--event', 'x', '--hours', '8']):
            buf = io.StringIO()
            with self.subTest(argv), contextlib.redirect_stdout(buf), mock.patch.dict(os.environ, {'TRAININGLOAD_ROOT': self.t.dir}), \
                    self.assertRaises(DataError):
                tl.main(['plan', 'new', *argv, '--no-open', '--json'], host=FakeHost())

    def test_cli_applies_and_runs_the_follow_up(self):
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf), mock.patch.dict(os.environ, {'TRAININGLOAD_ROOT': self.t.dir}):
            tl.main(['events', 'add', '--name', 'Cold', '--start', '2026-12-11', '--end', '2026-12-13', '--type',
                     'illness', '--no-open', '--json', '--apply'], host=FakeHost())
        d = json.loads(buf.getvalue())
        self.assertTrue(d['ok'] and d['applied'])
        self.assertIn('Cold', [e['name'] for e in events_mod.read(self.t.paths)[0]])
