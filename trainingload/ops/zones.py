"""How the training zones are set, per sport and by power, pace or heart rate (config.json -> zones, ADR 0095). The preview
has the zones before and after side by side, and what the new ones do to the time in zones of the sessions already done.
Applying it also writes the new targets into the planned sessions ahead. Nobody's TSS changes: that comes from thresholds."""
import copy, os
from datetime import timedelta

from trainingload.analysis import compute, runs
from trainingload.athlete import config, config_checks
from trainingload.domain import thresholds as thr, zone_methods as zm
from trainingload.domain.zones import ZONES
from trainingload.ingestion import samples
from trainingload.ops import changes, result
from trainingload.plan import build, library, revise, workout
from trainingload.platform import clock, files, plan_folders
from trainingload.platform.errors import ConfigError, DataError, ToolkitError

SPORT_WORDS = {'bike': 'cycling', 'run': 'running', 'other': 'other sports'}
BY_WORDS = {'power': 'power', 'speed': 'pace', 'hr': 'heart rate'}
UNITS = {'power': 'W', 'speed': 'seconds per km', 'hr': 'bpm'}
DAYS = 90


def listing(paths):
    """The zones in force per sport and channel, and the methods to choose from."""
    th = _thresholds(paths)
    return dict(zones=[dict(z, by=BY_WORDS[z['channel']], unit=UNITS[z['channel']], rows=_rows(z['tops'])) for z in zm.tables(_chosen(paths), th)],
                methods={ch: [dict(id=k, name=v['name'], needs_max_hr=bool(v.get('of'))) for k, v in m.items()] + [dict(id=zm.OWN, name=zm.OWN_NAME, needs_max_hr=False)]
                         for ch, m in zm.METHODS.items()})


def _chosen(paths):
    z = config.raw(paths).get('zones')
    return z if isinstance(z, dict) else {}


def _thresholds(paths):
    return runs.latest(paths).metrics.get('thresholds') or {}


def _rows(tops):
    return [dict(zone=r['zone'], name=r['name'], limits=r['after']) for r in zm.rows(tops, tops)]


@changes
def set_(paths, sport, channel, method, max_hr=None, tops=None, apply=False, today=None):
    """sport: bike, run or other; channel: power, speed or hr. method: one of zone_methods.METHODS[channel], or own with tops: the
    tops of zones 1 to 5 (or 1 to 4: five zones) in watts, seconds per km or bpm. They are kept as shares of the threshold, so
    they move with it."""
    today = today or clock.today(paths)
    if channel not in zm.CHANNELS.get(sport, ()):
        raise DataError(f'{sport} {channel}: zones are set for ' + ', '.join(f'{s} {c}' for s, cs in zm.CHANNELS.items() for c in cs))
    if method != zm.OWN and method not in zm.METHODS[channel]:
        raise DataError(f'{method}: choose from {", ".join([*zm.METHODS[channel], zm.OWN])}')
    th, was = _thresholds(paths), _chosen(paths)
    before = _table(was, th, sport, channel)
    choice: dict = {'method': method}
    if method == zm.OWN:
        try:
            choice['tops'] = zm.own(channel, before['anchor'], tops or [])
        except ValueError as e:
            raise DataError(f'{e}.') from None
    elif zm.METHODS[channel][method].get('of'):
        if not max_hr:
            raise DataError('This method needs your maximum heart rate: the highest you have really seen, not one worked out from age.')
        if max_hr <= before['anchor']:
            raise DataError(f"A maximum heart rate of {max_hr:g} isn't above your threshold heart rate ({before['anchor']:g}).")
        choice['max_hr'] = max_hr
    new = copy.deepcopy(config.raw(paths))
    mine = {**was, sport: {**(was.get(sport) or {}), channel: choice}}
    if method == 'standard':   # nothing recorded is the standard
        del mine[sport][channel]
    mine = {s: v for s, v in mine.items() if v}
    new.pop('zones', None)
    if mine:
        new['zones'] = mine
    problems = config.problems_of(new)
    if problems:
        raise ConfigError(f'The zones have {len(problems)} problem(s):', problems)
    label = f'{SPORT_WORDS[sport]} by {BY_WORDS[channel]}'
    after = _table(mine, th, sport, channel)
    if mine == was:
        return result('zones.set', f'Nothing to change: {label} already has these zones.')
    more, warnings = ({}, []) if apply else _time(paths, was, mine, sport, channel, today)
    planned = _retarget(paths, was, mine, today, apply)
    if apply:
        config.write_raw(paths, new)
    if planned['texts']:
        n = planned['texts']
        warnings.append(f"{n} planned session{'s' if n > 1 else ''} from today {'have' if n > 1 else 'has'} new targets.")
    return result('zones.set', f"Set the zones for {label}: {after['name']}.",
                  changes=[dict(before=before, after=after)], warnings=warnings, applied=apply,
                  written=([config.file_path(paths)] + planned['files']) if apply else [], follow_up=['analyse'],
                  zones=dict(channel=channel, rows=zm.rows(before['tops'], after['tops'])), planned=planned['texts'], **more)


def _table(chosen, th, sport, channel):
    got = next((z for z in zm.tables(chosen, th) if (z['sport'], z['channel']) == (sport, channel)), None)
    if not got:
        raise DataError(f'There is no threshold yet for {SPORT_WORDS[sport]} by {BY_WORDS[channel]}: record it first (tl thresholds set).')
    return got


def _time(paths, was, mine, sport, channel, today) -> tuple[dict, list]:
    """The preview's time in zones, before and after: every session judged by this channel, scored both ways."""
    try:
        master, held = samples.recorded(paths)
        if not master.activities:
            return {}, []
        rows, th = compute.scored(master, config.load(paths), today, held)
        since = today - timedelta(days=DAYS)
        old, now = ([z for z in compute.zone_rows(rows, th, held, c) if z['basis'] == channel and zm.group(z['sport']) == sport]
                    for c in (was, mine))
    except ToolkitError as e:   # the change itself is sound
        return {}, [f'What this does to the sessions already done could not be worked out: {e}']
    total = lambda zs: {k: round(sum(z['minutes'][k] for z in zs if z['date'] > since)) for k in ZONES}
    moved = sum(1 for a, b in zip(old, now) if a['minutes'] != b['minutes'])
    return dict(time=dict(days=DAYS, sessions=moved, before=total(old), after=total(now))), []


def _retarget(paths, was, mine, today, write):
    """Planned sessions from today whose written targets are the zones' as they were, with the new ones: {texts: how many,
    files}. One whose text says something else (written by hand) is left."""
    out: dict = dict(texts=0, files=[])
    th = _thresholds(paths)
    in_force = revise.find_plan(paths, today)
    for folder in dict.fromkeys([*([in_force] if in_force else []), *plan_folders.ahead(paths, today)]):
        path = os.path.join(folder, 'sessions.csv')
        if not os.path.exists(path):
            continue
        rows, n = files.read_csv(path), 0
        if not rows or not {'steps', 'structure', 'date'} <= set(rows[0]):
            continue
        meta = build.read_plan_json(folder)
        base = {**th, **(meta.get('working_values') or {})}
        if base.get('run_threshold_pace'):
            base['run_threshold_pace'] = thr.seconds(base['run_threshold_pace'])
        olds, news = (dict(base, zone_limits=zm.limits(c, th)) for c in (was, mine))
        for r in rows:
            if (r['date'] or '') < str(today) or not r['steps'] or r.get('sport') not in ('bike', 'run', 'swim', 'other'):
                continue
            try:
                steps = workout.decode(r['steps'])
                old, now = library.render(r['sport'], steps, olds), library.render(r['sport'], steps, news)
            except (DataError, KeyError, TypeError, ValueError):   # a strength session, or a damaged cell (tl plan reports it)
                continue
            if r['structure'] == old != now:
                r['structure'], n = now, n + 1
        if n:
            out['texts'] += n
            out['files'].append(path)
            if write:
                files.write_csv(path, list(rows[0]), [[r[c] for c in rows[0]] for r in rows])
    return out


def shown(channel, limits):
    """A zone's [from, to] as people read it: '140-190 W', 'slower than 5:33/km', '172+ bpm'."""
    if limits is None:
        return 'not used'
    lo, hi = limits
    if channel == 'speed':
        say = lambda v: f'{v // 60}:{v % 60:02d}'
        return f'slower than {say(hi)}/km' if lo is None else f'faster than {say(lo)}/km' if hi is None else f'{say(lo)}-{say(hi)}/km'
    u = 'W' if channel == 'power' else 'bpm'
    return f'under {hi} {u}' if lo is None else f'{lo}+ {u}' if hi is None else f'{lo}-{hi} {u}'


def parse_tops(channel, values):
    """Limits as typed: numbers, or paces like 5:30."""
    out = []
    for v in values:
        n = config_checks.pace_seconds(str(v).strip()) if channel == 'speed' else _number(v)
        if not n or n <= 0:
            raise DataError(f'{v!r}: expected ' + ('a pace like 5:30 (min:sec per km)' if channel == 'speed' else 'a number'))
        out.append(n)
    return out


def _number(v):
    try:
        return float(v)
    except (TypeError, ValueError):
        return None
