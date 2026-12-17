"""The installed package (pyproject.toml): its tl command, its data files, and where it looks for your data."""
import os, sys, tempfile, tomllib, unittest
from unittest import mock

from trainingload.cli import serve, tl
from trainingload.platform import paths
from trainingload.platform.errors import ConfigError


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

    def test_from_the_toolkits_folder_nothing_needs_setting(self):
        with mock.patch.dict(os.environ):
            os.environ.pop('TRAININGLOAD_ROOT', None)
            self.assertEqual(paths.default().root, paths.REPO_ROOT)
            self.assertTrue(serve.tl_command()[1][0].endswith(os.path.join('scripts', 'tl.py')))


if __name__ == '__main__':
    unittest.main()
