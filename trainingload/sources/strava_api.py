"""Strava API adapter: Strava's own JSON (as the Strava API, and connectors built on it, return it) -> canonical.

Raw file (what an agent saves from a Strava connector, unmodified apart from the wrapper):
  {"format": "strava_api",
   "pulled_at": ISO, "mode": "full|incremental", "since": "YYYY-MM-DD",       # optional
   "activities": [SummaryActivity or DetailedActivity, ...],
   "streams": {"<activity id>": {"time": {"data": [...]}, "watts": {"data": [...]}, "heartrate": {"data": [...]}}},
   "athlete": {"ftp": 265, "weight": 72.0}}                                     # optional
A bare list of activities is accepted too. Streams may also be in Strava's list form [{"type": "watts", "data": [...]}].
Only training fields are read: names of people, maps, GPS points and gear never reach the bundle.
"""
import re

from trainingload.domain import recording, schema

KEY = 'strava'
METHOD = 'api'   # how the data was got; part of the extract folder's name

# Strava sport_type / type (letters only, lowercased, so "Virtual Ride" and "VirtualRide" match) -> canonical sport
SPORT_MAP = {
    'ride': 'ride', 'virtualride': 'virtual_ride', 'mountainbikeride': 'mtb_ride', 'gravelride': 'gravel_ride',
    'ebikeride': 'ebike_ride', 'emountainbikeride': 'ebike_ride', 'velomobile': 'ride', 'handcycle': 'ride',
    'run': 'run', 'trailrun': 'trail_run', 'virtualrun': 'virtual_run',
    'walk': 'walk', 'hike': 'hike', 'yoga': 'yoga', 'pilates': 'pilates', 'workout': 'other',
    'swim': 'swim', 'rowing': 'row', 'virtualrow': 'row', 'weighttraining': 'strength', 'crossfit': 'strength',
    'highintensityintervaltraining': 'strength', 'elliptical': 'elliptical', 'stairstepper': 'elliptical',
    'alpineski': 'alpine_ski', 'backcountryski': 'alpine_ski', 'snowboard': 'alpine_ski', 'nordicski': 'nordic_ski',
    'rollerski': 'nordic_ski', 'snowshoe': 'snowshoe', 'rockclimbing': 'climb', 'tennis': 'racket',
    'pickleball': 'racket', 'badminton': 'racket', 'squash': 'racket', 'racquetball': 'racket', 'tabletennis': 'racket',
    'padel': 'racket',
}


def sport(name, trainer=False):
    s = SPORT_MAP.get(re.sub(r'[^a-z]', '', (name or '').lower()), 'unknown')
    return {'ride': 'indoor_ride', 'run': 'treadmill_run'}.get(s, s) if trainer else s


def detect(raw):
    if raw.get('format') == 'strava_api':
        return True
    acts = raw.get('activities')
    return isinstance(acts, list) and bool(acts) and isinstance(acts[0], dict) \
        and 'start_date_local' in acts[0] and 'elapsed_time' in acts[0]


def validate_raw(raw):
    errs, warns = [], []
    acts = raw.get('activities')
    if not isinstance(acts, list):
        return ['activities missing or not a list'], warns
    for a in acts:
        if not isinstance(a, dict):
            errs.append(f'strava activity {a!r} is not an object')
            break
        miss = [k for k in ('id', 'start_date_local', 'elapsed_time') if a.get(k) in (None, '')]
        if miss:
            errs.append(f"strava activity {a.get('id')} missing {miss}")
            break
    if errs:
        return errs, warns
    est = sum(1 for a in acts if a.get('average_watts') and a.get('device_watts') is False)
    if est:
        warns.append(f'{est} activities have Strava-estimated power (no power meter); their power is ignored')
    return errs, warns


def _ts(s):
    return s.replace('T', ' ').replace('Z', '')[:19] if s else None


def streams(st, use_power):
    """Strava streams (dict or list form) -> canonical streams, or None."""
    if not st:
        return None
    if isinstance(st, list):
        st = {s.get('type'): s for s in st}
    out = {}
    for k in ('time', 'watts', 'heartrate'):
        v = st.get(k)
        v = v.get('data') if isinstance(v, dict) else v
        if v and (k != 'watts' or use_power):
            out[k] = v
    n = {len(v) for v in out.values()}
    return out if out and len(n) == 1 and set(out) != {'time'} else None


def _plain(st):
    """Strava streams (dict or list form) -> {name: values}."""
    if isinstance(st, list):
        st = {s.get('type'): s for s in st}
    return {k: v.get('data') if isinstance(v, dict) else v for k, v in (st or {}).items()}


def recorded(st, use_power):
    """The data types in Strava's streams (recording.channels); estimated power was not recorded."""
    st = _plain(st)
    return recording.channels({k: v for k, v in st.items() if k != 'watts' or use_power})


def activity(a, st=None):
    power = a.get('device_watts') is not False   # False = Strava estimated it; None/True = measured or unknown
    out = dict(
        uid=f"{KEY}:{a['id']}", source=KEY, source_id=str(a['id']),
        start_local=_ts(a['start_date_local']), start_utc=_ts(a.get('start_date')),
        sport=sport(a.get('sport_type') or a.get('type'), a.get('trainer')), sport_raw=a.get('sport_type') or a.get('type'),
        name=a.get('name'), duration_s=a.get('elapsed_time'), moving_s=a.get('moving_time'),
        distance_m=a.get('distance'), elev_gain_m=a.get('total_elevation_gain'),
        avg_hr=a.get('average_heartrate'), max_hr=a.get('max_heartrate'),
        avg_power_w=a.get('average_watts') if power else None,
        np_w=a.get('weighted_average_watts') if power else None,
        calories=a.get('calories'), recorded=recorded(st, power), device=a.get('device_name'), streams=streams(st, power),
        **recording.temperature(_plain(st)),
        # Strava workout type: 1 = race (runs), 11 = race (rides); given but neither: not a race, or no longer one
        race=a['workout_type'] in (1, 11) if 'workout_type' in a else None,
    )
    return {k: v for k, v in out.items() if v not in (None, '')}


def to_canonical(raw, options=None):
    st = {str(k): v for k, v in (raw.get('streams') or {}).items()}
    acts = {a['id']: a for a in raw['activities']}.values()   # one listed twice while paging: the later copy counts
    ath = raw.get('athlete') or {}
    th = dict(ftp_w=ath.get('ftp'), weight_kg=ath.get('weight'))
    out = dict(schema=schema.CANONICAL_SCHEMA,
               meta=dict(source=KEY, adapter='strava_api', pulled_at=raw.get('pulled_at'), mode=raw.get('mode'),
                         since=raw.get('since'), source_detail='Strava API', backfilled=raw.get('backfilled') or []),
               activities=[activity(a, st.get(str(a['id']))) for a in acts],
               thresholds={k: v for k, v in th.items() if v} or None)
    return out
