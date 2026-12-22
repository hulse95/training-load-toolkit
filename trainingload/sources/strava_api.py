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

from trainingload.domain import recording, schema
from trainingload.sources import locations
from trainingload.sources.strava_sports import sport

KEY = 'strava'
METHOD = 'api'   # how the data was got; part of the extract folder's name

# stored without GPS, identity or free text (ADR 0030), as the Strava connector stores its pulls: an agent saves
# Strava's JSON whole into the inbox, and its activities hold start and end points, a map and the athlete's id
DROP = ('map', 'athlete', 'start_latlng', 'end_latlng', 'location_city', 'location_state', 'location_country',
        'photos', 'segment_efforts', 'splits_metric', 'splits_standard', 'laps', 'best_efforts', 'gear', 'description',
        'private_note', 'embed_token', 'similar_activities')   # connectors.strava.DROP (a test keeps them equal)
ATHLETE = ('ftp', 'weight')   # all that is read of the athlete
TRIM_NOTE = 'Strava JSON without GPS, maps, the athlete\'s identity or free text (ADR 0030)'
TRIM_CHECKS_BUNDLE = True   # a trimmed copy must convert to the very same bundle


def _clean(raw, gone):
    """Take out of Strava's JSON what is never read and says who or where: per activity DROP and location keys,
    latlng streams, and all of the athlete but FTP and weight."""
    for a in locations.activities(raw):
        for k in [k for k in DROP if isinstance(a, dict) and k in a]:
            del a[k]
            gone.add(k)
    locations._drop(locations.activities(raw), gone)
    if not isinstance(raw, dict):
        return
    for st in (raw.get('streams') or {}).values() if isinstance(raw.get('streams'), dict) else ():
        if isinstance(st, dict) and 'latlng' in st:
            del st['latlng']
            gone.add('latlng')
        elif isinstance(st, list):
            keep = [x for x in st if not (isinstance(x, dict) and x.get('type') == 'latlng')]
            if len(keep) < len(st):
                st[:] = keep
                gone.add('latlng')
    ath = raw.get('athlete')
    if isinstance(ath, dict):
        for k in [k for k in ath if k not in ATHLETE]:
            del ath[k]
            gone.add('athlete.' + k)


def trim(src, dest):
    return locations.trim(src, dest, _clean)


def has_locations(path):
    return locations.has_locations(path, _clean)


stored_digest, stored_name = locations.stored_digest, locations.stored_name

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
