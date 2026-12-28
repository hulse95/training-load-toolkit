"""The terminal's implementation of connectors.base.Host: messages, clipboard, browser, waiting for a download."""
import glob, os, shutil, subprocess, sys, time, webbrowser

from trainingload.cli.term import Reporter

CLIPBOARD = (['pbcopy'], ['wl-copy'], ['xclip', '-selection', 'clipboard'], ['clip'])   # macOS, Wayland, X11, Windows


class TerminalHost:
    def __init__(self, out=None, open_browser=True, clipboard=True, poll=1.0):
        """open_browser/clipboard False: touch nothing on screen (agents, scripts: tl ... --no-open)."""
        self.out, self.open_browser, self.clipboard, self.poll = out or sys.stdout, open_browser, clipboard, poll
        self.reporter = Reporter(stream=self.out)   # marks, sections, live lines (cli/term.py)

    def say(self, message):
        self.reporter.say(message)

    def copy(self, text):
        if not self.clipboard:
            return False
        for cmd in CLIPBOARD:
            if shutil.which(cmd[0]):
                try:
                    subprocess.run(cmd, input=text.encode('utf-16' if cmd == ['clip'] else 'utf-8'), check=True, timeout=10)
                    return True
                except (OSError, subprocess.SubprocessError):
                    continue
        return False

    def open_url(self, url):
        if not self.open_browser:
            self.say(f'Open {url}')
            return False
        try:
            if webbrowser.open(url):
                return True
        except webbrowser.Error:
            pass
        self.say(f'Open {url}')   # no browser to open it: the address, once
        return False

    def wait_for_file(self, folder, pattern, after, timeout):
        """Poll until a matching file newer than `after` exists and its size has stopped changing (the browser has
        finished writing it). Ctrl-C cancels and returns None."""
        deadline, seen = time.monotonic() + timeout, {}
        wait = self.reporter.waiting(f'waiting for {pattern} in {folder}', timeout=timeout)
        try:
            while time.monotonic() < deadline:
                found = []
                for p in glob.glob(os.path.join(folder, pattern)):
                    try:   # stat once each: a download renamed or removed meanwhile is skipped, not a crash
                        found.append((p, os.stat(p)))
                    except FileNotFoundError:
                        continue
                for p, st in sorted(found, key=lambda x: x[1].st_mtime, reverse=True):
                    if st.st_mtime < after:
                        continue
                    if seen.get(p) == st.st_size and st.st_size > 0:
                        wait.done()
                        return p
                    seen[p] = st.st_size
                time.sleep(self.poll)
        except KeyboardInterrupt:
            wait.done()
            self.say('Stopped waiting.')
        wait.done()
        return None


def open_file(path):
    """Open a local file (the dashboard) with the system's default app; False if there's no way to, or
    with TRAININGLOAD_OPEN=off (the test suite sets it)."""
    if os.environ.get('TRAININGLOAD_OPEN') == 'off':
        return False
    try:
        if sys.platform == 'darwin':
            return subprocess.run(['open', path], timeout=10, check=False).returncode == 0
        if os.name == 'nt':
            os.startfile(path)   # noqa: S606  (Windows only)
            return True
        if shutil.which('xdg-open'):
            return subprocess.run(['xdg-open', path], timeout=10, check=False).returncode == 0
        return webbrowser.open('file://' + os.path.abspath(path))
    except (OSError, subprocess.SubprocessError, webbrowser.Error):
        return False
