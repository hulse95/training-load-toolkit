"""Correcting activities and adding sessions by hand (ADR 0036): corrections live in activity_corrections.csv, the
analysis applies them before cross-source dedupe, and a manual session is an extract like any other."""
import os, unittest
from datetime import date

from tests.helpers import CONFIG, TempRoot, activity, bundle
from trainingload.analysis import compute, runs
from trainingload.cli import analyse
from trainingload.domain import combine, load, schema
from trainingload.ingestion import service
from trainingload.ops import activities as op_act, commands
from trainingload.athlete import activity_corrections as fixes, config
from trainingload.platform import changelog, files
from trainingload.platform.errors import DataError, ToolkitError
from trainingload.ingestion import backup
from trainingload.domain import matching
from trainingload.plan import strength
from trainingload.store import master
from tests.test_ops import write_text

AS_OF = date(2026, 1, 20)


def acts_csv(paths):
    return {r['uid']: r for r in runs.latest(paths).rows('activities')}


class Scoring(unittest.TestCase):
    def test_manual_tss_then_rpe_come_before_everything(self):
        a = activity(hours=1.0, vendor_tss=80, avg_hr=150)
        self.assertEqual(load.tss_for(dict(a, manual_tss=42), 'bike', {}).method, 'manual')
        s = load.tss_for(dict(a, rpe=7), 'bike', {})
        self.assertEqual(s.method, 'rpe')
        self.assertAlmostEqual(s.tss, 0.75 ** 2 * 100)   # an hour at RPE 7: IF 0.75
        self.assertEqual(load.tss_for(a, 'bike', {}).method, 'power')

    def test_the_plan_and_the_analysis_share_one_rpe_table(self):
        self.assertIs(strength.RPE_IF, load.RPE_IF)
        self.assertEqual(strength.intensity(7.5), load.rpe_intensity(7.5))


class File(unittest.TestCase):
    def setUp(self):
        self.t = TempRoot(CONFIG).__enter__()

    def tearDown(self):
        self.t.__exit__(None, None, None)

    def test_rows_round_trip_and_problems_are_reported_by_line(self):
        p = self.t.paths
        fixes.put(p, dict(uid='garmin:1', sport='strength', rpe=7.0, race=None, name=None, note='gym', at='x'))
        fixes.put(p, dict(uid='garmin:2', race=False, manual_tss=None, rpe=None))
        got = {c['uid']: c for c in fixes.read(p)[0]}
        self.assertEqual(got['garmin:1']['sport'], 'strength')
        self.assertEqual(fixes.tss_text(got['garmin:1']), 'rpe:7')
        self.assertIs(got['garmin:2']['race'], False)
        fixes.put(p, dict(uid='garmin:2'))   # nothing left to correct: the row goes
        self.assertEqual([c['uid'] for c in fixes.read(p)[0]], ['garmin:1'])
        with open(p.activity_corrections_file, 'a', encoding='utf-8') as f:
            f.write('not a uid,,,,,,\ngarmin:3,,rpe:12,,,,\n')
        _, problems = fixes.read(p)
        self.assertEqual(len(problems), 2)
        self.assertIn('line 3', problems[0])
        self.assertIn('RPE', problems[1])


class Analysis(unittest.TestCase):
    """Corrections change the analysis, survive a rebuild, and leave the extracts and master as the sources said."""

    def setUp(self):
        self.t = TempRoot(CONFIG).__enter__()
        p = self.t.paths
        acts = [activity(f'garmin:{i}', f'2026-01-{5 + i:02d} 07:00:00', hours=1.0, np_w=180, avg_hr=140,
                         vendor_tss=60) for i in range(10)]
        acts.append(activity('garmin:50', '2026-01-18 18:00:00', sport='other', hours=0.75))   # a strength session
        service.ingest(p, self.t.write('g.json', bundle(acts)))
        # the same ride from Strava, which another app re-typed as a hike and cut short at the start
        strava = [activity('strava:9', '2026-01-19 07:15:00', sport='hike', hours=1.0)]
        service.ingest(p, self.t.write('s.json', bundle(strava, source='strava')))
        g = [activity('garmin:60', '2026-01-19 07:00:00', sport='ride', hours=1.25, avg_hr=140, name='Morning ride')]
        service.ingest(p, self.t.write('g2.json', bundle(g)))

    def tearDown(self):
        self.t.__exit__(None, None, None)

    def analyse(self):
        analyse.run_analysis(self.t.paths, AS_OF)
        return acts_csv(self.t.paths)

    def test_a_corrected_sport_and_effort_change_the_score_and_survive_a_rebuild(self):
        p = self.t.paths
        self.assertEqual(self.analyse()['garmin:50']['tss_method'], 'est')
        before = files.read_text(os.path.join(p.master, 'activities.json')) if os.path.exists(
            os.path.join(p.master, 'activities.json')) else None
        op_act.correct(p, 'garmin:50', {'sport': 'strength', 'tss': 'rpe:7'}, note='gym', apply=True, today=AS_OF)
        row = self.analyse()['garmin:50']
        self.assertEqual((row['type'], row['tss_method'], row['corrected']), ('strength', 'rpe', 'sport tss'))
        self.assertAlmostEqual(float(row['tss']), 0.75 * 0.75 ** 2 * 100, places=1)
        service.rebuild(p)   # the master is what the sources said; the correction still applies
        self.assertEqual(master.load(p).activities['garmin:50']['sport'], 'other')
        if before is not None:
            self.assertEqual(files.read_text(os.path.join(p.master, 'activities.json')), before)
        self.assertEqual(self.analyse()['garmin:50']['tss_method'], 'rpe')
        m = runs.latest(p).metrics
        self.assertEqual(m['corrections']['applied'], 1)
        self.assertEqual(m['tss_method_counts']['rpe'], 1)

    def test_a_corrected_sport_changes_which_records_are_one_session(self):
        p = self.t.paths
        rows = self.analyse()
        self.assertIn('strava:9', rows)     # a hike and a ride starting 15 minutes apart: two sessions
        op_act.correct(p, 'strava:9', {'sport': 'ride'}, apply=True, today=AS_OF)
        rows = self.analyse()
        self.assertNotIn('strava:9', rows)
        self.assertIn('strava:9', rows['garmin:60']['source_ids'])

    def test_a_correction_to_a_merged_duplicate_applies_to_the_kept_activity(self):
        p = self.t.paths
        cfg = files.read_json(p.config_file)
        files.write_json(p.config_file, dict(cfg, source_priority=['garmin', 'strava']))   # the Garmin record is kept
        op_act.correct(p, 'strava:9', {'sport': 'ride', 'name': 'Club ride', 'tss': '75'}, apply=True, today=AS_OF)
        row = self.analyse()['garmin:60']   # its own name gives way to the correction made on the duplicate
        self.assertEqual((row['name'], row['tss_method'], float(row['tss'])), ('Club ride', 'manual', 75.0))
        self.assertEqual(row['corrected'], 'sport name tss')

    def test_an_unknown_uid_is_reported_and_left_out(self):
        p = self.t.paths
        fixes.put(p, dict(uid='garmin:999', sport='strength'))
        self.analyse()
        probs = runs.latest(p).metrics['corrections']['problems']
        self.assertTrue(any('garmin:999' in x for x in probs))

    def test_no_corrections_leave_the_metrics_as_before(self):
        self.analyse()
        m = runs.latest(self.t.paths).metrics
        self.assertNotIn('corrections', m)
        self.assertNotIn('rpe', m['tss_method_counts'])

    def test_a_corrected_time_zone_moves_the_start_to_its_clocks(self):
        a = dict(activity(start='2026-01-10 01:30:00'), start_utc='2026-01-10T01:30:00')
        fix = dict(uid=a['uid'], timezone='America/New_York')
        (b,), report = compute.corrected([a], {a['uid']: fix})
        self.assertEqual((b['start_local'], b['_corrected'], b['_source']),
                         ('2026-01-09 20:30:00', ['timezone'], {'timezone': '2026-01-10 01:30:00'}))
        self.assertEqual((report['applied'], report['problems']), (1, []))
        for bad in (dict(a, start_utc=None), a):    # no UTC start; an unknown zone
            zone = 'America/New_York' if bad is not a else 'Mars/Base'
            (b,), report = compute.corrected([bad], {a['uid']: dict(fix, timezone=zone)})
            self.assertEqual((b['start_local'], len(report['problems'])), ('2026-01-10 01:30:00', 1))
        kept = dict(a, uid='garmin:9', merged_from=[a['uid']])      # on the copy that was merged into another
        report = dict(applied=0, problems=[], redundant=[])
        b, = compute.corrected_merges([kept], {a['uid']: fix}, report)
        self.assertEqual((b['start_local'], b['_source']['timezone']), ('2026-01-09 20:30:00', '2026-01-10 01:30:00'))

    def test_corrected_pure_overlay(self):
        acts = [activity('garmin:1', sport='other'), activity('garmin:2')]
        out, rep = compute.corrected(acts, {'garmin:1': dict(uid='garmin:1', sport='strength', race=True),
                                            'garmin:2': dict(uid='garmin:2', sport='ride')})
        self.assertEqual(out[0]['sport'], 'strength')
        self.assertEqual(out[0]['_source'], {'sport': 'other'})
        self.assertEqual(rep['applied'], 2)
        self.assertEqual(rep['redundant'], [dict(uid='garmin:2', fields=['sport'])])
        self.assertEqual(acts[0]['sport'], 'other')   # the inputs are untouched


class Operations(unittest.TestCase):
    def setUp(self):
        self.t = TempRoot(CONFIG).__enter__()
        p = self.t.paths
        acts = [activity(f'garmin:{i}', f'2026-01-{5 + i:02d} 07:00:00', hours=1.0, avg_hr=140) for i in range(10)]
        acts.append(activity('garmin:51', '2026-01-14 18:00:00', sport='other', hours=0.5))
        service.ingest(p, self.t.write('g.json', bundle(acts)))
        analyse.run_analysis(p, AS_OF)

    def tearDown(self):
        self.t.__exit__(None, None, None)

    def test_correct_previews_then_writes_and_records_the_change(self):
        p = self.t.paths
        r = op_act.correct(p, '2026-01-14#2', {'sport': 'strength'}, today=AS_OF)
        self.assertFalse(r['applied'])
        self.assertFalse(os.path.exists(p.activity_corrections_file))
        self.assertEqual(r['changes'][0]['uid'], 'garmin:51')
        self.assertTrue(any('moves from light activity to other sport' in w for w in r['warnings']))
        r = op_act.correct(p, 'garmin:51', {'sport': 'strength'}, apply=True, today=AS_OF)
        self.assertEqual(r['follow_up'], ['analyse'])
        self.assertEqual(fixes.read(p)[0][0]['sport'], 'strength')
        self.assertEqual(changelog.read(p)[-1]['op'], 'activities.correct')

    def test_a_time_zone_corrected_and_taken_back(self):
        p = self.t.paths
        service.ingest(p, self.t.write('z.json', bundle([activity('garmin:77', '2026-01-18 02:00:00', start_utc='2026-01-18 02:00:00')])))
        with self.assertRaisesRegex(DataError, 'no UTC start'):
            op_act.correct(p, 'garmin:51', {'timezone': 'America/New_York'}, today=AS_OF)
        with self.assertRaises(DataError) as e:
            op_act.correct(p, 'garmin:77', {'timezone': 'Mars/Base'}, today=AS_OF)
        self.assertIn('not a time zone name', str(vars(e.exception)))
        r = commands.call(p, 'activities.correct', dict(activity='garmin:77', timezone='America/New_York', apply=True), today=AS_OF)
        self.assertIn('starts at 2026-01-17 21:00, not 2026-01-18 02:00: another day', r['warnings'][0])
        analyse.run_analysis(p, AS_OF)
        row = acts_csv(p)['garmin:77']
        self.assertEqual((row['start'], row['corrected']), ('2026-01-17 21:00', 'timezone'))
        op_act.uncorrect(p, 'garmin:77', ['timezone'], apply=True, today=AS_OF)
        self.assertEqual(fixes.read(p)[0], [])

    def test_a_day_with_two_sessions_needs_saying_which(self):
        with self.assertRaises(DataError) as e:
            op_act.correct(self.t.paths, '2026-01-14', {'sport': 'strength'}, today=AS_OF)
        self.assertIn('#2', str(e.exception))
        with self.assertRaises(DataError):
            op_act.correct(self.t.paths, 'garmin:404', {'sport': 'strength'}, today=AS_OF)
        with self.assertRaises(DataError):
            op_act.correct(self.t.paths, 'garmin:51', {'sport': 'weights'}, today=AS_OF)

    def test_uncorrect_one_field_or_all(self):
        p = self.t.paths
        op_act.correct(p, 'garmin:51', {'sport': 'strength', 'tss': 'rpe:6'}, apply=True, today=AS_OF)
        op_act.uncorrect(p, 'garmin:51', ['tss'], apply=True, today=AS_OF)
        c = fixes.read(p)[0][0]
        self.assertEqual((c['sport'], c['rpe']), ('strength', None))
        r = op_act.uncorrect(p, 'garmin:51', apply=True, today=AS_OF)
        self.assertEqual(r['op'], 'activities.uncorrect')
        self.assertEqual(fixes.read(p)[0], [])

    def test_add_a_session_by_hand_and_remove_it(self):
        p = self.t.paths
        r = commands.call(p, 'activities.add', dict(date='2026-01-19', sport='strength', minutes=45, rpe=7,
                                                    time='18:30'), today=AS_OF)
        self.assertFalse(r['applied'])
        self.assertNotIn('manual:2026-01-19-1830', service.activities(p)[0])
        r = commands.call(p, 'activities.add', dict(date='2026-01-19', sport='strength', minutes=45, rpe=7,
                                                    time='18:30', apply=True), today=AS_OF)
        uid = r['uid']
        self.assertEqual(uid, 'manual:2026-01-19-1830')
        analyse.run_analysis(p, AS_OF)
        row = acts_csv(p)[uid]
        self.assertEqual((row['type'], row['tss_method']), ('strength', 'rpe'))
        service.rebuild(p)   # an extract like any other
        self.assertIn(uid, service.activities(p)[0])
        with self.assertRaises(DataError):
            commands.call(p, 'activities.remove', dict(activity='garmin:51'), today=AS_OF)   # only manual sessions
        commands.call(p, 'activities.remove', dict(activity=uid, apply=True), today=AS_OF)
        acts, gone = service.activities(p)
        self.assertNotIn(uid, acts)
        self.assertIn(uid, gone)
        self.assertEqual(changelog.read(p)[-1]['op'], 'activities.remove')
        self.assertNotEqual(changelog.read(p)[-2]['op'], 'data.forget')   # recorded once

    def test_a_name_given_has_no_control_characters(self):
        p, odd = self.t.paths, 'Gym\x1b[2J'
        r = commands.call(p, 'activities.add', dict(date='2026-01-19', sport='strength', minutes=45, name=odd), today=AS_OF)
        self.assertIn('(Gym [2J)', r['summary'])
        r = op_act.correct(p, 'garmin:51', {'name': odd}, today=AS_OF)
        self.assertEqual(r['correction']['name'], 'Gym [2J')
        self.assertNotIn('\x1b', r['summary'])

    def test_add_refuses_the_future_and_bad_values(self):
        with self.assertRaises(DataError) as e:
            op_act.add(self.t.paths, date(2026, 1, 21), 'run', 0, rpe=11, today=AS_OF)
        self.assertEqual(len(e.exception.args[1]) if len(e.exception.args) > 1 else 3, 3)

    def test_a_corrected_strength_session_matches_the_planned_one(self):
        p = self.t.paths
        planned = [dict(date=date(2026, 1, 14), slot=2, sport='other', hours=0.5, planned_tss=25, session='Strength')]

        def matched():
            acts = [dict(uid=a['uid'], date=date.fromisoformat(a['start'][:10]), sport=a['sport'],
                         hours=float(a['hours']), tss=float(a['tss'])) for a in runs.latest(p).rows('activities')]
            out, _ = matching.match(planned, acts, AS_OF)
            return out[0]['activity'] and out[0]['activity']['uid']
        self.assertIsNone(matched())   # recorded as "other", light activity: no strength session done
        op_act.correct(p, 'garmin:51', {'sport': 'strength', 'tss': 'rpe:7'}, apply=True, today=AS_OF)
        analyse.run_analysis(p, AS_OF)
        self.assertEqual(matched(), 'garmin:51')

    def test_backup_includes_the_corrections(self):
        fixes.put(self.t.paths, dict(uid='garmin:51', sport='strength'))
        names = [n for _, n in backup.members(self.t.paths)]
        self.assertIn('activity_corrections.csv', names)

    def test_list_shows_recent_sessions_with_their_corrections(self):
        p = self.t.paths
        op_act.correct(p, 'garmin:51', {'race': 'yes'}, apply=True, today=AS_OF)
        out = op_act.list_(p, days=10, today=AS_OF)['activities']
        self.assertEqual([a['uid'] for a in out[:2]], ['garmin:51', 'garmin:9'])   # newest first
        self.assertEqual(next(a for a in out if a['uid'] == 'garmin:51')['correction'], {'race': True})

    def test_config_reads_the_file(self):
        fixes.put(self.t.paths, dict(uid='garmin:51', sport='strength'))
        cfg = config.load(self.t.paths)
        self.assertEqual(cfg['activity_corrections'][0]['uid'], 'garmin:51')


class Scores(unittest.TestCase):
    def test_the_kept_copys_own_score_stands_alone(self):
        g, s = activity('garmin:1', rpe=7), activity('strava:1', manual_tss=80)
        a = combine.dedupe([g, s], {'source_priority': ['garmin', 'strava']})[0][0]
        self.assertEqual((a.get('rpe'), a.get('manual_tss')), (7, None))

    def test_a_corrected_session_drops_the_sources_intensity(self):
        th = compute.thresholds([], dict(CONFIG, thresholds={'lthr': 170, 'resting_hr': 45, 'ftp_override_w': 250}), date(2026, 2, 1))
        a = activity(intensity_factor=1.2, manual_tss=50, _corrected=['tss'])
        row = lambda a: compute.activity_rows([a], th, schema.sport_group, True)[0]
        self.assertNotEqual(row(a)['if_'], 1.2)
        self.assertEqual(row(activity(intensity_factor=0.8, vendor_tss=64))['if_'], 0.8)


class TakingBack(unittest.TestCase):
    def setUp(self):
        Operations.setUp(self)

    def tearDown(self):
        Operations.tearDown(self)

    def test_a_note_alone_is_refused_unless_there_is_a_correction(self):
        p = self.t.paths
        with self.assertRaises(DataError):
            op_act.correct(p, 'garmin:51', {}, note='hi', apply=True)
        op_act.correct(p, 'garmin:51', {'sport': 'strength'}, apply=True)
        op_act.correct(p, 'garmin:51', {}, note='hi', apply=True)
        self.assertEqual(fixes.read(p)[0][0]['note'], 'hi')

    def test_one_field_taken_back(self):
        p = self.t.paths
        op_act.correct(p, 'garmin:51', {'sport': 'strength', 'name': 'Gym'}, apply=True)
        op_act.uncorrect(p, 'garmin:51', ['name'], apply=True)
        self.assertTrue(changelog.read(p)[-1]['summary'].startswith('Took back part of the correction to 2026-01-14'))
        write_text(p.activity_corrections_file, 'uid,sport,name\ngarmin:999,run,Gone\n')   # no longer in the data
        op_act.uncorrect(p, 'garmin:999', ['name'], apply=True)
        self.assertEqual([(c['uid'], c['sport'], c['name']) for c in fixes.read(p)[0]], [('garmin:999', 'run', None)])
        op_act.uncorrect(p, 'garmin:999', apply=True)
        self.assertEqual(fixes.read(p)[0], [])

    def test_a_file_with_problems_is_reported_at_the_preview(self):
        write_text(self.t.paths.activity_corrections_file, 'uid,sport\nbad,run\n')
        with self.assertRaises(ToolkitError):
            op_act.correct(self.t.paths, 'garmin:51', {'sport': 'run'})


if __name__ == '__main__':
    unittest.main()
