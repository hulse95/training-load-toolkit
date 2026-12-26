"""Refreshing the data from the dashboard (ADR 0078): one job at a time in the background, whose messages the page asks
for while it runs. What a refresh does is the caller's (cli/pull.py): this only runs it and keeps what it said."""
import threading
import time

from trainingload.platform.errors import ToolkitError

KEEP = 200   # lines


class Host:
    """The connectors' side of a refresh with nobody at a terminal: messages are kept, and there is no clipboard, browser
    or download to wait for."""
    def __init__(self, say, step=None):
        self.say, self.step = say, step or say   # step: what a longer job is doing now (cli/analyse.py)

    def copy(self, text):
        return False

    def open_url(self, url):
        return False

    def wait_for_file(self, folder, pattern, after, timeout):
        return None


class Job:
    """start(done) runs work(host) in a thread (or other work given to it: an import); state() is what the page shows of it."""
    def __init__(self, work, log):
        self.work, self.log = work, log
        self._guard = threading.Lock()
        self._state = dict(running=False, started=None, lines=[], result=None, error=None, kind='refresh')

    def _say(self, line):
        with self._guard:
            if str(line).strip():
                self._state['lines'] = [*self._state['lines'], str(line).strip()][-KEEP:]

    def state(self):
        with self._guard:
            s = dict(self._state)
        return dict(s, seconds=round(time.monotonic() - s.pop('started')) if s['running'] else None)

    def start(self, done, work=None, kind='refresh'):
        with self._guard:
            self._state = dict(running=True, started=time.monotonic(), lines=[], result=None, error=None, kind=kind)
        threading.Thread(target=self._run, args=(done, work or self.work), daemon=True, name='refresh').start()

    def _run(self, done, work):
        result, error = None, None
        try:
            result = work(Host(self._say))
        except ToolkitError as e:
            error = e.as_dict()
        except Exception as e:   # noqa: BLE001 - a bug: told to the page, and logged with its type
            self.log(f'{self._state["kind"].capitalize()} failed: {type(e).__name__}: {e}')
            error = dict(code='internal', error=f'Something went wrong ({type(e).__name__}: {e}). What had come in by then is kept.')
        finally:
            done()   # before it says it has finished, so that a change right after it isn't told to wait
            with self._guard:
                self._state.update(running=False, result=result, error=error)
