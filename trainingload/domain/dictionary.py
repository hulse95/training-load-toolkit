"""The data dictionary: what every table and column the toolkit can export means (ADR 0045). Pure.

A column is (type, unit, description); the types are Table Schema's (datapackage.org). COLUMNS describes a name wherever
it appears; OVERRIDES, one table's own meaning of it. A new column needs an entry here: tests/test_export.py fails
without one. An export still includes an undescribed column, as text, so nothing is lost meanwhile.
"""
import re

from trainingload.domain.measures import DAILY
from trainingload.domain.zones import ZONE_NAMES

S, N, I, B, D, T = 'string', 'number', 'integer', 'boolean', 'date', 'datetime'
FORMATS = {'start': '%Y-%m-%d %H:%M', 'start_local': '%Y-%m-%d %H:%M:%S', 'start_utc': '%Y-%m-%d %H:%M:%S'}

COLUMNS = {
    # ---- which record
    'uid': (S, '', "The activity's id: its source and that source's own id, e.g. garmin:123"),
    'source': (S, '', 'Where the record came from, e.g. garmin, strava, whoop, manual (added by hand)'),
    'source_id': (S, '', "The activity's id at its source"),
    'source_ids': (S, '', "The uids of every source's record of this session, separated by spaces"),
    'extract_id': (S, '', 'The stored import the record came from (a folder in originals/)'),
    'observed_at': (T, '', 'When the value was read from its source, in UTC'),
    'pulled_at': (S, '', 'When the snapshot was fetched from its source'),
    'id': (S, '', "The row's id"),
    'event_id': (S, '', 'The id of the event in events.csv'),
    'matched_by': (S, '', 'How the activity was matched to the event: linked (by you) or found automatically'),
    'corrected': (S, '', 'The fields you corrected, separated by spaces'),
    # ---- when
    'date': (D, '', 'The day, in local time'),
    'start': (T, '', 'When it started, in local time'),
    'start_local': (T, '', 'When it started, in local time'),
    'start_utc': (T, '', 'When it started, in UTC'),
    'week_start': (D, '', "The week's Monday"),
    'end': (D, '', 'The last day'),
    # ---- what
    'name': (S, '', "The activity's name at its source"),
    'type': (S, '', "The sport, as the toolkit names it (ride, run, hike, ...)"),
    'sport': (S, '', 'The sport group: bike, run, swim, low (easy activity) or other'),
    'sport_raw': (S, '', "The source's own name for the sport"),
    'day_only': (B, '', 'The source gives the day but no time: the start shown is noon'),
    'race': (B, '', 'Marked as a race'),
    'recorded': (S, '', 'What the recording holds (hr, power, cadence, ...), separated by spaces'),
    'device': (S, '', 'The model it was recorded on'),
    'power_meter': (S, '', 'The sensor its power came from, as far as the file names it'),
    'power_meter_id': (S, '', 'Which of your power meters: a code made from its serial number, which it does not reveal'),
    'rpe': (N, '0-10', 'How hard it felt, 0 to 10'),
    'manual_tss': (N, 'TSS', 'The training load you gave it yourself'),
    # ---- how much
    'hours': (N, 'h', 'Duration'),
    'moving_hours': (N, 'h', 'Time in motion'),
    'duration_s': (N, 's', 'Duration'),
    'moving_s': (N, 's', 'Time in motion'),
    'elapsed_s': (N, 's', 'Start to finish, stops included'),
    'signal_gap_s': (N, 's', 'Time under way while the distance signal was lost, which moving_s leaves out'),
    'km': (N, 'km', 'Distance'),
    'distance_m': (N, 'm', 'Distance'),
    'distance_km': (N, 'km', 'Distance'),
    'elev_m': (N, 'm', 'Climbing'),
    'elev_gain_m': (N, 'm', 'Climbing'),
    'elevation_m': (N, 'm', 'Climbing'),
    'calories': (N, 'kcal', 'Energy used, as the source estimates it'),
    'activities': (I, '', 'Number of activities'),
    # ---- heart rate and power
    'avg_hr': (N, 'bpm', 'Average heart rate'),
    'best_5s_w': (N, 'W', 'Best average power over 5 seconds'),
    'best_60s_w': (N, 'W', 'Best average power over 1 minute'),
    'best_300s_w': (N, 'W', 'Best average power over 5 minutes'),
    'best_1200s_w': (N, 'W', 'Best average power over 20 minutes'),
    'max_hr': (N, 'bpm', 'Highest heart rate'),
    'hr_close_10min': (N, 'bpm', "Average heart rate over the last 10 minutes of the session's main effort"),
    'avg_power': (N, 'W', 'Average power'),
    'avg_power_w': (N, 'W', 'Average power'),
    'np': (N, 'W', 'Normalised power: average power weighted towards the hard parts'),
    'np_w': (N, 'W', 'Normalised power: average power weighted towards the hard parts'),
    'if': (N, '', 'Intensity factor: normalised power as a share of threshold power'),
    'intensity_factor': (N, '', "Intensity factor as the source gives it: normalised power as a share of the source's threshold"),
    'seconds': (I, 's', 'The length of the effort'),
    'watts': (N, 'W', 'The best average power held for that long'),
    'window': (S, '', 'The period the best efforts are taken from'),
    'ef': (N, '', "Aerobic efficiency: output per heartbeat (bike: watts per bpm). Compare only within one sport"),
    'setting': (S, '', 'indoor or outdoor (rides)'),
    'warm_hours': (N, 'h', 'Outdoor rides and runs that averaged 25 degC or more at the device'),
    'heat_adapted': (N, '', 'How adapted to heat those days leave the average athlete, 0 to 1: a guide from published averages, not a measurement'),
    'expected_temp_c': (N, 'degC', 'The air temperature you expect on the day'),
    'ef_cool': (N, '', "Aerobic efficiency with what heat cost taken out, by the athlete's own sessions; blank without a temperature or a measurable effect"),
    # ---- load
    'tss': (N, 'TSS', 'Training load (Training Stress Score): an hour at threshold is 100'),
    'vendor_tss': (N, 'TSS', 'Training load as the source reports it'),
    'rated_effort': (N, '', 'How hard you rated the session at the source, from 1 to 10 (perceived effort). It does not change the load'),
    'rated_feel': (N, '', 'How you felt, as rated at the source: 1 very weak, 2 weak, 3 normal, 4 strong, 5 very strong'),
    'rated_source': (S, '', 'Where you rated it: garmin, strava, suunto, ...'),
    'tss_method': (S, '', 'How the load was worked out: power or np, pace, hr (heart rate), rpe, manual, or est (a flat rate per hour)'),
    'ctl_fitness': (N, 'TSS/day', 'Fitness: chronic training load, a 42-day weighted average of daily load'),
    'atl_fatigue': (N, 'TSS/day', 'Fatigue: acute training load, a 7-day weighted average of daily load'),
    'tsb_form': (N, 'TSS/day', 'Form: training stress balance, fitness minus fatigue'),
    'ctl_end_of_week': (N, 'TSS/day', "Fitness at the week's end"),
    'basis': (S, '', 'What the zones are of: power, speed (running) or hr (heart rate, which lags on short efforts)'),
    'anchor': (N, '', 'The threshold they are fractions of that day: watts, metres per second or bpm, as the basis'),
    # ---- long rides (ADR 0086)
    'work_kj': (N, 'kJ', 'Work done on the pedals'),
    'fresh_300s_w': (N, 'W', 'Best 5 minutes started before 1,000 kJ of work'),
    'tired_300s_w': (N, 'W', 'Best 5 minutes started after 1,500 kJ of work'),
    'fresh_1200s_w': (N, 'W', 'Best 20 minutes started before 1,000 kJ of work'),
    'tired_1200s_w': (N, 'W', 'Best 20 minutes started after 1,500 kJ of work'),
    'drift_pct': (N, '%', 'How much less power each heartbeat gave in the second half; steady rides only'),
    'np_half1': (N, 'W', 'Normalised power of the first half, after a 10-minute warm-up'),
    'np_half2': (N, 'W', 'Normalised power of the second half'),
    'hr_half1': (N, 'bpm', 'Average heart rate of the first half, after a 10-minute warm-up'),
    'hr_half2': (N, 'bpm', 'Average heart rate of the second half'),
    # ---- recovery
    'last_night_avg': (N, 'ms', "The night's average heart rate variability (Garmin: RMSSD)"),
    'weekly_avg': (N, 'ms', 'Seven-day average heart rate variability'),
    'baseline_low': (N, 'ms', 'Lower edge of your normal range'),
    'baseline_high': (N, 'ms', 'Upper edge of your normal range'),
    'status': (S, '', "The source's verdict, e.g. BALANCED"),
    'resting_hr': (N, 'bpm', 'Resting heart rate'),
    'min_avg_hr': (N, 'bpm', "The day's lowest averaged heart rate"),
    'max_avg_hr': (N, 'bpm', "The day's highest averaged heart rate"),
    'sleep_score': (N, '0-100', "The source's sleep score"),
    'quality': (S, '', "The source's verdict on the night"),
    'total_min': (N, 'min', 'Time asleep'),
    'deep_min': (N, 'min', 'Deep sleep'),
    'light_min': (N, 'min', 'Light sleep'),
    'rem_min': (N, 'min', 'REM sleep'),
    'awake_min': (N, 'min', 'Time awake during the night'),
    'need_min': (N, 'min', 'Sleep needed, as the source estimates it'),
    'bedtime': (S, '', 'When you fell asleep, local time (HH:MM)'),
    'wake_time': (S, '', 'When you woke, local time (HH:MM)'),
    'respiration': (N, 'breaths/min', 'Average breathing rate'),
    'body_battery_change': (N, '', "Garmin's Body Battery gained overnight"),
    # ---- body
    'weight_kg': (N, 'kg', "Weight: the day's latest weigh-in"),
    'min_kg': (N, 'kg', "The day's lowest weigh-in"),
    'max_kg': (N, 'kg', "The day's highest weigh-in"),
    'entries': (I, '', 'Number of weigh-ins that day'),
    'bmi': (N, 'kg/m2', 'Body mass index'),
    'body_fat_pct': (N, '%', 'Body fat'),
    'body_water_pct': (N, '%', 'Body water'),
    'muscle_mass_kg': (N, 'kg', 'Muscle mass'),
    'bone_mass_kg': (N, 'kg', 'Bone mass'),
    # ---- thresholds
    'ftp_w': (N, 'W', 'Cycling functional threshold power'),
    'ftp_date': (S, '', 'When the source set that cycling threshold power'),
    'lthr': (N, 'bpm', 'Lactate threshold heart rate, cycling'),
    'run_ftp_w': (N, 'W', 'Running functional threshold power'),
    'run_ftp_date': (S, '', 'When the source set that running threshold power'),
    'run_lthr': (N, 'bpm', 'Lactate threshold heart rate, running'),
    'run_threshold_pace': (N, 's/km', 'Running threshold pace'),
    'swim_css': (N, 's/100 m', 'Critical swim speed, as a pace'),
    'vendor': ('object', '', "The source's other figures (VO2max, heart rate zones), as JSON"),
    # ---- events
    'priority': (S, '', 'A, B or C'),
    'target': (S, '', 'Your goal for it'),
    'result': (S, '', 'How it went'),
    'notes': (S, '', 'Your notes'),
    'days_to_go': (I, 'days', 'Days from the analysis to the start (negative: past)'),
    'ctl_before': (N, 'TSS/day', 'Fitness the day before'),
    'atl_before': (N, 'TSS/day', 'Fatigue the day before'),
    'tsb_before': (N, 'TSS/day', 'Form the day before'),
    'act_n': (I, '', 'Number of activities matched to it'),
    'act_hours': (N, 'h', 'Their duration'),
    'act_km': (N, 'km', 'Their distance'),
    'act_elev_m': (N, 'm', 'Their climbing'),
    'act_tss': (N, 'TSS', 'Their training load'),
    # ---- data checks
    'check': (S, '', 'Which check raised it'),
    'uids': (S, '', 'The activities it is about, separated by spaces'),
    'message': (S, '', 'What looks wrong'),
    # ---- the samples and their index
    'file': (S, '', 'The file in this export'),
    'rows': (I, '', 'Number of samples'),
    'columns': (S, '', "The file's columns, separated by spaces"),
    'time_s': (N, 's', 'Time since the start'),
    'power_w': (N, 'W', 'Power'),
    'power_estimated_w': (N, 'W', "Power the source estimated without a power meter: the toolkit doesn't use it"),
    'hr_bpm': (N, 'bpm', 'Heart rate'),
    'cadence_rpm': (N, '1/min', 'Cadence as recorded: pedal turns, or strides of one leg'),
    'speed_mps': (N, 'm/s', 'Speed'),
    'altitude_m': (N, 'm', 'Altitude'),
    'avg_temp_c': (N, 'degC', 'Average temperature at the device, from when it had settled to the air outside'),
    'max_temp_c': (N, 'degC', 'Highest temperature at the device, from when it had settled to the air outside'),
    'temp_c': (N, 'degC', 'Temperature at the device'),
    'grade_pct': (N, '%', 'Gradient'),
    'moving': (B, '', 'Whether the source counts this moment as moving'),
}
OVERRIDES = {
    ('activities', 'source'): (S, '', 'The sources that have this session, e.g. garmin+strava; the first is the one used'),
    ('source_activities', 'sport'): (S, '', 'The sport, as the toolkit names it (ride, run, hike, ...)'),
    ('source_activities', 'duration_s'): (N, 's', "Duration as the source gives it (Garmin leaves stops out)"),
    ('events', 'name'): (S, '', "The event's name"),
    ('events', 'start'): (D, '', 'The first day'),
    ('events', 'type'): (S, '', 'race, test, camp, travel, illness, injury, ...'),
    ('events', 'status'): (S, '', 'past, ongoing or upcoming, or what you set'),
    ('events', 'sport'): (S, '', 'The sport you gave it'),
    ('thresholds', 'max_hr'): (N, 'bpm', 'Maximum heart rate'),
    ('thresholds', 'weight_kg'): (N, 'kg', 'Weight'),
    ('sleep', 'avg_hr'): (N, 'bpm', 'Average heart rate while asleep'),
    ('source_sleep', 'avg_hr'): (N, 'bpm', 'Average heart rate while asleep'),
    ('samples', 'distance_m'): (N, 'm', 'Distance since the start. A recording merged from several starts again at each join'),
}
PATTERNS = [
    (re.compile(r'^z([1-6])_min$'), lambda m: (N, 'min', f"Time in zone {m[1]}: {ZONE_NAMES['z' + m[1]].lower()}")),
    (re.compile(r'^(\d+)(s|min)$'), lambda m: (N, 'W', f"Best average power over {m[1]} {'seconds' if m[2] == 's' else 'minutes'}")),
    (re.compile(r'^(bike|run|swim|low|other)_(hours|km)$'), lambda m: (N, 'h' if m[2] == 'hours' else 'km',
     f"{'Duration' if m[2] == 'hours' else 'Distance'} of {dict(bike='rides', run='runs', swim='swims', low='easy activity (walks, yoga)', other='other sports')[m[1]]}")),
]

# table -> (title, what one row is, primary key). Every table an export writes
TABLES = {
    'activities': ('Training sessions', 'One row per session the analysis counts, once however many devices or platforms recorded it, with its training load.', ['uid']),
    'daily_load': ('Fitness, fatigue and form', 'One row per day.', ['date']),
    'weekly_summary': ('Weekly totals', 'One row per week, from Monday.', ['week_start']),
    'aerobic_efficiency': ('Aerobic efficiency', 'One row per steady session with power or pace and heart rate.', []),
    'power_curve': ('Best power', 'One row per sport and period: the best average power for each length of effort.', ['window', 'sport']),
    **{m.table: (m.title, f'One row per {m.row}, from the source you prefer.', ['date']) for m in DAILY.values()},
    'events': ('Races and other events', 'One row per event you recorded, with your form going in and what you did.', ['id']),
    'event_activities': ('Activities of each event', 'One row per event and activity.', ['event_id', 'uid']),
    'data_checks': ('Data checks', 'One row per thing that looked wrong in the data.', ['id']),
    'heat_exposure': ('Time in the heat', 'One row per day with outdoor riding or running in the heat, or with some adaptation to it left.', ['date']),
    'time_in_zones': ('Time in zones', 'One row per session with second-by-second samples: the minutes in each training zone.', ['uid']),
    'durability': ('Durability and heart-rate drift', 'One row per ride of 75 minutes or more with second-by-second power: its best efforts fresh and tired, and its drift.', ['uid']),
    'source_activities': ('Activities, from every source', "One row per activity per source: the same ride from Garmin and Strava is two rows.", ['uid']),
    'source_power_curves': ('Best power per activity', 'One row per activity and length of effort.', ['uid', 'seconds']),
    **{f'source_{k}': (f'{m.title}, from every source', f'One row per {m.row.split()[0]} and source.', ['date', 'source'])
       for k, m in DAILY.items()},
    'thresholds': ('Thresholds reported by your sources', 'One row per import: the thresholds the source held that day.', []),
    'samples': ('Second-by-second samples', 'One row per activity that has a file of samples.', ['uid']),
}


def column(table, name):
    """(type, unit, description) of a table's column, or None if nobody has described it."""
    if (table, name) in OVERRIDES:
        return OVERRIDES[table, name]
    if name in COLUMNS:
        return COLUMNS[name]
    for pattern, describe in PATTERNS:
        m = pattern.match(name)
        if m:
            return describe(m)
    return None


def field(table, name):
    """The column as a Table Schema field descriptor. `unit` is ours: the standard allows extra properties."""
    kind, unit, text = column(table, name) or (S, '', '')
    out = dict(name=name, type=kind, **({'description': text} if text else {}), **({'unit': unit} if unit else {}))
    if kind == T:
        out['format'] = FORMATS.get(name, '%Y-%m-%dT%H:%M:%SZ')
    return out
