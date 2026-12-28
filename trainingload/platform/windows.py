"""What only Windows needs (ADR 0112): who can open a folder, its time zone's usual name, and running its own tools without a
console window flashing up. Imported everywhere, run only there: `here` is False on other systems.

Who can open a file on Windows is in its access list, not in the owner/group/others bits os.chmod sets, which Windows ignores. A
data folder is made private by giving it a list of its own: this account, and the system and administrators, as a user's own
folder has. What is in it takes the folder's list, now and as files are added."""
import base64, csv, ctypes, functools, os, re, subprocess

from trainingload.platform.errors import ToolkitError

here = os.name == 'nt'
SYSTEM, ADMINS = 'S-1-5-18', 'S-1-5-32-544'
# who may be in a private list besides the account itself, as SDDL writes them: the system, administrators, and the owner
FINE = {'SY', 'BA', 'CO', 'OW', SYSTEM, ADMINS, 'S-1-3-0', 'S-1-3-4'}
NO_WINDOW = 0x08000000   # CREATE_NO_WINDOW


def run(args, timeout=60, **kw):
    """One of Windows' own commands: its CompletedProcess, with text output."""
    return subprocess.run(args, capture_output=True, text=True, errors='replace', timeout=timeout, check=False,
                          **(dict(creationflags=NO_WINDOW) if here else {}), **kw)


def powershell(script, timeout=60, **env):
    """A script in Windows PowerShell (5.1, part of Windows). Values go in as environment variables, never in its text."""
    code = base64.b64encode(('$ProgressPreference="SilentlyContinue"; [Console]::OutputEncoding=[Text.UTF8Encoding]::new($false);\n'
                             + script).encode('utf-16-le')).decode()
    return run(['powershell.exe', '-NoProfile', '-NonInteractive', '-EncodedCommand', code], timeout=timeout,
               encoding='utf-8', env={**os.environ, **env})


# ---------------------------------------------------------------- who can open a folder
@functools.lru_cache(maxsize=1)
def account():
    """This account's security identifier (S-1-5-21-...)."""
    r = run(['whoami', '/user', '/fo', 'csv', '/nh'])
    row = next(csv.reader(r.stdout.splitlines()), [])
    if r.returncode or len(row) != 2 or not row[1].startswith('S-1-'):
        raise ToolkitError('Windows did not say which account this is (whoami /user).')
    return row[1]


def access(path):
    """The path's access list as text (SDDL), or OSError."""
    dll = getattr(ctypes, 'WinDLL')   # noqa: B009 - only there on Windows
    adv, kernel = dll('advapi32', use_last_error=True), dll('kernel32', use_last_error=True)
    kernel.LocalFree.argtypes = [ctypes.c_void_p]
    adv.GetNamedSecurityInfoW.argtypes = [ctypes.c_wchar_p, ctypes.c_int, ctypes.c_uint32] + [ctypes.c_void_p] * 5
    adv.ConvertSecurityDescriptorToStringSecurityDescriptorW.argtypes = [ctypes.c_void_p, ctypes.c_uint32, ctypes.c_uint32,
                                                                         ctypes.c_void_p, ctypes.c_void_p]
    found, text = ctypes.c_void_p(), ctypes.c_wchar_p()
    code = adv.GetNamedSecurityInfoW(os.path.abspath(path), 1, 4, None, None, None, None, ctypes.byref(found))   # a file's DACL
    if code:
        raise OSError(code, 'Windows would not say who can open it', path)
    try:
        if not adv.ConvertSecurityDescriptorToStringSecurityDescriptorW(found, 1, 4, ctypes.byref(text), None):
            raise OSError(0, 'Windows would not say who can open it', path)
        said = text.value or ''
        kernel.LocalFree(ctypes.cast(text, ctypes.c_void_p))
        return said
    finally:
        kernel.LocalFree(found)


def others(sddl, me):
    """Whom an access list lets in besides this account, the system and administrators. No list at all lets in everyone."""
    m = re.search(r'D:([A-Z]*)((?:\([^()]*(?:\([^()]*\))*[^()]*\))*)', sddl)
    if not m or 'NO_ACCESS_CONTROL' in sddl:
        return {'WD'}
    fine = FINE | {me} | ({'LA'} if me.endswith('-500') else set())   # LA: the built-in Administrator
    aces = [a.split(';') for a in re.findall(r'\(([^()]*)', m.group(2))]
    return {a[5] for a in aces if len(a) > 5 and a[0] in ('A', 'OA', 'XA')} - fine


def exposed(path):
    return bool(others(access(path), account()))


def make_private(root):
    """Only this account, the system and administrators can open root, and everything in it takes that from root."""
    def icacls(*args):
        r = run(['icacls', *args, '/q'], timeout=600)
        if r.returncode:
            raise ToolkitError(f'Windows did not change who can open {root}: {(r.stderr or r.stdout).strip()[:300]}')
    root = os.path.abspath(root)
    icacls(root, '/reset')   # entries of its own go, so that what is left is inherited, which the next line takes off
    icacls(root, '/inheritance:r', '/grant:r', *(f'*{who}:(OI)(CI)F' for who in (account(), SYSTEM, ADMINS)))
    if os.listdir(root):
        icacls(os.path.join(root, '*'), '/reset', '/t', '/l')
    if exposed(root):
        raise ToolkitError(f'{root} can still be opened by other accounts.')


# ---------------------------------------------------------------- the time zone
@functools.lru_cache(maxsize=1)
def zone_name():
    """This computer's time zone as an IANA name (Windows has names of its own), or None off Windows or if it isn't known."""
    if not here:
        return None
    try:
        import tzlocal   # with tzdata, what pip installs on Windows (pyproject.toml)
        return tzlocal.get_localzone_name()
    except (ImportError, LookupError, OSError, ValueError):
        return None
