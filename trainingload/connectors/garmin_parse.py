"""Reading what the Garmin Connect Personal API returns (ADR 0030): the daily datasets (HRV, resting HR, sleep) as
the toolkit's rows, and an activity's original FIT file as per-second streams. No network and no state: garmin_api.py
fetches, this turns responses into rows. Split from garmin_api.py (ADR 0034).
"""
import io, zipfile
from datetime import datetime, timezone

from trainingload.platform import fit, unpack

# FIT record field -> stream name (Strava's names), and how to round it to keep the extract compact
CHANNELS = (('power', 'watts', 0), ('heart_rate', 'heartrate', 0), ('cadence', 'cadence', 1),
            ('speed', 'velocity_smooth', 3), ('distance', 'distance', 1), ('altitude', 'altitude', 1),
            ('temperature', 'temp', 0))


def dicts(j):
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


def has_items(j):
    return any(isinstance(x, list) and x for x in [j] + [v for d in dicts(j) for v in d.values()])


def num(*vals):
    for v in vals:
        if isinstance(v, dict):   # e.g. {"value": 78, "qualifierKey": "GOOD"}
            v = v.get('value')
        if isinstance(v, (int, float)) and not isinstance(v, bool):
            return v
    return None


def _blank(v):
    return '' if v is None else v


def _mins(v):
    v = num(v)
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


def _kg(v):
    """Garmin stores masses in grams; a value under 1000 is taken as kilograms already. Rounded to 0.01 kg."""
    v = num(v)
    if not v or v <= 0:
        return ''
    return round(v / 1000 if v >= 1000 else v, 2)


def parse_weight(j):
    """Weigh-ins ({"dailyWeightSummaries": [{summaryDate, numOfWeightEntries, minWeight, maxWeight, latestWeight:
    {weight, bmi, bodyFat, bodyWater, boneMass, muscleMass}}]}): one row per day with a weigh-in, its latest
    weigh-in plus the day's lowest and highest. Masses in kg, body fat and water in %."""
    out = []
    for x in (j or {}).get('dailyWeightSummaries') or []:
        w = x.get('latestWeight') if isinstance(x.get('latestWeight'), dict) else {}
        date = (x.get('summaryDate') or w.get('calendarDate') or '')[:10]
        kg = _kg(w.get('weight'))
        if not date or kg == '':
            continue
        out.append(dict(date=date, weight_kg=kg, min_kg=_kg(x.get('minWeight')), max_kg=_kg(x.get('maxWeight')),
                        entries=_blank(num(x.get('numOfWeightEntries'))), bmi=_blank(num(w.get('bmi'))),
                        body_fat_pct=_blank(num(w.get('bodyFat'))), body_water_pct=_blank(num(w.get('bodyWater'))),
                        muscle_mass_kg=_kg(w.get('muscleMass')), bone_mass_kg=_kg(w.get('boneMass'))))
    return out


RHR_FIELDS = ('restingHeartRate', 'restingHeartRateValue', 'restingHR', 'currentDayRestingHeartRate')


def parse_rhr_summaries(j):
    """Daily summaries ({"data": [{calendarDate, heartRate: {restingValue}}]}): any record with a calendarDate and a
    resting HR, at its top level, in heartRate.restingValue, or one level down."""
    out = {}
    for d in dicts(j):
        day = d.get('calendarDate')
        if not isinstance(day, str):
            continue
        inner = [v for v in d.values() if isinstance(v, dict)]
        hr = d.get('heartRate') if isinstance(d.get('heartRate'), dict) else {}
        v = num(hr.get('restingValue'), *(d.get(f) for f in RHR_FIELDS), *(i.get(f) for i in inner for f in RHR_FIELDS))
        if v and day[:10] not in out:
            out[day[:10]] = v
    return [dict(date=k, resting_hr=v) for k, v in sorted(out.items())]



def no_heart_rate(j):
    """True for daily summaries that hold no heart rate at all: each day's heartRate is there but empty, as for days
    before a watch that records it. Such a reply is read, and has nothing in it. Any value in heartRate that
    parse_rhr_summaries didn't take, or no heartRate, means the shape has changed."""
    days = j.get('data') if isinstance(j, dict) else None
    return isinstance(days, list) and all(
        isinstance(d, dict) and isinstance(d.get('calendarDate'), str) and isinstance(d.get('heartRate'), dict)
        and all(v is None for v in d['heartRate'].values()) for d in days)


def parse_sleep(j):
    """Nightly sleep summaries, from the web app's stats ({"individualStats": [{calendarDate, values}]}) or the
    Personal API's list of daily sleep records (sleepTimeSeconds, deepSleepSeconds, sleepScores.overall,
    sleepNeed.actual in minutes, ...; also inside dailySleepDTO). Summary values only."""
    out = {}
    for d in dicts(j):
        day = d.get('calendarDate')
        if not isinstance(day, str) or day[:10] in out:
            continue
        v = {**d, **(d.get('values') if isinstance(d.get('values'), dict) else {}),
             **(d.get('dailySleepDTO') if isinstance(d.get('dailySleepDTO'), dict) else {})}
        total = num(v.get('totalSleepTimeInSeconds'), v.get('sleepTimeSeconds'))
        if not total:
            continue
        scores = v.get('sleepScores') if isinstance(v.get('sleepScores'), dict) else {}
        overall = scores.get('overall') if isinstance(scores.get('overall'), dict) else {}
        out[day[:10]] = dict(
            date=day[:10], sleep_score=_blank(num(v.get('sleepScore'), overall.get('value'))),
            quality=_blank(v.get('sleepScoreQuality') or overall.get('qualifierKey')),
            total_min=_mins(total), deep_min=_mins(num(v.get('deepTime'), v.get('deepSleepSeconds'))),
            light_min=_mins(num(v.get('lightTime'), v.get('lightSleepSeconds'))),
            rem_min=_mins(num(v.get('remTime'), v.get('remSleepSeconds'))),
            awake_min=_mins(num(v.get('awakeTime'), v.get('awakeSleepSeconds'))),
            need_min=_blank(num(v.get('sleepNeed')) if not isinstance(v.get('sleepNeed'), dict)
                            else num(v['sleepNeed'].get('actual'))),
            bedtime=_hhmm(v.get('localSleepStartTimeInMillis') or v.get('sleepStartTimestampLocal')),
            wake_time=_hhmm(v.get('localSleepEndTimeInMillis') or v.get('sleepEndTimestampLocal')),
            avg_hr=_blank(num(v.get('avgHeartRate'), v.get('averageHeartRate'))),
            respiration=_blank(num(v.get('respiration'), v.get('averageRespirationValue'))),
            body_battery_change=_blank(num(v.get('bodyBatteryChange'))))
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


def fit_bytes(blob):
    """The .fit in an original file as Garmin gives it (a zip holding a .fit, or the .fit itself), or None."""
    if blob[:2] != b'PK':
        return blob
    with zipfile.ZipFile(io.BytesIO(blob)) as z:
        names = [n for n in z.namelist() if n.lower().endswith('.fit')]
        return unpack.member(z, names[0]) if names else None


def fit_contents(blob):
    """The original file (a zip holding a .fit, or the .fit itself) -> (samples, device). device: {"manufacturer",
    "product"} as numbers (the model, never the serial number), with "power" for the sensor that sent its power
    (fit.power_sensor) where the file names one, or None. samples: {"time": [s from start], "watts", "heartrate",
    "cadence", "velocity_smooth", "distance", "altitude", "temp"} (Strava's stream names; a channel the file lacks
    is left out; a missing sample is null), or None if it holds no samples. Position is never read."""
    data = fit_bytes(blob)
    if data is None:
        return None, None
    msgs = fit.read(data)
    ids = msgs['file_id'][0] if msgs['file_id'] else {}
    device = {k: ids[k] for k in ('manufacturer', 'product') if ids.get(k) is not None}
    sensor = fit.power_sensor(msgs.get('device_info') or [])
    if sensor:
        device['power'] = sensor
    device = device or None
    recs = [r for r in msgs['record'] if 'timestamp' in r]
    if not recs:
        return None, device
    t0 = recs[0]['timestamp']
    out = dict(time=[r['timestamp'] - t0 for r in recs])
    for field, name, digits in CHANNELS:
        vals = [_channel(r, field) for r in recs]
        if any(v is not None for v in vals):
            out[name] = [None if v is None else (round(v) if digits == 0 else round(v, digits)) for v in vals]
    return (out if len(out) > 1 else None), device
