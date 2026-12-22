"""The parts of the FIT profile the tools name: base types, messages and the fields of the messages an activity
file is made of. Written from Garmin's published protocol and profile documentation (developer.garmin.com/fit);
not copied from the SDK, whose licence doesn't allow it here (ADR 0051). Anything not listed is still read and
written, by number."""

# base type -> (name, size in bytes, struct code, invalid value). Floats are invalid when all bits are set (NaN).
BASE_TYPES = {
    0x00: ('enum', 1, 'B', 0xFF), 0x01: ('sint8', 1, 'b', 0x7F), 0x02: ('uint8', 1, 'B', 0xFF),
    0x83: ('sint16', 2, 'h', 0x7FFF), 0x84: ('uint16', 2, 'H', 0xFFFF), 0x85: ('sint32', 4, 'i', 0x7FFFFFFF),
    0x86: ('uint32', 4, 'I', 0xFFFFFFFF), 0x07: ('string', 1, None, None), 0x88: ('float32', 4, 'f', None),
    0x89: ('float64', 8, 'd', None), 0x0A: ('uint8z', 1, 'B', 0), 0x8B: ('uint16z', 2, 'H', 0),
    0x8C: ('uint32z', 4, 'I', 0), 0x0D: ('byte', 1, None, None), 0x8E: ('sint64', 8, 'q', 0x7FFFFFFFFFFFFFFF),
    0x8F: ('uint64', 8, 'Q', 0xFFFFFFFFFFFFFFFF), 0x90: ('uint64z', 8, 'Q', 0),
}
STRING, BYTE = 0x07, 0x0D

FILE_ID, DEVICE_INFO, SESSION, LAP, RECORD, EVENT, ACTIVITY = 0, 23, 18, 19, 20, 21, 34
FIELD_DESCRIPTION, DEVELOPER_DATA_ID = 206, 207
TIMESTAMP = 253   # the timestamp field of every message that has one, and the base for compressed timestamps

MESSAGES = {
    0: 'file_id', 1: 'capabilities', 2: 'device_settings', 3: 'user_profile', 4: 'hrm_profile', 5: 'sdm_profile',
    6: 'bike_profile', 7: 'zones_target', 8: 'hr_zone', 9: 'power_zone', 12: 'sport', 13: 'training_settings',
    15: 'goal', 18: 'session', 19: 'lap', 20: 'record', 21: 'event', 22: 'source', 23: 'device_info',
    26: 'workout', 27: 'workout_step', 31: 'course', 32: 'course_point', 34: 'activity', 35: 'software',
    49: 'file_creator', 55: 'monitoring', 72: 'training_file', 78: 'hrv', 79: 'user_metrics', 101: 'length',
    104: 'device_aux_battery_info', 140: 'activity_metrics', 141: 'epo_status', 142: 'segment_lap',
    148: 'segment_id', 150: 'segment_point', 160: 'gps_metadata', 29: 'location', 317: 'climb_pro', 206: 'field_description', 207: 'developer_data_id', 216: 'time_in_zone', 285: 'jump',
    312: 'split', 313: 'split_summary',
}

# message -> field -> (name, scale, offset, units)
_TS = {253: ('timestamp', 1, 0, 's'), 254: ('message_index', 1, 0, '')}
FIELDS = {
    FILE_ID: {0: ('type', 1, 0, ''), 1: ('manufacturer', 1, 0, ''), 2: ('product', 1, 0, ''),
              3: ('serial_number', 1, 0, ''), 4: ('time_created', 1, 0, 's'), 5: ('number', 1, 0, ''),
              8: ('product_name', 1, 0, '')},
    DEVICE_INFO: {253: ('timestamp', 1, 0, 's'), 0: ('device_index', 1, 0, ''), 1: ('device_type', 1, 0, ''),
                  2: ('manufacturer', 1, 0, ''), 3: ('serial_number', 1, 0, ''), 4: ('product', 1, 0, ''),
                  5: ('software_version', 100, 0, ''), 6: ('hardware_version', 1, 0, ''),
                  25: ('source_type', 1, 0, ''), 27: ('product_name', 1, 0, '')},
    SESSION: {**_TS, 0: ('event', 1, 0, ''), 1: ('event_type', 1, 0, ''), 2: ('start_time', 1, 0, 's'),
              3: ('start_position_lat', 1, 0, 'semicircles'), 4: ('start_position_long', 1, 0, 'semicircles'),
              5: ('sport', 1, 0, ''), 6: ('sub_sport', 1, 0, ''), 7: ('total_elapsed_time', 1000, 0, 's'),
              8: ('total_timer_time', 1000, 0, 's'), 9: ('total_distance', 100, 0, 'm'),
              11: ('total_calories', 1, 0, 'kcal'), 14: ('avg_speed', 1000, 0, 'm/s'),
              15: ('max_speed', 1000, 0, 'm/s'), 16: ('avg_heart_rate', 1, 0, 'bpm'),
              17: ('max_heart_rate', 1, 0, 'bpm'), 18: ('avg_cadence', 1, 0, 'rpm'), 19: ('max_cadence', 1, 0, 'rpm'),
              20: ('avg_power', 1, 0, 'W'), 21: ('max_power', 1, 0, 'W'), 22: ('total_ascent', 1, 0, 'm'),
              23: ('total_descent', 1, 0, 'm'), 25: ('first_lap_index', 1, 0, ''), 26: ('num_laps', 1, 0, ''),
              29: ('nec_lat', 1, 0, 'semicircles'), 30: ('nec_long', 1, 0, 'semicircles'),
              31: ('swc_lat', 1, 0, 'semicircles'), 32: ('swc_long', 1, 0, 'semicircles'),
              34: ('normalized_power', 1, 0, 'W'), 35: ('training_stress_score', 10, 0, ''),
              36: ('intensity_factor', 1000, 0, ''), 38: ('end_position_lat', 1, 0, 'semicircles'),
              39: ('end_position_long', 1, 0, 'semicircles'), 48: ('total_work', 1, 0, 'J'), 124: ('enhanced_avg_speed', 1000, 0, 'm/s'),
              125: ('enhanced_max_speed', 1000, 0, 'm/s')},
    LAP: {**_TS, 0: ('event', 1, 0, ''), 1: ('event_type', 1, 0, ''), 2: ('start_time', 1, 0, 's'),
          3: ('start_position_lat', 1, 0, 'semicircles'), 4: ('start_position_long', 1, 0, 'semicircles'),
          5: ('end_position_lat', 1, 0, 'semicircles'), 6: ('end_position_long', 1, 0, 'semicircles'),
          7: ('total_elapsed_time', 1000, 0, 's'), 8: ('total_timer_time', 1000, 0, 's'),
          9: ('total_distance', 100, 0, 'm'), 11: ('total_calories', 1, 0, 'kcal'), 13: ('avg_speed', 1000, 0, 'm/s'),
          14: ('max_speed', 1000, 0, 'm/s'), 15: ('avg_heart_rate', 1, 0, 'bpm'), 16: ('max_heart_rate', 1, 0, 'bpm'),
          17: ('avg_cadence', 1, 0, 'rpm'), 18: ('max_cadence', 1, 0, 'rpm'), 19: ('avg_power', 1, 0, 'W'), 20: ('max_power', 1, 0, 'W'),
          21: ('total_ascent', 1, 0, 'm'), 22: ('total_descent', 1, 0, 'm'), 24: ('lap_trigger', 1, 0, ''),
          25: ('sport', 1, 0, ''), 33: ('normalized_power', 1, 0, 'W'), 39: ('sub_sport', 1, 0, ''),
          41: ('total_work', 1, 0, 'J'), 110: ('enhanced_avg_speed', 1000, 0, 'm/s'),
          111: ('enhanced_max_speed', 1000, 0, 'm/s')},
    RECORD: {253: ('timestamp', 1, 0, 's'), 0: ('position_lat', 1, 0, 'semicircles'),
             1: ('position_long', 1, 0, 'semicircles'), 2: ('altitude', 5, 500, 'm'), 3: ('heart_rate', 1, 0, 'bpm'),
             4: ('cadence', 1, 0, 'rpm'), 5: ('distance', 100, 0, 'm'), 6: ('speed', 1000, 0, 'm/s'),
             7: ('power', 1, 0, 'W'), 13: ('temperature', 1, 0, 'C'), 29: ('accumulated_power', 1, 0, 'W'),
             30: ('left_right_balance', 1, 0, ''), 53: ('fractional_cadence', 128, 0, 'rpm'),
             73: ('enhanced_speed', 1000, 0, 'm/s'), 78: ('enhanced_altitude', 5, 500, 'm')},
    EVENT: {253: ('timestamp', 1, 0, 's'), 0: ('event', 1, 0, ''), 1: ('event_type', 1, 0, ''),
            3: ('data', 1, 0, ''), 4: ('event_group', 1, 0, '')},
    ACTIVITY: {253: ('timestamp', 1, 0, 's'), 0: ('total_timer_time', 1000, 0, 's'), 1: ('num_sessions', 1, 0, ''),
               2: ('type', 1, 0, ''), 3: ('event', 1, 0, ''), 4: ('event_type', 1, 0, ''),
               5: ('local_timestamp', 1, 0, 's'), 6: ('event_group', 1, 0, '')},
    12: {0: ('sport', 1, 0, ''), 1: ('sub_sport', 1, 0, ''), 3: ('name', 1, 0, '')},   # the sport message
    101: {253: ('timestamp', 1, 0, 's'), 2: ('start_time', 1, 0, 's')},   # length (a pool length)
    FIELD_DESCRIPTION: {0: ('developer_data_index', 1, 0, ''), 1: ('field_definition_number', 1, 0, ''),
                        2: ('fit_base_type_id', 1, 0, ''), 3: ('field_name', 1, 0, ''), 6: ('scale', 1, 0, ''),
                        7: ('offset', 1, 0, ''), 8: ('units', 1, 0, ''), 14: ('native_field_num', 1, 0, ''),
                        15: ('native_mesg_num', 1, 0, '')},
    DEVELOPER_DATA_ID: {0: ('developer_id', 1, 0, ''), 1: ('application_id', 1, 0, ''),
                        2: ('manufacturer_id', 1, 0, ''), 3: ('developer_data_index', 1, 0, ''),
                        4: ('application_version', 1, 0, '')},
}

# where a file says where someone was, or which device is theirs: read so as to keep it, never shown (ADR 0051)
POSITION = {(RECORD, 0), (RECORD, 1), (SESSION, 3), (SESSION, 4), (SESSION, 29), (SESSION, 30), (SESSION, 31),
            (SESSION, 32), (SESSION, 38), (SESSION, 39), (LAP, 3), (LAP, 4), (LAP, 5), (LAP, 6)}
# other messages that hold a place (the FIT profile): segment laps and points, GPS metadata, ClimbPro climbs, MTB
# jumps, course points, saved locations. A GPS strip clears them too: one left would still say where the ride was
POSITION |= {(142, 3), (142, 4), (142, 5), (142, 6), (142, 25), (142, 26), (142, 27), (142, 28), (150, 1), (150, 2),
             (160, 1), (160, 2), (317, 0), (317, 1), (312, 21), (312, 22), (312, 23), (312, 24), (285, 5), (285, 6), (32, 2), (32, 3), (29, 1), (29, 2)}
SERIAL = {(FILE_ID, 3), (DEVICE_INFO, 3)}
PRODUCT_NAME = {(FILE_ID, 8), (DEVICE_INFO, 27)}
SPORT_MESSAGE, LENGTH = 12, 101
# date_time fields besides every message's timestamp (253): what a time shift moves
DATE_TIMES = {(FILE_ID, 4), (SESSION, 2), (LAP, 2), (ACTIVITY, 5), (LENGTH, 2)}

# the toolkit's sport names -> (sport, sub_sport) to write; platform.fit.sport() reads each back as the same name
SPORTS = {'ride': (2, 0), 'indoor_ride': (2, 6), 'virtual_ride': (2, 58), 'mtb_ride': (2, 8),
          'gravel_ride': (2, 46), 'ebike_ride': (21, 0), 'run': (1, 0), 'treadmill_run': (1, 1), 'trail_run': (1, 3),
          'track_run': (1, 4), 'virtual_run': (1, 58), 'walk': (11, 0), 'hike': (17, 0), 'swim': (5, 17),
          'open_water_swim': (5, 18), 'strength': (10, 20), 'yoga': (10, 43), 'row': (15, 0), 'elliptical': (4, 15),
          'nordic_ski': (12, 0), 'alpine_ski': (13, 0), 'other': (0, 0)}

FILE_TYPES = {1: 'device', 2: 'settings', 3: 'sport', 4: 'activity', 5: 'workout', 6: 'course', 7: 'schedules',
              9: 'weight', 10: 'totals', 11: 'goals', 14: 'blood_pressure', 15: 'monitoring_a', 20: 'activity_summary',
              28: 'monitoring_daily', 32: 'monitoring_b', 34: 'segment', 35: 'segment_list'}
ACTIVITY_FILE = 4
CREATOR = 0   # device_info.device_index of the device that made the file


def message_name(num):
    return MESSAGES.get(num, f'message_{num}')


def field(msg, num):
    """(name, scale, offset, units) of a field, or a name made from its number."""
    return FIELDS.get(msg, {}).get(num) or (f'field_{num}', 1, 0, '')


def field_number(msg, name):
    for num, f in FIELDS.get(msg, {}).items():
        if f[0] == name:
            return num
    raise KeyError(f'{message_name(msg)} has no field {name!r} in the profile')
