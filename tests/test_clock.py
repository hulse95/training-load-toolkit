"""The athlete's date (platform/clock.py, config.json -> timezone; ADR 0032)."""
import json, os, unittest
from datetime import date, datetime, timedelta, timezone
from unittest import mock

from tests.helpers import CONFIG, TempRoot, fit_file
from trainingload.ingestion import service
from trainingload.athlete import config
from trainingload.platform import clock
from trainingload.platform.errors import ConfigError

EAST, WEST = 'Pacific/Kiritimati', 'Pacific/Pago_Pago'   # UTC+14 and UTC-11: never the same date


class Today(unittest.TestCase):
    def test_the_date_is_the_athletes_in_their_zone(self):
        with TempRoot({**CONFIG, 'timezone': EAST}) as east, TempRoot({**CONFIG, 'timezone': WEST}) as west:
            gap = clock.today(east.paths) - clock.today(west.paths)
        self.assertIn(gap, (timedelta(days=1), timedelta(days=2)))

    def test_without_a_zone_it_is_this_computers_date(self):
        with TempRoot() as t:
            before = date.today()
            self.assertIn(clock.today(t.paths), (before, date.today()))
        self.assertIn(clock.today(), (before, date.today()))

    def test_a_bad_zone_is_reported_and_the_clock_falls_back(self):
        with TempRoot({**CONFIG, 'timezone': 'Mars/Olympus'}) as t:
            with self.assertRaisesRegex(ConfigError, 'problem'):
                config.load_config(t.paths)
            try:
                config.load_config(t.paths)
            except ConfigError as e:
                self.assertTrue(any('timezone' in d for d in e.details))
            self.assertIsNone(clock.zone_name(t.paths))
            self.assertIn(clock.today(t.paths), (date.today(), date.today() - timedelta(days=1)))

    def test_a_missing_config_file_is_no_zone(self):
        with TempRoot() as t:
            os.remove(t.paths.config_file)
            self.assertIsNone(clock.zone_name(t.paths))

    def test_now_is_naive_local_time(self):
        self.assertIsNone(clock.now().tzinfo)
        self.assertLess(abs((clock.now() - datetime.now()).total_seconds()), 5)
        self.assertIsNotNone(clock.utc_now().tzinfo)


class FilesInTheAthletesZone(unittest.TestCase):
    def test_a_file_without_a_zone_is_read_in_the_configured_one(self):
        with TempRoot({**CONFIG, 'timezone': 'America/New_York'}) as t:
            self.assertEqual(service.with_timezone(t.paths, '/x/ride.fit', None), {'tz': 'America/New_York'})
            self.assertEqual(service.with_timezone(t.paths, '/x/export.zip', {'files': 'no'}),
                             {'files': 'no', 'tz': 'America/New_York'})
            self.assertEqual(service.with_timezone(t.paths, '/x/ride.fit', {'tz': 'UTC'}), {'tz': 'UTC'})   # caller wins
            self.assertIsNone(service.with_timezone(t.paths, '/x/bundle.json', None))   # times there carry their zone
        with TempRoot() as t, mock.patch.object(clock.windows, 'zone_name', return_value=None):
            self.assertIsNone(service.with_timezone(t.paths, '/x/ride.fit', None))   # no setting: as before

    def test_the_zone_is_recorded_for_rebuilds(self):
        with TempRoot({**CONFIG, 'timezone': 'America/New_York'}) as t:
            path = os.path.join(t.dir, 'ride.fit')
            with open(path, 'wb') as f:
                f.write(fit_file(datetime(2026, 1, 6, 7, 0, tzinfo=timezone.utc), [200] * 600, [140] * 600))
            service.ingest(t.paths, path)
            with open(t.paths.manifest, encoding='utf-8') as f:
                manifest = json.load(f)
        extracts = manifest['extracts'] if isinstance(manifest, dict) and 'extracts' in manifest else manifest
        self.assertEqual([e['adapter_options'].get('tz') for e in extracts], ['America/New_York'])


if __name__ == '__main__':
    unittest.main()
