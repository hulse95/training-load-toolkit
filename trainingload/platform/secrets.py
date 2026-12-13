"""Credentials in the operating system's keychain, never on disk (ADR 0006, SCHEMA.md -> Adding a connector).

macOS: the login keychain, through the `security` command. Elsewhere: the `keyring` package, if installed.
Each secret is a generic password with service "trainingload-<connector>" and an account naming what it is
(client_id, client_secret, refresh_token). Nothing here prints or logs a value.
TRAININGLOAD_KEYCHAIN=off (the test suite sets it) makes the keychain look empty and refuses to write to it.

Where secrets live is one swappable store (ADR 0032): get, put and delete by (service, account). use(store) puts
another in place, e.g. a hosted key store, or one in memory for a test; connectors only ever call get/put/delete.
"""
import os, shutil, subprocess, sys
from typing import Optional, Protocol

from trainingload.platform.errors import ToolkitError

PREFIX = 'trainingload-'


class Store(Protocol):
    name: str

    def get(self, service: str, account: str) -> Optional[str]:
        """The stored value, or None."""

    def put(self, service: str, account: str, value: str) -> None:
        """Keep value; raise ToolkitError if it can't."""

    def delete(self, service: str, account: str) -> None:
        """Remove it; no error if there was none."""


class Off:
    """TRAININGLOAD_KEYCHAIN=off: empty, and refuses to keep anything."""
    name = 'off'

    def get(self, service, account):
        return None

    def put(self, service, account, value):
        raise ToolkitError('The keychain is switched off (TRAININGLOAD_KEYCHAIN=off).')

    def delete(self, service, account):
        pass


class MacKeychain:
    """The macOS login keychain, through the `security` command."""
    name = 'macOS keychain'

    def get(self, service, account):
        r = subprocess.run(['security', 'find-generic-password', '-s', service, '-a', account, '-w'],
                           capture_output=True, text=True, timeout=30, check=False)
        return r.stdout.rstrip('\n') if r.returncode == 0 else None

    def put(self, service, account, value):
        # -U updates an existing item. The value is passed as an argument: visible to this user's own processes for
        # the moment the command runs, and never written to disk or a log.
        r = subprocess.run(['security', 'add-generic-password', '-U', '-s', service, '-a', account,
                            '-l', f'Training load toolkit: {service[len(PREFIX):]} {account}', '-w', value],
                           capture_output=True, text=True, timeout=30, check=False)
        if r.returncode != 0:
            raise ToolkitError(f'Could not save the {service[len(PREFIX):]} {account} to the keychain: {r.stderr.strip()}')

    def delete(self, service, account):
        subprocess.run(['security', 'delete-generic-password', '-s', service, '-a', account],
                       capture_output=True, text=True, timeout=30, check=False)   # fails if there was none: fine


class Keyring:
    """The keyring package's default backend (Windows Credential Locker, the Secret Service on Linux), if installed."""
    name = 'keyring'

    def __init__(self, kr):
        self.kr = kr

    def get(self, service, account):
        return self.kr.get_password(service, account) if self.kr else None

    def put(self, service, account, value):
        if not self.kr:
            raise ToolkitError('No keychain available: on this system, install the keyring package '
                               '(python3 -m pip install keyring) so credentials stay out of files.')
        self.kr.set_password(service, account, value)

    def delete(self, service, account):
        if not self.kr:
            return
        try:
            self.kr.delete_password(service, account)
        except self.kr.errors.PasswordDeleteError:   # nothing to delete
            pass


_chosen: Optional[Store] = None


def _keyring():
    try:
        import keyring   # optional dependency: only needed off macOS
        return keyring
    except ImportError:
        return None


def store() -> Store:
    """The store in use: one set with use(), else the switch-off, else this system's keychain."""
    if _chosen is not None:
        return _chosen
    if os.environ.get('TRAININGLOAD_KEYCHAIN') == 'off':
        return Off()
    if sys.platform == 'darwin' and shutil.which('security'):
        return MacKeychain()
    return Keyring(_keyring())


def use(s: Optional[Store]) -> Optional[Store]:
    """Put another store in place (None: back to the default); returns the one it replaces."""
    global _chosen
    before, _chosen = _chosen, s
    return before


def _service(connector):
    return PREFIX + connector


def get(connector, account):
    """The stored value, or None if there is none."""
    return store().get(_service(connector), account)


def put(connector, account, value):
    store().put(_service(connector), account, value)


def delete(connector, account):
    """Remove a stored value; no error if there was none."""
    store().delete(_service(connector), account)
