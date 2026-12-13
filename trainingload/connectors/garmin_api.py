"""Garmin Connect through the Garmin Personal API (a personal API key; ADR 0018). Used by the garmin connector.

Garmin lets you create a personal API key for your own data (Garmin Connect web -> Settings -> Personal API Key;
it lasts 30, 90, 180 or 365 days and is shown once). `tl connect garmin` keeps it in the OS keychain. Each pull
exchanges it for an access token (valid 24 hours), held only in memory, and fetches over HTTPS from
personal.connectapi.garmin.com the same data the browser pull gets:
  - activities started in the pull window (the activity list: summaries with power, HR and Garmin's own TSS);
  - HRV, resting HR and sleep summaries for the daily windows (ingestion.service.window);
  - a thresholds snapshot: lactate threshold HR, HR zones, weight (Garmin doesn't offer FTP to a personal key);
  - per-second samples for every activity, from its original FIT file: power, heart rate, cadence, speed,
    distance, altitude and temperature (as Strava names its streams). Ingest computes the power curve from them
    where Garmin gives none (about half of runs), and the extract keeps them for later analysis. Position is never
    read, and the FIT file itself is never written.
The result is one bundle in the browser pull's own layout (schema 1), read by sources.garmin_api, so activities keep
their uids (garmin:<activity id>) whichever way they arrived.

Garmin publishes the paths but not the response shapes. Each daily dataset therefore has a list of variants (the
paths the Garmin Connect web app uses, whose responses are known, then the paths Garmin's own Python client
documents, read tolerantly). The first one Garmin offers is used and remembered in the connector's state. A dataset
Garmin doesn't offer at all is listed in the bundle (meta.unavailable), not treated as a failure. `tl connect garmin
--check` shows which paths answer and the field names (never the values) they return.

Garmin documents no rate limits: calls are paced, and 429 and 5xx are retried with back-off.
"""
import gzip, io, json, os, re, tempfile, time, urllib.error, urllib.parse, urllib.request, zipfile
from datetime import datetime, timedelta, timezone

from trainingload.connectors import net
from trainingload.platform import clock, files, fit, secrets
from trainingload.platform.errors import DataError

SERVICE = 'garmin'   # keychain service trainingload-garmin
ACCOUNT, EXPIRES = 'api_key', 'key_expires'   # the key itself; the expiry date the user chose (not secret)
BASE = 'https://personal.connectapi.garmin.com'
TOKEN_PATH = '/personalapitoken-service/personal-api/personal-api-key/token'
KEY_PAGE = 'https://connect.garmin.com/app/settings/personalApiToken'
SOURCE = 'Garmin Connect Personal API'   # meta.source: how sources.garmin_api recognises the bundle
EXPIRY_CHOICES = (30, 90, 180, 365)
WARN_DAYS = 10            # tl status warns this many days before the key expires
PACE_S = 0.3              # pause before every call
RETRIES = 4               # attempts for a throttled (429) or failing (5xx) call
MAX_WAIT_S = 60           # longest back-off, whatever Retry-After says
PAGE = 100                # activities per page
PII_FIELDS = ('ownerDisplayName', 'ownerFullName', 'ownerProfileImageUrlSmall', 'ownerProfileImageUrlMedium',
              'ownerProfileImageUrlLarge', 'userRoles', 'ownerId')
LOCATION = re.compile(r'latitude|longitude|polyline|^locationname$', re.I)   # where: never kept (a run from home is
#                                                                                   a home address)
NOT_OFFERED = (403, 404, 405)   # Garmin doesn't offer this path to a personal key
FIT_PATH = '/download-service/files/activity/{id}'   # the original file, zipped
TRANCHE = 50              # FIT downloads in an everyday pull (settings: tranche): new activities, then older ones
BACKFILL_TRANCHE = 400    # per tranche of tl pull garmin --backfill (settings: backfill_tranche)
MAX_PACE_S = 5.0          # the pause between calls grows (doubling) after Garmin throttles, up to this
RATE_WAIT_S = 900         # how long to wait after a 429 that persists and gives no Retry-After
KEEP_FIT_IDS = 20000      # how many activity ids state.samples_done remembers
DONE_KEY = 'samples_done'   # state key; 'fit_done' (power and HR only, before all channels) is not honoured
# FIT record field -> stream name (Strava's names), and how to round it to keep the extract compact
CHANNELS = (('power', 'watts', 0), ('heart_rate', 'heartrate', 0), ('cadence', 'cadence', 1),
            ('speed', 'velocity_smooth', 3), ('distance', 'distance', 1), ('altitude', 'altitude', 1),
            ('temperature', 'temp', 0))


NETWORK = 0   # http()'s status for a timeout or dropped connection: retried like a 5xx


def http(method, url, headers, timeout=60):
    """(status, body bytes, headers). An error status is returned, not raised; a timeout or dropped connection is
    status NETWORK. Tests replace this function."""
    req = urllib.request.Request(url, method=method, headers=headers, data=b'' if method == 'POST' else None)
    try:
        with net.open(req, timeout=timeout) as r:
            return r.status, r.read(), dict(r.headers)
    except urllib.error.HTTPError as e:
        return e.code, e.read() or b'', dict(e.headers or {})
    except urllib.error.URLError as e:
        if isinstance(e.reason, (TimeoutError, ConnectionError)):
            return NETWORK, str(e.reason).encode(), {}
        raise DataError(f'Could not reach Garmin ({BASE}): {e.reason}', code='unreachable')
    except (TimeoutError, ConnectionError) as e:   # a read that stalls mid-response isn't wrapped by urllib
        return NETWORK, (str(e) or type(e).__name__).encode(), {}


def sleep(seconds):   # tests replace this
    time.sleep(seconds)


# ---------------------------------------------------------------- the key (tl connect garmin)
def has_key():
    return bool(secrets.get(SERVICE, ACCOUNT))


def expires_on():
    """The key's expiry date (date) as given at tl connect, or None."""
    v = secrets.get(SERVICE, EXPIRES)
    try:
        return datetime.strptime(v, '%Y-%m-%d').date() if v else None
    except ValueError:
        return None


def connect_key(key, days=None):
    """Check the key with Garmin (it must give an access token), then keep it, and its expiry, in the keychain."""
    key = (key or '').strip()
    if not key or any(c.isspace() for c in key):
        raise DataError("That doesn't look like a Garmin API key (one line, no spaces); nothing saved.")
    access_token(key)   # raises with what to do if Garmin refuses it
    secrets.put(SERVICE, ACCOUNT, key)
    if days:
        secrets.put(SERVICE, EXPIRES, str(clock.today() + timedelta(days=int(days))))
    else:
        secrets.delete(SERVICE, EXPIRES)


def disconnect():
    for a in (ACCOUNT, EXPIRES):
        secrets.delete(SERVICE, a)


def access_token(key=None):
    """A fresh access token for the key (the stored one by default). Never stored: it lasts a day, and a pull asks
    for a new one."""
    key = key or secrets.get(SERVICE, ACCOUNT)
    if not key:
        raise DataError('No Garmin API key: run `tl connect garmin` in your own terminal (once).', code='needs_connect')
    status, body, _ = http('POST', BASE + TOKEN_PATH, {'Authorization': f'ApiKey {key}', 'Accept': '*/*'})
    if status == NETWORK:
        raise DataError(f'Could not reach Garmin for a token ({body.decode("utf-8", "replace")}); try again later.')
    if status in (400, 401, 403):
        raise DataError(f'Garmin refused the API key ({status}): it may have expired or been deleted. Create a new '
                        f'one at {KEY_PAGE} and run `tl connect garmin` again.', code='needs_connect')
    if status != 200:
        raise DataError(f'Garmin sign-in failed ({status}); try again later.')
    text = body.decode('utf-8', 'replace').strip()
    if text.startswith('{'):   # documented as the bare token; accept a JSON wrapper too
        try:
            j = json.loads(text)
        except json.JSONDecodeError:
            j = {}
        text = str(j.get('access_token') or j.get('accessToken') or j.get('token') or '')
    if not text or any(c.isspace() for c in text):
        raise DataError('Garmin gave no access token for the key; try `tl connect garmin` again.')
    return text


def attention(today=None):
    """For tl status: (level, message, fix) when the key is close to expiring or has expired, else None."""
    exp = expires_on()
    if not exp or not has_key():
        return None
    left = (exp - (today or clock.today())).days
    fix = f'create a new key at {KEY_PAGE}, then run tl connect garmin in your own terminal'
    if left < 0:
        return 'warn', f'the Garmin API key expired on {exp}: pulls will fail', fix
    if left <= WARN_DAYS:
        return 'warn', f'the Garmin API key expires on {exp} ({left} day{"s" if left != 1 else ""})', fix
    return None


# ---------------------------------------------------------------- calling the API
class NotOffered(Exception):
    pass


class CallFailed(Exception):
    pass


class RateLimited(Exception):
    """Garmin still answered 429 after the retries: stop this tranche. args[0]: seconds to wait before the next."""


class Api:
    """GETs against the Personal API with one access token, renewed once if Garmin stops accepting it."""

    def __init__(self):
        self.token = access_token()
        self.renewed = False
        self.calls = 0
        self.pace = PACE_S   # grows after a 429, for the rest of this pull

    def get(self, path, params=None, raw=False):
        """Parsed JSON (or the bytes, with raw=True). Raises NotOffered, CallFailed or DataError."""
        url = BASE + path + (f'?{urllib.parse.urlencode(params)}' if params else '')
        last, throttled = '', None
        for attempt in range(1, RETRIES + 1):
            sleep(self.pace)
            self.calls += 1
            status, body, headers = http('GET', url, {'Authorization': f'Bearer {self.token}',
                                                      'Accept': '*/*' if raw else 'application/json'})
            if status == 200 and raw:
                return body
            if status == 200:
                try:
                    return json.loads(body.decode('utf-8') or 'null')
                except (UnicodeDecodeError, json.JSONDecodeError):
                    raise CallFailed('the response was not JSON')
            if status == 204:
                return None
            if status == 401 and not self.renewed:   # the token lapsed mid-pull: get a new one, once
                self.token, self.renewed = access_token(), True
                continue
            if status == 401:
                raise DataError('Garmin stopped accepting the API key (401): create a new one at '
                                f'{KEY_PAGE} and run `tl connect garmin` again.', code='needs_connect')
            if status in NOT_OFFERED:
                raise NotOffered(status)
            last = (f'network: {body[:120].decode("utf-8", "replace")}' if status == NETWORK
                    else f'{status} {body[:120].decode("utf-8", "replace")}'.strip())
            if status == 429:
                self.pace = min(MAX_PACE_S, self.pace * 2)
                throttled = _retry_after(headers)
            if status in (429, NETWORK) or status >= 500:
                sleep(_wait(headers, attempt))
                continue
            break
        if throttled is not None or last.startswith('429'):
            raise RateLimited(throttled or RATE_WAIT_S)
        raise CallFailed(last)


def without_personal(a):
    """An activity summary without who (owner fields) or where (coordinates, place, map): in place, and returned."""
    for k in [k for k in a if k in PII_FIELDS or LOCATION.search(k)]:
        del a[k]
    return a


def _dur(seconds):
    return f'{round(seconds)} s' if seconds < 90 else f'{round(seconds / 60)} min'


def _retry_after(headers):
    h = {k.lower(): v for k, v in (headers or {}).items()}
    try:
        return max(1.0, float(h.get('retry-after')))
    except (TypeError, ValueError):
        return None


def _wait(headers, attempt):
    ra = _retry_after(headers)
    return min(MAX_WAIT_S, ra) if ra else min(MAX_WAIT_S, 2.0 * 2 ** (attempt - 1))


# ---------------------------------------------------------------- reading responses
def _dicts(j):
    """Every dict anywhere in a response, outermost first."""
    stack, out = [j], []
    while stack:
        x = stack.pop(0)
        if isinstance(x, dict):
            out.append(x)
            stack.extend(x.values())
        elif isinstance(x, list):
            stack.extend(x)
    return out


def _has_items(j):
    return any(isinstance(x, list) and x for x in [j] + [v for d in _dicts(j) for v in d.values()])


def _num(*vals):
    for v in vals:
        if isinstance(v, dict):   # e.g. {"value": 78, "qualifierKey": "GOOD"}
            v = v.get('value')
        if isinstance(v, (int, float)) and not isinstance(v, bool):
            return v
    return None


def _blank(v):
    return '' if v is None else v


def _mins(v):
    v = _num(v)
    return '' if v is None else round(v / 60)


def _hhmm(v):
    """Local clock time from a timestamp in ms (the watch's local time as Garmin stores it) or an ISO string."""
    if isinstance(v, (int, float)) and v:
        return datetime.fromtimestamp(v / 1000, timezone.utc).strftime('%H:%M')
    if isinstance(v, str) and len(v) >= 16 and v[10] in 'T ':
        return v[11:16]
    return ''


def parse_hrv(j):
    return [dict(date=x['calendarDate'], last_night_avg=_blank(x.get('lastNightAvg')), weekly_avg=_blank(x.get('weeklyAvg')),
                 baseline_low=_blank((x.get('baseline') or {}).get('balancedLow')),
                 baseline_high=_blank((x.get('baseline') or {}).get('balancedUpper')), status=_blank(x.get('status')))
            for x in (j or {}).get('hrvSummaries') or [] if x.get('calendarDate')]


def parse_rhr_wellness(j):
    rows = (((j or {}).get('allMetrics') or {}).get('metricsMap') or {}).get('WELLNESS_RESTING_HEART_RATE') or []
    return [dict(date=x['calendarDate'], resting_hr=x['value']) for x in rows if x.get('value') and x.get('calendarDate')]


RHR_FIELDS = ('restingHeartRate', 'restingHeartRateValue', 'restingHR', 'currentDayRestingHeartRate')


def parse_rhr_summaries(j):
    """Daily summaries ({"data": [{calendarDate, heartRate: {restingValue}}]}): any record with a calendarDate and a
    resting HR, at its top level, in heartRate.restingValue, or one level down."""
    out = {}
    for d in _dicts(j):
        day = d.get('calendarDate')
        if not isinstance(day, str):
            continue
        inner = [v for v in d.values() if isinstance(v, dict)]
        hr = d.get('heartRate') if isinstance(d.get('heartRate'), dict) else {}
        v = _num(hr.get('restingValue'), *(d.get(f) for f in RHR_FIELDS), *(i.get(f) for i in inner for f in RHR_FIELDS))
        if v and day[:10] not in out:
            out[day[:10]] = v
    return [dict(date=k, resting_hr=v) for k, v in sorted(out.items())]


def parse_sleep(j):
    """Nightly sleep summaries, from the web app's stats ({"individualStats": [{calendarDate, values}]}) or the
    Personal API's list of daily sleep records (sleepTimeSeconds, deepSleepSeconds, sleepScores.overall,
    sleepNeed.actual in minutes, ...; also inside dailySleepDTO). Summary values only."""
    out = {}
    for d in _dicts(j):
        day = d.get('calendarDate')
        if not isinstance(day, str) or day[:10] in out:
            continue
        v = {**d, **(d.get('values') if isinstance(d.get('values'), dict) else {}),
             **(d.get('dailySleepDTO') if isinstance(d.get('dailySleepDTO'), dict) else {})}
        total = _num(v.get('totalSleepTimeInSeconds'), v.get('sleepTimeSeconds'))
        if not total:
            continue
        scores = v.get('sleepScores') if isinstance(v.get('sleepScores'), dict) else {}
        overall = scores.get('overall') if isinstance(scores.get('overall'), dict) else {}
        out[day[:10]] = dict(
            date=day[:10], sleep_score=_blank(_num(v.get('sleepScore'), overall.get('value'))),
            quality=_blank(v.get('sleepScoreQuality') or overall.get('qualifierKey')),
            total_min=_mins(total), deep_min=_mins(_num(v.get('deepTime'), v.get('deepSleepSeconds'))),
            light_min=_mins(_num(v.get('lightTime'), v.get('lightSleepSeconds'))),
            rem_min=_mins(_num(v.get('remTime'), v.get('remSleepSeconds'))),
            awake_min=_mins(_num(v.get('awakeTime'), v.get('awakeSleepSeconds'))),
            need_min=_blank(_num(v.get('sleepNeed')) if not isinstance(v.get('sleepNeed'), dict)
                            else _num(v['sleepNeed'].get('actual'))),
            bedtime=_hhmm(v.get('localSleepStartTimeInMillis') or v.get('sleepStartTimestampLocal')),
            wake_time=_hhmm(v.get('localSleepEndTimeInMillis') or v.get('sleepEndTimestampLocal')),
            avg_hr=_blank(_num(v.get('avgHeartRate'), v.get('averageHeartRate'))),
            respiration=_blank(_num(v.get('respiration'), v.get('averageRespirationValue'))),
            body_battery_change=_blank(_num(v.get('bodyBatteryChange'))))
    for r in out.values():
        if r['quality'] and not isinstance(r['quality'], str):
            r['quality'] = ''
    return [out[k] for k in sorted(out)]


# ---------------------------------------------------------------- FIT samples
def needs_samples(a):
    """Every activity with a recording (not one entered by hand)."""
    return not a.get('manualActivity') and (a.get('duration') or 0) > 0


def _channel(r, field):
    """A record's value, with the enhanced (wider) field preferred and fractional cadence added."""
    if field == 'speed':
        return r.get('enhanced_speed', r.get('speed'))
    if field == 'altitude':
        return r.get('enhanced_altitude', r.get('altitude'))
    if field == 'cadence' and r.get('cadence') is not None:
        return r['cadence'] + (r.get('fractional_cadence') or 0)
    return r.get(field)


def fit_samples(blob):
    """The original file (a zip holding a .fit, or the .fit itself) -> {"time": [s from start], "watts", "heartrate",
    "cadence", "velocity_smooth", "distance", "altitude", "temp"} (Strava's stream names; a channel the file lacks
    is left out; a missing sample is null), or None if it holds no samples. Position is never read."""
    data = blob
    if blob[:2] == b'PK':
        with zipfile.ZipFile(io.BytesIO(blob)) as z:
            names = [n for n in z.namelist() if n.lower().endswith('.fit')]
            if not names:
                return None
            data = z.read(names[0])
    recs = [r for r in fit.read(data)['record'] if 'timestamp' in r]
    if not recs:
        return None
    t0 = recs[0]['timestamp']
    out = dict(time=[r['timestamp'] - t0 for r in recs])
    for field, name, digits in CHANNELS:
        vals = [_channel(r, field) for r in recs]
        if any(v is not None for v in vals):
            out[name] = [None if v is None else (round(v) if digits == 0 else round(v, digits)) for v in vals]
    return out if len(out) > 1 else None


# ---------------------------------------------------------------- datasets
def _d(x):
    return x.isoformat()


class Variant:
    def __init__(self, name, days, path, params, parse, needs_name=False):
        self.name, self.days, self.path, self.params, self.parse = name, days, path, params, parse
        self.needs_name = needs_name   # the path includes the account's display name (fetched, never stored)


DATASETS = {
    'hrv': [Variant('hrv_daily', 89, lambda s, e, n: f'/hrv-service/hrv/daily/{_d(s)}/{_d(e)}', None, parse_hrv)],
    'rhr': [
        Variant('wellness_daily', 365, lambda s, e, n: f'/userstats-service/wellness/daily/{urllib.parse.quote(n)}',
                lambda s, e: dict(fromDate=_d(s), untilDate=_d(e), metricId=60), parse_rhr_wellness, needs_name=True),
        Variant('dailysummaries_v2', 28, lambda s, e, n: '/usersummary-service/v2/dailysummaries',
                lambda s, e: dict(startDate=_d(s), endDate=_d(e)), parse_rhr_summaries),
    ],
    'sleep': [
        Variant('sleep_stats', 28, lambda s, e, n: f'/sleep-service/stats/sleep/daily/{_d(s)}/{_d(e)}', None, parse_sleep),
        Variant('sleep_summaries', 28, lambda s, e, n: '/sleep-service/sleep/dailySleepSummariesByDate',
                lambda s, e: dict(startDate=_d(s), endDate=_d(e)), parse_sleep),
    ],
}
PROFILE = {   # thresholds snapshot: the first path that answers, per item
    'settings': ('/userprofile-service/userprofile/user-settings', '/userprofile-service/userprofile/settings'),
    'zones': ('/biometric-service/heartRateZones', '/biometric-service/heartRateZones/v2'),
    'ftp_cycling': ('/biometric-service/biometric/latestFunctionalThresholdPower/CYCLING',),
    'ftp_running': ('/biometric-service/biometric/latestFunctionalThresholdPower/RUNNING',),
}
NAME_PATH = '/userprofile-service/socialProfile'
WEIGHT_PATH = '/weight-service/weight/range/{start}/{end}'   # when the settings carry no weight (the Personal API's)
WEIGHT_DAYS = 365


def windows(start, end, days):
    s = start
    while s <= end:
        yield s, min(s + timedelta(days=days - 1), end)
        s += timedelta(days=days)


class Pull:
    """One pull's collected data and what went wrong, written as a schema-1 bundle."""

    def __init__(self, api, state):
        self.api, self.state = api, state
        self.failed, self.unavailable = [], []
        self.streams, self.left = {}, 0
        self._name = None

    def display_name(self):
        if self._name is None:
            j = self.api.get(NAME_PATH) or {}
            self._name = j.get('displayName') or ''
            if not self._name:
                raise NotOffered(404)
        return self._name

    def activities(self, since, today):
        acts = []
        for start in range(0, 100000, PAGE):
            q = dict(start=start, limit=PAGE, **(dict(startDate=since, endDate=_d(today)) if since else {}))
            try:
                page = self.api.get('/activitylist-service/activities/search/activities', q)
            except (NotOffered, CallFailed) as e:
                raise DataError(f'Garmin activity list failed ({e}); try `tl pull garmin` again later.')
            except RateLimited as e:   # nothing fetched yet, so no bundle: say when to try again
                raise DataError(f'Garmin is rate limiting; try `tl pull garmin` again in {_dur(e.args[0])}.', code='rate_limited')
            if not page:
                return acts
            if not isinstance(page, list):
                raise DataError('Garmin returned the activity list in a form this toolkit does not know; '
                                'run `tl connect garmin --check` and report what it shows.')
            for a in page:
                without_personal(a)
            acts += page
        raise DataError('Garmin kept returning pages of activities; stopped (runaway paging).')

    def dataset(self, name, since, today):
        remembered = (self.state.get('endpoints') or {}).get(name)
        variants = sorted(DATASETS[name], key=lambda v: v.name != remembered)
        for v in variants:
            rows, offered = [], True
            for i, (s, e) in enumerate(windows(since, today, v.days)):
                try:
                    path = v.path(s, e, self.display_name() if v.needs_name else '')
                    j = self.api.get(path, v.params(s, e) if v.params else None)
                except NotOffered:
                    if i == 0:
                        offered = False
                        break
                    self.failed.append(dict(path=f'{v.name}/{_d(s)}/{_d(e)}', error='not offered'))
                    continue
                except CallFailed as err:
                    self.failed.append(dict(path=f'{v.name}/{_d(s)}/{_d(e)}', error=str(err)))
                    continue
                got = v.parse(j)
                if not got and _has_items(j):
                    self.failed.append(dict(path=f'{v.name}/{_d(s)}/{_d(e)}',
                                            error='response not recognised (tl connect garmin --check)'))
                rows += got
            if offered:
                self.state.setdefault('endpoints', {})[name] = v.name
                return rows
        self.unavailable.append(name)
        return []

    def older_pending(self, have):
        """Activities still without samples that the pull window doesn't hold, newest first: the whole list is paged
        (summaries only, about 30 calls for 3,000 activities) until none are left; state.samples_complete then
        stops the paging. Returns None if the list couldn't be read."""
        done = set(self.state.get(DONE_KEY) or [])
        out = []
        for start in range(0, 100000, PAGE):
            try:
                page = self.api.get('/activitylist-service/activities/search/activities', dict(start=start, limit=PAGE))
            except (NotOffered, CallFailed) as e:
                self.failed.append(dict(path='activity list (older)', error=str(e)))
                return None
            if not page:
                break
            for a in page:
                aid = str(a.get('activityId'))
                if aid not in have and aid not in done and needs_samples(a):
                    out.append(without_personal(a))
        return out

    def samples(self, acts, cap):
        """Fetch samples for the activities needing them, newest first, up to cap, into self.streams. Each id done
        (fetched, or found to have no file) goes into state.samples_done at once, so a tranche that stops part-way
        keeps what it fetched. Returns how many still need them. Raises RateLimited or DataError to stop."""
        self.state.pop('fit_done', None)   # power-only downloads (before all channels): fetched again
        done = self.state.setdefault(DONE_KEY, [])
        seen = set(done)
        todo = sorted((a for a in acts if needs_samples(a) and str(a['activityId']) not in seen),
                      key=lambda a: a.get('startTimeLocal') or '', reverse=True)
        self.left = len(todo)
        for a in todo[:cap]:
            aid = str(a['activityId'])
            try:
                blob = self.api.get(FIT_PATH.format(id=aid), raw=True)
            except NotOffered as e:
                if e.args[0] != 404:   # downloads aren't offered to this key at all
                    self.unavailable.append('fit')
                    self.left = 0
                    return 0
                done.append(aid)   # this one has no original file
                self.left -= 1
                continue
            except CallFailed as err:
                self.failed.append(dict(path=f'fit/{aid}', error=str(err)))
                continue
            try:
                st = fit_samples(blob)
            except (zipfile.BadZipFile, fit.FitError, ValueError) as err:
                self.failed.append(dict(path=f'fit/{aid}', error=f'unreadable FIT file: {err}'))
                st = None   # it will be just as unreadable next time: counted as done, not fetched again
            if st:
                self.streams[aid] = st
            done.append(aid)
            self.left -= 1
        del done[:-KEEP_FIT_IDS]
        return self.left

    def first(self, paths):
        for p in paths:
            try:
                return self.api.get(p)
            except NotOffered:
                continue
            except CallFailed as err:
                self.failed.append(dict(path=p, error=str(err)))
                return None
        return None

    def latest_weight(self, today=None):
        """Grams, from the newest weigh-in in the last year, or None."""
        today = today or clock.today()
        path = WEIGHT_PATH.format(start=_d(today - timedelta(days=WEIGHT_DAYS)), end=_d(today))
        try:
            j = self.api.get(path, dict(includeAll='true'))
        except NotOffered:
            self.unavailable.append('profile.weight')
            return None
        except CallFailed as err:
            self.failed.append(dict(path='weight', error=str(err)))
            return None
        days = [d for d in (j or {}).get('dailyWeightSummaries') or [] if isinstance(d.get('latestWeight'), dict)]
        if not days:
            return None
        w = _num(max(days, key=lambda d: d.get('summaryDate') or '')['latestWeight'].get('weight'))
        return w * 1000 if w and w < 1000 else w   # Garmin stores grams; take a kg value as kg

    def profile(self):
        got = {k: self.first(paths) for k, paths in PROFILE.items()}
        self.unavailable += [f'profile.{k}' for k, v in got.items() if v is None]
        us = got['settings'] if isinstance(got['settings'], dict) else {}
        us = us.get('userData') if isinstance(us.get('userData'), dict) else us
        ftp = got['ftp_cycling'] if isinstance(got['ftp_cycling'], dict) else {}
        rftp = got['ftp_running'] if isinstance(got['ftp_running'], dict) else {}
        zones = [d for d in _dicts(got['zones']) if 'sport' in d]
        cyc = next((z for z in zones if z.get('sport') == 'CYCLING'), None) or \
            next((z for z in zones if z.get('sport') == 'DEFAULT'), {})
        run = next((z for z in zones if z.get('sport') == 'RUNNING'), {})
        weight = _num(us.get('weight')) or self.latest_weight()
        return dict(
            ftp_w=_num(ftp.get('functionalThresholdPower')), ftp_date=(ftp.get('calendarDate') or '')[:10] or None,
            weight_kg=weight / 1000 if weight else None,
            lthr_cycling=_num(cyc.get('lactateThresholdHeartRateUsed'), us.get('lactateThresholdHeartRate')),
            resting_hr=_num(cyc.get('restingHeartRateUsed')), max_hr=_num(cyc.get('maxHeartRateUsed')),
            vo2max_cycling=_num(us.get('vo2MaxCycling')), vo2max_running=_num(us.get('vo2MaxRunning')),
            hr_zone_floors_cycling={f'z{i}': cyc.get(f'zone{i}Floor') for i in range(1, 6)},
            lthr_running=_num(run.get('lactateThresholdHeartRateUsed')),
            run_ftp_w=_num(rftp.get('functionalThresholdPower')),
            run_ftp_date=(rftp.get('calendarDate') or '')[:10] or None,
            lactate_threshold_speed=_num(us.get('lactateThresholdSpeed')))


def pull(window, state, today=None, tranche=TRANCHE, backfill=False):
    """Fetch the window and one tranche of samples, and write one bundle. Returns dict(path, note, more, wait_s,
    stopped): more = activities still need samples; wait_s = Garmin asked to wait this long (rate limit);
    stopped = why the pull ended early (what was fetched is still in the bundle). A backfill tranche skips the daily
    data and profile, which a tranche doesn't change. state (the connector's) is updated in place."""
    today = today or clock.today()
    p = Pull(Api(), state)
    since = window.get('since')
    acts = p.activities(since, today)   # required: nothing to save without it
    older, daily, profile, stopped, wait_s = [], {k: [] for k in DATASETS}, None, '', None
    try:
        if not state.get('samples_complete'):
            older = p.older_pending({str(a['activityId']) for a in acts}) if since else []
            if older is None:   # the list failed: new activities still get theirs
                older = []
                p.samples(acts, tranche)
            elif not p.samples(acts + older, tranche):
                state['samples_complete'] = True
        else:
            p.samples(acts, tranche)   # only new activities can lack samples now
        if not backfill:
            for name in DATASETS:
                start = window.get(f'{name}_since')
                daily[name] = p.dataset(name, datetime.strptime(start, '%Y-%m-%d').date() if start else today, today)
            profile = p.profile()
    except RateLimited as e:
        stopped, wait_s = 'Garmin is rate limiting', e.args[0]
    except DataError as e:   # e.g. the key was refused mid-pull: keep what was fetched, say why it stopped
        stopped = str(e)
    carried = [a for a in older if str(a['activityId']) in p.streams]
    acts += carried   # their current summaries ride along (meta.backfilled: not a since-window mistake)
    more = p.left > 0 or (not state.get('samples_complete') and bool(stopped))
    meta = dict(source=SOURCE, pulled_at=clock.now().isoformat(timespec='seconds'),
                mode='incremental' if since else 'full', since=since, n_activities=len(acts),
                failed_windows=p.failed, unavailable=p.unavailable, partial=bool(stopped), error=stopped or None,
                calls=p.api.calls, backfill=backfill, n_streams=len(p.streams), streams_left=p.left,
                backfilled=[f"garmin:{a['activityId']}" for a in carried],
                **{f'{k}_since': window.get(f'{k}_since') for k in DATASETS})
    raw = dict(schema=1, meta=meta, activities=acts, profile=profile, streams=p.streams, **daily)
    folder = tempfile.mkdtemp(prefix='trainingload-garmin-')
    name = f"garmin_api_{time.strftime('%Y-%m-%dT%H-%M-%S')}"
    if p.streams:   # per-second samples: stored compressed (mtime 0, so the same pull gives the same bytes)
        path = os.path.join(folder, name + '.json.gz')
        with files.atomic_write(path, 'wb') as f, gzip.GzipFile(fileobj=f, mode='wb', mtime=0) as gz:
            gz.write(json.dumps(raw, separators=(',', ':')).encode())
    else:
        path = os.path.join(folder, name + '.json')
        files.write_json(path, raw, indent=None)
    missing = [u for u in p.unavailable if not u.startswith('profile.ftp')]   # FTP is often not set: not news
    notes = [f'Garmin does not offer {", ".join(missing)} to a personal API key; the rest was pulled'] if missing else []
    if stopped:
        notes.append(f'stopped early ({stopped}); the {len(p.streams)} activities fetched are kept'
                     + (f'; try again in {_dur(wait_s)}' if wait_s else ''))
    return dict(path=path, note='; '.join(notes), more=more, left=p.left, wait_s=wait_s, stopped=stopped)


# ---------------------------------------------------------------- tl connect garmin --check
def _shape(j, depth=0):
    """Field names and types of a response, never its values."""
    if isinstance(j, dict):
        return {k: _shape(v, depth + 1) if depth < 2 else type(v).__name__ for k, v in list(j.items())[:40]}
    if isinstance(j, list):
        return [_shape(j[0], depth + 1)] if j else []
    return type(j).__name__


def check(today=None):
    """Which paths answer the stored key, with the shape of what they return (no values). [dict(name, path,
    status, shape)]."""
    today = today or clock.today()
    api, s = Api(), today - timedelta(days=6)
    probes = [('activities', '/activitylist-service/activities/search/activities', dict(start=0, limit=1))]
    for name, vs in DATASETS.items():
        for v in vs:
            if v.needs_name:
                probes.append((f'{name}: {v.name}', NAME_PATH, None))   # the path itself carries the name: not shown
                continue
            probes.append((f'{name}: {v.name}', v.path(s, today, ''), v.params(s, today) if v.params else None))
    for k, paths in PROFILE.items():
        probes += [(f'profile: {k}', p, None) for p in paths]
    probes.append(('profile: weight', WEIGHT_PATH.format(start=_d(s), end=_d(today)), dict(includeAll='true')))
    out = []
    for name, path, params in probes:
        try:
            j = api.get(path, params)
            out.append(dict(name=name, path=path, status=200, shape=_shape(j)))
        except NotOffered as e:
            out.append(dict(name=name, path=path, status=e.args[0], shape=None))
        except CallFailed as e:
            out.append(dict(name=name, path=path, status=str(e)[:3], shape=None))
        except RateLimited:
            out.append(dict(name=name, path=path, status=429, shape=None))
            break   # the rest would be refused too
    return out
