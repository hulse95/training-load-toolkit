"""The installed package (pyproject.toml): its tl command, its data files, and where it looks for your data."""
import os, sys, tempfile, tomllib, unittest
from unittest import mock

from tests.helpers import TempRoot
from trainingload.cli import fit as fit_cli, serve, tl
from trainingload.ingestion import backup
from trainingload.platform import files, paths
from trainingload.platform.errors import ConfigError, DataError


def project():
    with open(os.path.join(paths.REPO_ROOT, 'pyproject.toml'), 'rb') as f:
        return tomllib.load(f)


class Package(unittest.TestCase):
    def test_the_command_exists(self):
        self.assertEqual(project()['project']['scripts'], {'tl': 'trainingload.cli.tl:entry',
                                                           'fittools': 'trainingload.cli.fit:entry'})
        self.assertTrue(callable(tl.entry) and callable(fit_cli.entry))

    def test_every_file_that_is_not_python_is_packaged(self):
        kinds = {p.rpartition('.')[2] for p in project()['tool']['setuptools']['package-data']['*']}
        found = {f.rpartition('.')[2] for _, _, names in os.walk(os.path.join(paths.REPO_ROOT, 'trainingload')) for f in names}
        self.assertEqual(found - {'py', 'pyc', 'DS_Store'}, kinds)

    def test_installed_without_a_project_folder_it_asks_for_one(self):
        with tempfile.TemporaryDirectory() as d, mock.patch.object(paths, 'REPO_ROOT', d), \
                mock.patch.dict(os.environ):
            os.environ.pop('TRAININGLOAD_ROOT', None)
            with self.assertRaisesRegex(ConfigError, 'TRAININGLOAD_ROOT'):
                paths.default()
            os.environ['TRAININGLOAD_ROOT'] = d
            self.assertEqual(paths.default().root, d)
            self.assertEqual(serve.tl_command(), (sys.executable, ['-m', 'trainingload.cli.tl']))

    def toolkit(self):
        """A toolkit folder of its own, with nothing set: the real one may name a data folder."""
        d = self.enterContext(tempfile.TemporaryDirectory())
        os.makedirs(os.path.join(d, 'scripts'))
        open(os.path.join(d, 'scripts', 'tl.py'), 'w', encoding='utf-8').close()
        self.enterContext(mock.patch.object(paths, 'REPO_ROOT', d))
        self.enterContext(mock.patch.dict(os.environ))
        os.environ.pop('TRAININGLOAD_ROOT', None)
        return d

    def put(self, d, name):
        os.makedirs(os.path.dirname(os.path.join(d, name)), exist_ok=True)
        open(os.path.join(d, name), 'w', encoding='utf-8').close()

    def test_from_the_toolkits_folder_nothing_needs_setting(self):
        d = self.toolkit()
        data = os.path.join(d, 'data')
        self.assertEqual(paths.default().root, data)
        self.assertFalse(files.exposed(data))   # health data: the athlete's only
        self.assertEqual(serve.tl_command()[1], [os.path.join(d, 'scripts', 'tl.py')])
        os.environ['TRAININGLOAD_ROOT'] = os.path.dirname(d)
        self.assertEqual(paths.default().root, os.path.dirname(d))

    def test_data_beside_the_code_is_still_found(self):
        for name in ('01_Raw fitness files/manifest.json', '02_Fitness analysis/x', '03_Training plan/x',
                     'raw/manifest.json', 'analysis/x', 'plans/x', 'scripts/config.json', 'events.csv', 'change_log.jsonl'):
            with self.subTest(name):
                d = self.toolkit()
                os.makedirs(os.path.join(d, 'data'))   # an empty data/ doesn't hide it
                self.put(d, name)
                self.assertEqual(paths.default().root, d)

    def test_data_in_both_places_is_never_chosen_between(self):
        d = self.toolkit()
        self.put(d, 'events.csv')
        self.put(d, 'data/raw/manifest.json')
        with self.assertRaisesRegex(ConfigError, 'two places: events.csv .*raw'):
            paths.default()

    def test_no_copy_of_the_data_goes_into_the_repository(self):
        with TempRoot() as t, self.assertRaisesRegex(DataError, 'toolkit folder'):
            backup.destination(t.paths, os.path.join(paths.REPO_ROOT, 'docs'))


if __name__ == '__main__':
    unittest.main()
