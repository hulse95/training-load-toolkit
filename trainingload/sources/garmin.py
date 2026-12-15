"""Garmin Connect adapter: bundles from the Garmin pull script (tl pull garmin; schema 1) -> canonical bundle (schema 2)."""
from trainingload.domain import schema
from trainingload.sources import locations

KEY = 'garmin'
METHOD = 'browser'   # how the data was got; part of the extract folder's name
RAW_SCHEMA = 1
REQUIRED = ('activityId', 'startTimeLocal', 'activityType', 'duration')
PII_FIELDS = ('ownerDisplayName', 'ownerFullName', 'ownerProfileImageUrlSmall', 'ownerProfileImageUrlMedium',
              'ownerProfileImageUrlLarge', 'userRoles', 'ownerId')

# Garmin activityType.typeKey -> canonical sport (see schema.SPORTS). Unlisted types become "unknown".
SPORT_MAP = {
    'cycling': 'ride', 'road_biking': 'ride', 'virtual_ride': 'virtual_ride', 'indoor_cycling': 'indoor_ride',
    'mountain_biking': 'mtb_ride', 'gravel_cycling': 'gravel_ride', 'e_bike_fitness': 'ebike_ride',
    'e_bike_mountain': 'ebike_ride',
    'running': 'run', 'trail_running': 'trail_run', 'treadmill_running': 'treadmill_run',
    'track_running': 'track_run', 'virtual_run': 'virtual_run',
    'walking': 'walk', 'hiking': 'hike', 'yoga': 'yoga', 'pilates': 'pilates', 'breathwork': 'breathwork',
    'horseback_riding': 'horse_riding', 'other': 'other',
    'lap_swimming': 'swim', 'open_water_swimming': 'open_water_swim', 'indoor_rowing': 'row', 'rowing': 'row',
    'strength_training': 'strength', 'resort_skiing': 'alpine_ski', 'resort_skiing_snowboarding_ws': 'alpine_ski',
    'cross_country_skiing_ws': 'nordic_ski', 'skate_skiing_ws': 'nordic_ski', 'backcountry_skiing': 'alpine_ski',
    'snow_shoe_ws': 'snowshoe', 'pickleball': 'racket', 'tennis': 'racket', 'padel': 'racket',
    'elliptical': 'elliptical', 'indoor_climbing': 'climb', 'bouldering': 'climb', 'rock_climbing': 'climb',
}
PROFILE_VENDOR = ('vo2max_cycling', 'vo2max_running', 'hr_zone_floors_cycling', 'lactate_threshold_speed')
# a converted running threshold pace outside the range a user may enter (config.RANGES; a test keeps them equal) is
# dropped, not trusted. Not imported: the adapter's conversion cache is keyed by the code it imports.
THRESHOLD_PACE_S_KM = (120, 720)

# stored without where each activity happened (ADR 0030): ingest stores trim()'s copy, tl data trim cuts older ones
TRIM_NOTE = locations.NOTE
TRIM_CHECKS_BUNDLE = True   # a trimmed copy must convert to the very same bundle, daily data included
trim, stored_digest, stored_name, has_locations = (locations.trim, locations.stored_digest, locations.stored_name,
                                                   locations.has_locations)


def run_threshold_pace(speed):
    """Seconds per km from Garmin's user-settings lactateThresholdSpeed. Garmin stores it in tenths of m/s (0.35 is
    3.5 m/s, 4:46/km); a value already in m/s is taken as is. None if the result isn't a plausible running pace."""
    if not speed or not isinstance(speed, (int, float)) or speed <= 0:
        return None
    mps = speed * 10 if speed < 1.5 else speed
    pace = 1000 / mps
    return round(pace, 1) if THRESHOLD_PACE_S_KM[0] <= pace <= THRESHOLD_PACE_S_KM[1] else None


def detect(raw):
    src = str((raw.get('meta') or {}).get('source', ''))
    return raw.get('schema') == RAW_SCHEMA and 'Garmin' in src and 'Personal API' not in src   # that's garmin_api


def validate_raw(raw):
    """Checks that only make sense on the raw Garmin pull (truncation, failed API windows, owner fields)."""
    errs, warns = [], []
    meta, acts = raw.get('meta') or {}, raw.get('activities')
    if not isinstance(acts, list):
        return ['activities missing or not a list'], warns
    if meta.get('n_activities') is not None and meta['n_activities'] != len(acts):
        errs.append(f"meta.n_activities={meta['n_activities']} but bundle holds {len(acts)} (truncated download?)")
    for a in acts:
        miss = [k for k in REQUIRED if a.get(k) in (None, '')]
        if miss:
            errs.append(f"activity {a.get('activityId')} missing {miss}")
            break
    if meta.get('partial'):
        warns.append(f"PARTIAL bundle (pull stopped early: {meta.get('error')}); merged as-is, re-pull to complete")
    fw = meta.get('failed_windows') or []
    if fw:
        warns.append(f'{len(fw)} API windows failed during the pull (data gap; listed in manifest, re-pull those dates): '
                     + ', '.join(window_name(x['path']) for x in fw[:5]))
    leaked = sorted({k for a in acts for k in PII_FIELDS if k in a})
    if leaked:
        warns.append(f'stripping owner fields at ingest: {leaked}')
    return errs, warns


def _ts(s):
    return s.replace('T', ' ')[:19] if s else None


def streams(st):
    """Samples the API connector took from the activity's FIT file ({time, watts, heartrate}) -> canonical
    streams, or None. Equal lengths, and power or heart rate, or they are ignored."""
    if not isinstance(st, dict) or not (st.get('watts') or st.get('heartrate')):
        return None
    out = {k: st[k] for k in ('time', 'watts', 'heartrate') if st.get(k)}
    return out if len({len(v) for v in out.values()}) == 1 else None


def activity(a, st=None):
    tk = a['activityType']['typeKey']
    mmp = {k.split('_', 1)[1]: v for k, v in a.items() if k.startswith('maxAvgPower_') and v}
    out = dict(
        uid=f"{KEY}:{a['activityId']}", source=KEY, source_id=str(a['activityId']),
        start_local=_ts(a['startTimeLocal']), start_utc=_ts(a.get('startTimeGMT')),
        sport=SPORT_MAP.get(tk, 'unknown'), sport_raw=tk, name=a.get('activityName'),
        duration_s=a.get('duration'), moving_s=a.get('movingDuration'), distance_m=a.get('distance'),
        elev_gain_m=a.get('elevationGain'), avg_hr=a.get('averageHR'), max_hr=a.get('maxHR'),
        avg_power_w=a.get('avgPower'), np_w=a.get('normPower'), intensity_factor=a.get('intensityFactor'),
        vendor_tss=a.get('trainingStressScore'), mean_max_power=mmp or None, calories=a.get('calories'),
        race=True if (a.get('eventType') or {}).get('typeKey') == 'race' else None,   # tagged as a race in Garmin Connect
        streams=streams(st),   # API pulls: power samples where Garmin gave no power curve (domain.metrics fills it)
    )
    return {k: v for k, v in out.items() if v is not None}


def window_name(path):
    """A failed window's start date ('hrv_daily/2026-12-01/2026-12-31' -> '2026-12-01'), or a path without one
    as it is ('weight', 'fit/123')."""
    parts = str(path).rsplit('/', 2)
    return parts[-2] if len(parts) == 3 else str(path)


def thresholds(p):
    if not p or not (p.get('lthr_cycling') and p.get('resting_hr')):
        return None   # incomplete snapshot: a profile call failed during the pull
    out = dict(ftp_w=p.get('ftp_w'), ftp_date=p.get('ftp_date'), lthr=p.get('lthr_cycling'),
               resting_hr=p.get('resting_hr'), max_hr=p.get('max_hr'), weight_kg=p.get('weight_kg'),
               run_ftp_w=p.get('run_ftp_w'), run_ftp_date=p.get('run_ftp_date'), run_lthr=p.get('lthr_running'),
               run_threshold_pace=run_threshold_pace(p.get('lactate_threshold_speed')),
               vendor={k: p[k] for k in PROFILE_VENDOR if p.get(k) is not None})
    return out


def to_canonical(raw, options=None):
    meta = dict(raw.get('meta') or {})
    meta.update(source=KEY, adapter=KEY, source_detail=meta.get('source'))
    out = dict(schema=schema.CANONICAL_SCHEMA, meta=meta,
               activities=[activity(a, (raw.get('streams') or {}).get(str(a['activityId']))) for a in raw['activities']],
               thresholds=thresholds(raw.get('profile')))
    for k, cols in schema.DAILY.items():
        out[k] = [{c: r[c] for c in cols if c in r} for r in raw.get(k) or []]
    return out
