"""Strava, through its API (OAuth).

Needs a Strava subscription: since June 2026 Strava lets only subscribers create the API app this uses.
Set up once with `tl connect strava` (in your own terminal: it asks for your Strava API app's client ID and secret,
then opens Strava to approve access). After that `tl refresh` and `tl pull strava` fetch, without a browser:
  - the activities that started in the pull window (ingestion.service.window: from 14 days before the latest
    Strava activity held, or everything with --full), as Strava's summary JSON;
  - each one's time, power and heart-rate streams (power curve, NP, HR TSS), newest first, up to max_streams per
    pull and within Strava's rate limits; an activity whose streams were fetched before is not asked for again;
  - your FTP and weight from the athlete profile.
The result is one Strava API JSON file (trainingload.sources.strava_api reads it); its activity uids are the same
as a Strava export's, so the two update the same records.

Credentials (client ID, client secret, refresh token) live only in the OS keychain (platform.secrets). Strava
rotates the refresh token; the new one replaces the old there. GPS (maps, start and end points) and the athlete's
identity are removed from the response before it is written.

Settings (config.json -> connectors.strava, optional)
  max_streams   streams to fetch per pull (default 80; Strava allows 100 reads per 15 minutes, 1000 a day)
"""
import json, os, secrets as rnd, tempfile, time, urllib.error, urllib.parse, urllib.request
from datetime import datetime, timezone

from trainingload.connectors.base import Pulled
from trainingload.platform import secrets
from trainingload.platform.errors import DataError

KEY = 'strava'
NAME = 'Strava'
KIND = 'api'
SUMMARY = 'activities, power and heart-rate streams, FTP and weight from the Strava API (tl connect strava once)'
API = 'https://www.strava.com/api/v3'
AUTHORIZE = 'https://www.strava.com/oauth/authorize'
TOKEN = 'https://www.strava.com/oauth/token'
APP_SETTINGS = 'https://www.strava.com/settings/api'
SCOPE = 'read,activity:read_all,profile:read_all'
STREAM_KEYS = 'time,watts,heartrate'
DROP = ('map', 'athlete', 'start_latlng', 'end_latlng', 'location_city', 'location_state', 'location_country',
        'photos', 'segment_efforts', 'splits_metric', 'splits_standard', 'laps', 'best_efforts', 'gear', 'description',
        'private_note', 'embed_token', 'similar_activities')   # identity, GPS and free text: never stored
KEEP_STREAM_IDS = 2000   # how many fetched-stream activity ids ctx.state remembers
ACCOUNTS = ('client_id', 'client_secret', 'refresh_token')


class RateLimited(Exception):
    pass


def http_json(method, url, data=None, token=None):
    """(parsed JSON, headers). Raises urllib.error.HTTPError for an error status. Tests replace this function."""
    body = urllib.parse.urlencode(data).encode() if data is not None else None
    req = urllib.request.Request(url, data=body, method=method)
    if token:
        req.add_header('Authorization', f'Bearer {token}')
    with urllib.request.urlopen(req, timeout=60) as r:
        return json.loads(r.read().decode() or 'null'), dict(r.headers)


# ---------------------------------------------------------------- connecting (tl connect strava)
def ready():
    """(connected?, what to do if not)."""
    if all(secrets.get(KEY, a) for a in ACCOUNTS):
        return True, ''
    return False, 'Strava is not connected yet: run `tl connect strava` in your own terminal (once).'


def connect_url(client_id, redirect_uri, state):
    """The Strava page that asks you to approve access; it sends the browser back to redirect_uri with a code."""
    q = dict(client_id=client_id, response_type='code', redirect_uri=redirect_uri, approval_prompt='auto',
             scope=SCOPE, state=state)
    return f'{AUTHORIZE}?{urllib.parse.urlencode(q)}'


def new_state():
    return rnd.token_urlsafe(24)


def finish_connect(client_id, client_secret, code, granted_scope=''):
    """Exchange the approval code for tokens and keep them (and the app's ID and secret) in the keychain."""
    missing = [s for s in ('activity:read_all',) if granted_scope and s not in granted_scope.split(',')]
    if missing:
        raise DataError('Strava access was approved without "View data about your private activities"; '
                        'run `tl connect strava` again and leave that box ticked.')
    try:
        tok, _ = http_json('POST', TOKEN, dict(client_id=client_id, client_secret=client_secret, code=code,
                                               grant_type='authorization_code'))
    except urllib.error.HTTPError as e:
        raise DataError(f'Strava refused the approval ({e.code}): check the client ID and secret at {APP_SETTINGS}.')
    if not (tok or {}).get('refresh_token'):
        raise DataError('Strava gave no token; try `tl connect strava` again.')
    secrets.put(KEY, 'client_id', str(client_id))
    secrets.put(KEY, 'client_secret', client_secret)
    secrets.put(KEY, 'refresh_token', tok['refresh_token'])


def disconnect():
    for a in ACCOUNTS:
        secrets.delete(KEY, a)


def access_token():
    """A fresh access token from the stored refresh token; a rotated refresh token is stored in its place."""
    ok, why = ready()
    if not ok:
        raise DataError(why)
    cid, sec, ref = (secrets.get(KEY, a) for a in ACCOUNTS)
    try:
        tok, _ = http_json('POST', TOKEN, dict(client_id=cid, client_secret=sec, refresh_token=ref,
                                               grant_type='refresh_token'))
    except urllib.error.HTTPError as e:
        if e.code in (400, 401):
            raise DataError('Strava refused the saved access (revoked, or the app changed): '
                            'run `tl connect strava` again.')
        raise DataError(f'Strava sign-in failed ({e.code}); try again later.')
    except urllib.error.URLError as e:
        raise DataError(f'Could not reach Strava: {e.reason}')
    if tok.get('refresh_token') and tok['refresh_token'] != ref:
        secrets.put(KEY, 'refresh_token', tok['refresh_token'])
    return tok['access_token']


# ---------------------------------------------------------------- pulling
def _near_limit(headers):
    """True when Strava's 15-minute or daily read allowance is (almost) used up."""
    h = {k.lower(): v for k, v in (headers or {}).items()}
    for kind in ('x-readratelimit', 'x-ratelimit'):
        lim, use = h.get(f'{kind}-limit'), h.get(f'{kind}-usage')
        if lim and use:
            try:
                return any(int(u) >= int(l) - 2 for u, l in zip(use.split(','), lim.split(',')))
            except ValueError:
                return False
    return False


def _get(token, path, params=None):
    url = f'{API}{path}' + (f'?{urllib.parse.urlencode(params)}' if params else '')
    try:
        return http_json('GET', url, token=token)
    except urllib.error.HTTPError as e:
        if e.code == 429:
            raise RateLimited()
        if e.code == 401:
            raise DataError('Strava refused the request (401): run `tl connect strava` again.')
        raise
    except urllib.error.URLError as e:
        raise DataError(f'Could not reach Strava: {e.reason}')


def _strip(a):
    return {k: v for k, v in a.items() if k not in DROP}


def pull(ctx):
    token = access_token()
    since = ctx.window.get('since')
    full = not since
    after = int(datetime.strptime(since, '%Y-%m-%d').replace(tzinfo=timezone.utc).timestamp()) if since else None
    acts, page = [], 1
    while True:
        params = dict(per_page=200, page=page, **({'after': after} if after else {}))
        try:
            batch, _ = _get(token, '/athlete/activities', params)
        except RateLimited:
            raise DataError('Strava rate limit reached while listing activities; try again in 15 minutes.')
        if not batch:
            break
        acts += [_strip(a) for a in batch]
        page += 1
        if page > 200:
            raise DataError('Strava kept returning pages of activities; stopped (runaway paging).')
    try:
        ath, _ = _get(token, '/athlete')
    except (RateLimited, urllib.error.HTTPError):
        ath = {}
    done = list(ctx.state.get('streams_fetched') or [])
    have, cap = set(done), int(ctx.settings.get('max_streams', 80))
    streams, skipped, limited = {}, 0, False
    for a in sorted(acts, key=lambda a: a.get('start_date') or '', reverse=True):
        aid = str(a['id'])
        if aid in have or a.get('manual'):
            continue   # fetched on an earlier pull (streams don't change), or entered by hand (no streams)
        if limited or len(streams) >= cap:
            skipped += 1
            continue
        try:
            st, headers = _get(token, f'/activities/{aid}/streams', dict(keys=STREAM_KEYS, key_by_type='true'))
        except RateLimited:
            limited, skipped = True, skipped + 1
            continue
        except urllib.error.HTTPError as e:
            if e.code == 404:   # no streams recorded
                continue
            raise DataError(f'Strava streams for activity {aid} failed ({e.code}).')
        streams[aid] = st
        done.append(aid)
        limited = _near_limit(headers)
    ctx.state['streams_fetched'] = done[-KEEP_STREAM_IDS:]
    if not acts:
        return []
    raw = dict(format='strava_api', pulled_at=datetime.now().isoformat(timespec='seconds'),
               mode='full' if full else 'incremental', since=since, activities=acts, streams=streams,
               athlete={k: ath.get(k) for k in ('ftp', 'weight') if ath.get(k)})
    folder = tempfile.mkdtemp(prefix='trainingload-strava-')
    path = os.path.join(folder, f"strava_api_{time.strftime('%Y-%m-%dT%H-%M-%S')}.json")
    with open(path, 'w') as f:
        json.dump(raw, f)
    note = ''
    if skipped:
        note = (f'{skipped} activities came without streams ({"Strava rate limit" if limited else f"max_streams {cap}"}): '
                'they keep summaries, and any power data from a Strava export')
    return [Pulled(path, adapter='strava', remove_after_ingest=True, note=note)]
