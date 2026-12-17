"""HTTPS for the API connectors: credentials stay with the host they were meant for.

urllib's default redirect handling copies every header to wherever a redirect points, Authorization included, even
to another host or plain http. A redirect from a file download to a CDN would then carry the access token, and one
from a token endpoint the API key itself. open() follows redirects like urlopen, but drops Authorization when the
host changes or the scheme is no longer https.
"""
import http.client
import urllib.parse
import urllib.request

# a connection that drops or stalls, whenever it does: urllib wraps only some of these in URLError (itself an OSError)
FAILURES = (OSError, http.client.HTTPException)


class _KeepCredentials(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        new = super().redirect_request(req, fp, code, msg, headers, newurl)
        if new is not None and not same_origin(req.full_url, new.full_url):
            new.remove_header('Authorization')
        return new


def same_origin(old, new):
    """True if new keeps old's host and port, over https."""
    a, b = urllib.parse.urlsplit(old), urllib.parse.urlsplit(new)
    return b.scheme == 'https' and (a.hostname, a.port) == (b.hostname, b.port)


_OPENER = urllib.request.build_opener(_KeepCredentials)


def open(req, timeout=60):   # noqa: A001 (urlopen's name, for callers)
    return _OPENER.open(req, timeout=timeout)
