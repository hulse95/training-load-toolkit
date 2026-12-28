"""Reading an analysis run (analysis/runs.Run, ADR 0034): every table a reader may ask for is there, with the columns
the run format promises, and a folder this toolkit can't read is a clear error."""
import os, unittest
from datetime import date, timedelta

from tests.helpers import CONFIG, TempRoot, activity, bundle
from trainingload.analysis import runs
from trainingload.cli import analyse
from trainingload.ingestion import service
from trainingload.platform import files
from trainingload.platform.errors import DataError

AS_OF = date(2026, 2, 20)


class Reader(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.t = TempRoot(CONFIG).__enter__()
        acts = [activity(f'garmin:{i}', f'{AS_OF - timedelta(days=i)} 07:00:00', hours=1.2, np_w=200, avg_hr=140)
                for i in range(1, 40, 2)]
        service.ingest(cls.t.paths, cls.t.write('a.json', bundle(acts)))
        cls.out, _ = analyse.run_analysis(cls.t.paths, AS_OF)

    @classmethod
    def tearDownClass(cls):
        cls.t.__exit__(None, None, None)

    def test_the_latest_run_and_its_documents(self):
        run = runs.latest(self.t.paths, check_format=True)
        self.assertEqual(run.folder, os.path.abspath(self.out))
        self.assertEqual(run.as_of, str(AS_OF))
        self.assertIn('ctl', run.metrics['now'])
        self.assertEqual(run.config['goal']['ctl'], CONFIG['goal']['ctl'])
        self.assertEqual(run.meta['as_of'], str(AS_OF))

    def test_every_table_has_the_promised_columns(self):
        run = runs.Run(self.out)
        for name, f in runs.TABLES.items():
            self.assertTrue(run.has(name), name)
            cols = runs.COLUMNS.get(f) or {'events.csv': runs.EVENT_COLUMNS, 'activities.csv': runs.ACTIVITY_COLUMNS,
                                            'event_activities.csv': runs.EVENT_LINK_COLUMNS,
                                            'weight.csv': runs.WEIGHT_COLUMNS}.get(f)
            rows = run.rows(name)
            if cols and rows:
                self.assertTrue(set(cols) <= set(rows[0]), (name, set(cols) - set(rows[0])))
        self.assertEqual(len(run.rows('activities')), 20)
        with self.assertRaises(KeyError):
            run.rows('no_such_table')

    def test_a_folder_this_toolkit_cannot_read(self):
        bad = os.path.join(self.t.dir, 'not a run')
        os.makedirs(bad)
        with self.assertRaisesRegex(DataError, 'not a complete analysis run'):
            runs.Run(bad, check_format=True)
        self.assertEqual(runs.Run(bad).rows('daily'), [])   # unchecked: an older run without a table reads as empty


class Latest(unittest.TestCase):
    def test_of_two_runs_in_one_second_the_later_one_is_the_latest(self):
        for first, second in (('a', 'b'), ('b', 'a')):   # whatever order the folders are listed in
            with self.subTest(first=first), TempRoot(CONFIG) as t:
                for i, name in enumerate((first, second)):
                    f = os.path.join(t.paths.runs, name, 'run_meta.json')
                    os.makedirs(os.path.dirname(f))
                    files.write_json(f, dict(run_at='2026-12-10T08:00:00'))
                    os.utime(f, ns=(0, 10**18 + i * 1000))
                self.assertEqual(os.path.basename(runs.latest_run(t.paths)), second)


if __name__ == '__main__':
    unittest.main()
