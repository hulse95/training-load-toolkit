"""The edits by name, with the options each takes, for any front-end (tl fit, fittools, later the dashboard).
apply(f, tool, options) checks the options and returns an edit.Edited. Pure."""
from trainingload.fittools.edits import device, elevation, power, shift, sport, strip
from trainingload.platform.errors import DataError

# tool -> (what it does, the options it takes)
TOOLS = {
    'device': ('change the device the file says recorded it', {'device', 'manufacturer', 'product', 'serial'}),
    'sport': ('change the sport of its sessions and laps', {'sport', 'sport_numbers'}),
    'shift': ('move it in time, or change only its time zone', {'by', 'start', 'utc_offset'}),
    'power': ('scale its power (a meter that read high or low)', {'scale', 'percent'}),
    'spikes': ('remove readings above a limit', {'power_max', 'hr_max', 'cadence_max'}),
    'strip': ('take data out: power, heart_rate, cadence, temperature, gps, serial, developer', {'what'}),
    'elevation': ('set the climb of an indoor session, or move the elevation up or down', {'height', 'gain', 'offset'}),
}


def apply(f, tool, opts):
    """opts: {option: value}, None for an option not given."""
    if tool not in TOOLS:
        raise DataError(f"No tool {tool!r}: {', '.join(TOOLS)}.")
    given = {k: v for k, v in opts.items() if v is not None and v != []}
    extra = sorted(set(given) - TOOLS[tool][1])
    if extra:
        raise DataError(f"tl fit {tool} doesn't take {', '.join('--' + k.replace('_', '-') for k in extra)}.")
    return globals()['_' + tool](f, given)


def _device(f, o):
    maker, product = device.resolve(o.get('device'), o.get('manufacturer'), o.get('product'))
    return device.change(f, maker, product, o.get('serial'))


def _sport(f, o):
    if not o:
        raise DataError('Say which sport: --sport virtual_ride, or --sport-numbers 2,58.')
    return sport.change(f, *sport.codes(o.get('sport'), o.get('sport_numbers')))


def _shift(f, o):
    moves = [k for k in ('by', 'start') if k in o]
    if len(moves) > 1 or not (moves or 'utc_offset' in o):
        raise DataError('Say how to move it: --by 1h30m, or --start 2026-12-18T07:30; and/or --utc-offset +01:00.')
    out = shift.move(f, shift.seconds(o['by']) if 'by' in o else shift.to_start(f, o['start'])) if moves else None
    if 'utc_offset' not in o:
        return out
    tz = shift.time_zone(out.file if out else f, shift.offset(o['utc_offset']))
    if out:
        tz.changes, tz.warnings = out.changes + tz.changes, out.warnings + tz.warnings
    return tz


def _power(f, o):
    if ('scale' in o) == ('percent' in o):
        raise DataError('Say how much: --scale 0.92, or --percent -8.')
    return power.scale(f, o['scale'] if 'scale' in o else 1 + o['percent'] / 100)


def _spikes(f, o):
    return power.spikes(f, dict(power=o.get('power_max'), heart_rate=o.get('hr_max'), cadence=o.get('cadence_max')))


def _strip(f, o):
    return strip.strip(f, o.get('what') or [])


def _elevation(f, o):
    if 'offset' in o:
        if 'height' in o or 'gain' in o:
            raise DataError('--offset moves the elevation there is; --height and --gain set a new one. Not both.')
        return elevation.offset(f, o['offset'])
    if 'gain' not in o:
        raise DataError('Say the climb: --gain 450 [--height 100], or --offset 25 to move the elevation there is.')
    return elevation.ramp(f, o.get('height', 0.0), o['gain'])
