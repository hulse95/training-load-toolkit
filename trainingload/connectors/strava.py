"""Strava, through its API (OAuth).

Needs a Strava subscription: since June 2026 Strava lets only subscribers create the API app this uses.
Set up once with `tl connect strava` (in your own terminal: it asks for your Strava API app's client ID and secret,
then opens Strava to approve access). After that `tl refresh` and `tl pull strava` fetch, without a browser:
  - the activities that started in the pull window (ingestion.service.window: from 14 days before the latest
    Strava activity held, or everything with --full), as Strava's summary JSON;
  - each one's per-second streams, every kind Strava has except GPS (latlng): time, power, heart rate, cadence,
    speed, distance, altitude, temperature, grade and moving. Power and heart rate give the power curve, NP and HR
    TSS; the rest is kept in the extract for later analysis. Newest first, up to max_streams per pull and within
    Strava's rate limits; an activity whose streams were fetched before is not asked for again;
  - your FTP and weight from the athlete profile.
The result is one Strava API JSON file (trainingload.sources.strava_api reads it); its activity uids are the same
as a Strava export's, so the two update the same records.

Credentials (client ID, client secret, refresh token) live only in the OS keychain (platform.secrets). Strava
rotates the refresh token; the new one replaces the old there. GPS (maps, start and end points) and the athlete's
identity are removed from the response before it is written.

Streams come in tranches: an everyday pull fetches up to `tranche` (new activities first, then older ones, paging
back from where the last tranche stopped); `tl pull strava --backfill` repeats tranches, waiting for Strava's
15-minute allowance to reset in between, until every activity has its streams or the daily allowance is used.

Settings (config.json -> connectors.strava, optional)
  tranche           streams per everyday pull (default 80; the older max_streams is read the same way)
  backfill_tranche  streams per tranche of --backfill (default 90; Strava allows 100 reads per 15 minutes, 1000 a day)
"""
import json, os, secrets as rnd, tempfile, time, urllib.error, urllib.parse, urllib.request
from datetime import datetime, timezone

from trainingload.connectors import net
from trainingload.connectors.base import Pulled
from trainingload.platform import clock, files, secrets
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
STREAM_KEYS = 'time,watts,heartrate,cadence,velocity_smooth,distance,altitude,temp,grade_smooth,moving'   # never latlng
DROP = ('map', 'athlete', 'start_latlng', 'end_latlng', 'location_city', 'location_state', 'location_country',
        'photos', 'segment_efforts', 'splits_metric', 'splits_standard', 'laps', 'best_efforts', 'gear', 'description',
        'private_note', 'embed_token', 'similar_activities')   # identity, GPS and free text: never stored
KEEP_STREAM_IDS = 20000
TRANCHE, BACKFILL_TRANCHE = 80, 90   # streams per everyday pull, per --backfill tranche   # how many fetched-stream activity ids ctx.state remembers
ACCOUNTS = ('client_id', 'client_secret', 'refresh_token')


class RateLimited(Exception):
    pass


def http_json(method, url, data=None, token=None):
    """(parsed JSON, headers). Raises urllib.error.HTTPError for an error status. Tests replace this function."""
    body = urllib.parse.urlencode(data).encode() if data is not None else None
    req = urllib.request.Request(url, data=body, method=method)
    if token:
        req.add_header('Authorization', f'Bearer {token}')
    with net.open(req, timeout=60) as r:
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
                            'run `tl connect strava` again.', code='needs_connect')
        raise DataError(f'Strava sign-in failed ({e.code}); try again later.')
    except urllib.error.URLError as e:
        raise DataError(f'Could not reach Strava: {e.reason}', code='unreachable')
    if tok.get('refresh_token') and tok['refresh_token'] != ref:
        secrets.put(KEY, 'refresh_token', tok['refresh_token'])
    return tok['access_token']


# ---------------------------------------------------------------- pulling
def _near_limit(headers):
    """'' when there's allowance left; '15min' or 'daily' when Strava's 15-minute or daily read allowance is
    (almost) used up."""
    h = {k.lower(): v for k, v in (headers or {}).items()}
    for kind in ('x-readratelimit', 'x-ratelimit'):
        lim, use = h.get(f'{kind}-limit'), h.get(f'{kind}-usage')
        if lim and use:
            try:
                hit = [int(u) >= int(l) - 2 for u, l in zip(use.split(','), lim.split(','))]
            except ValueError:
                return ''
            return 'daily' if len(hit) > 1 and hit[1] else '15min' if any(hit) else ''
    return ''


def until_next_window(now=None):
    """Seconds until Strava's 15-minute allowance resets (at :00, :15, :30, :45), plus a margin."""
    now = now or clock.utc_now()
    return (15 - now.minute % 15) * 60 - now.second + 30


def _get(token, path, params=None):
    url = f'{API}{path}' + (f'?{urllib.parse.urlencode(params)}' if params else '')
    try:
        return http_json('GET', url, token=token)
    except urllib.error.HTTPError as e:
        if e.code == 429:
            raise RateLimited()
        if e.code == 401:
            raise DataError('Strava refused the request (401): run `tl connect strava` again.', code='needs_connect')
        raise
    except urllib.error.URLError as e:
        raise DataError(f'Could not reach Strava: {e.reason}', code='unreachable')


def _strip(a):
    return {k: v for k, v in a.items() if k not in DROP}


def tranches(settings=None):
    """Streams come in tranches (tl pull strava --backfill)."""
    return True


def _list(token, params):
    """Pages of /athlete/activities (200 each) with these filters, stripped. Raises DataError on a rate limit."""
    acts, page = [], 1
    while True:
        try:
            batch, _ = _get(token, '/athlete/activities', dict(per_page=200, page=page, **params))
        except RateLimited:
            raise DataError('Strava rate limit reached while listing activities; try again in 15 minutes.', code='rate_limited')
        if not batch:
            return acts
        acts += [_strip(a) for a in batch]
        page += 1
        if page > 200:
            raise DataError('Strava kept returning pages of activities; stopped (runaway paging).')


def _epoch(a):
    return int(datetime.strptime(a['start_date'][:19], '%Y-%m-%dT%H:%M:%S').replace(tzinfo=timezone.utc).timestamp())


def _older(token, state, have, want):
    """Up to `want` activities older than the backfill cursor (state.backfill_before), newest first, still without
    streams; [] and state.streams_complete once there are none. Returns (activities, rate limited?)."""
    done, out = set(state.get('streams_done') or []), []
    before = state.get('backfill_before')
    page = 1
    while len(out) < want:
        params = dict(per_page=200, page=page, **({'before': before} if before else {}))
        try:
            batch, _ = _get(token, '/athlete/activities', params)
        except RateLimited:
            return out, True
        if not batch:
            if not out:
                state['streams_complete'] = True
            return out, False
        out += [_strip(a) for a in batch if str(a['id']) not in done and str(a['id']) not in have and not a.get('manual')]
        page += 1
    return out[:want], False


def pull(ctx):
    token = access_token()
    since = ctx.window.get('since')
    full = not since
    acts = _list(token, {'after': int(datetime.strptime(since, '%Y-%m-%d').replace(tzinfo=timezone.utc).timestamp())}
                 if since else {})
    try:
        ath, _ = _get(token, '/athlete')
    except (RateLimited, urllib.error.HTTPError):
        ath = {}
    st_ = ctx.state
    st_.pop('streams_fetched', None)   # power and HR only (before every stream kind): fetched again
    done = st_.setdefault('streams_done', [])
    have = set(done)
    cap = int(ctx.settings.get('backfill_tranche', BACKFILL_TRANCHE) if ctx.backfill
              else ctx.settings.get('tranche', ctx.settings.get('max_streams', TRANCHE)))
    todo = sorted((a for a in acts if str(a['id']) not in have and not a.get('manual')),
                  key=lambda a: a.get('start_date') or '', reverse=True)
    older, limit = [], ''
    if not full and len(todo) < cap and not st_.get('streams_complete'):
        older, listed_to_limit = _older(token, st_, {str(a['id']) for a in acts}, cap - len(todo))
        limit = '15min' if listed_to_limit and not older else ''
    streams, stopped = {}, ''
    for a in (todo + older)[:cap] if not limit else []:
        aid = str(a['id'])
        try:
            st, headers = _get(token, f'/activities/{aid}/streams', dict(keys=STREAM_KEYS, key_by_type='true'))
        except RateLimited:
            limit = limit or '15min'
            break
        except urllib.error.HTTPError as e:
            if e.code != 404:   # 404: no streams recorded
                stopped = f'Strava streams for activity {aid} failed ({e.code})'
                break
            st, headers = None, {}
        except DataError as e:
            stopped = str(e)
            break
        if isinstance(st, dict):   # never keep GPS, even if Strava sends it
            st.pop('latlng', None)
        elif isinstance(st, list):
            st = [x for x in st if not (isinstance(x, dict) and x.get('type') == 'latlng')]
        if st:
            streams[aid] = st
        done.append(aid)
        if a in older:
            st_['backfill_before'] = _epoch(a)   # the cursor moves only past what was fetched
        limit = _near_limit(headers)
        if limit:
            break
    del done[:-KEEP_STREAM_IDS]
    carried = [a for a in older if str(a['id']) in streams]
    acts += carried   # their summaries ride along (backfilled: not a since-window mistake)
    left = sum(1 for a in todo + older if str(a['id']) not in set(done))
    if full and not left:   # a full pull lists every activity: none left means history is complete
        st_['streams_complete'] = True
    more = bool(left) or not st_.get('streams_complete')
    wait_s = until_next_window() if limit == '15min' else None
    if limit == 'daily':
        stopped = "Strava's daily allowance is used up; the next pull tomorrow continues"
    if not acts:   # nothing to ingest, but say whether history is still to come (tl pull --backfill, tl status)
        return [Pulled('', more=True, wait_s=wait_s, stopped=stopped)] if more and (wait_s or stopped) else []
    raw = dict(format='strava_api', pulled_at=clock.now().isoformat(timespec='seconds'),
               mode='full' if full else 'incremental', since=since, activities=acts, streams=streams,
               backfilled=[f"strava:{a['id']}" for a in carried],
               athlete={k: ath.get(k) for k in ('ftp', 'weight') if ath.get(k)})
    folder = tempfile.mkdtemp(prefix='trainingload-strava-')
    path = os.path.join(folder, f"strava_api_{time.strftime('%Y-%m-%dT%H-%M-%S')}.json")
    files.write_json(path, raw, indent=None)
    notes = []
    if left and limit:
        notes.append(f'{left} activities came without streams (Strava rate limit): they keep summaries, and any '
                     'power data from a Strava export; the next pull continues')
    elif left:
        notes.append(f'{left} activities still need streams (tranche {cap}); the next pull continues')
    if stopped:
        notes.append(f'stopped early ({stopped})')
    return [Pulled(path, adapter='strava', remove_after_ingest=True, note='; '.join(notes), more=more,
                   left=left or None, wait_s=wait_s, stopped=stopped)]
