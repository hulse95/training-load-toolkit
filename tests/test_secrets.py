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
        class PasswordDeleteError(Exception):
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


if __name__ == '__main__':
    unittest.main()
