"""Error codes (platform/errors.py): every error carries one, and every front-end returns it."""
import pickle, unittest

from tests.helpers import CONFIG, TempRoot
from trainingload.assist import catalogue
from trainingload.ops import commands
from trainingload.platform.errors import CODES, ConfigError, DataError, ToolkitError


class Codes(unittest.TestCase):
    def test_each_kind_has_a_default_and_a_code_can_be_given(self):
        self.assertEqual([ToolkitError('x').code, ConfigError('x').code, DataError('x').code],
                         ['error', 'invalid_config', 'invalid_data'])
        e = DataError('No such event', ['a'], code='not_found')
        self.assertEqual(e.as_dict(), dict(error='No such event', code='not_found', details=['a']))
        self.assertTrue(set(CODES) >= {'busy', 'needs_connect', 'rate_limited', 'unreachable', 'not_found'})

    def test_an_unknown_code_is_a_bug(self):
        with self.assertRaises(ValueError):
            DataError('x', code='oops')

    def test_the_code_survives_a_worker_process(self):
        e = pickle.loads(pickle.dumps(DataError('x', ['d'], code='rate_limited')))
        self.assertEqual((type(e), str(e), e.details, e.code), (DataError, 'x', ['d'], 'rate_limited'))

    def test_front_ends_return_the_code(self):
        with TempRoot(CONFIG) as t:
            with self.assertRaises(DataError) as cm:
                commands.call(t.paths, 'no.such', {})
            self.assertEqual(cm.exception.code, 'not_found')
            r, err = catalogue.Assistant(t.paths, lambda r: None, may_apply=True).call('apply_change', {'change_id': 'ch-none'})
        self.assertTrue(err)
        self.assertEqual(r['code'], 'not_found')


if __name__ == '__main__':
    unittest.main()
