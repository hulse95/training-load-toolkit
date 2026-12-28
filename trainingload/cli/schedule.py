"""tl schedule: a refresh every day by itself (ADR 0107), through the system's own scheduler (schedulers.py: launchd, systemd or the
Windows Task Scheduler). Off until the athlete turns it on.

  tl schedule                    whether it is on, when it runs and how the last one went
  tl schedule on [--at 08:00]    turn it on (or change the time); shows it first, --apply writes
  tl schedule off                turn it off
  tl schedule test               have the system run it now, as it will each day, and say how it went
  tl schedule run                what the system starts: not for people

It fetches what needs nobody there (an API key, the inbox), never through the browser, and opens nothing. A run that fails, and
a key about to expire, are told in a notification, which holds no training data; tl status says so too.
"""
import io, os, re, subprocess, time
from datetime import datetime

from trainingload import connectors
from trainingload.athlete import config
from trainingload.cli import pull, schedulers, term
from trainingload.cli.host import TerminalHost
from trainingload.cli.term import emit_json
from trainingload.ingestion.health import item
from trainingload.platform import clock, files
from trainingload.platform.errors import DataError, ToolkitError

AT = '08:00'              # after most nights: sleep and HRV reach Garmin once the watch has synced
RETRIES, RETRY_S = 2, 120   # a computer that has just woken may have no network yet
NOT_AGAIN = ('needs_connect', 'rate_limited', 'invalid_config', 'invalid_data', 'not_found')   # another try now changes nothing
LATE_DAYS = 2             # tl status says so when it is on and hasn't run for this long
REMIND_DAYS = 3           # a key about to expire is told again after this many days
TEST_S = 600


def log_path():
    return schedulers.this().log_path()


def notify(message):
    """A notification of this system's own. If there can't be one, tl status says the same."""
    try:
        schedulers.this().notify(message[:200])
    except (OSError, subprocess.SubprocessError):
        pass


def current(p):
    """This data folder's job {root, at}, or None. One for another data folder isn't ours."""
    try:
        job = schedulers.this().installed()
    except (OSError, subprocess.SubprocessError):   # its scheduler can't be asked: tl status goes on without it
        return None
    return job if job and job['root'] == os.path.abspath(p.root) else None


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
    return dict(on=bool(job), at=job['at'] if job else None, last=s.get('last'), log=log_path())


# ---------------------------------------------------------------- the run the system starts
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


def turn_on(p, at):
    schedulers.this().turn_on(os.path.abspath(p.root), at)
    _keep(p, on_since=clock.now().isoformat())


def _log_tail(start):
    try:
        lines = files.read_bytes(log_path())[start:].decode('utf-8', 'replace').strip().splitlines()
    except OSError:
        return ''
    return lines[-1] if lines else ''


def test(p, sleep=time.sleep):
    """Run the job through the scheduler now. Returns its outcome; raises if it could not start or doesn't finish."""
    if not current(p):
        raise DataError('The daily refresh is off: tl schedule on turns it on.', code='not_found')
    sched, before = schedulers.this(), _state(p).get('last')
    start = os.path.getsize(log_path()) if os.path.exists(log_path()) else 0
    code, said = sched.start()
    if code:
        raise ToolkitError(f'{sched.name} could not start the job ({said}). tl schedule on --apply sets it up again.')
    idle = 0
    for _ in range(TEST_S):
        sleep(1)
        idle = 0 if sched.running() else idle + 1   # asked before reading the outcome, which is written first
        last = _state(p).get('last')
        if last != before:
            return last
        if idle >= 3:   # not just about to start
            raise ToolkitError(f"The job stopped before it could refresh: {_log_tail(start) or 'it said nothing'}. If that says {sched.refused}")
    raise ToolkitError(f'The job is still running after {TEST_S // 60} minutes; tl schedule shows how it ended.{sched.asking}')


# ---------------------------------------------------------------- the command
def _proposal(p, a):
    """(summary, changes, warnings) of on or off."""
    sched = schedulers.this()
    job, other = current(p), sched.installed()
    if a.action == 'off':
        if not job:
            return 'The daily refresh is already off here.', [], []
        return 'Turn the daily refresh off.', [f'remove {sched.path()}'], []
    at = _time(a.at or (job['at'] if job else AT))
    cfg = config.load_config(p)
    alone = [k for k in pull.refresh_keys(cfg)[0] if k in pull.refreshable(cfg) and connectors.unattended(k, (cfg.get('connectors') or {}).get(k))]
    inbox = [k for k in pull.refresh_keys(cfg)[0] if connectors.get(k).KIND == 'folder']
    names = lambda keys: ', '.join(connectors.get(k).NAME for k in keys)
    warnings = []
    if not alone:
        warnings.append('Nothing is connected that can be fetched with nobody there, so it would only read the inbox and analyse the new day: '
                        'tl connect garmin first.')
    if other and not job:
        warnings.append(f'This replaces the daily refresh of another data folder ({other["root"]}).')
    return (f'Refresh every day at {at} (or {sched.wakes}).',
            [f"fetch: {names([*alone, *inbox]) or 'nothing'}; then analyse", f'write {sched.path()}', 'notify you only if something goes wrong'], warnings)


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
        turn_on(p, _time(a.at or (current(p) or dict(at=AT))['at']))
    elif apply:
        schedulers.this().turn_off()
    nxt = 'tl schedule test: runs it now, while you are here to see that it works' if apply and a.action == 'on' else None
    if a.json:
        return emit_json(dict(ok=True, applied=apply, summary=summary, changes=changes, warnings=warnings, next=nxt))
    if changes:
        host.say('Done.' + (f' Next: {nxt}.' if nxt else '') if apply else 'Nothing written (--apply writes it).')
    return None


def cmd_schedule(p, a, host):
    if a.action == 'run':
        return run(p, host)
    if a.action in ('on', 'off'):
        return _change(p, a, host)
    if a.action == 'test':
        if not a.json:
            host.say('Running the daily refresh now, as it will run each day...')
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
