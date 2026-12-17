"""Regression tests for the findings of the platform and domain review (December 2026)."""
import os, threading, time, unittest
from datetime import timezone

from tests.helpers import CONFIG, TempRoot, activity, bundle
from trainingload.domain import combine, schema
from trainingload.ops import events as op_events
from trainingload.athlete import activity_corrections, config, config_checks, data_reviews, event_links, events
from trainingload.platform import lock
from trainingload.platform.errors import ConfigError, DataError
from trainingload.sources import activity_files

HEAD = 'id,name,start,end,type,limits\n'


def put(path, text, encoding='utf-8'):
    with open(path, 'wb') as f:
        f.write(text.encode(encoding))


class FallbackInALongRide(unittest.TestCase):
    RIDE = activity('garmin:1', '2026-07-01 06:00:00', hours=60)

    def kept(self, ride, w, cfg=None):
        return combine.dedupe([ride, w], cfg)[0]

    def test_a_workout_on_the_third_day_of_a_ride_is_dropped(self):
        for sport in ('ride', 'other'):
            w = activity('whoop:1', '2026-07-03 08:00:00', sport=sport, hours=2, avg_hr=120.0)
            for cfg in ({}, {'source_priority': ['garmin']}):
                kept = self.kept(self.RIDE, w, cfg)
                self.assertEqual([(a['uid'], a['merged_from']) for a in kept], [('garmin:1', ['whoop:1'])])
                self.assertIsNone(kept[0].get('avg_hr'))   # nothing borrowed from the wrist

    def test_stops_count_as_part_of_the_recording(self):
        ride = activity('garmin:1', '2026-07-01 06:00:00', hours=30, elapsed_s=60 * 3600.0)   # 30 h on the timer
        w = activity('whoop:1', '2026-07-03 08:00:00', sport='other', hours=2)
        self.assertEqual([a['uid'] for a in self.kept(ride, w)], ['garmin:1'])

    def test_one_after_the_ride_still_counts(self):
        w = activity('whoop:1', '2026-07-03 19:00:00', hours=2)
        self.assertEqual([a['uid'] for a in self.kept(self.RIDE, w)], ['garmin:1', 'whoop:1'])


class EventsFile(unittest.TestCase):
    def test_a_date_without_zeros_is_normalised(self):
        with TempRoot() as t:
            put(t.paths.events_file, HEAD + ',Race,2026-7-4,2026-7-5,race,\n,Test,2026-12-01,,test,\n'
                                            ',Knee,2026-8-1,,injury,cleared:2026-9-1\n')
            evs = events.load(t.paths, {})
            self.assertEqual([(e['name'], e['start'], e['end']) for e in evs],
                             [('Race', '2026-07-04', '2026-07-05'), ('Knee', '2026-08-01', '2026-08-01'),
                              ('Test', '2026-12-01', '2026-12-01')])
            self.assertEqual(evs[1]['_limits']['cleared'], '2026-09-01')

    def test_a_name_that_would_be_a_comment_is_refused(self):
        with TempRoot() as t:
            put(t.paths.events_file, HEAD + 'ev-1,Race,2026-07-04,,race,\n')
            with self.assertRaises(DataError) as cm:
                op_events.add(t.paths, dict(name='#1 goal', start='2026-08-01', type='race'))
            self.assertIn('#', cm.exception.details[0])
            with self.assertRaises(DataError) as cm:
                op_events.edit(t.paths, 'ev-1', dict(name='#1 goal'))
            self.assertIn('#', cm.exception.details[0])
            with self.assertRaises(DataError):
                op_events.add(t.paths, {})


class NotUtf8(unittest.TestCase):
    """A CSV an older Excel saved in its own encoding is reported, not a traceback."""

    def test_each_file_says_what_to_do(self):
        with TempRoot() as t:
            put(t.paths.events_file, HEAD + ',Côte,2026-07-04,,race,\n', 'cp1252')
            put(t.paths.event_links_file, 'event_id,uid,note\nev-1,garmin:1,Côte\n', 'cp1252')
            put(t.paths.activity_corrections_file, 'uid,name\ngarmin:1,Côte\n', 'cp1252')
            put(t.paths.data_reviews_file, 'id,note,at\nspeed:garmin:1,Côte,\n', 'cp1252')
            for read in (events.read, event_links.read_links, activity_corrections.read):
                rows, problems = read(t.paths)
                self.assertEqual(rows, [])
                self.assertIn('UTF-8', problems[0])
            with self.assertRaisesRegex(ConfigError, 'data_reviews.csv.*UTF-8'):
                data_reviews.read(t.paths)
            self.assertEqual(config.load_optional(t.paths)['goal'], CONFIG['goal'])   # tl status still runs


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


class ConfigValues(unittest.TestCase):
    def problems(self, **kw):
        return ' '.join(config_checks.validate({**config.DEFAULTS, **CONFIG, **kw}))

    def test_readiness_rules_are_numbers(self):
        for v in (None, '45', True):
            self.assertIn('readiness_rules.hrv_7d_min_ms', self.problems(readiness_rules={'hrv_7d_min_ms': v}))
        self.assertEqual(self.problems(readiness_rules={'tsb_min': -30, 'mine': 'kept'}), '')

    def test_fixed_thresholds_and_ftp_history_are_in_range(self):
        for k, v in (('ftp_override_w', -5), ('run_ftp_w', 5), ('lthr', 20), ('resting_hr', 5), ('run_threshold_pace', '0:04')):
            self.assertIn(f'thresholds.{k}:', self.problems(thresholds={k: v}))
        self.assertIn('ftp_history[0].ftp_w', self.problems(thresholds={'ftp_history': [{'from': '2026-01-01', 'ftp_w': 25}]}))
        self.assertEqual(self.problems(thresholds={'ftp_override_w': 250, 'lthr': 170, 'resting_hr': 45, 'swim_css': '1:45',
                                                   'ftp_history': [{'from': '2026-01-01', 'ftp_w': 240}]}), '')


class LockBetweenThreads(unittest.TestCase):
    def test_a_second_thread_waits_its_turn(self):
        with TempRoot() as t:
            path, log, inside = os.path.join(t.dir, 'x.lock'), [], threading.Event()

            def first():
                with lock.held(path), lock.held(path):   # still re-entrant in one thread
                    inside.set(); time.sleep(0.2); log.append('first out')

            def second():
                inside.wait()
                with lock.held(path):
                    log.append('second in')
            threads = [threading.Thread(target=f) for f in (first, second)]
            for x in threads:
                x.start()
            for x in threads:
                x.join()
            self.assertEqual(log, ['first out', 'second in'])

    def test_a_second_thread_gives_up_as_busy(self):
        with TempRoot() as t:
            path, got = os.path.join(t.dir, 'x.lock'), []

            def other():
                try:
                    with lock.held(path, wait=0.1):
                        got.append('in')
                except DataError as e:
                    got.append(e.code)
            with lock.held(path):
                x = threading.Thread(target=other); x.start(); x.join()
            self.assertEqual(got, ['busy'])


if __name__ == '__main__':
    unittest.main()
