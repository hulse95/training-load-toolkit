"""Regression tests for the findings of the scoring and import review (December 2026)."""
import json, os, unittest
from datetime import date, datetime, timezone
from unittest import mock

from tests.helpers import CONFIG, TempRoot, activity, bundle, fit_file, strava_zip
from trainingload import sources
from trainingload.analysis import compute
from trainingload.domain import combine, metrics, readiness, schema, thresholds
from trainingload.ingestion import backup, lifecycle, service
from trainingload.platform.errors import DataError
from trainingload.sources import activity_files, apple_health, garmin, strava_api
from trainingload.store import extracts, master

RULES = {'hrv_7d_min_ms': 40, 'rhr_7d_max_bpm': 55, 'rhr_single_day_max_bpm': 60}


def full(acts, at, source='garmin'):
    b = bundle(acts, source)
    b['meta'].update(mode='full', pulled_at=at)
    return b


def raw_garmin(*acts, **meta):
    return dict(schema=1, meta=dict(source='Garmin Connect web API', pulled_at='2026-02-01T08:00:00Z', **meta),
                activities=list(acts))


def raw_act(i=1, **kw):
    return dict(dict(activityId=i, startTimeLocal='2026-01-05 07:00:00', duration=3600.0,
                     activityType={'typeKey': 'cycling'}), **kw)


def merged(*steps):
    """The master after merging (bundle, observed) in this order."""
    m = master.Master()
    for i, (b, seen) in enumerate(steps):
        m, _ = master.merge(m, b, f'e{i}', seen)
    return m


class StaleRecovery(unittest.TestCase):
    def assess(self, hrv_day, rhr):
        m = {'as_of': '2026-02-10', 'now': {'tsb': 0},
             'hrv_latest': {'date': hrv_day, 'weekly_avg': 30, 'baseline': [45, 60]},
             'rhr': {'last_7d_avg': 46, 'baseline_avg': 46}}
        return readiness.assess(m, {'readiness_rules': RULES, 'baseline_window': {'name': 'B'}}, rhr)

    def test_old_hrv_is_shown_but_does_not_count(self):
        sig, level, *_ = self.assess('2026-01-20', [['2026-02-10', 46]])
        self.assertEqual((level, sig[0]['level'], sig[0]['label']), ('good', 'neutral', 'Out of date'))
        self.assertEqual(self.assess('2026-02-09', [['2026-02-10', 46]])[1], 'warning')

    def test_one_high_resting_hr_days_ago_is_not_today(self):
        self.assertEqual(self.assess('2026-02-01', [['2026-02-05', 70]])[1], 'neutral')   # nothing recent at all
        self.assertEqual(self.assess('2026-02-01', [['2026-02-10', 70]])[1], 'serious')

    def test_hours_round_to_whole_minutes(self):
        self.assertEqual(readiness.hm(7.999), '8h 00m')


class Pulls(unittest.TestCase):
    def test_an_activity_listed_twice_is_one(self):
        g = garmin.to_canonical(raw_garmin(raw_act(1), raw_act(2), raw_act(1, activityName='Later copy')))
        self.assertEqual(schema.validate(g)[0], [])
        self.assertEqual({a['uid']: a.get('name') for a in g['activities']}, {'garmin:1': 'Later copy', 'garmin:2': None})
        a = dict(id=1, start_date_local='2026-01-05T07:00:00Z', elapsed_time=60, type='Ride')
        self.assertEqual(len(strava_api.to_canonical({'activities': [a, a]})['activities']), 1)

    def test_a_race_tag_taken_off_goes_here_too(self):
        steps = [(garmin.to_canonical(raw_garmin(raw_act(eventType={'typeKey': t}))), s)
                 for t, s in (('race', '2026-02-01'), ('training', '2026-02-02'))]
        self.assertFalse(merged(*steps).activities['garmin:1'].get('race'))
        self.assertFalse(merged(*reversed(steps)).activities['garmin:1'].get('race'))
        self.assertTrue(merged(*steps[:1]).activities['garmin:1']['race'])
        s = dict(id=1, start_date_local='2026-01-05T07:00:00Z', elapsed_time=60, type='Run')
        self.assertIs(strava_api.activity(dict(s, workout_type=0))['race'], False)
        self.assertNotIn('race', strava_api.activity(s))

    def test_another_source_can_still_say_it_was_a_race(self):
        g, s = activity('garmin:1', race=False), activity('strava:1', race=True)
        kept = lambda g: combine.dedupe([g, s], {'source_priority': ['garmin', 'strava']})[0][0]
        self.assertTrue(kept(g)['race'])
        self.assertFalse(kept(dict(g, _corrected=['race']))['race'])   # the athlete said no

    def test_a_treadmill_run_on_strava(self):
        self.assertEqual(strava_api.sport('Run', True), 'treadmill_run')
        self.assertEqual(strava_api.sport('Ride', True), 'indoor_ride')
        with TempRoot() as t:
            z = os.path.join(t.dir, 'export.zip')
            data = fit_file(datetime(2026, 1, 5, 6, tzinfo=timezone.utc), [200] * 60, [140] * 60, sport=1, sub_sport=1)
            strava_zip(z, [dict(id=1, date='Jan 5, 2026, 6:00:00 AM', type='Run', elapsed=60, metres=200, file='activities/1.fit')],
                       {'activities/1.fit': data})
            b = sources.load(z, options={'tz': 'UTC'})[0]
        self.assertEqual(b['activities'][0]['sport'], 'treadmill_run')

    def test_hard_sports_from_apple_health_are_not_capped_as_light(self):
        self.assertEqual({schema.sport_group(apple_health.SPORTS[s]) for s in ('MixedCardio', 'Hockey', 'Soccer', 'Basketball')},
                         {'other'})


class Malformed(unittest.TestCase):
    def errors(self, text, name='x.json'):
        with TempRoot() as t:
            p = os.path.join(t.dir, name)
            with open(p, 'w') as f:
                f.write(text)
            b, _, errs, _, _ = sources.load(p)
            self.assertIsNone(b)
            with self.assertRaises(DataError):   # what the inbox skips and carries on from
                service.ingest(t.paths, p)
            return errs

    def test_json_of_the_wrong_shape_is_refused_not_a_crash(self):
        for text in ('null', '3', '"x"', '{"schema": 1, "meta": "Garmin"}', '{"schema": 2, "meta": [], "activities": []}',
                     json.dumps(raw_garmin(None)), json.dumps(raw_garmin(raw_act(activityType=None))),
                     json.dumps(dict(bundle([]), activities=[None])), '{"format": "strava_api", "activities": [1]}'):
            self.assertTrue(self.errors(text), text)

    def test_impossible_values_are_refused(self):
        self.assertTrue(self.errors(json.dumps(bundle([activity(start='2026-02-30 07:00:00')]))))
        self.assertTrue(self.errors(json.dumps(bundle([activity(start='2026-02-03 27:00:00')]))))
        self.assertTrue(self.errors(json.dumps(bundle([activity(np_w=float('nan'))]))))
        self.assertTrue(schema.validate(bundle([activity(np_w=float('inf'))]))[0])
        self.assertTrue(schema.validate(bundle([], rhr=[{'date': '2026-01-05', 'resting_hr': 'nan'}]))[0])
        self.assertTrue(schema.validate(bundle([], rhr=[{'date': '2026-13-05', 'resting_hr': 50}]))[0])


class Files(unittest.TestCase):
    def test_gpx_climbing_ignores_wandering_heights_and_tcx_has_some(self):
        pts = [100 + (i % 2) for i in range(200)] + [100 + i for i in range(51)]   # 200 s of noise, then 50 m up
        at = lambda i: f'2026-01-05T06:{i // 60:02d}:{i % 60:02d}Z'
        gpx = '<gpx><trk>' + ''.join(f'<trkpt lat="51" lon="0"><ele>{h}</ele><time>{at(i)}</time></trkpt>'
                                     for i, h in enumerate(pts)) + '</trk></gpx>'
        tcx = '<T><Activity Sport="Biking"><Id>2026-01-05T06:00:00Z</Id><Lap>' + ''.join(
            f'<Trackpoint><Time>{at(i)}</Time><AltitudeMeters>{h}</AltitudeMeters></Trackpoint>'
            for i, h in enumerate(pts)) + '</Lap></Activity></T>'
        for name, text in (('a.gpx', gpx), ('a.tcx', tcx)):
            a = activity_files.parse(name, text.encode(), {'tz': 'UTC'})[0]
            self.assertAlmostEqual(a['elev_gain_m'], 50, delta=3, msg=name)

    def test_power_that_is_all_zero_is_no_power(self):
        hr = [100] * 1200 + [150] * 2400
        a = metrics.derive_activity(activity(streams={'watts': [0] * 3600, 'heartrate': hr}))
        self.assertFalse({'avg_power_w', 'np_w', 'mean_max_power', 'hr_close_10min'} & set(a))


class Order(unittest.TestCase):
    def test_the_newest_value_of_each_field_wins_in_any_order(self):
        import itertools
        seen = {'2026-02-01': 500, '2026-02-02': 600, '2026-02-03': None}
        for order in itertools.permutations(seen):
            m = merged(*((bundle([activity(**({'elev_gain_m': seen[d]} if seen[d] else {'name': 'n'}))]), d) for d in order))
            self.assertEqual(m.activities['garmin:1']['elev_gain_m'], 600, order)

    def test_daily_values_too_and_after_a_save(self):
        import itertools
        rows = {'2026-02-01T08:00:00Z': dict(total_min=400, rem_min=50), '2026-02-02T08:00:00Z': dict(total_min=410, rem_min=60),
                '2026-02-03T08:00:00Z': dict(total_min=420)}
        want = ('420', '60')
        for order in itertools.permutations(rows):
            with TempRoot() as t:
                m = master.Master()
                for i, seen in enumerate(order):
                    m, _ = master.merge(m, bundle([], sleep=[dict(rows[seen], date='2026-01-31')]), f'e{i}', seen)
                    built = master.built_from(extracts.load_manifest(t.paths))
                    master.save(t.paths, m, built)   # a pull a day: each starts from what the last one stored
                    m = master.load(t.paths)
                r = m.daily['sleep'][('2026-01-31', 'garmin')]
                self.assertEqual((r['total_min'], r['rem_min'], r['observed_at']), want + ('2026-02-03T08:00:00Z',), order)

    def test_a_confirmed_daily_row_keeps_the_age_of_what_it_lacks(self):
        day = lambda **kw: bundle([], sleep=[dict(date='2026-01-31', total_min=400, **kw)])
        m = merged((day(rem_min=50), '2026-02-01'), (day(), '2026-02-03'), (day(rem_min=60), '2026-02-02'))
        self.assertEqual(m.daily['sleep'][('2026-01-31', 'garmin')]['rem_min'], '60')

    def test_an_older_full_export_does_not_report_newer_activities_as_deleted(self):
        with TempRoot() as t:
            new = activity('garmin:2', '2026-02-08 07:00:00')
            service.ingest(t.paths, t.write('a.json', full([activity('garmin:1'), new], '2026-02-09T08:00:00')))
            r = service.ingest(t.paths, t.write('b.json', full([activity('garmin:1')], '2026-02-01T08:00:00')))
            self.assertEqual(r['merge']['missing_from_source'], [])
            man = extracts.load_manifest(t.paths)   # as an ingest before this fix recorded it
            man['extracts'][-1]['merge']['missing_from_source'] = ['garmin:2']
            extracts.save_manifest(t.paths, man)
            self.assertEqual(lifecycle.deleted_at_source(t.paths), [])

    def test_a_rebuild_dates_a_file_as_at_ingest(self):
        with TempRoot() as t:
            z = os.path.join(t.dir, 'old.zip')
            strava_zip(z, [dict(id=1, date='Jan 5, 2026, 6:00:00 AM', type='Ride', elapsed=3600, metres=100)])
            os.utime(z, (datetime(2026, 1, 10).timestamp(),) * 2)
            r = service.ingest(t.paths, z, options={'tz': 'UTC'})
            service.ingest(t.paths, t.write('n.json', full([activity('strava:1', distance_m=999.0)], '2026-02-01T08:00:00', 'strava')))
            stored = extracts.path_of(t.paths, extracts.find(extracts.load_manifest(t.paths), r['extract_id']))
            os.chmod(stored, 0o600)
            os.utime(stored)   # a copy of the folder: every file is from now
            with mock.patch.object(service.cache, 'get', return_value=None):   # a copy without the cache
                m, _, _ = service.rebuild(t.paths)
            self.assertEqual(m.activities['strava:1']['distance_m'], 999.0)

    def test_an_export_read_without_its_files_can_be_read_with_them(self):
        with TempRoot() as t:
            z = os.path.join(t.dir, 'export.zip')
            strava_zip(z, [dict(id=1, date='Jan 5, 2026, 6:00:00 AM', type='Ride', elapsed=60, metres=200, file='activities/1.fit')],
                       {'activities/1.fit': fit_file(datetime(2026, 1, 5, 6, tzinfo=timezone.utc), [200] * 60, [140] * 60)})
            service.ingest(t.paths, z, options={'tz': 'UTC', 'files': 'no'})
            with self.assertRaises(service.AlreadyIngested):
                service.ingest(t.paths, z, options={'tz': 'UTC', 'files': 'no'})
            service.ingest(t.paths, z, options={'tz': 'UTC'})
            self.assertEqual(master.load(t.paths).activities['strava:1']['avg_hr'], 140)
            with self.assertRaises(service.AlreadyIngested):
                service.ingest(t.paths, z, options={'tz': 'UTC'})


class Backup(unittest.TestCase):
    def test_the_change_log_is_in_it(self):
        with TempRoot() as t:
            with open(t.paths.change_log, 'w') as f:
                f.write('{}\n')
            self.assertIn('change_log.jsonl', [name for _, name in backup.members(t.paths)])

    def test_another_windows_drive_is_outside_the_toolkit(self):
        with TempRoot() as t, TempRoot() as other:
            service.ingest(t.paths, t.write('a.json', bundle([activity()])))
            with mock.patch.object(backup.os.path, 'commonpath', side_effect=ValueError("Paths don't have the same drive")):
                self.assertTrue(os.path.isfile(backup.backup(t.paths, other.dir)['path']))


class Thresholds(unittest.TestCase):
    def test_swim_only_and_run_only_snapshots_are_kept(self):
        for f, v in (('swim_css', 100), ('run_ftp_w', 300), ('run_threshold_pace', 270), ('run_lthr', 170)):
            self.assertEqual(len(merged((bundle([], thresholds={f: v}), '2026-02-01')).thresholds), 1, f)
        self.assertEqual(len(merged((bundle([], thresholds={'weight_kg': 70}), '2026-02-01')).thresholds), 0)

    def test_a_less_trusted_source_does_not_override(self):
        snaps = [dict(source='strava', ftp_w=180, pulled_at='2026-01-01', observed_at='2026-01-01'),
                 dict(source='garmin', ftp_w=250, pulled_at='2026-01-10', observed_at='2026-01-10'),
                 dict(source='strava', ftp_w=180, pulled_at='2026-01-20', observed_at='2026-01-20')]
        on = lambda cfg, d: compute.thresholds(snaps, dict(CONFIG, **cfg), date(2026, 2, 1)).series['ftp_w'].on(d)[0]
        mine = {'source_priority': ['garmin', 'strava']}
        self.assertEqual((on(mine, date(2026, 1, 25)), on(mine, date(2026, 1, 5))), (250, 180))
        self.assertEqual(on({}, date(2026, 1, 25)), 180)   # no preference set: the latest, as before

    def test_a_test_that_confirms_the_old_value_ends_the_hold(self):
        E = lambda d: thresholds.Entry(d, 250, 'estimate', '20min')
        gap = [dict(start=date(2026, 1, 1), end=date(2026, 1, 31), name='Illness')]
        held = lambda *days: compute.compared(thresholds.Series('ftp_w', estimate=[E(d) for d in days]), date(2026, 2, 20), breaks=gap)
        self.assertIn('held', held(date(2025, 12, 1)))
        self.assertNotIn('held', held(date(2025, 12, 1), date(2026, 2, 10)))

    def test_a_pace_never_shows_sixty_seconds(self):
        self.assertEqual(thresholds.fmt('run_threshold_pace', 299.7), '5:00/km')


class Corrections(unittest.TestCase):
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


if __name__ == '__main__':
    unittest.main()
