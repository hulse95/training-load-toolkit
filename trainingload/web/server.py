"""A local HTTP server for the dashboard and its operations (ADR 0028). Standard library only.

  GET  /?t=<token>      the dashboard (dashboard.html, read on each request), with this server's token in the page:
                        only for the link tl serve opens, so another account on the computer can't read either
  GET  /api/health      {"ok": true}
  POST /api/<operation> JSON in (with "apply": true to write, and "expect": the preview's "preview" key, so only what
                        was previewed is written), {"ok": true, "result": ...} or
                        {"ok": false, "error": ..., "details": [...]} out
  POST /api/fit/...     the FIT tools on a file the page sends (web/fit.py): nothing is written, the browser saves
  POST /api/refresh     starts fetching and analysing new data in the background (ADR 0078), or joins one that runs;
       /api/refresh/state what it has said so far, and its result once it has finished
  POST /api/import/file, /api/import   files to bring in, picked on the page (web/incoming.py, ADR 0105)
  POST /api/layout      how the athlete arranged the tiles (ADR 0085), saved as they do it; with "done": true the
                        dashboard file is drawn again with it
  POST /api/connections/list, /state, /key, /app, /stop, /test, /disconnect, /calendars: the services to fetch from (ADR 0094);
                        a key goes to the keychain and is in no reply, log or file
  POST /api/progress    how long the change being written has taken, and what it is doing now
  POST /api/pending     the changes proposed elsewhere (an assistant, tl) and waiting for a yes (ADR 0034);
       /api/pending/apply {"id": ...} writes one if its preview still holds, /api/pending/discard {"id": ...} drops it

It listens on 127.0.0.1 only. Requests must name this server as their Host (a page elsewhere can't reach it through
DNS rebinding), and every POST must carry the token the page was served with, as an X-TL-Token header (a page on
another site can't read the token or set the header). One change runs at a time; after a change is written,
`on_change(result)` runs what it needs (a new analysis, or the dashboard) before the reply, so a reload shows it; if
that fails, the reply still says the change is saved (ops.follow_up).
Nothing here prints: messages go to `log`.
"""
import json
import os
import secrets
import threading
import time
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from trainingload.platform import changelog, clock
from trainingload.platform.errors import ToolkitError
from trainingload.ops import activities, commands, follow_up, lab_report, layout, pending, personal_calendar, queries, undo as op_undo
from trainingload.web import fit, incoming, refresh

MAX_BODY = 64 * 1024
IDLE_S = 20   # a connection that sends nothing for this long is closed
# What the page may do (ADR 0042): only its own script (marked with a nonce made for each reply) and this server. Were
# text from a service ever to reach the page as HTML, it could neither run nor send anything out.
CSP = ("default-src 'none'; script-src 'nonce-{nonce}'; style-src 'unsafe-inline'; img-src 'self' data:; "
       "connect-src 'self'; base-uri 'none'; form-action 'none'; frame-ancestors 'none'")



def _no_constant(name):
    """NaN, Infinity and -Infinity are not JSON: Python reads them, and a number check passes them through."""
    raise ValueError(f'{name} is not a JSON number')

def _same(given, token):
    """Compare in constant time; as bytes, because compare_digest refuses text that isn't ASCII."""
    return secrets.compare_digest(given.encode('utf-8', 'surrogateescape'), token.encode())


class App:
    def __init__(self, paths, on_change, log=lambda msg: None, today=None, on_refresh=None, connections=None, on_import=None, import_folder=None, on_open=None):
        self.paths, self.on_change, self.log, self.today = paths, on_change, log, today
        self.job = refresh.Job(on_refresh, log) if on_refresh else None
        self.on_import, self.incoming = on_import, incoming.Incoming(import_folder) if on_import else None   # (paths, host) -> result
        self.on_open, self.opening = on_open, threading.Lock()   # (host): brings the dashboard to today before it is shown
        self.connections = connections   # cli/connections.py: this layer may not know the connectors
        self.token = secrets.token_urlsafe(24)
        self.busy = threading.Lock()
        self.doing = None   # (when the change being written began, what it is doing now), for the page to show
        self.fit_busy = threading.Lock()   # the FIT tools change nothing here, but one file at a time keeps memory down

    def url(self, port):
        """The link that opens the dashboard: the token is in it (the page is served to nobody without it)."""
        return f'http://127.0.0.1:{port}/?t={self.token}'

    def page(self, nonce):
        path = self.paths.dashboard_copy
        if not os.path.exists(path):
            return None
        with open(path, encoding='utf-8') as f:
            html = f.read()
        tag = f'<script>window.TL = {json.dumps(dict(token=self.token, layout=layout.read(self.paths)))};</script>'
        # data in the page has every < escaped (dashboard/build.py), so each <script> is one of its own
        return html.replace('</head>', tag + '</head>', 1).replace('<script>', f'<script nonce="{nonce}">')

    def opened(self):
        """The page is asked for: bring it to today first (ADR 0106). While a change or refresh runs it is shown as it is, and
        a failure is only logged: yesterday's page is better than none. A second request waits for the first one's work."""
        if self.on_open is None:
            return
        with self.opening:
            if not self.busy.acquire(blocking=False):
                return
            try:
                self.on_open(self.host())
            except Exception as e:   # noqa: BLE001 - told in the log; the page offers to try again
                self.log(f'Today could not be analysed: {e if isinstance(e, ToolkitError) else f"{type(e).__name__}: {e}"}')
            finally:
                self.busy.release()

    def _layout(self, q):
        """Also while a change or refresh runs: only the file's own redraw waits, for whatever draws it next."""
        r = layout.save(self.paths, q.get('layout'))
        if q.get('done') is True and self.busy.acquire(blocking=False):
            try:
                r = follow_up(r, self.on_change)
            finally:
                self.busy.release()
        return r

    def _pending(self, name, q):
        store, cid = pending.Pending(self.paths), str(q.get('id') or '')
        if name == 'pending/discard':
            store.discard(cid)
            return dict(discarded=cid, applied=None)
        if name == 'pending/apply':
            return store.apply(cid, self.today)
        raise ToolkitError(f'No operation {name!r}.', code='not_found')

    def _change(self, name, q):
        expect, q = q.get('expect'), {k: v for k, v in q.items() if k != 'expect'}
        if q.get('apply') is True and not expect:   # only what the page showed is written: a preview's key, or nothing
            raise ToolkitError('Preview the change first: apply writes the preview shown, sent back as "expect".',
                               code='needs_approval')
        if q.get('apply') is True:
            r = pending.apply_previewed(self.paths, name, q, lambda now: pending.preview_key(now) == expect, self.today)
        else:
            r = commands.call(self.paths, name, q, self.today)
        return r if r['applied'] else dict(r, preview=pending.preview_key(r))

    def run(self, name, q):
        """(HTTP status, reply) of one request; a bug is a reply too, so the page can say what happened."""
        if not isinstance(q, dict):
            return 400, dict(ok=False, code='invalid_data', error='Expected a JSON object.')
        try:
            return self._run(name, q)
        except Exception as e:   # noqa: BLE001 - a bug: told to the page, and logged with its type
            self.log(f'{name} failed: {type(e).__name__}: {e}')
            return 500, dict(ok=False, code='internal', error=f'Something went wrong in tl serve ({type(e).__name__}: {e}). '
                                                             'tl changes shows whether anything was written.')

    def _fit(self, name, q):
        if not self.fit_busy.acquire(blocking=False):
            return 409, dict(ok=False, code='busy', error='Another file is still being worked on; try again when it has finished.')
        try:
            return 200, dict(ok=True, result=fit.run(name, q))
        except ToolkitError as e:
            return 200, dict(ok=False, **e.as_dict())
        finally:
            self.fit_busy.release()

    def _connect(self, name, q):
        """The services to fetch from. Whatever goes wrong, nothing that was sent is repeated: it may be a key."""
        try:
            if self.connections is None:
                raise ToolkitError('Connecting is not available here: run tl connect.', code='not_found')
            return 200, dict(ok=True, result=self.connections.run(name, q, self.busy))
        except ToolkitError as e:
            return 200, dict(ok=False, **e.as_dict())
        except Exception as e:   # noqa: BLE001 - a bug: its type only, as its text could hold a key
            self.log(f'connections/{name} failed: {type(e).__name__}')
            return 500, dict(ok=False, code='internal', error=f'Something went wrong in tl serve ({type(e).__name__}).')

    def _report(self, q):
        """A lab's report read into a form (ADR 0097), one at a time. Nothing is written, and the log never says what it held."""
        if not self.fit_busy.acquire(blocking=False):
            return 200, dict(ok=False, code='busy', error='Another file is still being read; try again in a moment.')
        try:
            return 200, dict(ok=True, result=lab_report.read(fit.taken(q)))
        except ToolkitError as e:
            return 200, dict(ok=False, **e.as_dict())
        except Exception as e:   # noqa: BLE001 - an odd file: the form can still be filled in by hand
            self.log(f'lab/read failed: {type(e).__name__}')
            return 500, dict(ok=False, code='internal', error=f"The report couldn't be read ({type(e).__name__}). Fill in the results by hand instead.")
        finally:
            self.fit_busy.release()

    def host(self):
        """The host for what runs after a change: its messages go to the log, its steps to the page (progress)."""
        return refresh.Host(self.log, self._step)

    def _step(self, text):
        if self.doing:
            self.doing = (self.doing[0], text)

    def _progress(self):
        doing = self.doing   # one read: the change may finish meanwhile
        return dict(running=bool(doing), seconds=round(time.monotonic() - doing[0]) if doing else None, step=doing[1] if doing else None)

    def _refresh(self):
        """Start a refresh, or join the one running. It holds `busy` until it has finished: no change is written meanwhile."""
        if self.job is None:
            raise ToolkitError('Refreshing is not available here: run tl refresh.', code='not_found')
        if not self.job.state()['running']:
            if not self.busy.acquire(blocking=False):
                raise ToolkitError('A change is still being written; try again when it has finished.', code='busy')
            self.job.start(self.busy.release)
        return self.job.state()

    def receive(self, name, size, stream, modified):
        """(HTTP status, reply, whether the body was read) for one file sent to be brought in."""
        try:
            if self.incoming is None:
                raise ToolkitError('Importing is not available here: run tl ingest.', code='not_found')
            self.incoming.check(name, size)
        except ToolkitError as e:
            left = size if 0 < size <= incoming.MAX_FILE else 0
            while left and (data := stream.read(min(left, 1 << 20))):   # read past it, so that the page hears why
                left -= len(data)
            return 200, dict(ok=False, **e.as_dict()), not left
        except OSError as e:
            return 500, dict(ok=False, code='internal', error=f'{name} could not be saved ({e.strerror or e}).'), False
        try:
            return 200, dict(ok=True, result=dict(id=self.incoming.take(name, size, stream, modified), name=name)), True
        except OSError as e:
            self.log(f'import/file failed: {type(e).__name__}')
            return 500, dict(ok=False, code='internal', error=f'{name} could not be saved ({e.strerror or e}).'), False

    def _import(self, q):
        """Read the files sent, in the background. It holds `busy` as a refresh does, and shares its state."""
        if self.incoming is None or self.job is None:
            raise ToolkitError('Importing is not available here: run tl ingest.', code='not_found')
        paths = self.incoming.claim(q.get('files'))
        if not self.busy.acquire(blocking=False):
            self.incoming.give_back(paths)
            what = 'A refresh' if self.job.state()['running'] else 'A change'
            raise ToolkitError(f'{what} is still running; try again when it has finished.', code='busy')

        def done():
            self.incoming.drop(paths)
            self.busy.release()
        self.job.start(done, lambda host: self.on_import(paths, host), 'import')
        return self.job.state()

    def _run(self, name, q):
        if name == 'import':
            try:
                return 200, dict(ok=True, result=self._import(q))
            except ToolkitError as e:
                return 200, dict(ok=False, **e.as_dict())
        if name == 'refresh' or (name == 'refresh/state' and self.job):
            try:
                return 200, dict(ok=True, result=self._refresh() if name == 'refresh' else self.job.state())
            except ToolkitError as e:
                return 200, dict(ok=False, **e.as_dict())
        if name.startswith('connections/'):
            return self._connect(name[len('connections/'):], q)
        if name == 'progress':
            return 200, dict(ok=True, result=self._progress())
        if name == 'lab/read':
            return self._report(q)
        if name in fit.OPS:
            return self._fit(name, q)
        if name == 'layout':
            try:
                return 200, dict(ok=True, result=self._layout(q))
            except ToolkitError as e:
                return 200, dict(ok=False, **e.as_dict())
        if name in READS or name in ASKS:   # what a form or list needs to show; writes nothing
            try:
                return 200, dict(ok=True, result=READS[name](self.paths, self.today) if name in READS
                                 else ASKS[name](self.paths, q, self.today))
            except ToolkitError as e:
                return 200, dict(ok=False, **e.as_dict())
        if not self.busy.acquire(blocking=False):
            what = 'A refresh is' if self.job and self.job.state()['running'] else 'Another change is still'
            return 409, dict(ok=False, code='busy', error=f'{what} running; try again when it has finished.')
        self.doing = (time.monotonic(), None)
        try:
            with changelog.via('web'):
                r = self._pending(name, q) if name.startswith('pending/') else self._change(name, q)
            if r.get('applied') and r['follow_up']:
                self.log(f"{r['summary']} Running: {', '.join(r['follow_up'])}.")
                r = follow_up(r, self.on_change)
                if r.get('follow_up_error'):
                    self.log(r['warnings'][0])
            return 200, dict(ok=True, result=r)
        except ToolkitError as e:
            return 200, dict(ok=False, **e.as_dict())
        finally:
            self.doing = None
            self.busy.release()


READS = {'info/calendar': lambda paths, today: personal_calendar.listing(paths, today or clock.today(paths)),
         'info/left-out': lambda paths, today: dict(left_out=activities.left_out(paths)),
         'pending': lambda paths, today: dict(pending=pending.Pending(paths).list(), applied=None),
         'info/events': lambda paths, today: queries.events(paths),
         'info/strength': queries.strength, 'info/exercises': lambda paths, today: queries.strength(paths, today, every=True), 'info/plan-settings': queries.plan_settings,
         'info/workouts': queries.workouts, 'info/exports': queries.exports, 'info/undo': lambda paths, today: dict(changes=op_undo.recent(paths))}


def _intervals(paths, q, today):
    uid, day, slot = q.get('activity'), q.get('date'), q.get('slot') or 1
    if not isinstance(uid, str) or not isinstance(day, str) or not isinstance(slot, int):
        raise ToolkitError('activity: an id; date: YYYY-MM-DD; slot: a whole number', code='invalid_data')
    return queries.intervals(paths, uid, day, slot, today)


ASKS = {'info/intervals': _intervals}   # reads that need to know of what


def handler(app, port):
    hosts = {f'127.0.0.1:{port}', f'localhost:{port}'}
    origins = {f'http://{h}' for h in hosts}

    class Handler(BaseHTTPRequestHandler):
        server_version, sys_version = 'tl', ''
        timeout = IDLE_S

        def log_message(self, fmt, *args):
            pass   # quiet: each change is logged by App.run

        def _send(self, code, body, ctype='application/json', nonce=''):
            data = body if isinstance(body, bytes) else (json.dumps(body, default=str) if ctype == 'application/json'
                                                         else body).encode('utf-8')
            self.send_response(code)
            self.send_header('Content-Type', ctype + '; charset=utf-8')
            self.send_header('Content-Length', str(len(data)))
            self.send_header('Cache-Control', 'no-store')
            self.send_header('X-Content-Type-Options', 'nosniff')
            self.send_header('Referrer-Policy', 'no-referrer')
            self.send_header('Content-Security-Policy', CSP.format(nonce=nonce) if nonce else "default-src 'none'")
            self.send_header('X-Frame-Options', 'DENY')
            self.end_headers()
            self.wfile.write(data)

        def _allowed(self):
            if self.headers.get('Host') not in hosts:
                self._send(421, dict(ok=False, error='Wrong host.'))
                return False
            origin = self.headers.get('Origin')
            if origin and origin not in origins:
                self._send(403, dict(ok=False, error='Wrong origin.'))
                return False
            return True

        def do_GET(self):
            if not self._allowed():
                return
            url = urllib.parse.urlsplit(self.path)
            if url.path in ('/', '/index.html'):
                given = (urllib.parse.parse_qs(url.query).get('t') or [''])[0]
                if not _same(given, app.token):
                    return self._send(403, 'Open the link tl serve printed (it carries this session\'s key).',
                                      'text/plain')
                app.opened()
                nonce = secrets.token_urlsafe(16)
                html = app.page(nonce)
                if html is None:
                    return self._send(404, 'No dashboard yet: run tl analyse first.', 'text/plain')
                return self._send(200, html, 'text/html', nonce)
            if self.path == '/api/health':
                return self._send(200, dict(ok=True))
            self._send(404, dict(ok=False, error='Not found.'))

        def do_POST(self):
            if not self._allowed():
                return
            if not _same(self.headers.get('X-TL-Token', ''), app.token):
                return self._send(403, dict(ok=False, error='Missing or wrong token: reload the page.'))
            if not self.path.startswith('/api/'):
                return self._send(404, dict(ok=False, error='Not found.'))
            file = self.path == '/api/import/file'
            expected = 'application/octet-stream' if file else 'application/json'
            if (self.headers.get('Content-Type') or '').split(';')[0].strip() != expected:
                return self._send(415, dict(ok=False, error=f'Expected {expected}.'))
            try:
                n = int(self.headers.get('Content-Length') or 0)
            except ValueError:
                n = -1
            if n < 0:
                return self._send(400, dict(ok=False, error='Bad Content-Length.'))
            if file:
                return self._receive(n)
            if n > (fit.MAX_BODY if self.path[len('/api/'):] in (*fit.OPS, 'lab/read', 'events.route_add') else MAX_BODY):
                return self._send(413, dict(ok=False, error='Too large.'))
            try:
                q = json.loads(self.rfile.read(n) or b'{}', parse_constant=_no_constant)
            except (ValueError, RecursionError):   # RecursionError: nested thousands deep
                return self._send(400, dict(ok=False, error='Not valid JSON.'))
            code, body = app.run(self.path[len('/api/'):], q)
            self._send(code, body)

        def _receive(self, n):
            try:
                modified = int(self.headers.get('X-TL-Modified') or 0) / 1000
            except ValueError:
                modified = None
            code, body, read = app.receive(incoming.clean_name(self.headers.get('X-TL-File')), n, self.rfile, modified)
            if not read:   # what is left of the body must not be taken for the next request
                self.close_connection = True
            self._send(code, body)

    return Handler


def make_server(app, port=0):
    """A server on 127.0.0.1 (port 0: a free one). Returns (server, the port it got)."""
    srv = ThreadingHTTPServer(('127.0.0.1', port), None)
    port = srv.server_address[1]
    srv.RequestHandlerClass = handler(app, port)
    srv.daemon_threads = True
    return srv, port
