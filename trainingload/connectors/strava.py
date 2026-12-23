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
CLOUD = False
TERMS = ("Strava's API policy (June 2026) allows keeping API data for 7 days only, and bars using it for analytics or with "
         "AI assistants. This toolkit keeps what it pulls, analyses it, and tl mcp shows it to assistants. A Strava "
         "export (strava.com, Settings, My Account) isn't API data and brings in your whole history.")
SUMMARY = 'activities, power and heart-rate streams, FTP and weight from the Strava API (tl connect strava once)'
API = 'https://www.strava.com/api/v3'
AUTHORIZE = 'https://www.strava.com/oauth/authorize'
TOKEN = 'https://www.strava.com/oauth/token'
APP_SETTINGS = 'https://www.strava.com/settings/api'
REDIRECT_PATH = '/strava'
STEPS = (f'In the Strava page that opens ({APP_SETTINGS}), create an API application: any name and',
         '   website, "Authorization Callback Domain" 127.0.0.1. It then shows a Client ID and Client Secret.')
APPROVE = 'Approve access in the browser tab that opens (leave "private activities" ticked).'
SCOPE = 'read,activity:read_all,profile:read_all'
STREAM_KEYS = 'time,watts,heartrate,cadence,velocity_smooth,distance,altitude,temp,grade_smooth,moving'   # never latlng
DROP = ('map', 'athlete', 'start_latlng', 'end_latlng', 'location_city', 'location_state', 'location_country',
        'photos', 'segment_efforts', 'splits_metric', 'splits_standard', 'laps', 'best_efforts', 'gear', 'description',
        'private_note', 'embed_token', 'similar_activities')   # identity, GPS and free text: never stored
KEEP_STREAM_IDS = 20000   # how many fetched-stream activity ids ctx.state remembers
TRANCHE, BACKFILL_TRANCHE = 80, 90   # streams per everyday pull, per --backfill tranche
OUTAGE = 3       # this many stream requests failing in a row: Strava is having trouble, so stop
GIVE_UP = 5      # pulls in which one activity's streams failed while others came: then it counts as having none
ACCOUNTS = ('client_id', 'client_secret', 'refresh_token')


class RateLimited(Exception):
    """args[0]: which allowance is used up, '15min' or 'daily'."""


def _unreachable(e):
    return DataError(f'Could not reach Strava: {getattr(e, "reason", None) or e or type(e).__name__}', code='unreachable')


def http_json(method, url, data=None, token=None):
    """(parsed JSON, headers). Raises urllib.error.HTTPError for an error status, its reply closed (callers need only
    its code and headers), one of net.FAILURES when the connection fails. Tests replace this function."""
    body = urllib.parse.urlencode(data).encode() if data is not None else None
    req = urllib.request.Request(url, data=body, method=method)
    if token:
        req.add_header('Authorization', f'Bearer {token}')
    try:
        with net.open(req, timeout=60) as r:
            return json.loads(r.read().decode() or 'null'), dict(r.headers)
    except urllib.error.HTTPError as e:
        e.close()   # else the connection stays open until the error is collected
        raise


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


def check_client(client_id, client_secret):
    if not client_id.isdigit() or not client_secret:
        raise DataError('That doesn\'t look like a Strava client ID (a number) and secret; nothing saved.')


def new_state():
    return rnd.token_urlsafe(24)


def finish_connect(client_id, client_secret, code, granted_scope='', redirect_uri='', state=''):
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
    except net.FAILURES as e:
        raise _unreachable(e)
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
    except net.FAILURES as e:
        raise _unreachable(e)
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
    """http_json for an API path. Raises RateLimited, DataError (access refused, Strava unreachable), or HTTPError for
    any other error status, for the caller to judge."""
    url = f'{API}{path}' + (f'?{urllib.parse.urlencode(params)}' if params else '')
    try:
        return http_json('GET', url, token=token)
    except urllib.error.HTTPError as e:
        if e.code == 429:
            raise RateLimited(_near_limit(e.headers) or '15min')
        if e.code == 401:
            raise DataError('Strava refused the request (401): run `tl connect strava` again.', code='needs_connect')
        raise
    except net.FAILURES as e:
        raise _unreachable(e)
    except ValueError:
        raise DataError('Strava sent a reply that is not JSON; try again later.', code='unreachable')


def _strip(a):
    return {k: v for k, v in a.items() if k not in DROP}


def tranches(settings=None):
    """Streams come in tranches (tl pull strava --backfill)."""
    return True


def _page(token, page, params):
    try:
        return _get(token, '/athlete/activities', dict(per_page=200, page=page, **params))[0]
    except urllib.error.HTTPError as e:
        raise DataError(f'Strava could not list your activities ({e.code}); try again later.', code='unreachable')


def _list(token, params):
    """Pages of /athlete/activities (200 each) with these filters, stripped. Raises RateLimited or DataError."""
    acts, page = [], 1
    while True:
        batch = _page(token, page, params)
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
    streams; [] and state.streams_complete once there are none. Returns (activities, the rate limit hit or '')."""
    done, out = set(state.get('streams_done') or []), []
    before = state.get('backfill_before')
    page = 1
    while len(out) < want:
        try:
            batch = _page(token, page, {'before': before} if before else {})
        except RateLimited as e:
            return out[:want], e.args[0]
        if not batch:
            if not out:
                state['streams_complete'] = True
            return out, ''
        out += [_strip(a) for a in batch if str(a['id']) not in done and str(a['id']) not in have and not a.get('manual')]
        page += 1
    return out[:want], ''


def pull(ctx):
    token = access_token()
    since = ctx.window.get('since')
    full = not since
    try:
        acts = _list(token, {'after': int(datetime.strptime(since, '%Y-%m-%d').replace(tzinfo=timezone.utc).timestamp())}
                     if since else {})
    except RateLimited as e:
        if ctx.backfill and e.args[0] != 'daily':   # a backfill waits it out, like a limit reached later on
            return [Pulled('', more=True, wait_s=until_next_window())]
        raise DataError('Strava rate limit reached while listing activities; try again '
                        + ('tomorrow.' if e.args[0] == 'daily' else 'in 15 minutes.'), code='rate_limited')
    older, limit, stopped = [], '', ''
    ath = {}
    try:
        ath, _ = _get(token, '/athlete')
    except (RateLimited, urllib.error.HTTPError):
        pass
    except DataError as e:   # FTP and weight can wait; a refused access can't
        if e.code != 'unreachable':
            raise
    st_ = ctx.state
    st_.pop('streams_fetched', None)   # power and HR only (before every stream kind): fetched again
    done = st_.setdefault('streams_done', [])
    failures = st_.setdefault('streams_failed', {})   # activity id -> pulls in which only its streams failed
    have = set(done)
    cap = int(ctx.settings.get('backfill_tranche', BACKFILL_TRANCHE) if ctx.backfill
              else ctx.settings.get('tranche', ctx.settings.get('max_streams', TRANCHE)))
    todo = sorted((a for a in acts if str(a['id']) not in have and not a.get('manual')),
                  key=lambda a: a.get('start_date') or '', reverse=True)
    if not full and len(todo) < cap and not st_.get('streams_complete'):
        try:
            older, hit = _older(token, st_, {str(a['id']) for a in acts}, cap - len(todo))
            limit = hit if not older else ''
        except DataError as e:   # the new activities still get their streams; history waits for the next pull
            stopped = str(e)
    wanted = sorted((todo + older)[:cap], key=lambda a: failures.get(str(a['id']), 0))   # one that keeps failing goes last
    streams, failed, in_a_row = {}, [], 0
    for a in wanted if not limit else []:
        aid = str(a['id'])
        try:
            st, headers = _get(token, f'/activities/{aid}/streams', dict(keys=STREAM_KEYS, key_by_type='true'))
        except RateLimited as e:
            limit = e.args[0]
            break
        except urllib.error.HTTPError as e:
            if e.code != 404:   # 404: no streams recorded
                failed.append(aid)
                in_a_row += 1
                if in_a_row < OUTAGE:
                    continue   # this one only, perhaps: it mustn't hold up the rest
                stopped = f'Strava streams failed {OUTAGE} times in a row (last: {e.code})'
                break
            st, headers = None, {}
        except DataError as e:
            stopped = str(e)
            break
        in_a_row = 0
        if isinstance(st, dict):   # never keep GPS, even if Strava sends it
            st.pop('latlng', None)
        elif isinstance(st, list):
            st = [x for x in st if not (isinstance(x, dict) and x.get('type') == 'latlng')]
        if st:
            streams[aid] = st
        done.append(aid)
        limit = _near_limit(headers)
        if limit:
            break
    for aid in failed if in_a_row < OUTAGE else []:   # Strava was answering, so the fault is the activity's
        failures[aid] = failures.get(aid, 0) + 1
        if failures[aid] >= GIVE_UP:
            done.append(aid)
    del done[:-KEEP_STREAM_IDS]
    have = set(done)
    for aid in [x for x in failures if x in have]:
        del failures[aid]
    for a in older:   # the cursor moves only past what is done, newest first
        if str(a['id']) not in have:
            break
        st_['backfill_before'] = _epoch(a)
    carried = [a for a in older if str(a['id']) in streams]
    acts += carried   # their summaries ride along (backfilled: not a since-window mistake)
    left = sum(1 for a in todo + older if str(a['id']) not in have)
    if full and not left:   # a full pull lists every activity: none left means history is complete
        st_['streams_complete'] = True
    elif any(str(a['id']) not in have for a in todo):
        # new ones are left, and the next window may start after them: look through history for them again
        st_['streams_complete'] = False
        st_.pop('backfill_before', None)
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
    if failed and not stopped:
        notes.append(f'the streams of {len(failed)} activities failed; later pulls ask for them again')
    if stopped:
        notes.append(f'stopped early ({stopped})')
    return [Pulled(path, adapter='strava', remove_after_ingest=True, note='; '.join(notes), more=more,
                   left=left or None, wait_s=wait_s, stopped=stopped)]
