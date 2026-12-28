"""Credentials in the operating system's keychain, never on disk (ADR 0006, docs/SCHEMA.md -> Adding a connector).

macOS: the login keychain, through the `security` command. Elsewhere: the `keyring` package, if installed.
Each secret is a generic password with service "trainingload-<connector>" and an account naming what it is
(client_id, client_secret, refresh_token). Nothing here prints or logs a value.
TRAININGLOAD_KEYCHAIN=off (the test suite sets it) makes the keychain look empty and refuses to write to it.

Where secrets live is one swappable store (ADR 0032): get, put and delete by (service, account). use(store) puts
another in place, e.g. a hosted key store, or one in memory for a test; connectors only ever call get/put/delete.
"""
import os, shlex, shutil, subprocess, sys
from typing import Optional, Protocol

from trainingload.platform.errors import ToolkitError

PREFIX = 'trainingload-'
MOST = 1280   # characters in one entry of Windows' Credential Manager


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
        # The command goes in on stdin (security -i), not as arguments: every account on the computer can list the
        # arguments of running programs (ps). -X takes the value as hex, so nothing in it needs quoting; -U updates
        # an existing item. security -i reports a failed command poorly, so the value is read back.
        what = f'{service[len(PREFIX):]} {account}'
        if not (value.isascii() and value.isprintable()):
            raise ToolkitError(f'The {what} has characters a key never has (a line break, an accent): copy it again.')
        line = shlex.join(['add-generic-password', '-U', '-s', service, '-a', account,
                           '-l', f'Training load toolkit: {what}', '-X', value.encode().hex()])
        r = subprocess.run(['security', '-i'], input=line + '\n', capture_output=True, text=True, timeout=30, check=False)
        if r.returncode != 0 or self.get(service, account) != value:
            raise ToolkitError(f'Could not save the {what} to the keychain: {r.stderr.strip() or "it was not kept"}')

    def delete(self, service, account):
        subprocess.run(['security', 'delete-generic-password', '-s', service, '-a', account],
                       capture_output=True, text=True, timeout=30, check=False)   # fails if there was none: fine


class Keyring:
    """The keyring package's default backend (Windows Credential Manager, the Secret Service on Linux), if there is one."""
    name = 'keyring'

    def __init__(self, kr):
        self.kr = kr

    def get(self, service, account):
        return self._ask(self.kr.get_password, service, account) if self.kr else None

    def _ask(self, call, *args):
        try:
            return call(*args)
        except self.kr.errors.KeyringError as e:   # locked, or its service isn't running; never says the value
            raise ToolkitError(f"This computer's keychain can't be used ({type(e).__name__}): unlock it, then try again.") from None

    def put(self, service, account, value):
        if not self.kr:
            raise ToolkitError('No keychain available: on this system, install the keyring package '
                               f'({os.path.basename(sys.executable)} -m pip install keyring) so credentials stay out of files. On Linux it also '
                               'needs a desktop keychain, such as GNOME Keyring or KWallet.')
        if len(value) > MOST:   # Windows' limit; it would refuse with a number
            raise ToolkitError(f'The {service[len(PREFIX):]} {account} is too long for this keychain ({MOST} characters at most).')
        self._ask(self.kr.set_password, service, account, value)
        if self.get(service, account) != value:
            raise ToolkitError(f'Could not save the {service[len(PREFIX):]} {account} to the keychain: it was not kept.')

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
        import keyring   # only needed off macOS, where pip installs it (pyproject.toml)
        from keyring.backends import fail
    except ImportError:
        return None
    return None if isinstance(keyring.get_keyring(), fail.Keyring) else keyring   # fail: no keychain on this system


def store() -> Store:
    """The store in use: one set with use(), else the switch-off, else this system's keychain."""
    if _chosen is not None:
        return _chosen
    if os.environ.get('TRAININGLOAD_KEYCHAIN') == 'off':
        return Off()
    if sys.platform == 'darwin' and shutil.which('security'):
        return MacKeychain()
    return Keyring(_keyring())


def keeps() -> Optional[str]:
    """The name of the store credentials would be kept in, or None when there is none here to keep them."""
    s = store()
    return None if isinstance(s, Off) or (isinstance(s, Keyring) and not s.kr) else s.name


def redacted(text: str, *values: object) -> str:
    """text without any of these credentials, for a message about them."""
    for v in values:
        if isinstance(v, str) and len(v.strip()) >= 4:
            text = text.replace(v.strip(), '(hidden)')
    return text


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
