"""One record per real session (domain/combine.py): several devices, split recordings, fallback sources."""
import os, unittest
from datetime import date

from tests.helpers import activity, bundle, CONFIG, TempRoot
from trainingload.analysis import runs
from trainingload.cli import analyse
from trainingload.domain import combine
from trainingload.ingestion import service
from trainingload.platform import files


class WrongClocks(unittest.TestCase):
    """A file whose first point has the clock's zero spans every session since: it must not stand for them all."""
    DAYS = [activity(f'garmin:{i}', f'2026-01-{i:02d} 08:00:00', hours=1, avg_hr=140) for i in range(5, 15)]

    def test_a_recording_with_impossible_times_is_left_out_and_swallows_nothing(self):
        for bad in (activity('file:x', '1980-01-06 00:00:00', hours=403000), activity('file:x', '2025-12-20 08:00:00', hours=24 * 40),
                    activity('garmin:x', '2025-12-20 08:00:00', hours=24 * 40), activity('file:x', '1980-01-06 00:00:00', hours=1)):
            kept, merges = combine.dedupe([*self.DAYS, bad], {'source_priority': ['file', 'garmin']})
            self.assertEqual((len(kept), merges), (10, []), bad['start_local'])

    def test_a_device_left_on_for_days_does_not_replace_the_sessions_in_it(self):
        for uid in ('file:x', 'garmin:x'):
            kept, _ = combine.dedupe([*self.DAYS, activity(uid, '2026-01-05 07:00:00', hours=96)], {'source_priority': ['file', 'garmin']})
            self.assertEqual(len(kept), 11)
            self.assertEqual(combine.one_recording(kept)[1], [])

    def test_a_long_event_and_an_old_diary_still_count(self):
        ultra = [activity('garmin:1', '2026-06-01 06:00:00', hours=60), activity('strava:1', '2026-06-01 06:00:00', hours=59)]
        self.assertEqual(len(combine.dedupe(ultra)[0]), 1)
        self.assertEqual(len(combine.dedupe([activity('manual:1', '1985-06-01 06:00:00', hours=1)])[0]), 1)

    def test_the_file_is_named_when_it_comes_in_and_in_the_checks(self):
        gpx = ('<?xml version="1.0"?><gpx version="1.1" creator="x" xmlns="http://www.topografix.com/GPX/1/1"><trk><name>Loop</name>'
               '<type>cycling</type><trkseg>' + ''.join(f'<trkpt lat="1.{i}" lon="1"><time>{at}</time></trkpt>' for i, at in
                                                       enumerate(['1980-01-06T00:00:00Z', '2026-01-28T08:00:00Z', '2026-01-28T08:20:00Z']))
               + '</trkseg></trk></gpx>')
        with TempRoot({**CONFIG, 'timezone': 'UTC'}) as t:
            service.ingest(t.paths, t.write('a.json', bundle(self.DAYS)))
            src = os.path.join(t.dir, 'bad.gpx')
            files.write_text(src, gpx)
            self.assertTrue(any('before its device had the time' in w for w in service.ingest(t.paths, src)['warnings']))
            analyse.run_analysis(t.paths, date(2026, 2, 1))
            now = runs.latest(t.paths)
            self.assertEqual(len(now.rows('activities')), 10)
            self.assertEqual([(c['check'], c['date']) for c in now.rows('checks')], [('clock', '2026-02-01')])


class SplitRecordings(unittest.TestCase):
    """Major: two activities from one source, bridged by another source's single record, became one."""

    def setUp(self):
        self.acts = [activity('garmin:1', '2026-01-05 07:00:00', hours=1, avg_hr=140),
                     activity('garmin:2', '2026-01-05 08:05:00', hours=1, avg_hr=150),
                     activity('file:x', '2026-01-05 07:00:00', hours=2.1)]

    def hours(self, priority):
        kept, merges = combine.dedupe(self.acts, {'source_priority': priority})
        return [a['uid'] for a in kept], round(sum(a['duration_s'] for a in kept) / 3600, 1), merges

    def test_preferred_source_with_two_records_keeps_both(self):
        uids, h, merges = self.hours(['garmin', 'file'])
        self.assertEqual((uids, h), (['garmin:1', 'garmin:2'], 2.0))
        self.assertEqual(merges[0]['dropped'], ['file:x'])

    def test_preferred_single_record_replaces_both(self):
        uids, h, _ = self.hours(['file', 'garmin'])
        self.assertEqual((uids, h), (['file:x'], 2.1))

    def test_parts_that_follow_each_other_are_not_one_recording(self):
        kept, dropped, doubtful = combine.one_recording(self.acts[:2])
        self.assertEqual(([a['uid'] for a in kept], dropped, doubtful), (['garmin:1', 'garmin:2'], [], []))

    def test_no_field_filling_across_unequal_records(self):
        kept, _ = combine.dedupe(self.acts, {'source_priority': ['file', 'garmin']})
        self.assertNotIn('avg_hr', kept[0])   # one ride's HR is not the whole ride's


class TwoDevicesOneRide(unittest.TestCase):
    """ADR 0041: a watch and a bike computer on one ride, both synced to one source, counted twice."""
    def one(self, *acts):
        kept, dropped, doubtful = combine.one_recording(list(acts))
        return {a['uid']: a for a in kept}, [x['dropped'] for x in dropped], doubtful

    def test_the_one_with_power_is_kept_and_gains_the_heart_rate(self):
        kept, dropped, _ = self.one(activity('garmin:watch', '2026-01-05 07:00:00', hours=2.05, avg_hr=140),
                                    activity('garmin:bike', '2026-01-05 07:00:05', hours=2, np_w=200))
        self.assertEqual((list(kept), dropped), (['garmin:bike'], ['garmin:watch']))
        self.assertEqual((kept['garmin:bike']['avg_hr'], kept['garmin:bike']['merged_from']), (140, ['garmin:watch']))

    def test_a_long_recording_beats_the_pieces_of_another_even_after_a_stop(self):
        # 2 h of riding with an hour's stop: duration_s alone would end it before the second piece
        kept, dropped, _ = self.one(activity('garmin:whole', '2026-01-05 07:00:00', hours=2, elapsed_s=10800),
                                    activity('garmin:a', '2026-01-05 07:00:00', hours=1, np_w=200),
                                    activity('garmin:b', '2026-01-05 09:10:00', hours=0.8))
        self.assertEqual((list(kept), sorted(dropped)), (['garmin:whole'], ['garmin:a', 'garmin:b']))
        self.assertNotIn('np_w', kept['garmin:whole'])   # half a ride's power is not the whole ride's

    def test_a_race_tag_on_the_one_left_out_carries_over(self):
        kept, dropped, _ = self.one(activity('garmin:whole', '2026-01-05 07:00:00', hours=3),
                                    activity('garmin:part', '2026-01-05 08:00:00', hours=1, race=True))
        self.assertEqual((dropped, kept['garmin:whole'].get('race')), (['garmin:part'], True))

    def test_a_device_without_a_time_zone_is_compared_in_utc(self):
        kept, dropped, _ = self.one(activity('garmin:bad', '2026-07-05 06:00:00', hours=1, start_utc='2026-07-05 06:00:00'),
                                    activity('garmin:ok', '2026-07-05 07:10:00', hours=1, start_utc='2026-07-05 06:10:00', np_w=200))
        self.assertEqual((list(kept), dropped), (['garmin:ok'], ['garmin:bad']))

    def test_what_is_left_alone(self):
        day = '2026-01-05 12:00:00'
        for a, b in ((activity('garmin:1', day, hours=1), activity('strava:1', day, hours=1)),          # dedupe's work
                     (activity('manual:1', day, sport='strength', hours=1), activity('manual:2', day, sport='strength', hours=1)),
                     (activity('garmin:1', day, hours=3, sport_raw='multi_sport'), activity('garmin:2', day, hours=1)),
                     (activity('garmin:1', day, hours=3), activity('garmin:2', '2026-01-05 13:00:00', sport='yoga', hours=1))):
            self.assertEqual(len(self.one(a, b)[0]), 2, (a['uid'], b['uid']))
        kept, dropped, doubtful = self.one(activity('garmin:1', day, hours=1), activity('garmin:2', '2026-01-05 12:40:00', hours=1))
        self.assertEqual((len(kept), dropped, doubtful), (2, [], [dict(uids=['garmin:1', 'garmin:2'], share=0.33)]))

    def test_the_analysis_counts_the_ride_once_and_says_so(self):
        acts = [activity('garmin:watch', '2026-01-05 07:00:00', hours=2, avg_hr=140),
                activity('garmin:bike', '2026-01-05 07:00:05', hours=2, np_w=200)]
        with TempRoot(CONFIG) as t:
            service.ingest(t.paths, t.write('a.json', bundle(acts)))
            out, _ = analyse.run_analysis(t.paths, date(2026, 1, 31))
            m = files.read_json(os.path.join(out, 'metrics.json'))
            summary = files.read_text(os.path.join(out, 'summary.md'))
            rows = files.read_csv(os.path.join(out, 'activities.csv'))
        self.assertEqual([(r['uid'], r['source_ids']) for r in rows], [('garmin:bike', 'garmin:bike garmin:watch')])
        self.assertEqual(m['same_source_recordings'], dict(left_out=1, doubtful=[]))
        self.assertEqual(m['sources']['cross_source_duplicates_merged'], 0)
        self.assertIn('**Recorded on two devices:** 1 recording(s) left out', summary)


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
