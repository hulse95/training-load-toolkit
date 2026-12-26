"""Google Calendar, read only (ADR 0076).

Set up once with `tl connect google-calendar` in your own terminal: you make a Google app of your own in Personal mode
(only the account that made it can use it, so Google asks for no review and the access doesn't lapse after a week), give
its client ID and secret, and approve two read-only permissions: the list of your calendars, and their events.

A pull fetches the events of the calendars chosen, from today to `days_ahead`, whole each time. Only an event's IDs, times,
title, whether it is marked free, its kind and your own answer to it are asked for: Google never sends its guests,
description or place. Left out: cancelled events, ones you declined, birthdays and working locations.

It brings no training data, so nothing is ingested: the events go to athlete/personal_calendar.py (Pulled.calendar), for
the athlete to choose from.

Credentials (client ID, secret, refresh token) live only in the OS keychain (platform.secrets).

Settings (config.json -> connectors.google-calendar, optional)
  calendars    the IDs of the calendars to read (chosen in tl connect, or tl calendar use; default your main one)
  days_ahead   how far ahead (default 183, at most 400)
"""
import base64, hashlib, json, secrets as rnd, urllib.error, urllib.parse, urllib.request
from datetime import datetime, timedelta, timezone

from trainingload.connectors import net
from trainingload.connectors.base import Pulled
from trainingload.domain import calendar_events as ce, schema
from trainingload.platform import clock, secrets
from trainingload.platform.errors import DataError

KEY = 'google-calendar'
NAME = 'Google Calendar'
KIND = 'api'
CLOUD = False
TERMS = ("Google's API terms (User Data Policy) let your own app read your own calendar. What it reads stays on this computer; an "
         'event you choose is then in your plan, which an assistant connected with tl mcp can read.')
SUMMARY = "your own calendar's events, to choose which matter for training (tl connect google-calendar once; not yet tried with a real account)"
API = 'https://www.googleapis.com/calendar/v3'
AUTHORIZE = 'https://accounts.google.com/o/oauth2/v2/auth'
TOKEN = 'https://oauth2.googleapis.com/token'   # nosec B105: an address, not a password
REVOKE = 'https://oauth2.googleapis.com/revoke'
APP_SETTINGS = 'https://console.cloud.google.com/auth/overview/personal?apis=ws&clientType=desktop'
ENABLE_API = 'https://console.cloud.google.com/flows/enableapi?apiid=calendar-json.googleapis.com'
SCOPES = ('https://www.googleapis.com/auth/calendar.calendarlist.readonly', 'https://www.googleapis.com/auth/calendar.events.readonly')
REDIRECT_PATH = ''      # Google's form for a desktop app: http://127.0.0.1:port
STEPS = ('In the Google page that opens, sign in with the account whose calendar it is, make a new project in',
         '   Personal mode, and create a client of the type Desktop app. It then shows a Client ID and Client Secret.')
APPROVE = 'Approve access in the browser tab that opens (leave both calendar permissions ticked).'
ACCOUNTS = ('client_id', 'client_secret', 'refresh_token')
FIELDS = ('nextPageToken,items(id,iCalUID,recurringEventId,originalStartTime,status,summary,start,end,transparency,eventType,'
          'attendees(self,responseStatus))')
SKIP_KINDS = ('birthday', 'workingLocation')
DAYS_AHEAD, MOST_DAYS, MOST_PAGES = 183, 400, 40
TITLE = 160
_verifiers: dict[str, str] = {}   # state -> PKCE verifier, while an approval is under way


def http_json(method, url, data=None, token=None):
    """Parsed JSON. Raises urllib.error.HTTPError for an error status, one of net.FAILURES when the connection fails.
    Tests replace this function."""
    body = urllib.parse.urlencode(data).encode() if data is not None else None
    req = urllib.request.Request(url, data=body, method=method)
    if token:
        req.add_header('Authorization', f'Bearer {token}')
    with net.open(req, timeout=60) as r:
        return json.loads(r.read().decode() or 'null')


def _reason(e):
    """(Google's word for an error, e.g. accessNotConfigured; its reply is closed)."""
    try:
        err = json.loads(e.read().decode() or 'null').get('error')
        if isinstance(err, dict):
            found = [x.get('reason') for x in (err.get('errors') or []) + (err.get('details') or []) if isinstance(x, dict)]
            return next((str(r) for r in found if r), str(err.get('status') or ''))
        return str(err or '')
    except (ValueError, AttributeError, OSError):
        return ''
    finally:
        e.close()


def _unreachable(e):
    return DataError(f'Could not reach Google: {getattr(e, "reason", None) or e or type(e).__name__}', code='unreachable')


# ---------------------------------------------------------------- connecting (tl connect google-calendar)
def ready():
    if all(secrets.get(KEY, a) for a in ACCOUNTS):
        return True, ''
    return False, 'Google Calendar is not connected yet: run `tl connect google-calendar` in your own terminal (once).'


def check_client(client_id, client_secret):
    if not client_id.endswith('.apps.googleusercontent.com') or not client_secret:
        raise DataError("That doesn't look like a Google client ID (it ends in .apps.googleusercontent.com) and secret; nothing saved.")


def new_state():
    state = rnd.token_urlsafe(24)
    _verifiers[state] = rnd.token_urlsafe(64)
    return state


def connect_url(client_id, redirect_uri, state):
    challenge = base64.urlsafe_b64encode(hashlib.sha256(_verifiers[state].encode()).digest()).decode().rstrip('=')
    q = dict(client_id=client_id, redirect_uri=redirect_uri, response_type='code', scope=' '.join(SCOPES), state=state,
             code_challenge=challenge, code_challenge_method='S256', access_type='offline', prompt='consent')
    return f'{AUTHORIZE}?{urllib.parse.urlencode(q)}'


def finish_connect(client_id, client_secret, code, granted_scope='', redirect_uri='', state=''):
    """Exchange the approval code for tokens and keep them (and the app's ID and secret) in the keychain."""
    try:
        tok = http_json('POST', TOKEN, dict(client_id=client_id, client_secret=client_secret, code=code, redirect_uri=redirect_uri,
                                            grant_type='authorization_code', code_verifier=_verifiers.pop(state, '')))
    except urllib.error.HTTPError as e:
        raise DataError(f'Google refused the approval ({e.code} {_reason(e)}): check the client ID and secret, and that the client is a Desktop app.')
    except net.FAILURES as e:
        raise _unreachable(e)
    given = str((tok or {}).get('scope') or granted_scope).split()
    if [s for s in SCOPES if s not in given]:
        raise DataError('Access was approved without both calendar permissions, so nothing is saved: run `tl connect google-calendar` '
                        'again and leave both ticked.')
    if not tok.get('refresh_token'):
        raise DataError('Google gave no lasting access; try `tl connect google-calendar` again.')
    for a, v in (('client_id', client_id), ('client_secret', client_secret), ('refresh_token', tok['refresh_token'])):
        secrets.put(KEY, a, v)


def disconnect():
    """Tell Google to end the access, then forget it (forgotten even if Google can't be reached)."""
    ref = secrets.get(KEY, 'refresh_token')
    try:
        if ref:
            http_json('POST', REVOKE, dict(token=ref))
    except urllib.error.HTTPError as e:
        e.close()
    except (ValueError, *net.FAILURES):
        pass
    finally:
        for a in ACCOUNTS:
            secrets.delete(KEY, a)


def access_token():
    ok, why = ready()
    if not ok:
        raise DataError(why, code='needs_connect')
    cid, sec, ref = (secrets.get(KEY, a) for a in ACCOUNTS)
    try:
        return http_json('POST', TOKEN, dict(client_id=cid, client_secret=sec, refresh_token=ref, grant_type='refresh_token'))['access_token']
    except urllib.error.HTTPError as e:
        why = _reason(e)
        if e.code in (400, 401):
            raise DataError(f'Google refused the saved access ({why or e.code}: ended, or the app was deleted): run '
                            '`tl connect google-calendar` again.', code='needs_connect')
        raise DataError(f'Google sign-in failed ({e.code}); try again later.')
    except net.FAILURES as e:
        raise _unreachable(e)


# ---------------------------------------------------------------- reading
def _get(token, path, params):
    try:
        return http_json('GET', f'{API}{path}?{urllib.parse.urlencode(params)}', token=token) or {}
    except urllib.error.HTTPError as e:
        why = _reason(e)
        if why in ('accessNotConfigured', 'SERVICE_DISABLED'):
            raise DataError(f'The Google Calendar API is off in your Google project. Turn it on at {ENABLE_API}, wait a minute, and try again.')
        if e.code in (403, 429) and 'ateLimit' in why:
            raise DataError('Google asks to wait before the next request; try again in a few minutes.', code='rate_limited')
        if e.code == 404:
            raise DataError('not there any more', code='not_found')
        raise DataError(f'Google Calendar answered {e.code} {why}'.rstrip() + '; try again later.')
    except net.FAILURES as e:
        raise _unreachable(e)


def _pages(token, path, params):
    page = None
    for _ in range(MOST_PAGES):
        got = _get(token, path, dict(params, **({'pageToken': page} if page else {})))
        yield from got.get('items') or []
        page = got.get('nextPageToken')
        if not page:
            return
    raise DataError('That calendar has more events than can be read: lower days_ahead in config.json -> connectors.google-calendar.')


def calendars(token=None):
    """[{id, name, main}] the account has, its main one first."""
    rows = _pages(token or access_token(), '/users/me/calendarList',
                  dict(maxResults=250, fields='nextPageToken,items(id,summary,summaryOverride,primary)'))
    out = [dict(id=r['id'], name='Main calendar' if r.get('primary') else _title(r.get('summaryOverride') or r.get('summary')), main=bool(r.get('primary')))
           for r in rows]
    return sorted(out, key=lambda c: (not c['main'], c['name'].lower()))


def _title(text):
    return ' '.join(schema.clean_text(str(text or '')).split())[:TITLE] or '(no title)'


def _utc(v):
    """A dateTime as 2027-01-14T18:00Z."""
    return datetime.fromisoformat(v.replace('Z', '+00:00')).astimezone(timezone.utc).strftime('%Y-%m-%dT%H:%MZ')


def _original(e):
    """The date a series gave this one of its events, in the series' own time zone; None for an event alone."""
    o = e.get('originalStartTime') if e.get('recurringEventId') else None
    if not o:
        return None
    if o.get('date'):
        return o['date']
    at = datetime.fromisoformat(o['dateTime'].replace('Z', '+00:00'))
    if clock.zone_ok(o.get('timeZone')):
        from zoneinfo import ZoneInfo
        at = at.astimezone(ZoneInfo(o['timeZone']))
    return str(at.date())


def event(e, tag):
    """One of Google's events in the toolkit's form (domain/calendar_events.py), or None for one left out."""
    if e.get('status') == 'cancelled' or e.get('eventType') in SKIP_KINDS or not e.get('start') or not e.get('end'):
        return None
    if any(a.get('self') and a.get('responseStatus') == 'declined' for a in e.get('attendees') or []):
        return None
    all_day = 'date' in e['start']
    if all_day:   # Google's last day is the one after
        start = e['start']['date']
        end = max(start, str(datetime.fromisoformat(e['end']['date']).date() - timedelta(days=1)))
    else:
        start, end = _utc(e['start']['dateTime']), _utc(e['end']['dateTime'])
    return dict(key=ce.key_of(e.get('iCalUID') or e.get('recurringEventId') or e['id'], _original(e)), title=_title(e.get('summary')),
                start=start, end=end, all_day=all_day, free=e.get('transparency') == 'transparent', kind=e.get('eventType') or 'default',
                calendars=[tag])


def tag_of(calendar_id):
    """A calendar's short name in the files: its ID can be an email address."""
    return hashlib.sha1(calendar_id.encode(), usedforsecurity=False).hexdigest()[:8]


def _days_ahead(settings):
    v = settings.get('days_ahead', DAYS_AHEAD)
    if not isinstance(v, int) or isinstance(v, bool) or not 1 <= v <= MOST_DAYS:
        raise DataError(f'connectors.google-calendar.days_ahead: whole days, 1 to {MOST_DAYS}, got {v!r}')
    return v


def pull(ctx):
    first = clock.today(ctx.paths)
    until = first + timedelta(days=_days_ahead(ctx.settings))
    token = access_token()
    have = calendars(token)
    wanted = ctx.settings.get('calendars') or [c['id'] for c in have if c['main']]
    # a day early, for a time zone behind; what is over is left out where it is listed
    span = dict(timeMin=f'{first - timedelta(days=1)}T00:00:00Z', timeMax=f'{until + timedelta(days=1)}T00:00:00Z')
    found, read = [], set()
    for c in have:
        if c['id'] not in wanted:
            continue
        rows = _pages(token, f"/calendars/{urllib.parse.quote(c['id'], safe='')}/events",
                      dict(span, singleEvents='true', showDeleted='false', maxResults=2500, fields=FIELDS))
        found += [x for x in (event(e, tag_of(c['id'])) for e in rows) if x]
        read.add(c['id'])
    lost = len([i for i in wanted if i not in read])
    note = f"{lost} calendar{'s' if lost != 1 else ''} you chose can't be read any more (tl calendar use chooses again)" if lost else ''
    return [Pulled(path='', note=note, calendar=dict(
        at=clock.now().isoformat(timespec='seconds'), first=str(first), until=str(until), events=ce.merged(found),
        calendars=[dict(id=c['id'], name=c['name'], tag=tag_of(c['id']), used=c['id'] in read) for c in have]))]
