"""Credentials in the operating system's keychain, never on disk (ADR 0006, SCHEMA.md -> Adding a connector).

macOS: the login keychain, through the `security` command. Elsewhere: the `keyring` package, if installed.
Each secret is a generic password with service "trainingload-<connector>" and an account naming what it is
(client_id, client_secret, refresh_token). Nothing here prints or logs a value.
TRAININGLOAD_KEYCHAIN=off (the test suite sets it) makes the keychain look empty and refuses to write to it.
"""
import os, shutil, subprocess, sys

from trainingload.platform.errors import ToolkitError

PREFIX = 'trainingload-'


def _service(connector):
    return PREFIX + connector


def _keyring():
    try:
        import keyring   # optional dependency: only needed off macOS
        return keyring
    except ImportError:
        return None


def _mac():
    return sys.platform == 'darwin' and shutil.which('security')


def _off():
    return os.environ.get('TRAININGLOAD_KEYCHAIN') == 'off'


def get(connector, account):
    """The stored value, or None if there is none."""
    if _off():
        return None
    if _mac():
        r = subprocess.run(['security', 'find-generic-password', '-s', _service(connector), '-a', account, '-w'],
                           capture_output=True, text=True, timeout=30, check=False)
        return r.stdout.rstrip('\n') if r.returncode == 0 else None
    kr = _keyring()
    return kr.get_password(_service(connector), account) if kr else None


def put(connector, account, value):
    if _off():
        raise ToolkitError('The keychain is switched off (TRAININGLOAD_KEYCHAIN=off).')
    if _mac():
        # -U updates an existing item. The value is passed as an argument: visible to this user's own processes for
        # the moment the command runs, and never written to disk or a log.
        r = subprocess.run(['security', 'add-generic-password', '-U', '-s', _service(connector), '-a', account,
                            '-l', f'Training load toolkit: {connector} {account}', '-w', value],
                           capture_output=True, text=True, timeout=30, check=False)
        if r.returncode != 0:
            raise ToolkitError(f'Could not save the {connector} {account} to the keychain: {r.stderr.strip()}')
        return
    kr = _keyring()
    if not kr:
        raise ToolkitError('No keychain available: on this system, install the keyring package '
                           '(python3 -m pip install keyring) so credentials stay out of files.')
    kr.set_password(_service(connector), account, value)


def delete(connector, account):
    """Remove a stored value; no error if there was none."""
    if _off():
        return
    if _mac():
        subprocess.run(['security', 'delete-generic-password', '-s', _service(connector), '-a', account],
                       capture_output=True, text=True, timeout=30, check=False)   # fails if there was none: fine
        return
    kr = _keyring()
    if kr:
        try:
            kr.delete_password(_service(connector), account)
        except kr.errors.PasswordDeleteError:   # nothing to delete
            pass
