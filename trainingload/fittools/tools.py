"""The edits by name, with the options each takes, for any front-end (tl fit, fittools, the tl serve dashboard).
apply(f, tool, options, others) checks the options and returns an edit.Edited; others are the files join and merge
take as well. Pure."""
import math

from trainingload.fittools import structure
from trainingload.fittools.edits import combine, device, elevation, gaps, laps, power, repair, shift, sport, strip, trim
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
    'trim': ('keep only part of it: the drive home taken off', {'begin', 'end'}),
    'cut': ('take a stretch out of the middle (a lift, a ferry): a pause there instead', {'begin', 'end'}),
    'laps': ('laps again: every 5 km or 10 min, or at places you name', {'every', 'at'}),
    'join': ('several files into one activity, one after another', {'others'}),
    'merge': ('channels from a second device on the same ride, record by record', {'others', 'take'}),
    'fill-gaps': ('fill the stops with rest, so averages count them and the timer runs', {'over'}),
    'repair': ('make a damaged recording whole: a clock that jumped, a file cut short, a missing session', set()),
}
TAKES_FILES = {'join', 'merge'}
# an option's flag where it isn't --<option> ('from' is a word Python keeps for itself)
FLAGS = dict(begin='--from', end='--to', others='--with', to_format='--format', stops='--stop')


# the type of each option that isn't text, as tl fit's flags give them; LISTS are comma-separated
NUMBERS = dict(manufacturer=int, product=int, serial=int, scale=float, percent=float, power_max=int, hr_max=int,
               cadence_max=int, height=float, gain=float, offset=float, over=int)
LISTS = {'what', 'take'}


def options(tool, given):
    """The options of a form, all text ({'scale': '0.92', 'what': 'gps,serial'}), as apply takes them: numbers as
    numbers, lists as lists, blanks left out. For a front-end without tl fit's flags (the dashboard)."""
    if tool not in TOOLS:
        raise DataError(f"No tool {tool!r}: {', '.join(TOOLS)}.")
    out = {}
    for k, v in given.items():
        if k not in TOOLS[tool][1] or k == 'others':
            raise DataError(f"{tool} doesn't take {k!r}.")
        if isinstance(v, list):
            v = ','.join(str(x) for x in v)
        v = str(v).strip() if v is not None else ''
        if not v:
            continue
        if k in NUMBERS:
            try:
                v = NUMBERS[k](v)
            except ValueError:
                v = None
            if v is None or not math.isfinite(v):
                raise DataError(f"{k.replace('_', ' ')}: {given[k]!r} is not a number.")
        elif k in LISTS:
            v = [x.strip() for x in v.split(',') if x.strip()]
        out[k] = v
    return out


def flag(option):
    return FLAGS.get(option, '--' + option.replace('_', '-'))


def apply(f, tool, opts, others=()):
    """opts: {option: value}, None for an option not given. others: the files of --with, read."""
    if tool not in TOOLS:
        raise DataError(f"No tool {tool!r}: {', '.join(TOOLS)}.")
    given = {k: v for k, v in opts.items() if v is not None and v != [] and k != 'others'}
    if others:
        given['others'] = list(others)
    extra = sorted(set(given) - TOOLS[tool][1])
    if extra:
        raise DataError(f"tl fit {tool} doesn't take {', '.join(flag(k) for k in extra)}.")
    return globals()['_' + tool.replace('-', '_')](f, given)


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


def _places(f, o, need_both):
    recs = structure.records(f)
    if not recs:
        raise DataError('The file has no records with a time.')
    if need_both and not ('begin' in o and 'end' in o):
        raise DataError('Say what to take out: --from and --to, each like +10m, -5m, 12.5km or 2026-12-18T07:30.')
    if not ('begin' in o or 'end' in o):
        raise DataError('Say what to keep: --from and/or --to, each like +10m, -5m, 12.5km or 2026-12-18T07:30.')
    a = structure.point(f, o['begin'], recs) if 'begin' in o else recs[0][0]
    b = structure.point(f, o['end'], recs) if 'end' in o else recs[-1][0]
    if b <= a:
        raise DataError('--to is not after --from.')
    return a, b


def _trim(f, o):
    return trim.trim(f, *_places(f, o, need_both=False))


def _cut(f, o):
    return trim.cut(f, *_places(f, o, need_both=True))


def _laps(f, o):
    return laps.laps(f, every=o.get('every'), at=o.get('at'))


def _join(f, o):
    if not o.get('others'):
        raise DataError('Say what to join it with: --with <file>, once for each.')
    return combine.join([f, *o['others']])


def _merge(f, o):
    if len(o.get('others') or []) != 1:
        raise DataError('Say the one file to take channels from: --with <file>.')
    take = [t.strip() for x in o.get('take') or [] for t in x.split(',') if t.strip()]
    return combine.merge(f, o['others'][0], take)


def _fill_gaps(f, o):
    return gaps.fill(f, o.get('over'))


def _repair(f, o):
    return repair.repair(f)
