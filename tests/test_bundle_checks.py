"""Bundles are checked at the edge: wrong shapes, impossible values and unsafe ids are refused, not a crash."""
import json, os, unittest
from datetime import timezone

from tests.helpers import activity, bundle, TempRoot
from trainingload.domain import schema
from trainingload.ingestion import service
from trainingload.platform.errors import DataError
from trainingload.store import extracts
from trainingload.sources import activity_files
from trainingload import sources


class BundleValidation(unittest.TestCase):
    """Blocker: daily rows and thresholds reached the master unchecked, then broke every analysis and rebuild."""

    def errors(self, **kw):
        return schema.validate(bundle([activity()], **kw))[0]

    def test_daily_dates_and_numbers(self):
        self.assertTrue(self.errors(rhr=[{'date': '06/12/2026', 'resting_hr': 50}]))
        self.assertTrue(self.errors(rhr=[{'date': '2026-12-06', 'resting_hr': 'abc'}]))
        self.assertTrue(self.errors(hrv=['not a row']))
        self.assertEqual(self.errors(rhr=[{'date': '2026-12-06', 'resting_hr': '50'}],   # CSV-style string numbers
                                     sleep=[{'date': '2026-12-06', 'total_min': 420, 'quality': 'GOOD', 'bedtime': '23:10'}]), [])

    def test_thresholds(self):
        self.assertTrue(self.errors(thresholds={'ftp_w': '250'}))
        self.assertTrue(self.errors(thresholds={'ftp_w': 250, 'ftp_date': 'last week'}))
        self.assertEqual(self.errors(thresholds={'ftp_w': 250, 'ftp_date': '2026-01-01'}), [])

    def test_meta_cannot_steer_paths_or_ids(self):
        for meta in ({'pulled_at': '../../evil'}, {'source': '../x'}, {'source': 'Strava'}, {'mode': 'everything'},
                     {'since': 'yesterday'}):
            b = bundle([activity()])
            b['meta'].update(meta)
            self.assertTrue(schema.validate(b)[0], meta)

    def test_rejected_at_ingest_so_nothing_is_stored(self):
        with TempRoot() as t:
            with self.assertRaises(DataError):
                service.ingest(t.paths, t.write('a.json', bundle([activity()], rhr=[{'date': '06/12/2026'}])))
            self.assertFalse(os.path.exists(t.paths.manifest))

    def test_missing_start_local_is_an_error_not_a_crash(self):
        b = bundle([{'uid': 'x:1', 'source': 'x', 'source_id': '1'}])
        b['meta']['since'] = '2026-01-01'
        self.assertTrue(schema.validate(b)[0])

    def test_store_never_leaves_extracts_even_if_validation_is_bypassed(self):
        with TempRoot() as t:
            src = t.write('a.json', {})
            eid, dest = extracts.store(t.paths, src, '../../evil')
            self.assertTrue(os.path.realpath(dest).startswith(os.path.realpath(t.paths.extracts) + os.sep))
            self.assertRegex(eid, r'^\d{4}-\d{2}-\d{2}-\d{2}-\d{2}$')


class BundleChecks(unittest.TestCase):
    def test_negative_amounts_are_refused(self):
        for k in ('duration_s', 'moving_s', 'elapsed_s', 'distance_m'):
            errs, _ = schema.validate(bundle([activity(**{k: -1.0})]))
            self.assertIn(k, ' '.join(errs))
        self.assertEqual(schema.validate(bundle([activity(duration_s=0.0, distance_m=0.0)]))[0], [])

    def test_an_activity_of_another_source_is_refused(self):
        self.assertIn('meta.source', ' '.join(schema.validate(bundle([activity('garmin:1')], 'strava'))[0]))

    def test_points_out_of_order_never_give_a_negative_duration(self):
        pts = ''.join(f'<trkpt lat="0" lon="0"><time>2026-01-05T{t}Z</time></trkpt>' for t in ('07:00:00', '07:30:00', '06:59:00'))
        a = activity_files.parse_gpx(f'<gpx><trk><trkseg>{pts}</trkseg></trk></gpx>'.encode(), timezone.utc)[0]
        self.assertEqual(a['duration_s'], 1800)
        tps = ''.join(f'<Trackpoint><Time>2026-01-05T{t}Z</Time></Trackpoint>' for t in ('06:58:00', '06:59:00'))
        a = activity_files.parse_tcx(('<T><Activity Sport="Biking"><Id>2026-01-05T07:00:00Z</Id><Lap><Track>'
                                      f'{tps}</Track></Lap></Activity></T>').encode(), timezone.utc)[0]
        self.assertEqual(a['duration_s'], 0)


def raw_garmin(*acts, **meta):
    return dict(schema=1, meta=dict(source='Garmin Connect web API', pulled_at='2026-02-01T08:00:00Z', **meta),
                activities=list(acts))


def raw_act(i=1, **kw):
    return dict(dict(activityId=i, startTimeLocal='2026-01-05 07:00:00', duration=3600.0,
                     activityType={'typeKey': 'cycling'}), **kw)


class Malformed(unittest.TestCase):
    def errors(self, text, name='x.json'):
        with TempRoot() as t:
            p = os.path.join(t.dir, name)
            with open(p, 'w', encoding='utf-8') as f:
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
