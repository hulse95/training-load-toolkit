"""A trip in another time zone: a travel event's timezone moves "today", file times and the page with the athlete
(platform/clock.py); dedupe and Apple Health read across zones."""
import contextlib, os, re, shutil, subprocess, time, unittest  # nosec B404 - runs node on the page's own code, in a test
from datetime import date, datetime, timezone
from unittest import mock

from tests.helpers import CONFIG, TempRoot, activity
from tests.test_apple_health import BODY, health_zip, sleep
from trainingload.athlete import events
from trainingload.domain import combine
from trainingload.ingestion import service
from trainingload.ops import health
from trainingload.platform import clock, files
from trainingload.sources import activity_files, apple_health as ah

HOME, AWAY = 'Europe/London', 'America/Los_Angeles'
HEAD = 'name,start,end,type,priority,sport,distance_km,elevation_m,target,result,status,notes,discipline,duration_h,limits,timezone\n'
TRIP = 'Trip,2026-12-26,2027-01-08,travel,,,,,,,,,,,,America/Los_Angeles\n'


def at(text):
    return datetime.fromisoformat(text).replace(tzinfo=timezone.utc)


@contextlib.contextmanager
def trip_root(rows=TRIP):
    with TempRoot({**CONFIG, 'timezone': HOME}) as t:
        files.write_text(t.paths.events_file, HEAD + rows)
        yield t


class Today(unittest.TestCase):
    def test_on_a_trip_today_is_where_the_athlete_is(self):
        with trip_root() as t:
            # 17:00 in Los Angeles on 30 Dec is 01:00 on the 31st in London: still the 30th for the athlete
            with mock.patch.object(clock, 'utc_now', return_value=at('2026-12-31 01:00')):
                self.assertEqual(clock.today(t.paths), date(2026, 12, 30))
            # after the trip, home's date again
            with mock.patch.object(clock, 'utc_now', return_value=at('2027-01-10 01:00')):
                self.assertEqual(clock.today(t.paths), date(2027, 1, 10))

    def test_without_a_timezone_a_trip_changes_nothing(self):
        with trip_root(TRIP.replace('America/Los_Angeles', '')) as t, \
                mock.patch.object(clock, 'utc_now', return_value=at('2026-12-31 01:00')):
            self.assertEqual(clock.today(t.paths), date(2026, 12, 31))

    def test_a_race_has_its_own_also_within_a_trip(self):
        race = 'Race,2027-01-02,2027-01-03,race,A,run,,,,,,,,,,Asia/Tokyo\n'
        for rows, when, day in ((TRIP + race, '2027-01-01 16:00', date(2027, 1, 2)),    # already the race's day in Tokyo
                                (TRIP + race, '2027-01-04 02:00', date(2027, 1, 3)),    # after it, the trip's again
                                (race, '2027-01-02 16:00', date(2027, 1, 3))):
            with self.subTest(when=when), trip_root(rows) as t, mock.patch.object(clock, 'utc_now', return_value=at(when)):
                self.assertEqual(events.read(t.paths)[1], [])
                self.assertEqual(clock.today(t.paths), day)

    def test_only_a_trip_or_race_may_have_a_timezone_and_it_must_be_a_real_one(self):
        with trip_root(TRIP + 'Test,2027-03-01,,test,,run,,,,,,,,,,Asia/Tokyo\n'
                       'Camp,2027-04-01,2027-04-08,camp,,,,,,,,,,,,Mars/Olympus\n') as t:
            _, problems = events.read(t.paths)
        self.assertEqual(len(problems), 2, problems)
        self.assertIn('only on', problems[0])
        self.assertIn('zone name', problems[1])

    def test_a_ride_from_a_file_is_dated_where_it_was(self):
        with trip_root() as t:
            options = service.with_timezone(t.paths, 'ride.gpx', {})
            gpx = ('<gpx><trk><type>cycling</type><trkseg>'
                   + ''.join(f'<trkpt lat="34" lon="-118"><time>2026-12-31T07:{m:02d}:00Z</time></trkpt>' for m in (30, 40))
                   + '</trkseg></trk></gpx>')
            path = os.path.join(t.dir, 'ride.gpx')
            files.write_text(path, gpx)
            b, errs, _ = activity_files.read(path, options)
        self.assertEqual(errs, [])
        self.assertEqual(b['activities'][0]['start_local'], '2026-12-30 23:30:00')   # LA's evening, not London's morning
        self.assertEqual(options['tz'], 'Europe/London;2026-12-26..2027-01-08=America/Los_Angeles')   # kept in the manifest

    @unittest.skipUnless(hasattr(time, 'tzset'), 'cannot change the zone here')
    def test_status_warns_when_this_computers_zone_is_not_tls(self):
        with trip_root(TRIP.replace('America/Los_Angeles', '')) as t, \
                mock.patch.object(clock, 'utc_now', return_value=at('2026-12-31 01:00')), \
                mock.patch.dict(os.environ, {'TZ': AWAY}):
            time.tzset()
            try:
                warn = [h for h in health._zone(t.paths, True) if h['level'] == 'warn']
                self.assertTrue(warn and '--timezone' in warn[0]['fix'], warn)
                files.write_text(t.paths.events_file, HEAD + TRIP)   # the trip's zone given: nothing to say
                self.assertEqual(health._zone(t.paths, True), [])
            finally:
                os.environ.pop('TZ', None)
                time.tzset()


NODE = shutil.which('node')


@unittest.skipUnless(NODE, 'needs node')
class ThePagesToday(unittest.TestCase):
    def test_the_dashboard_agrees_with_tl_about_the_day(self):
        js = files.read_text(os.path.join(os.path.dirname(__file__), '..', 'trainingload', 'dashboard', 'page', 'js', 'changes.js'))
        code = re.search(r'^const dayIn.*?^const TODAY_MS = [^\n]*$', js, re.S | re.M).group(0)
        zone = "{home: 'Europe/London', trips: [{first: '2026-12-26', last: '2027-01-08', zone: 'America/Los_Angeles'}]}"
        for now, day in (('2026-12-31T01:00:00Z', '2026-12-30'), ('2027-01-10T01:00:00Z', '2027-01-10')):
            script = (f"const R = Date; globalThis.Date = class extends R {{ constructor(...a) {{ super(...(a.length ? a : ['{now}'])); }} "
                      f"static now() {{ return new R('{now}').getTime(); }} }};\nconst DATA = {{zone: {zone}}};\n{code}\n"
                      "console.log(new Date(TODAY_MS).toISOString().slice(0, 10));")
            out = subprocess.run([NODE, '-e', script], capture_output=True, encoding='utf-8', timeout=30, check=True,  # nosec B603 - node on a fixed script
                                 env={**os.environ, 'TZ': 'Asia/Tokyo'})   # a browser in Tokyo: a day ahead of LA
            self.assertEqual(out.stdout.strip(), day, now)


class AcrossZones(unittest.TestCase):
    def test_one_ride_dated_in_two_zones_far_apart_is_still_one(self):
        # Auckland at home (UTC+13 in December), the ride in Los Angeles: 21 h between the two local times
        garmin = activity('garmin:1', '2026-12-30 07:00:00', start_utc='2026-12-30 15:00:00')
        strava = activity('strava:9', '2026-12-31 04:00:00', start_utc='2026-12-30 15:00:00')
        kept, _ = combine.dedupe([garmin, strava], {'source_priority': {'activities': ['garmin', 'strava']}})
        self.assertEqual([a['uid'] for a in kept], ['garmin:1'])

    def test_an_apple_health_export_made_on_a_trip_dates_home_nights_at_home(self):
        # a London night, 22:30-06:30, written by a phone in Los Angeles as 14:30-22:30 -0800
        body = [b for b in BODY if 'SleepAnalysis' not in b] + [
            sleep('Watch', '2026-12-14 14:30:00 -0800', '2026-12-14 22:30:00 -0800', 'AsleepCore')]
        with TempRoot() as t:
            path = health_zip(os.path.join(t.dir, 'export.zip'), body=body)
            b, errs, _ = ah.read(path, {'tz': HOME})
        self.assertEqual(errs, [])
        n = b['sleep'][0]
        self.assertEqual((n['date'], n['bedtime'], n['wake_time']), ('2026-12-15', '22:30', '06:30'))


if __name__ == '__main__':
    unittest.main()
