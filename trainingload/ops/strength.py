"""Record the athlete's strength maxes (ADR 0035): config.json -> strength.history, dated like thresholds. A generated
plan turns a prescription's % of max into kilograms with the max in force on the session's day; without one, loads
are by reps in reserve alone. A max can be given in kg, or estimated from a set ("8x80": 8 reps at 80 kg, Epley)."""
import math, re

from trainingload.ops import changes, result
from trainingload.plan import strength as strength_mod
from trainingload.athlete import config
from trainingload.platform.errors import ConfigError

SET_RE = re.compile(r'^\s*(\d{1,2})\s*[xX×]\s*(\d+(?:\.\d+)?)\s*$')
MAX_REPS = 12   # an estimate from more reps than this is too rough to use


def loadable():
    """The exercises a max means something for: those loaded by % of max or with weight held."""
    return [k for k, v in strength_mod.EXERCISES.items() if v['load'] in ('max', 'added')]


def parse(values):
    """{exercise: kg, "<reps>x<kg>", or None (remove)} -> ({exercise: kg or None}, {exercise: how it was got},
    problems)."""
    out: dict[str, float | None] = {}
    how: dict[str, str] = {}
    problems: list[str] = []
    for ex, v in values.items():
        if ex not in strength_mod.EXERCISES:
            problems.append(f'{ex}: not in the exercise library (tl strength lists them)')
            continue
        if ex not in loadable():
            problems.append(f'{ex}: a bodyweight or timed exercise has no max')
            continue
        if v is None:
            out[ex] = None
            continue
        m = SET_RE.match(str(v))
        if m:
            reps, kg = int(m.group(1)), float(m.group(2))
            if not 1 <= reps <= MAX_REPS:
                problems.append(f'{ex}: estimate from a set of 1 to {MAX_REPS} reps, got {reps}')
                continue
            est = round(strength_mod.estimate_max(reps, kg) * 2) / 2
            out[ex], how[ex] = est, f'estimated from {reps} x {kg:g} kg'
            continue
        try:
            if isinstance(v, bool):   # float(True) is 1.0: not a weight
                raise TypeError
            kg = float(v)
        except (TypeError, ValueError):
            problems.append(f'{ex}: kg (100) or a set, reps x kg (8x80), got {v!r}')
            continue
        if not math.isfinite(kg):
            problems.append(f'{ex}: kg (100) or a set, reps x kg (8x80), got {v!r}')
            continue
        out[ex], how[ex] = kg, 'as given'
    for ex, given in out.items():
        if given is not None and not 0 < given <= 500:
            problems.append(f'{ex}: more than 0 and at most 500 kg, got {given:g}')
    return {k: (int(v) if v is not None and v == int(v) else v) for k, v in out.items()}, how, problems


@changes
def set_(paths, start, values, apply=False):
    """start: a date; values: {exercise: kg, "8x80", or None to remove it from the entry dated start}."""
    vals, how, problems = parse(values)
    if not vals and not problems:
        problems.append('Which exercise? e.g. back_squat=100 or back_squat=8x80')
    if problems:
        raise ConfigError(f'The max has {len(problems)} problem(s):', problems)
    new, before, after, problems = config.prepare_strength(paths, str(start), vals)
    if problems:
        raise ConfigError(f'The max has {len(problems)} problem(s):', problems)
    if before == after:
        return result('strength.set', f'Nothing to change: maxes from {start} already have those values.')
    if apply:
        config.write_raw(paths, new)
    shown = ', '.join(f"{strength_mod.EXERCISES[k]['name']} {v:g} kg" + (f' ({how[k]})' if how.get(k, 'as given') != 'as given' else '')
                      for k, v in vals.items() if v is not None) or 'nothing (removed)'
    return result('strength.set', f"{'Recorded' if apply else 'Record'} strength maxes from {start}: {shown}.",
                  changes=[dict(before=before, after=after)],
                  warnings=['Plans use them when built: tl plan new, or tl plan <folder> for a generated plan.'],
                  applied=apply, written=[config.file_path(paths)] if apply else [])
