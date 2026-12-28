"""Time in zones and the sample store behind it (ADR 0072)."""
import contextlib, csv, gzip, io, os, unittest, zipfile
from datetime import date
from unittest import mock

from tests.helpers import CONFIG, TempRoot, activity, bundle
from trainingload.analysis import compute, runs
from trainingload.cli import analyse
from trainingload.cli.plan import print_adapt
from trainingload.domain import zones
from trainingload.ingestion import lifecycle, samples, service
from trainingload.ops import activities as op_activities, queries
from trainingload.plan import revise
from trainingload.store import master, streams

WORKOUT = [(15, 'z2', ''), ('repeat', 5, [(8, (0.95, 1.0), 'work'), (4, 'z1', '')]), (10, 'z1', '')]


def ride(work_w=244, reps=5):
    """A 5x8 on a trainer, second by second."""
    w = [165] * 900 + ([work_w] * 480 + [110] * 240) * reps + [110] * 600
    return dict(time=list(range(len(w))), watts=w, heartrate=[140] * len(w))


def pull(rides, at='2026-02-01T08:00:00', start='2026-01-20 18:00:00', **extra):
    """A Garmin API pull: {activity id: its samples}."""
    acts = [dict(activityId=i, startTimeLocal=start, startTimeGMT=start, activityName='Ride', duration=len(st['time']) * 1.0,
                 activityType={'typeKey': 'virtual_ride'}, avgPower=170, averageHR=140) for i, st in rides.items()]
    return dict(schema=1, meta=dict(source='Garmin API', connector='garmin', pulled_at=at, mode='incremental', since='2026-01-01', **extra),
                activities=acts, profile={}, streams={str(k): v for k, v in rides.items()}, devices={}, hrv=[], rhr=[], sleep=[], weight=[])


class Zones(unittest.TestCase):
    def test_a_workouts_minutes_and_what_it_is_for(self):
        planned = zones.zone_minutes('bike', WORKOUT)
        self.assertEqual(planned, {'z2': 15, 'z4': 40, 'z1': 30})
        self.assertEqual(zones.work(planned), ('z4', 40))
        self.assertIsNone(zones.work({'z2': 60}))
        self.assertIsNone(zones.work({'z2': 45, 'z6': 2}))              # strides aren't the point of an easy run
        self.assertEqual(zones.work({'z3': 30, 'z5': 5}), ('z3', 35))   # harder than asked still counts

    def test_a_ride_done_as_planned_has_its_minutes(self):
        r = ride()
        s = zones.spread(dict(time_s=r['time'], power_w=r['watts']))
        done = zones.minutes_done(s['power'], 250, 'power')
        self.assertAlmostEqual(done['z4'], 40, delta=0.7)
        self.assertAlmostEqual(sum(done.values()), len(r['time']) / 60, places=6)
        self.assertLess(zones.minutes_done(s['power'], 320, 'power')['z4'], 0.1)   # another FTP, the same spread

    def test_gaps_hold_pauses_do_not_and_standing_still_is_left_out(self):
        s = zones.spread(dict(time_s=[0, 4, 8, 600, 601], hr_bpm=[150] * 5))
        self.assertEqual(sum(s['hr'].values()), 4 + 4 + 1 + 1 + 1)
        stop = zones.spread(dict(time_s=list(range(100)), speed_mps=[3.0] * 60 + [0.0] * 40, hr_bpm=[150] * 100))
        self.assertEqual(stop['hr'], {'150': 60})
        trainer = zones.spread(dict(time_s=list(range(100)), speed_mps=[3.0] * 10 + [0.0] * 90, hr_bpm=[150] * 100))
        self.assertEqual((trainer['hr'], trainer['still']['hr']), ({'150': 10}, {'150': 90}))   # is it the speed that is wrong?
        self.assertEqual(zones.of(trainer, 'hr', 100), {'150': 100})    # yes: the session was that long
        self.assertEqual(zones.of(trainer, 'hr', 20), {'150': 10})      # no: the watch was left running
        self.assertEqual(zones.of(stop, 'hr', 100), {'150': 60})
        self.assertIsNone(zones.of(None, 'hr', 100))
        self.assertEqual(zones.spread(dict(time_s=[0, 1], power_w=[0, 0])), {})


class Rows(unittest.TestCase):
    """zone_rows through compute.analyse: which channel, whose samples, on whose scale."""
    def zones_of(self, acts, spreads, **cfg):
        th = dict(CONFIG['thresholds'], history=[{'from': '2026-01-01', 'ftp_w': 250, 'run_threshold_pace': 250}])
        m, _ = master.merge(master.Master(), bundle(acts), 'e1', '2026-02-01T08:00:00Z')
        return compute.analyse(m, {**CONFIG, **cfg, 'thresholds': th}, date(2026, 2, 1), spreads).zones

    def test_runs_go_by_pace_on_the_flat_and_by_heart_rate_on_hills(self):
        s = {'speed': {'4.00': 1800}, 'hr': {'165': 1800}}
        run = lambda n, **kw: activity(f'garmin:{n}', f'2026-01-1{n} 07:00:00', 'run', 0.5, distance_m=7200, **kw)
        flat, hilly = self.zones_of([run(1), run(2, elev_gain_m=400)], {'garmin:1': s, 'garmin:2': s})
        self.assertEqual((flat['basis'], flat['minutes']['z4']), ('speed', 30))
        self.assertEqual((hilly['basis'], hilly['minutes']['z4']), ('hr', 30))

    def test_other_sports_go_by_heart_rate(self):
        s = {'power': {'240': 1800}, 'speed': {'4.00': 1800}, 'hr': {'165': 1800}}
        walk, swim, none = [activity(f'garmin:{n}', f'2026-01-1{n} 07:00:00', sport, 0.5)
                            for n, sport in enumerate(('walk', 'swim', 'strength'), 1)]
        got = self.zones_of([walk, swim, none], {'garmin:1': s, 'garmin:2': s, 'garmin:3': {'speed': {'1.00': 1800}}})
        self.assertEqual([(z['uid'], z['sport'], z['basis'], z['minutes']['z4']) for z in got],
                         [('garmin:1', 'low', 'hr', 30), ('garmin:2', 'swim', 'hr', 30)])

    def test_a_stop_longer_than_the_ride_is_not_training(self):
        s = {'garmin:1': {'hr': {'140': 1800}, 'still': {'hr': {'80': 7200}}}}
        total = lambda **kw: sum(self.zones_of([activity('garmin:1', **kw)], s)[0]['minutes'].values())
        self.assertEqual(total(hours=2.5, moving_s=1800), 30)
        self.assertEqual(total(hours=2.5), 150)

    def test_a_calibrated_meter_is_judged_on_the_trusted_scale(self):
        a = activity('garmin:1', hours=0.5, device='Kickr', avg_power_w=220, np_w=220)
        s = {'garmin:1': {'power': {'220': 1800}}}                      # 88% of 250 W as recorded, 97% once scaled
        self.assertEqual(self.zones_of([a], s)[0]['minutes']['z3'], 30)
        got = self.zones_of([a], s, power_calibration={'Kickr': [{'from': '2026-01-01', 'scale': 1.1}]})
        self.assertEqual(got[0]['minutes']['z4'], 30)

    def test_another_records_samples_count_only_if_they_cover_the_session(self):
        a, b = activity('garmin:1', hours=1), activity('strava:9', '2026-01-05 07:00:30', hours=1)
        m, _ = master.merge(master.Master(), bundle([a]), 'e1', '2026-02-01T08:00:00Z')
        m, _ = master.merge(m, bundle([b], source='strava'), 'e2', '2026-02-01T08:00:00Z')
        run = lambda secs: compute.analyse(m, dict(CONFIG, source_priority=['garmin', 'strava']), date(2026, 2, 1),
                                           {'strava:9': {'hr': {'150': secs}}}).zones
        self.assertEqual([z['uid'] for z in run(3500)], ['garmin:1'])
        self.assertEqual(run(600), [])


class PlannedAgainstDone(unittest.TestCase):
    def match(self, minutes, planned=None):
        s = dict(date=date(2026, 1, 20), slot=1, sport='bike', session='Threshold 5x8', hours=1.4, planned_tss=90, key=True,
                 zones=zones.zone_minutes('bike', WORKOUT) if planned is None else planned)
        a = dict(uid='garmin:1', date=date(2026, 1, 20), sport='bike', name='Ride', hours=1.4, tss=88)
        got = {'garmin:1': dict(basis='power', minutes=dict(zip(zones.ZONES, minutes)))} if minutes else {}
        return revise._brief_match(dict(status='done', session=s, activity=a), got)

    def test_adapt_says_how_much_of_the_work_was_done(self):
        x = self.match([20, 20, 5, 30, 8, 0.2])
        self.assertEqual(x['work'], dict(zone='z4', planned_min=40, done_min=38, basis='power'))
        self.assertIsNone(self.match(None)['work'])                      # no samples: nothing to say
        self.assertIsNone(self.match([50, 30, 0, 0, 0, 0], planned={'z2': 80})['work'])
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            print_adapt(dict(folder='P', today='2026-01-21', readiness=dict(verdict='Train'), tsb=None, extras=[], changes=[], matched=[x],
                             week=dict(week_start='2026-01-19', planned_hours=1, planned_tss=1, done_hours=1, done_tss=1, extra_hours=0),
                             progression={}, more_running=[], applied=None))
        self.assertIn('Threshold or harder: 38 of 40 min', out.getvalue())


class Store(unittest.TestCase):
    def setUp(self):
        self.t = TempRoot(dict(CONFIG, timezone='UTC'))
        self.t.__enter__()
        self.addCleanup(self.t.__exit__)
        self.p = self.t.paths

    def ingest(self, name, obj):
        return service.ingest(self.p, self.t.write(name, obj), keep=True)['extract_id']

    def test_the_store_follows_the_imports(self):
        self.assertEqual(samples.sync(self.p), {})
        self.ingest('a.json', pull({1: ride(), 2: ride(200)}))
        got = samples.sync(self.p)
        self.assertEqual(sorted(got), ['garmin:1', 'garmin:2'])
        self.assertEqual(streams.read(self.p, 'garmin:1')['power_w'], ride()['watts'])
        with mock.patch.object(samples, '_read', side_effect=AssertionError('nothing new to read')):
            self.assertEqual(samples.sync(self.p), got)
        newer = self.ingest('b.json', pull({1: ride(260)}, at='2026-02-03T08:00:00'))
        self.assertIn('260', samples.sync(self.p)['garmin:1']['power'])
        lifecycle.retire(self.p, newer, 'test')                          # what it had replaced comes back
        self.assertEqual(samples.sync(self.p), got)
        lifecycle.forget(self.p, ['garmin:2'], 'test')
        self.assertEqual(list(samples.sync(self.p)), ['garmin:1'])
        self.assertIsNone(streams.read(self.p, 'garmin:2'))              # its file is gone too

    def test_an_older_pull_ingested_late_does_not_win(self):
        self.ingest('b.json', pull({1: ride(260)}, at='2026-02-03T08:00:00'))
        samples.sync(self.p)
        self.ingest('a.json', pull({1: ride()}))
        self.assertIn('260', samples.sync(self.p)['garmin:1']['power'])
        self.assertIn(260, streams.read(self.p, 'garmin:1')['power_w'])

    def test_a_damaged_index_or_a_deleted_store_is_made_again(self):
        self.ingest('a.json', pull({1: ride()}))
        got = samples.sync(self.p)
        with open(os.path.join(streams.root(self.p), streams.INDEX), 'wb') as f:
            f.write(gzip.compress(b'{"version": 1, "read"')[:-6])
        self.assertEqual(samples.sync(self.p), got)

    def test_a_strava_export_fills_in_only_what_no_other_source_has(self):
        tcx = lambda day: ('<TrainingCenterDatabase><Activities><Activity Sport="Biking"><Lap>'
                           '<TotalTimeSeconds>60</TotalTimeSeconds><DistanceMeters>500</DistanceMeters><Track>'
                           + ''.join(f'<Trackpoint><Time>{day}T18:{i // 60:02d}:{i % 60:02d}Z</Time><HeartRateBpm><Value>150</Value>'
                                     '</HeartRateBpm></Trackpoint>' for i in range(61))
                           + '</Track></Lap></Activity></Activities></TrainingCenterDatabase>')
        rows, src = io.StringIO(), os.path.join(self.t.dir, 'export_1.zip')
        w = csv.writer(rows)
        w.writerow(['Activity ID', 'Activity Date', 'Activity Name', 'Activity Type', 'Elapsed Time', 'Distance', 'Filename'])
        w.writerow(['10', 'Jan 20, 2026, 6:00:00 PM', 'Both', 'Ride', '5100', '30', 'activities/10.tcx'])
        w.writerow(['11', 'Jan 25, 2026, 6:00:00 PM', 'Strava only', 'Ride', '60', '0.5', 'activities/11.tcx'])
        with zipfile.ZipFile(src, 'w') as z:
            z.writestr('activities.csv', rows.getvalue())
            z.writestr('activities/10.tcx', tcx('2026-01-20'))
            z.writestr('activities/11.tcx', tcx('2026-01-25'))
        self.ingest('a.json', pull({1: ride()}))
        service.ingest(self.p, src, keep=True)
        self.assertEqual(sorted(samples.sync(self.p)), ['garmin:1', 'strava:11'])
        with mock.patch.object(samples, '_read', side_effect=AssertionError('nothing new to read')):
            samples.sync(self.p)

    def test_the_run_has_the_zones_and_a_failing_store_costs_only_them(self):
        self.ingest('a.json', pull({1: ride()}))
        out, _ = analyse.run_analysis(self.p, date(2026, 2, 1))
        self.assertEqual(list(runs.Run(out).zones()), ['garmin:1'])
        self.assertEqual(runs.Run(out).metrics['zones']['last_28d']['bike']['sessions'], 1)
        for got in (op_activities.list_(self.p, days=30, today=date(2026, 2, 1)), queries.activities(self.p, today=date(2026, 2, 1))):
            z = got['activities'][0]['zones']      # tl activities --json, and an assistant's get_activities
            self.assertEqual((z['basis'], sum(z['minutes'].values())), ('hr', 85))      # this config has no FTP
        with mock.patch.object(samples, 'sync', side_effect=OSError('No space left on device')):
            out, res = analyse.run_analysis(self.p, date(2026, 2, 1))
        self.assertEqual((runs.Run(out).zones(), len(res.rows)), ({}, 1))

    def test_an_id_that_is_no_file_name_stays_inside_the_store(self):
        for uid in ('garmin:../../x', 'garmin:a/b', 'garmin:.new'):
            self.assertRegex(streams.relpath(uid), r'^garmin[/\\]x[0-9a-f]{24}\.json\.gz$')


if __name__ == '__main__':
    unittest.main()
