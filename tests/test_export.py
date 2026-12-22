"""tl export (ADR 0045): everything the athlete has, described, and growing with the toolkit."""
import contextlib, csv, gzip, hashlib, io, json, os, shutil, stat, tempfile, unittest, zipfile
from datetime import date, datetime
from unittest import mock

from tests.helpers import CONFIG, TempRoot, activity, bundle
from tests.test_tl import FakeHost
from trainingload.analysis import runs
from trainingload.cli import analyse, tl
from trainingload.connectors import strava
from trainingload.domain import dictionary, measures, schema
from trainingload.ingestion import backup, lifecycle, service, takeout
from trainingload.ops import export
from trainingload.platform import files
from trainingload.platform.errors import DataError
from trainingload.platform.paths import Paths

LAYOUT = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'export_layout.json')
NOW = datetime(2026, 3, 1, 9)


def strava_pull(pulled_at, watts, acts=((7, True), (8, False), (9, True))):
    """A Strava API bundle: activity 8's power is Strava's estimate."""
    return dict(source='strava', pulled_at=pulled_at, mode='incremental', activities=[
        dict(id=i, name='Ride "é", <b>', type='Ride', sport_type='Ride', start_date=f'2026-02-0{i}T07:00:00Z', start_date_local=f'2026-02-0{i}T07:00:00Z',
             elapsed_time=3, moving_time=3, distance=30.0, average_watts=200.0, device_watts=measured) for i, measured in acts],
        streams={str(i): dict(time=dict(data=[0, 1, 2]), watts=dict(data=[watts, None, 210]), power_balance=dict(data=[50, 51, 52]),
                              moving=dict(data=[True, True, False])) for i, _ in acts})


class GrowsWithTheToolkit(unittest.TestCase):
    """What to do when one of these fails: say where the new data goes (ops/export.py) or what it means (domain/dictionary.py)."""

    def test_every_place_the_toolkit_keeps_data_is_accounted_for(self):
        places = {n for n in dir(Paths) if not n.startswith('_')}
        self.assertEqual(places, set(export.PLACES))

    def test_every_table_of_a_run_is_exported_or_left_out_on_purpose(self):
        self.assertEqual(set(runs.TABLES), set(export.RUN_TABLES) | set(export.RUN_TABLES_LEFT_OUT))

    def test_every_channel_a_source_records_has_a_name_and_a_meaning(self):
        for k in strava.STREAM_KEYS.split(','):
            self.assertIsNotNone(dictionary.column('samples', takeout.CHANNELS.get(k, k)), k)


class Export(unittest.TestCase):
    def setUp(self):
        self.t = TempRoot(CONFIG).__enter__()
        self.addCleanup(self.t.__exit__, None, None, None)
        self.dest = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.dest)

    def populate(self):
        p = self.t.paths
        acts = [activity('garmin:1', '2026-02-07 07:00:20', hours=1, avg_hr=130, race=False, recorded=['hr', 'speed'],
                         mean_max_power={'5': 700, '60': 400}), activity('garmin:2', hours=2)]
        service.ingest(p, self.t.write('g.json', bundle(
            acts, sleep=[dict(date='2026-01-05', total_min=400)], hrv=[dict(date='2026-01-05', last_night_avg=50)],
            rhr=[dict(date='2026-01-05', resting_hr=45)], weight=[dict(date='2026-01-05', weight_kg=70.0)],
            thresholds={'ftp_w': 250, 'vendor': {'vo2max_cycling': 50}})))
        service.ingest(p, self.t.write('s1.json', strava_pull('2026-02-11T08:00:00', 200)))
        service.ingest(p, self.t.write('s2.json', strava_pull('2026-02-10T08:00:00', 100)))
        lifecycle.forget(p, ['strava:9'], 'not mine')
        with open(p.events_file, 'w') as f:
            f.write('name,start,type\nSpring race,2026-02-07,race\n')
        analyse.run_analysis(p, date(2026, 2, 12))

    def run_export(self, **kw):
        r = export.export(self.t.paths, self.dest, now=NOW, **kw)
        z = zipfile.ZipFile(r['path'])
        self.addCleanup(z.close)
        return r, z

    def rows(self, z, name):
        return list(csv.DictReader(io.StringIO(z.read(name).decode('utf-8'), newline='')))

    def test_holds_everything_described(self):
        self.populate()
        r, z = self.run_export()
        self.assertEqual(os.path.basename(r['path']), 'training-data_2026-03-01_090000.zip')
        self.assertEqual(stat.S_IMODE(os.stat(r['path']).st_mode), 0o600)
        names = set(z.namelist())
        for _, name in backup.own_files(self.t.paths):   # what the athlete wrote: all a backup holds
            self.assertIn('your-files/' + name, names)
        pkg = json.loads(z.read('datapackage.json'))
        readme = z.read('README.html').decode()
        for t in pkg['resources']:
            data = z.read(t['path'])
            self.assertEqual((t['bytes'], t['hash']), (len(data), 'sha256:' + hashlib.sha256(data).hexdigest()))
            head = data.decode('utf-8').split('\n')[0].split(',')
            self.assertEqual([f['name'] for f in t['schema']['fields']], head)
            self.assertIn(t['name'], dictionary.TABLES)
            for f in t['schema']['fields']:
                self.assertTrue(f.get('description'), f"{t['name']}.{f['name']} has no entry in domain/dictionary.py")
            for k in t['schema'].get('primaryKey', []):
                self.assertIn(k, head)
            self.assertIn(t['path'], readme)
        mine = {a['uid']: a for a in self.rows(z, 'sources/activities.csv')}
        self.assertEqual(set(mine), {'garmin:1', 'garmin:2', 'strava:7', 'strava:8'})   # 9 was forgotten
        self.assertEqual((mine['garmin:1']['race'], mine['garmin:1']['recorded'], mine['strava:7']['name']), ('false', 'hr speed', 'Ride "é", <b>'))
        self.assertIn(dict(uid='garmin:1', seconds='60', watts='400'), self.rows(z, 'sources/power_curves.csv'))
        self.assertEqual(json.loads(self.rows(z, 'sources/thresholds.csv')[0]['vendor']), {'vo2max_cycling': 50})
        self.assertEqual(self.rows(z, 'training/events.csv')[0]['name'], 'Spring race')

    def test_samples_are_the_latest_and_say_what_is_an_estimate(self):
        self.populate()
        _, z = self.run_export()
        index = {r['uid']: r for r in self.rows(z, 'samples/index.csv')}
        self.assertEqual(set(index), {'strava:7', 'strava:8'})   # not the forgotten one
        self.assertEqual(z.read(index['strava:7']['file']).decode(),   # a channel nobody has named keeps its own name
                         'time_s,power_w,power_balance,moving\n0,200,50,true\n1,,51,true\n2,210,52,false\n')
        self.assertIn('power_estimated_w', index['strava:8']['columns'])

    def test_of_two_imports_from_the_same_moment_the_later_one_counts(self):
        for name, watts in (('s1.json', 100), ('s2.json', 200)):
            service.ingest(self.t.paths, self.t.write(name, strava_pull('2026-02-10T08:00:00', watts)))
        self.assertEqual(dict(takeout.samples(self.t.paths))['strava:7']['power_w'][0], 200)

    def test_tables_only_has_no_samples_or_originals(self):
        self.populate()
        r, z = self.run_export(tables_only=True)
        self.assertFalse([n for n in z.namelist() if n.startswith(('samples/', 'originals/'))])
        self.assertFalse(r['originals'])
        self.assertIn('tables-only', z.read('README.html').decode())

    def test_an_imported_zip_is_laid_out_as_its_files_and_nothing_can_escape_the_folder(self):
        self.populate()
        fit = gzip.compress(b'a ride')
        src = os.path.join(self.dest, 'source.zip')
        with zipfile.ZipFile(src, 'w') as z:
            for name, data in (('activities/1.fit.gz', fit), ('../../evil', b'x'), ('/evil', b'x'), ('a\\..\\..\\evil', b'x'), ('C:/evil', b'x')):
                z.writestr(name, data)
        entry = dict(id='x_strava_export', path='x')
        with mock.patch.object(takeout.extracts, 'load_manifest', lambda p: dict(extracts=[entry])), \
                mock.patch.object(takeout.extracts, 'path_of', lambda p, e: src):
            self.assertEqual([(n, read()) for n, read in takeout.originals(self.t.paths)], [('x_strava_export/activities/1.fit.gz', fit)])

    def test_before_any_analysis_and_with_nothing_at_all(self):
        service.ingest(self.t.paths, self.t.write('g.json', bundle([activity()])))
        r, z = self.run_export()
        self.assertIsNone(r['as_of'])
        self.assertEqual(len(self.rows(z, 'sources/activities.csv')), 1)
        with TempRoot(CONFIG) as empty:
            os.remove(empty.paths.config_file)
            with self.assertRaisesRegex(DataError, 'Nothing to export'):
                export.export(empty.paths, self.dest)

    def test_a_failure_leaves_nothing_behind_and_the_toolkit_folder_is_refused(self):
        self.populate()
        with mock.patch.object(export, '_readme', side_effect=OSError('disk full')), self.assertRaises(OSError):
            export.export(self.t.paths, self.dest, now=NOW)
        self.assertEqual(os.listdir(self.dest), [])
        with self.assertRaisesRegex(DataError, 'outside the toolkit folder'):
            export.export(self.t.paths, self.t.dir)
        link = os.path.join(self.dest, 'link')
        os.symlink(self.t.dir, link)
        with self.assertRaisesRegex(DataError, 'outside the toolkit folder'):
            export.export(self.t.paths, link)

    def test_the_command(self):
        self.populate()
        out = io.StringIO()
        with mock.patch.dict(os.environ, {'TRAININGLOAD_ROOT': self.t.dir}), contextlib.redirect_stdout(out):
            tl.main(['export', self.dest, '--no-open', '--json'], host=FakeHost())
        r = json.loads(out.getvalue())
        self.assertTrue(r['ok'] and os.path.exists(r['path']))
        self.assertEqual(r['tables']['source_activities'], 4)

    def test_every_daily_measure_is_described_in_one_place(self):
        self.assertEqual(list(measures.DAILY), list(schema.DAILY))
        self.assertLessEqual(set(measures.DAILY), set(runs.TABLES))

    def test_the_layout_changes_only_with_its_version(self):
        """Someone may have built on these names. Adding a table or column: raise VERSION's minor; renaming or removing one: its
        major. Then UPDATE_GOLDEN=1 python3 -m unittest tests.test_export and review the diff."""
        self.populate()
        _, z = self.run_export()
        tables = {t['path']: [f['name'] for f in t['schema']['fields']] for t in json.loads(z.read('datapackage.json'))['resources']}
        if os.environ.get('UPDATE_GOLDEN'):
            files.write_json(LAYOUT, dict(version=export.VERSION, tables=tables))
        was = files.read_json(LAYOUT)
        self.assertEqual((was['version'], was['tables']), (export.VERSION, tables))


class SchemaFields(unittest.TestCase):
    def test_a_field_added_to_the_store_is_exported_without_a_change_here(self):
        rows = [dict(uid='a:1', new_field=3, _bookkeeping=1)]
        self.assertEqual(takeout._columns(['uid'], rows), ['uid', 'new_field'])
        self.assertEqual(dictionary.field('source_activities', 'new_field'), dict(name='new_field', type='string'))

    def test_every_field_of_the_schema_is_described(self):
        for f in set(schema.ACTIVITY_FIELDS) - {'streams', 'mean_max_power'}:
            self.assertIsNotNone(dictionary.column('source_activities', f), f)


if __name__ == '__main__':
    unittest.main()
