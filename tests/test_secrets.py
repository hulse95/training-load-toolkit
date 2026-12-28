"""The secrets store (platform/secrets.py, ADR 0032): connectors call get/put/delete; where the values live is one
swappable store. The real keychain is never touched (TRAININGLOAD_KEYCHAIN=off, tests/__init__.py)."""
import os, unittest
from unittest import mock

from trainingload.platform import secrets
from trainingload.platform.errors import ToolkitError


class Memory:
    name = 'memory'

    def __init__(self):
        self.d = {}

    def get(self, service, account):
        return self.d.get((service, account))

    def put(self, service, account, value):
        self.d[(service, account)] = value

    def delete(self, service, account):
        self.d.pop((service, account), None)


class FakeKeyring:
    class errors:
        class KeyringError(Exception):
            pass

        class PasswordDeleteError(KeyringError):
            pass

    def __init__(self):
        self.d = {}

    def get_password(self, s, a):
        return self.d.get((s, a))

    def set_password(self, s, a, v):
        self.d[(s, a)] = v

    def delete_password(self, s, a):
        if (s, a) not in self.d:
            raise self.errors.PasswordDeleteError()
        del self.d[(s, a)]


class Stores(unittest.TestCase):
    def tearDown(self):
        secrets.use(None)

    def test_another_store_takes_every_call(self):
        mem = Memory()
        self.assertIsNone(secrets.use(mem))
        secrets.put('strava', 'refresh_token', 'r1')
        self.assertEqual(secrets.get('strava', 'refresh_token'), 'r1')
        self.assertEqual(mem.d, {('trainingload-strava', 'refresh_token'): 'r1'})
        secrets.delete('strava', 'refresh_token')
        secrets.delete('strava', 'refresh_token')   # twice: no error
        self.assertIsNone(secrets.get('strava', 'refresh_token'))
        self.assertIs(secrets.use(None), mem)

    def test_switched_off_it_is_empty_and_keeps_nothing(self):
        with mock.patch.dict(os.environ, {'TRAININGLOAD_KEYCHAIN': 'off'}):
            self.assertEqual(secrets.store().name, 'off')
            self.assertIsNone(secrets.get('garmin', 'api_key'))
            with self.assertRaisesRegex(ToolkitError, 'switched off'):
                secrets.put('garmin', 'api_key', 'x')
            secrets.delete('garmin', 'api_key')

    def test_keyring_backend(self):
        kr = secrets.Keyring(FakeKeyring())
        kr.put('trainingload-x', 'a', 'v')
        self.assertEqual(kr.get('trainingload-x', 'a'), 'v')
        kr.delete('trainingload-x', 'a')
        kr.delete('trainingload-x', 'a')   # nothing left: no error
        none = secrets.Keyring(None)
        self.assertIsNone(none.get('trainingload-x', 'a'))
        with self.assertRaisesRegex(ToolkitError, 'install the keyring package'):
            none.put('trainingload-x', 'a', 'v')
        none.delete('trainingload-x', 'a')

    def test_a_keychain_that_is_locked_or_forgets_says_so_without_the_value(self):
        fake = FakeKeyring()
        kr = secrets.Keyring(fake)
        with mock.patch.object(fake, 'set_password', side_effect=fake.errors.KeyringError('s3cret')), self.assertRaises(ToolkitError) as e:
            kr.put('trainingload-x', 'a', 's3cret')
        self.assertIn('unlock', str(e.exception))
        self.assertNotIn('s3cret', str(e.exception))
        with mock.patch.object(fake, 'set_password'), self.assertRaisesRegex(ToolkitError, 'not kept'):
            kr.put('trainingload-x', 'a', 'v')
        with self.assertRaisesRegex(ToolkitError, 'too long'):
            kr.put('trainingload-x', 'a', 'v' * (secrets.MOST + 1))

    @unittest.skipUnless(os.environ.get('TRAININGLOAD_LIVE') == 'on', "writes to the real keychain: for CI's machines")
    def test_the_real_keychain_keeps_reads_and_forgets(self):
        with mock.patch.dict(os.environ):
            os.environ.pop('TRAININGLOAD_KEYCHAIN', None)
            long = 'é"$%\\ ' + 'k' * 1000
            for value in ('first', long):   # the second takes the first one's place
                secrets.put('live-test', 'api_key', value)
                self.assertEqual(secrets.get('live-test', 'api_key'), value)
            secrets.delete('live-test', 'api_key')
            self.assertIsNone(secrets.get('live-test', 'api_key'))


if __name__ == '__main__':
    unittest.main()
