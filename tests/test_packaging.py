"""The installed package (pyproject.toml): its tl command, its data files, and where it looks for your data."""
import os, sys, tempfile, tomllib, unittest
from unittest import mock

from tests.helpers import TempRoot
from trainingload.cli import serve, tl
from trainingload.ingestion import backup
from trainingload.platform import paths
from trainingload.platform.errors import ConfigError, DataError


def project():
    with open(os.path.join(paths.REPO_ROOT, 'pyproject.toml'), 'rb') as f:
        return tomllib.load(f)


class Package(unittest.TestCase):
    def test_the_command_exists(self):
        self.assertEqual(project()['project']['scripts'], {'tl': 'trainingload.cli.tl:entry'})
        self.assertTrue(callable(tl.entry))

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
            os.environ['TRAININGLOAD_ROOT'] = '/data'
            self.assertEqual(paths.default().root, '/data')
            self.assertEqual(serve.tl_command(), (sys.executable, ['-m', 'trainingload.cli.tl']))

    def toolkit(self):
        """A toolkit folder of its own, with nothing set: the real one may name a data folder."""
        d = self.enterContext(tempfile.TemporaryDirectory())
        os.makedirs(os.path.join(d, 'scripts'))
        open(os.path.join(d, 'scripts', 'tl.py'), 'w').close()
        self.enterContext(mock.patch.object(paths, 'REPO_ROOT', d))
        self.enterContext(mock.patch.dict(os.environ))
        os.environ.pop('TRAININGLOAD_ROOT', None)
        return d

    def name_folder(self, d, text):
        with open(os.path.join(d, paths.POINTER), 'w', encoding='utf-8') as f:
            f.write(text)

    def test_from_the_toolkits_folder_nothing_needs_setting(self):
        d = self.toolkit()
        self.assertEqual(paths.default().root, d)
        self.assertEqual(serve.tl_command()[1], [os.path.join(d, 'scripts', 'tl.py')])

    def test_a_data_folder_of_its_own(self):
        d = self.toolkit()
        data = os.path.join(d, 'Träning data')
        os.makedirs(data)
        for text in (data + '\n', '\ufeffTräning data\n'):   # a full path, or one from the toolkit's folder
            self.name_folder(d, text)
            self.assertEqual(paths.default().root, data)
        os.environ['TRAININGLOAD_ROOT'] = '/elsewhere'
        self.assertEqual(paths.default().root, '/elsewhere')

    def test_a_data_folder_that_is_not_there_is_never_a_fresh_start(self):
        d = self.toolkit()
        for text in ('/no/such/folder', ''):
            self.name_folder(d, text)
            with self.assertRaisesRegex(ConfigError, 'not there'):
                paths.default()

    def test_no_copy_of_the_data_goes_into_the_repository(self):
        with TempRoot() as t, self.assertRaisesRegex(DataError, 'toolkit folder'):
            backup.destination(t.paths, os.path.join(paths.REPO_ROOT, 'docs'))


if __name__ == '__main__':
    unittest.main()
