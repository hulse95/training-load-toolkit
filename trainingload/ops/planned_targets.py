"""The targets written into the planned sessions ahead ("4x8 min 240-255 W"), when a threshold or the zones they come from
change (ADR 0095, 0100). A session's steps are kept as shares of the threshold: only the text people read is written again."""
import os

from trainingload.athlete import config
from trainingload.domain import thresholds as thr, zones
from trainingload.plan import build, library, revise, workout
from trainingload.platform import files, plan_folders
from trainingload.platform.errors import DataError

SPORTS = ('bike', 'run', 'swim', 'other')


def renew(paths, olds, now, today):
    """Planned sessions from today whose text is what one of `olds` gives, with what `now` gives, for write():
    {texts: how many, files: {path: (columns, rows)}}. olds, now:
    thresholds as in metrics.json, with their zone_limits. A text that says something else (written by hand) is left, and a plan's
    own working thresholds count before either."""
    out: dict = dict(texts=0, files={})
    in_force = revise.find_plan(paths, today)
    for folder in dict.fromkeys([*([in_force] if in_force else []), *plan_folders.ahead(paths, today)]):
        path = os.path.join(folder, 'sessions.csv')
        rows = files.read_csv(path) if os.path.exists(path) else []
        if not rows or not {'steps', 'structure', 'date'} <= set(rows[0]):
            continue
        working = build.read_plan_json(folder).get('working_values') or {}
        before, after = [_with(x, working) for x in olds], _with(now, working)
        n = 0
        for r in rows:
            if (r['date'] or '') < str(today) or not r['steps'] or r.get('sport') not in SPORTS:
                continue
            try:
                steps = workout.decode(r['steps'])
                was, new = {library.render(r['sport'], steps, x) for x in before}, library.render(r['sport'], steps, after)
            except (DataError, KeyError, TypeError, ValueError):   # a strength session, or a damaged cell (tl plan reports it)
                continue
            said = zones.fast_first(r['structure'])
            if said in was and said != new:
                r['structure'], n = new, n + 1
        if n:
            out['texts'] += n
            out['files'][path] = (list(rows[0]), [[r[c] for c in rows[0]] for r in rows])
    return out


def _with(th, working):
    base = {**th, **working}
    if base.get('run_threshold_pace'):
        base['run_threshold_pace'] = thr.seconds(base['run_threshold_pace'])
    return base


def write(paths, planned, cfg):
    """Write the new texts and the config they go with: all of them or, if one can't be written, none."""
    was = {p: files.read_bytes(p) for p in planned['files']}
    try:
        for p, (columns, rows) in planned['files'].items():
            files.write_csv(p, columns, rows)
        config.write_raw(paths, cfg)   # last: a file of its own is written whole or not at all
    except BaseException:
        for p, data in was.items():
            if files.read_bytes(p) != data:
                with files.atomic_write(p, 'wb') as f:
                    f.write(data)
        raise


def said(planned):
    n = planned['texts']
    return f"{n} planned session{'s' if n > 1 else ''} from today {'have' if n > 1 else 'has'} new targets."
