"""What runs the daily refresh on each system (ADR 0107, 0112): launchd on a Mac, the Task Scheduler on Windows, systemd on Linux.
Each is a job of the athlete's own account, needs no password, and catches up when the computer was asleep or off. All answer to the
same calls; tl schedule (schedule.py) is the same command everywhere.

  installed()        {root, at} of the job there is, or None
  turn_on(root, at)  set it up in place of any there is, or leave things as they were and raise
  turn_off()         stop it and remove it
  start()            run it now, as it runs each day
  running()          whether it is running
  notify(message)    a notification of the system's own
"""
import json, os, plistlib, re, shutil, subprocess, sys, time
from xml.sax.saxutils import escape

from trainingload.cli.serve import tl_command
from trainingload.platform import files, paths as paths_mod, windows
from trainingload.platform.errors import DataError, ToolkitError


def _run(args):
    """(exit status, what it said)."""
    r = subprocess.run(args, capture_output=True, encoding='utf-8', errors='replace', timeout=30, check=False)
    return r.returncode, (r.stdout + r.stderr).strip()


def _write(path, data):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with files.atomic_write(path, 'wb') as f:
        f.write(data)


def _bytes(path):
    return files.read_bytes(path) if os.path.exists(path) else None


def _job(text):
    """{root, at} written as JSON in a job by turn_on, or None."""
    try:
        got = json.loads(text)
        return dict(root=str(got['root']), at=str(got['at']))
    except (ValueError, TypeError, KeyError):
        return None


class Launchd:
    """A launchd agent. A Mac asleep at that time runs it when it wakes."""
    name, wakes = 'macOS', 'when the Mac next wakes'
    LABEL = 'io.github.training-load-toolkit.refresh'
    refused = ('"Operation not permitted", macOS keeps background programs out of the folder this is in (Desktop, Documents and Downloads '
               'are protected): allow Python under System Settings > Privacy & Security > Files and Folders, or move the toolkit elsewhere.')
    asking = ' If macOS is asking whether Python may use a folder, answer it.'

    def path(self):
        return os.path.join(os.path.expanduser('~/Library/LaunchAgents'), self.LABEL + '.plist')

    def log_path(self):
        """What a run that can't even start says goes here (launchd writes it). Outside the data folder, which macOS may be refusing."""
        return os.path.expanduser('~/Library/Logs/training-load-toolkit.log')

    def _launchctl(self, *args):
        return _run(['launchctl', *args])

    def _target(self):
        return f'{self._domain()}/{self.LABEL}'

    def _domain(self):
        return f"gui/{getattr(os, 'getuid')()}"   # noqa: B009 - not there on Windows

    def _plist(self, root, at):
        py, args = tl_command()
        hour, minute = map(int, at.split(':'))
        return dict(Label=self.LABEL, ProgramArguments=[py, *args, 'schedule', 'run'], StartCalendarInterval=dict(Hour=hour, Minute=minute),
                    EnvironmentVariables=dict(TRAININGLOAD_ROOT=root), WorkingDirectory=os.path.expanduser('~'),
                    StandardOutPath=self.log_path(), StandardErrorPath=self.log_path(), Umask=0o077, RunAtLoad=False)

    def installed(self):
        try:
            got = plistlib.loads(files.read_bytes(self.path()))
            when = got.get('StartCalendarInterval') or {}
            return dict(root=(got.get('EnvironmentVariables') or {}).get('TRAININGLOAD_ROOT'), at=f"{when.get('Hour', 0):02d}:{when.get('Minute', 0):02d}")
        except (OSError, ValueError, AttributeError, plistlib.InvalidFileException):
            return None

    def turn_on(self, root, at):
        before = _bytes(self.path())
        os.makedirs(os.path.dirname(self.log_path()), exist_ok=True)
        self._launchctl('bootout', self._target())   # not loaded: nothing to do
        _write(self.path(), plistlib.dumps(self._plist(root, at)))
        try:
            self._load()
        except ToolkitError:   # as it was
            if before is None:
                os.remove(self.path())
            else:
                _write(self.path(), before)
                self._launchctl('bootstrap', self._domain(), self.path())
            raise

    def _load(self):
        """Load the file into launchd. Straight after an unload it can refuse for a moment."""
        said = ''
        for _ in range(5):
            code, said = self._launchctl('bootstrap', self._domain(), self.path())
            if code == 0:
                return
            time.sleep(1)
        raise ToolkitError(f'macOS did not accept the job ({said}).')

    def turn_off(self):
        self._launchctl('bootout', self._target())
        if self._launchctl('print', self._target())[0] == 0:
            raise ToolkitError('macOS did not stop the job; nothing was removed. Try again when it is not running.')
        os.remove(self.path())

    def start(self):
        return self._launchctl('kickstart', self._target())

    def running(self):
        code, said = self._launchctl('print', self._target())
        return code == 0 and 'state = running' in said

    def notify(self, message):
        """The text goes in as an argument, so nothing in it is run as script."""
        script = ['on run argv', 'display notification (item 1 of argv) with title "Training load"', 'end run']
        _run(['osascript', *(x for line in script for x in ('-e', line)), message])


class Systemd:
    """A timer of the account's own systemd. A computer that was off at that time runs it once its owner has logged in."""
    name, wakes = 'systemd', 'when you next log in'
    UNIT = 'training-load-toolkit'
    refused = '"Permission denied", check that your account can read the toolkit and the data folder.'
    asking = ''

    def path(self):
        return self._unit('timer')

    def _unit(self, kind):
        return os.path.join(os.environ.get('XDG_CONFIG_HOME') or os.path.expanduser('~/.config'), 'systemd', 'user', f'{self.UNIT}.{kind}')

    def log_path(self):
        return os.path.join(os.environ.get('XDG_STATE_HOME') or os.path.expanduser('~/.local/state'), 'training-load-toolkit.log')

    def _systemctl(self, *args):
        return _run(['systemctl', '--user', *args])

    def _service(self, root, at):
        py, args = tl_command()
        # systemd's own quoting: % and $ stand for something in a unit file
        q = lambda s: '"' + s.replace('\\', '\\\\').replace('"', '\\"').replace('%', '%%') + '"'
        line = ' '.join(q(x).replace('$', '$$') for x in (py, *args, 'schedule', 'run'))
        log = self.log_path().replace('%', '%%')
        return (f'# tl {json.dumps(dict(root=root, at=at))}\n[Unit]\nDescription=Training load toolkit: the daily refresh\n\n'
                f'[Service]\nType=oneshot\nEnvironment={q("TRAININGLOAD_ROOT=" + root)}\nUMask=0077\nExecStart={line}\n'
                f'StandardOutput=append:{log}\nStandardError=append:{log}\n')

    def installed(self):
        first = (_bytes(self._unit('service')) or b'').decode('utf-8', 'replace').partition('\n')[0]
        return _job(first.removeprefix('# tl ')) if os.path.exists(self.path()) else None

    def turn_on(self, root, at):
        if '\n' in root or not shutil.which('systemctl') or self._systemctl('show-environment')[0]:
            raise DataError('This Linux has no systemd for your account to set the refresh up with. Have cron run it instead: '
                            'tl schedule run', code='not_found')
        before = {k: _bytes(self._unit(k)) for k in ('service', 'timer')}
        os.makedirs(os.path.dirname(self.log_path()), exist_ok=True)
        _write(self._unit('service'), self._service(root, at).encode())
        _write(self._unit('timer'), (f'[Unit]\nDescription=Training load toolkit: every day\n\n[Timer]\nOnCalendar=*-*-* {at}:00\n'
                                     'Persistent=true\n\n[Install]\nWantedBy=timers.target\n').encode())
        code, said = self._systemctl('daemon-reload')
        if code == 0:
            code, said = self._systemctl('enable', f'{self.UNIT}.timer')
        if code == 0:
            code, said = self._systemctl('restart', f'{self.UNIT}.timer')   # restart: a new time counts at once
        if code == 0:
            return
        if before['timer'] is None:
            self._systemctl('disable', '--now', f'{self.UNIT}.timer')
        for k, data in before.items():   # as it was
            if data is not None:
                _write(self._unit(k), data)
            elif os.path.exists(self._unit(k)):
                os.remove(self._unit(k))
        self._systemctl('daemon-reload')
        if before['timer'] is not None:
            self._systemctl('restart', f'{self.UNIT}.timer')
        raise ToolkitError(f'systemd did not accept the job ({said}).')

    def turn_off(self):
        code, said = self._systemctl('disable', '--now', f'{self.UNIT}.timer')
        if code:
            raise ToolkitError(f'systemd did not stop the job ({said}); nothing was removed.')
        for k in ('timer', 'service'):
            if os.path.exists(self._unit(k)):
                os.remove(self._unit(k))
        self._systemctl('daemon-reload')

    def start(self):
        return self._systemctl('start', '--no-block', f'{self.UNIT}.service')

    def running(self):
        return self._systemctl('is-active', f'{self.UNIT}.service')[1] in ('active', 'activating')

    def notify(self, message):
        if shutil.which('notify-send'):
            _run(['notify-send', '--app-name=Training load', '--', 'Training load', escape(message)])


class TaskScheduler:
    """A task of the Windows Task Scheduler, run while its owner is logged in."""
    name, wakes = 'Windows', 'when the PC is next on and you are logged in'
    TASK = 'Training load toolkit refresh'
    refused = '"Access is denied" or "Permission denied", check that your account can open the toolkit and the data folder.'
    asking = ''

    def path(self):
        return f'the task "{self.TASK}" in the Task Scheduler'

    def log_path(self):
        return os.path.join(os.environ.get('LOCALAPPDATA') or os.path.expanduser('~'), 'training-load-toolkit', 'refresh.log')

    def _schtasks(self, *args):
        r = windows.run(['schtasks', *args])
        return r.returncode, (r.stdout + r.stderr).strip()

    def _xml(self, root, at):
        # pythonw: no console window every morning. A task can't set an environment, so cli/scheduled.py is told the folder
        quiet = os.path.join(os.path.dirname(sys.executable), 'pythonw.exe')
        args = subprocess.list2cmdline(['-m', 'trainingload.cli.scheduled', root, self.log_path()])
        return f'''<?xml version="1.0" encoding="UTF-16"?>
<Task version="1.2" xmlns="http://schemas.microsoft.com/windows/2004/02/mit/task">
  <RegistrationInfo><Description>{escape(json.dumps(dict(root=root, at=at)))}</Description></RegistrationInfo>
  <Triggers><CalendarTrigger><StartBoundary>2026-01-01T{at}:00</StartBoundary><Enabled>true</Enabled><ScheduleByDay><DaysInterval>1</DaysInterval></ScheduleByDay></CalendarTrigger></Triggers>
  <Principals><Principal id="Author"><UserId>{windows.account()}</UserId><LogonType>InteractiveToken</LogonType><RunLevel>LeastPrivilege</RunLevel></Principal></Principals>
  <Settings><MultipleInstancesPolicy>IgnoreNew</MultipleInstancesPolicy><DisallowStartIfOnBatteries>false</DisallowStartIfOnBatteries><StopIfGoingOnBatteries>false</StopIfGoingOnBatteries><StartWhenAvailable>true</StartWhenAvailable><ExecutionTimeLimit>PT2H</ExecutionTimeLimit></Settings>
  <Actions Context="Author"><Exec><Command>{escape(quiet if os.path.exists(quiet) else sys.executable)}</Command><Arguments>{escape(args)}</Arguments><WorkingDirectory>{escape(paths_mod.REPO_ROOT)}</WorkingDirectory></Exec></Actions>
</Task>
'''

    def installed(self):
        code, said = self._schtasks('/query', '/tn', self.TASK, '/xml')
        m = re.search(r'<Description>(.*?)</Description>', said, re.S) if code == 0 else None
        return _job(m.group(1).replace('&quot;', '"').replace('&lt;', '<').replace('&gt;', '>').replace('&amp;', '&')) if m else None

    def turn_on(self, root, at):
        """The Task Scheduler takes a new task in the old one's place only whole, so a refusal changes nothing."""
        folder = os.path.dirname(self.log_path())
        spec = os.path.join(folder, 'task.xml')
        _write(spec, self._xml(root, at).encode('utf-16'))
        try:
            code, said = self._schtasks('/create', '/tn', self.TASK, '/xml', spec, '/f')
        finally:
            os.remove(spec)
        if code:
            raise ToolkitError(f'Windows did not accept the job ({said}).')

    def turn_off(self):
        code, said = self._schtasks('/delete', '/tn', self.TASK, '/f')
        if code:
            raise ToolkitError(f'Windows did not remove the job ({said}).')

    def start(self):
        return self._schtasks('/run', '/tn', self.TASK)

    def running(self):
        # schtasks says it in the system's language; this is a number: 2 queued, 4 running
        r = windows.powershell('[int](Get-ScheduledTask -TaskName $env:TL_TASK).State', TL_TASK=self.TASK)
        return r.stdout.strip() in ('2', '4')

    def notify(self, message):
        windows.powershell('''
[Windows.UI.Notifications.ToastNotificationManager, Windows.UI.Notifications, ContentType=WindowsRuntime] | Out-Null
$x = [Windows.UI.Notifications.ToastNotificationManager]::GetTemplateContent([Windows.UI.Notifications.ToastTemplateType]::ToastText02)
$t = $x.GetElementsByTagName('text')
$t.Item(0).AppendChild($x.CreateTextNode('Training load')) | Out-Null
$t.Item(1).AppendChild($x.CreateTextNode($env:TL_MESSAGE)) | Out-Null
$app = '{1AC14E77-02E7-4E5D-B744-2EB1AE5198B7}\\WindowsPowerShell\\v1.0\\powershell.exe'
[Windows.UI.Notifications.ToastNotificationManager]::CreateToastNotifier($app).Show([Windows.UI.Notifications.ToastNotification]::new($x))
''', timeout=30, TL_MESSAGE=message)


def this():
    """The scheduler of this computer."""
    if sys.platform == 'darwin':
        return Launchd()
    return TaskScheduler() if windows.here else Systemd()
