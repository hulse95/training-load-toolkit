"""tl schedule: a refresh every day by itself, on a Mac, as a launchd agent (ADR 0107). Off until the athlete turns it on.

  tl schedule                    whether it is on, when it runs and how the last one went
  tl schedule on [--at 08:00]    turn it on (or change the time); shows it first, --apply writes
  tl schedule off                turn it off
  tl schedule test               have macOS run it now, as it will each day, and say how it went
  tl schedule run                what macOS starts: not for people

It fetches what needs nobody there (an API key, the inbox), never through the browser, and opens nothing. A run that fails, and
a key about to expire, are told in a macOS notification, which holds no training data; tl status says so too.
"""
import io, os, plistlib, re, subprocess, sys, time
from datetime import datetime

from trainingload import connectors
from trainingload.athlete import config
from trainingload.cli import pull, term
from trainingload.cli.host import TerminalHost
from trainingload.cli.serve import tl_command
from trainingload.cli.term import emit_json
from trainingload.ingestion.health import item
from trainingload.platform import clock, files
from trainingload.platform.errors import DataError, ToolkitError

LABEL = 'io.github.training-load-toolkit.refresh'
AT = '08:00'              # after most nights: sleep and HRV reach Garmin once the watch has synced
RETRIES, RETRY_S = 2, 120   # a Mac that has just woken may have no network yet
NOT_AGAIN = ('needs_connect', 'rate_limited', 'invalid_config', 'invalid_data', 'not_found')   # another try now changes nothing
LATE_DAYS = 2             # tl status says so when it is on and hasn't run for this long
REMIND_DAYS = 3           # a key about to expire is told again after this many days
TEST_S = 600


# ---------------------------------------------------------------- macOS
def plist_path():
    return os.path.join(os.path.expanduser('~/Library/LaunchAgents'), LABEL + '.plist')


def log_path():
    """What a run that can't even start says goes here (launchd writes it). Outside the data folder, which macOS may be refusing."""
    return os.path.expanduser('~/Library/Logs/training-load-toolkit.log')


def _launchctl(*args):
    """(exit status, what it said)."""
    r = subprocess.run(['launchctl', *args], capture_output=True, text=True, timeout=30, check=False)
    return r.returncode, (r.stdout + r.stderr).strip()


def _domain():
    return f'gui/{os.getuid()}'


def _loaded():
    """What launchd knows of the job, or None if it isn't loaded."""
    code, said = _launchctl('print', f'{_domain()}/{LABEL}')
    return said if code == 0 else None


def notify(message):
    """A macOS notification. The text goes in as an argument, so nothing in it is run as script."""
    script = ['on run argv', 'display notification (item 1 of argv) with title "Training load"', 'end run']
    try:
        subprocess.run(['osascript', *(x for line in script for x in ('-e', line)), message[:200]],
                       capture_output=True, timeout=20, check=False)
    except (OSError, subprocess.SubprocessError):
        pass   # tl status says the same


def _job(p, at):
    py, args = tl_command()
    hour, minute = map(int, at.split(':'))
    return dict(Label=LABEL, ProgramArguments=[py, *args, 'schedule', 'run'], StartCalendarInterval=dict(Hour=hour, Minute=minute),
                EnvironmentVariables=dict(TRAININGLOAD_ROOT=os.path.abspath(p.root)), WorkingDirectory=os.path.expanduser('~'),
                StandardOutPath=log_path(), StandardErrorPath=log_path(), Umask=0o077, RunAtLoad=False)


def _installed():
    """The job's file as it stands, or None."""
    try:
        got = plistlib.loads(files.read_bytes(plist_path()))
    except (OSError, ValueError, plistlib.InvalidFileException):
        return None
    return got if isinstance(got, dict) else None


def _root(job):
    return (job.get('EnvironmentVariables') or {}).get('TRAININGLOAD_ROOT')


def _at(job):
    when = job.get('StartCalendarInterval') or {}
    return f"{when.get('Hour', 0):02d}:{when.get('Minute', 0):02d}"


def current(p):
    """This data folder's job, or None. One for another data folder isn't ours."""
    job = _installed()
    return job if job and _root(job) == os.path.abspath(p.root) else None


# ---------------------------------------------------------------- state
def _state(p):
    try:
        got = files.read_json(p.schedule_file, {})
    except (OSError, ValueError):
        return {}
    return got if isinstance(got, dict) else {}


def _keep(p, **new):
    files.write_json(p.schedule_file, {**_state(p), **new})


def health(p):
    """What tl status says about it: only when it is on and something is wrong."""
    if not current(p):
        return []
    s = _state(p)
    last = s.get('last') or {}
    if last and not last.get('ok'):
        return [item('warn', 'schedule', f"the daily refresh failed ({last['at'][:16].replace('T', ' ')}): {last.get('message')}",
                     'tl refresh, then tl schedule test')]
    since = max(last.get('at') or '', s.get('on_since') or '')
    try:
        days = (clock.now().date() - datetime.fromisoformat(since).date()).days
    except ValueError:
        return []
    if days < LATE_DAYS:
        return []
    return [item('warn', 'schedule', f'the daily refresh is on but has not run for {days} days', 'tl schedule test')]


def facts(p):
    job, s = current(p), _state(p)
    return dict(on=bool(job), at=_at(job) if job else None, last=s.get('last'), log=log_path())


# ---------------------------------------------------------------- the run macOS starts
def _refresh(p, host, sleep):
    """What went wrong, in words. What failed for want of a network is tried again; the rest is analysed either way."""
    cfg = config.load_config(p)
    keys, chosen = pull.refresh_keys(cfg)
    ingested, failed, report = pull.fetch(p, cfg, keys, chosen, host, unattended=True)
    for _ in range(RETRIES):
        again = [k for k in failed if report[k].get('code') not in NOT_AGAIN]
        if not again:
            break
        sleep(RETRY_S)
        n, _, more = pull.fetch(p, cfg, again, chosen, host, unattended=True)
        ingested += n
        report.update(more)
        failed = [k for k in failed if not report[k]['ok']]
    pull.analyse_if_needed(p, ingested, host)
    said = [f"{connectors.get(k).NAME}: {report[k].get('error')}" for k in failed]
    left = sum(len(r.get('left_in_place') or []) for r in report.values())
    return said + ([f'{left} file(s) in the inbox could not be read'] if left else [])


def _warn_of_keys(p):
    """Tell of a key about to expire, once every few days: from then on every pull fails."""
    notes = [n[1] for n in pull.connector_notes().values() if n and n[0] == 'warn']
    told, today = _state(p).get('told') or '', clock.now().date()
    if notes and (not told or (today - datetime.fromisoformat(told).date()).days >= REMIND_DAYS):
        notify(f'{notes[0][:1].upper()}{notes[0][1:]}. tl status says how to renew it.')
        _keep(p, told=str(today))


def run(p, host, sleep=time.sleep):
    """One daily refresh. What it says on the way is dropped (it names activities); only the outcome is kept."""
    quiet = TerminalHost(out=io.StringIO(), open_browser=False, clipboard=False)
    try:
        wrong = _refresh(p, quiet, sleep)
    except Exception as e:
        _done(p, [str(e) if isinstance(e, ToolkitError) else f'{type(e).__name__} (see {log_path()})'])
        raise
    _done(p, wrong)
    if not wrong:
        _warn_of_keys(p)
    host.say(f"{clock.now().isoformat(timespec='seconds')} {'failed: ' + '; '.join(wrong) if wrong else 'ok'}")


def _done(p, wrong):
    if wrong:   # first, as the folder may be what fails
        notify('The daily refresh had a problem. ' + '; '.join(wrong))
    _keep(p, last=dict(at=clock.now().isoformat(), ok=not wrong, message='; '.join(wrong) or None))


# ---------------------------------------------------------------- on, off, test
def _time(text):
    if not re.fullmatch(r'([01]?\d|2[0-3]):[0-5]\d', text):
        raise DataError(f'--at {text}: a time of day such as 08:00.', code='invalid_data')
    return text.zfill(5)


def _load():
    """Load the file into launchd. Straight after an unload it can refuse for a moment."""
    said = ''
    for _ in range(5):
        code, said = _launchctl('bootstrap', _domain(), plist_path())
        if code == 0:
            return
        time.sleep(1)
    raise ToolkitError(f'macOS did not accept the job ({said}).')


def turn_on(p, at):
    before = files.read_bytes(plist_path()) if os.path.exists(plist_path()) else None
    for folder in (os.path.dirname(plist_path()), os.path.dirname(log_path())):
        os.makedirs(folder, exist_ok=True)
    _launchctl('bootout', f'{_domain()}/{LABEL}')   # not loaded: nothing to do
    _write(plistlib.dumps(_job(p, at)))
    try:
        _load()
    except ToolkitError:   # as it was
        if before is None:
            os.remove(plist_path())
        else:
            _write(before)
            _launchctl('bootstrap', _domain(), plist_path())
        raise
    _keep(p, on_since=clock.now().isoformat())


def _write(data):
    with files.atomic_write(plist_path(), 'wb') as f:
        f.write(data)


def turn_off():
    _launchctl('bootout', f'{_domain()}/{LABEL}')
    if _loaded() is not None:
        raise ToolkitError('macOS did not stop the job; nothing was removed. Try again when it is not running.')
    os.remove(plist_path())


def _log_tail(start):
    try:
        lines = files.read_bytes(log_path())[start:].decode('utf-8', 'replace').strip().splitlines()
    except OSError:
        return ''
    return lines[-1] if lines else ''


def test(p, sleep=time.sleep):
    """Run the job through launchd now. Returns its outcome; raises if it could not start or doesn't finish."""
    if not current(p):
        raise DataError('The daily refresh is off: tl schedule on turns it on.', code='not_found')
    before = _state(p).get('last')
    start = os.path.getsize(log_path()) if os.path.exists(log_path()) else 0
    code, said = _launchctl('kickstart', f'{_domain()}/{LABEL}')
    if code:
        raise ToolkitError(f'macOS could not start the job ({said}). tl schedule on --apply sets it up again.')
    idle = 0
    for _ in range(TEST_S):
        sleep(1)
        idle = 0 if 'state = running' in (_loaded() or '') else idle + 1   # asked before reading the outcome, which is written first
        last = _state(p).get('last')
        if last != before:
            return last
        if idle >= 3:   # not just about to start
            raise ToolkitError(f"The job stopped before it could refresh: {_log_tail(start) or 'it said nothing'}. If that says "
                               '"Operation not permitted", macOS keeps background programs out of the folder this is in (Desktop, '
                               'Documents and Downloads are protected): allow Python under System Settings > Privacy & Security > '
                               'Files and Folders, or move the toolkit elsewhere.')
    raise ToolkitError(f'The job is still running after {TEST_S // 60} minutes; tl schedule shows how it ended. If macOS is asking whether '
                       'Python may use a folder, answer it.')


# ---------------------------------------------------------------- the command
def _proposal(p, a):
    """(summary, changes, warnings) of on or off."""
    job, other = current(p), _installed()
    if a.action == 'off':
        if not job:
            return 'The daily refresh is already off here.', [], []
        return 'Turn the daily refresh off.', [f'remove {plist_path()}'], []
    at = _time(a.at or (_at(job) if job else AT))
    cfg = config.load_config(p)
    alone = [k for k in pull.refresh_keys(cfg)[0] if k in pull.refreshable(cfg) and connectors.unattended(k, (cfg.get('connectors') or {}).get(k))]
    inbox = [k for k in pull.refresh_keys(cfg)[0] if connectors.get(k).KIND == 'folder']
    names = lambda keys: ', '.join(connectors.get(k).NAME for k in keys)
    warnings = []
    if not alone:
        warnings.append('Nothing is connected that can be fetched with nobody there, so it would only read the inbox and analyse the new day: '
                        'tl connect garmin first.')
    if other and not job:
        warnings.append(f'This replaces the daily refresh of another data folder ({_root(other)}).')
    return (f'Refresh every day at {at} (or when the Mac next wakes).',
            [f"fetch: {names([*alone, *inbox]) or 'nothing'}; then analyse", f'write {plist_path()}', 'notify you only if something goes wrong'], warnings)


def _change(p, a, host):
    summary, changes, warnings = _proposal(p, a)
    apply = bool(changes and a.apply)
    if not a.json:
        host.say(summary)
        for c in changes:
            host.say(f'  - {c}')
        for w in warnings:
            term.reporter_for(host).warn(w)
        if changes and not apply and term.interactive():
            apply = term.confirm('Apply?')
    if apply and a.action == 'on':
        turn_on(p, _time(a.at or (_at(current(p) or {}) if current(p) else AT)))
    elif apply:
        turn_off()
    nxt = 'tl schedule test: runs it now, while you can answer if macOS asks to allow it' if apply and a.action == 'on' else None
    if a.json:
        return emit_json(dict(ok=True, applied=apply, summary=summary, changes=changes, warnings=warnings, next=nxt))
    if changes:
        host.say('Done.' + (f' Next: {nxt}.' if nxt else '') if apply else 'Nothing written (--apply writes it).')
    return None


def cmd_schedule(p, a, host):
    if a.action == 'run':
        return run(p, host)
    if sys.platform != 'darwin':
        raise DataError('tl schedule is for a Mac. Elsewhere, have cron or the Task Scheduler run: tl schedule run')
    if a.action in ('on', 'off'):
        return _change(p, a, host)
    if a.action == 'test':
        if not a.json:
            host.say('Running the daily refresh now, through macOS...')
        last = test(p)
        if not last['ok']:
            raise ToolkitError(f"It ran, but with a problem: {last['message']}")
        return emit_json(dict(ok=True, last=last)) if a.json else host.say('It works: refreshed and analysed.')
    f = facts(p)
    if a.json:
        return emit_json(dict(ok=True, **f))
    host.say(f"Daily refresh: {'on, at ' + f['at'] if f['on'] else 'off (tl schedule on turns it on)'}.")
    if f['last']:
        host.say(f"Last run {f['last']['at'][:16].replace('T', ' ')}: {'fine' if f['last']['ok'] else f['last']['message']}")
    return None
