"""The services tl can fetch from, for the dashboard's Connections tile under tl serve (ADR 0094): what is connected, and
connecting, testing and disconnecting one. A key or secret goes from the request straight to the keychain, as with tl connect:
never into a file, a log, a reply or the change log. Handed to the server by cli/serve.py; no assistant tool reaches it."""
import threading
import time

from trainingload import connectors
from trainingload.athlete import config
from trainingload.cli.oauth import Catcher
from trainingload.connectors import google_calendar
from trainingload.ingestion import service
from trainingload.ops import personal_calendar
from trainingload.platform import changelog, secrets
from trainingload.platform.errors import DataError, ToolkitError

APPROVE_S = 300   # how long an approval in the browser may take
NOTES = {'strava': 'Strava lets only subscribers create an API app. Without a subscription, use a Strava export instead.'}


def _form(con):
    """What connecting asks for: 'key' (one API key), 'app' (an app's ID and secret, then approval in the browser) or None."""
    return 'key' if getattr(con, 'CONNECT_KEY', False) else 'app' if hasattr(con, 'connect_url') else None


def _text(q, name):
    v = q.get(name)
    if not isinstance(v, str) or not v.strip() or len(v) > 2000:
        raise DataError(f'{name}: nothing was entered; nothing saved.')
    return v.strip()


class Attempt:
    """One approval under way: the browser is at the service, and a one-shot server here waits for it to come back."""
    def __init__(self, con, client_id, client_secret, hold, approve_s=APPROVE_S):
        self.key, self.stage, self.error, self.calendars = con.KEY, 'waiting', None, None
        self._con, self._app, self._hold, self._time = con, (client_id, client_secret), hold, approve_s
        self._state, self._catch, self._stopped = con.new_state(), Catcher(con.REDIRECT_PATH), False
        self.url = con.connect_url(client_id, self._catch.redirect_uri, self._state)
        threading.Thread(target=self._run, daemon=True, name='connect').start()

    def stop(self):
        self._stopped = True
        self._catch.stop()

    def _run(self):
        try:
            with self._catch as c:
                got = c.wait(self._time)
            if self._stopped:
                self.stage = 'stopped'
                return
            self.stage = 'finishing'
            with self._hold:   # not while a refresh reads the credentials
                self._finish(got)
            self.stage = 'done'
        except ToolkitError as e:
            self.error, self.stage = secrets.redacted(str(e), *self._app), 'failed'
        except Exception as e:   # noqa: BLE001 - a bug: only its type is told, as its text could hold a secret
            self.error, self.stage = f'Something went wrong ({type(e).__name__}); nothing more was done.', 'failed'
        finally:
            self._app = ('', '')

    def _finish(self, got):
        name = self._con.NAME
        if not got:
            raise ToolkitError('No approval arrived in time; nothing saved.')
        if got.get('state') != self._state:
            raise ToolkitError("The approval didn't match this request; nothing saved.")
        if 'code' not in got:
            raise ToolkitError(f"{name} access wasn't approved; nothing saved.")
        self._con.finish_connect(*self._app, got['code'], got.get('scope', ''), self._catch.redirect_uri, self._state)
        if self.key == google_calendar.KEY:
            try:
                self.calendars = [dict(id=c['id'], name=c['name']) for c in self._con.calendars()]
            except ToolkitError:   # connected all the same: it reads the main calendar
                self.calendars = []


class Connections:
    """run(name, q, hold): one request from the page. hold: the lock that changes and refreshes take."""
    def __init__(self, paths):
        self.paths, self.attempt = paths, None

    def run(self, name, q, hold):
        if name == 'list':
            return self.listing()
        if name == 'state':
            return self.state()
        if name == 'stop':
            self._stop()
            return self.state()
        actions = {'key': self.key, 'app': self.app, 'test': self.test, 'disconnect': self.disconnect, 'calendars': self.calendars}
        if name not in actions:
            raise ToolkitError(f'No operation connections/{name}.', code='not_found')
        if not hold.acquire(blocking=False):
            raise ToolkitError('A refresh or a change is running; try again when it has finished.', code='busy')
        try:
            return actions[name](q, hold) if name == 'app' else actions[name](q)
        except ToolkitError as e:
            hide = [q.get(k) for k in ('key', 'client_id', 'client_secret')]
            e.args = tuple(secrets.redacted(a, *hide) if isinstance(a, str) else a for a in e.args)
            e.details = [secrets.redacted(str(x), *hide) for x in e.details]
            raise
        finally:
            hold.release()

    def _con(self, q):
        con = connectors.get(str(q.get('service') or ''))
        if not _form(con):
            raise DataError(f'{con.NAME} needs no connecting.')
        return con

    def _stop(self):
        if self.attempt and self.attempt.stage == 'waiting':
            self.attempt.stop()

    def _settings(self):
        return config.load_optional(self.paths).get('connectors') or {}

    def _one(self, con, settings, pulled):
        ready = con.ready()[0] if hasattr(con, 'ready') else bool(con.has_key())
        expires, note = getattr(con, 'expires_on', lambda: None)(), con.attention() if hasattr(con, 'attention') else None
        out = dict(key=con.KEY, name=con.NAME, connected=ready, asks=_form(con), terms=con.TERMS, last=pulled.get(con.KEY),
                   note=NOTES.get(con.KEY, ''), expires=str(expires) if ready and expires else None,
                   attention=note[1] if ready and note else None)
        if out['asks'] == 'key':
            out.update(page=con.KEY_PAGE, days=list(con.EXPIRY_CHOICES))
        else:
            out.update(page=con.APP_SETTINGS, steps=' '.join(s.strip() for s in con.STEPS), approve=con.APPROVE)
        order = settings.get('refresh') or connectors.DEFAULT_REFRESH
        if con.KEY not in order:
            out['unused'] = 'Refresh leaves it out: config.json → connectors.refresh doesn’t name it.'
        elif (settings.get(con.KEY) or {}).get('method') == 'browser':
            out['unused'] = 'The key isn’t used: config.json → connectors.garmin.method is "browser".'
        return out

    def listing(self):
        settings, pulled = self._settings(), service.last_pulls(self.paths)
        return dict(services=[self._one(c, settings, pulled) for c in connectors.CONNECTORS.values() if _form(c)],
                    keeps=secrets.keeps())

    def state(self):
        a = self.attempt
        return dict(service=a.key, stage=a.stage, error=a.error, calendars=a.calendars) if a else dict(stage=None)

    def key(self, q):
        con, days = self._con(q), q.get('days') or None
        if _form(con) != 'key':
            raise DataError(f'{con.NAME} is connected with an app, not a key.')
        if days is not None and (isinstance(days, bool) or days not in con.EXPIRY_CHOICES):
            raise DataError(f"days: one of {', '.join(map(str, con.EXPIRY_CHOICES))}, or nothing")
        con.connect_key(_text(q, 'key'), days)   # checks it with the service first
        return dict(connected=con.KEY)

    def app(self, q, hold):
        con = self._con(q)
        if _form(con) != 'app':
            raise DataError(f'{con.NAME} is connected with a key, not an app.')
        client_id, client_secret = _text(q, 'client_id'), _text(q, 'client_secret')
        con.check_client(client_id, client_secret)
        self._stop()
        self.attempt = Attempt(con, client_id, client_secret, hold)
        return dict(self.state(), url=self.attempt.url)

    def test(self, q):
        con, began = self._con(q), time.monotonic()
        con.access_token()   # signs in with what is stored; the token is dropped
        return dict(works=con.KEY, seconds=round(time.monotonic() - began, 1))

    def disconnect(self, q):
        con = self._con(q)
        self._stop()
        con.disconnect()
        return dict(disconnected=con.KEY, page=getattr(con, 'KEY_PAGE', None) or con.APP_SETTINGS)

    def calendars(self, q):
        """Which of the account's calendars to read, chosen just after connecting."""
        have = {c['id']: c['name'] for c in google_calendar.calendars()}
        ids = [i for i in q.get('ids') or [] if isinstance(i, str) and i in have] if isinstance(q.get('ids'), list) else []
        if not ids:
            raise DataError('Choose at least one calendar.')
        with changelog.via('web'):
            personal_calendar.set_calendars(self.paths, ids, [have[i] for i in ids], apply=True)
        return dict(reads=[have[i] for i in ids])
