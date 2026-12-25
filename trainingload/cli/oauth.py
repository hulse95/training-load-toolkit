"""Catch an OAuth redirect on this machine: a one-shot web server on 127.0.0.1 that a service's approval page sends
the browser back to (tl connect). It answers one request on its path, then stops. Nothing is stored."""
import http.server, threading, urllib.parse

PAGE = ('<!doctype html><meta charset="utf-8"><title>Training load toolkit</title>'
        '<body style="font:16px system-ui;margin:3em">{}</body>')


class Catcher:
    """with Catcher('/strava') as c: open a page that redirects to c.redirect_uri; c.wait(300) -> query dict."""

    def __init__(self, path):
        self.path, self.result, self._done = path, None, threading.Event()
        catcher = self

        class Handler(http.server.BaseHTTPRequestHandler):
            def do_GET(self):
                u = urllib.parse.urlparse(self.path)
                if u.path != (catcher.path or '/'):
                    self.send_error(404)
                    return
                catcher.result = {k: v[0] for k, v in urllib.parse.parse_qs(u.query).items()}
                ok = 'code' in catcher.result
                self.send_response(200)
                self.send_header('Content-Type', 'text/html; charset=utf-8')
                self.end_headers()
                self.wfile.write(PAGE.format('Done: you can close this tab and go back.' if ok else
                                             'Access was not approved. Go back and try again.').encode())
                catcher._done.set()

            def log_message(self, *args):   # quiet: the CLI says what matters
                pass

        self.server = http.server.HTTPServer(('127.0.0.1', 0), Handler)
        self.redirect_uri = f'http://127.0.0.1:{self.server.server_port}{path}'

    def __enter__(self):
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        return self

    def wait(self, timeout):
        """The redirect's query parameters (code, state, scope, or error), or None on timeout."""
        self._done.wait(timeout)
        return self.result

    def stop(self):
        """End the wait with nothing."""
        self._done.set()

    def __exit__(self, *exc):
        self.server.shutdown()
        self.server.server_close()
