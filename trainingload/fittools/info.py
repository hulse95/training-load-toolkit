"""What a FIT file holds, for a person or an agent to read: devices, sessions, laps, which data each record has.
Position is counted, never given, and serial numbers are only said to be there (ADR 0051)."""
from collections import Counter

from trainingload.domain import devices
from trainingload.fittools import profile as P, validate
from trainingload.platform import fit

CHANNELS = ('heart_rate', 'power', 'cadence', 'speed', 'enhanced_speed', 'distance', 'altitude', 'enhanced_altitude',
            'temperature')


def summary(f, size):
    fid = f.first(P.FILE_ID)
    found = validate.check(f)
    return dict(
        bytes=size, segments=len(f.segments),
        type=P.FILE_TYPES.get(fid.get('type'), fid.get('type')) if fid else None,
        created=when(fid.get('time_created')) if fid else None,
        devices=_devices(f), sessions=[_session(m) for m in f.messages(P.SESSION)],
        laps=sum(1 for _ in f.messages(P.LAP)), records=_records(f),
        developer_fields=_developer_fields(f), messages=dict(Counter(m.name for m in f.messages())),
        valid=not validate.errors(found), findings=found)


def brief(f):
    """The few things an edit changes, to show before and after: devices, sessions, how many records."""
    return dict(devices=_devices(f), sessions=[_session(m) for m in f.messages(P.SESSION)],
                records=sum(1 for _ in f.messages(P.RECORD)), start=when(_first_time(f)))


def _first_time(f):
    s = f.first(P.SESSION)
    return s.get('start_time') if s else next((m.timestamp for m in f.messages(P.RECORD)), None)


def when(v):
    """A FIT date_time as ISO UTC, or the seconds since the device was switched on when it isn't a date."""
    if v is None:
        return None
    return fit.to_datetime(v).isoformat() if fit.is_absolute(v) else f'device time +{v}s'


def _devices(f):
    out, seen = [], set()
    fid = f.first(P.FILE_ID)
    if fid:
        v = fid.values()
        out.append(_device('file', v.get('manufacturer'), v.get('product'), v.get('product_name'), None,
                           'serial_number' in v))
    for m in f.messages(P.DEVICE_INFO):
        v = m.values()
        key = (v.get('device_index'), v.get('manufacturer'), v.get('product'))
        if key in seen:
            continue
        seen.add(key)
        role = 'creator' if v.get('device_index') == P.CREATOR else f"device {v.get('device_index', '?')}"
        out.append(_device(role, v.get('manufacturer'), v.get('product'), v.get('product_name'),
                           v.get('software_version'), 'serial_number' in v))
    return out


def _device(role, maker, product, product_name, software, serial):
    return dict(role=role, name=product_name or devices.name(maker, product), manufacturer=maker, product=product,
                software=software, serial_number='present' if serial else None)


def _session(m):
    v = m.values()
    sp, sub = v.get('sport'), v.get('sub_sport')
    keep = ('total_elapsed_time', 'total_timer_time', 'total_distance', 'total_ascent', 'avg_heart_rate',
            'max_heart_rate', 'avg_power', 'normalized_power', 'total_calories')
    return dict(start=when(v.get('start_time')), sport=fit.sport(sp, sub) if sp is not None else None,
                sport_numbers=[sp, sub], **{k: v[k] for k in keep if k in v})


def _records(f):
    """Counted by field number from each record's raw values: a long ride has tens of thousands."""
    nums = {P.field_number(P.RECORD, k): k for k in CHANNELS}
    lat, long_ = P.field_number(P.RECORD, 'position_lat'), P.field_number(P.RECORD, 'position_long')
    have: Counter[str] = Counter()
    n, gps, first, last = 0, 0, None, None
    for m in f.messages(P.RECORD):
        n += 1
        r = m.raw()
        have.update(name for num, name in nums.items() if r.get(num) is not None)
        gps += r.get(lat) is not None and r.get(long_) is not None
        if m.timestamp is not None:
            first = m.timestamp if first is None else first
            last = m.timestamp
    return dict(count=n, first=when(first), last=when(last), channels=dict(have), gps_points=gps)


def _developer_fields(f):
    out = []
    for m in f.messages(P.FIELD_DESCRIPTION):
        v = m.values()
        out.append(dict(name=v.get('field_name'), units=v.get('units'), index=v.get('developer_data_index'),
                        number=v.get('field_definition_number')))
    return out
