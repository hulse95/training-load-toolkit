"""Read a plan folder (plan.json, sessions.csv) and the analysis run it starts from; write plan_schedule.csv and
projected_ctl.png next to them. The projection continues the run's own CTL/ATL with the same model."""
import os
from datetime import datetime, timedelta

from trainingload.analysis import runs
from trainingload.analysis.runs import latest_run
from trainingload.domain import schema, thresholds as thr
from trainingload.platform import files
from trainingload.platform.errors import DataError
from trainingload.plan import projection

PLAN_VERSION = '1.2'   # bump when plan_schedule.csv or plan_meta.json change (and add a CHANGELOG.md entry)


def build(paths, folder):
    """Returns (rows, summary dict)."""
    folder = os.path.abspath(folder)
    meta = read_plan_json(folder)
    start = datetime.strptime(meta['start'], '%Y-%m-%d').date()
    run_dir = os.path.join(paths.runs, meta['analysis_run']) if meta.get('analysis_run') else latest_run(paths)
    if not os.path.isdir(run_dir):
        raise DataError(f'plan.json analysis_run: no analysis run {os.path.basename(run_dir)!r} in {paths.runs}')
    runs.check(run_dir)   # a run in a format this toolkit can't read is a clear error, not a KeyError
    if not os.path.exists(os.path.join(folder, 'sessions.csv')):
        raise DataError(f'No sessions.csv in {folder} (start from examples/plan/).')
    hist = files.read_csv(os.path.join(run_dir, 'daily_load.csv'))
    goal = (files.read_json(os.path.join(run_dir, 'config_used.json')) or {}).get('goal', {}).get('ctl')
    sessions = projection.parse_sessions(files.read_csv(os.path.join(folder, 'sessions.csv')), meta.get('sport'))
    prev = [h for h in hist if h['date'] < str(start)]   # the last day of history before the plan
    if not prev:
        raise DataError(f'The analysis run {os.path.basename(run_dir)} has no history before {start}.')
    # the run ends at its as-of date; days between it and the plan's start have no recorded training, so they are rest
    last = datetime.strptime(prev[-1]['date'], '%Y-%m-%d').date()
    gap_days = (start - last).days - 1
    ctl0, atl0 = projection.rest(float(prev[-1]['ctl_fitness']), float(prev[-1]['atl_fatigue']), gap_days)
    rows = projection.project(sessions, start, ctl0, atl0)
    files.write_csv(os.path.join(folder, 'plan_schedule.csv'), projection.COLUMNS, rows)
    goal_date = projection.goal_date(rows, goal)
    # what the schedule was built from, stamped with the builder's version (no clock: the same inputs give the same file)
    meta_out = dict(plan_version=PLAN_VERSION, run=os.path.basename(run_dir), start=str(start), end=str(rows[-1][2]),
                    gap_days=gap_days, start_ctl=round(ctl0, 1), start_atl=round(atl0, 1), goal_ctl=goal,
                    goal_date=str(goal_date) if goal_date else None, weeks=projection.weeks(rows))
    files.write_json(os.path.join(folder, 'plan_meta.json'), meta_out)
    chart(folder, start, hist, rows, goal)
    return rows, dict(meta_out, start_ctl=ctl0, goal=goal, goal_date=goal_date, out=os.path.join(folder, 'plan_schedule.csv'))


def read_plan_json(folder):
    """plan.json, validated: start (a date), analysis_run (a run folder name or null), sport (a sport group, optional),
    working (the thresholds the sessions are written against, e.g. {"ftp_w": 250} or {"run_threshold_pace": "4:15"};
    the older working_ftp still works), notes. Adds working_values: {field: number}."""
    path = os.path.join(folder, 'plan.json')
    try:
        meta = files.read_json(path)
    except ValueError as e:
        raise DataError(f'{path} is not valid JSON: {e}')
    if meta is None:
        raise DataError(f'No plan.json in {folder} (start from examples/plan/).')
    problems = []
    if not isinstance(meta, dict):
        raise DataError('plan.json must be a JSON object (see examples/plan/plan.json).')
    try:
        datetime.strptime(str(meta.get('start')), '%Y-%m-%d')
    except ValueError:
        problems.append(f"start: expected a date \"YYYY-MM-DD\" (a Monday), got {meta.get('start')!r}")
    if meta.get('analysis_run') is not None and not isinstance(meta['analysis_run'], str):
        problems.append('analysis_run: expected a run folder name or null (the latest run)')
    if meta.get('sport') is not None and meta['sport'] not in schema.GROUPS:
        problems.append(f"sport: expected one of {', '.join(schema.GROUPS)} or null, got {meta['sport']!r}")
    meta['working_values'], bad = thr.working(meta)
    problems += bad
    if problems:
        raise DataError(f'plan.json has {len(problems)} problem(s):', problems)
    return meta


def chart(folder, start, hist, rows, goal):
    import matplotlib
    matplotlib.use('Agg')
    import matplotlib.pyplot as plt
    BLUE, ORANGE, INK2 = '#257de0', '#f47230', '#666666'
    lo = str(start - timedelta(days=120))
    H = [(datetime.strptime(h['date'], '%Y-%m-%d').date(), float(h['ctl_fitness'])) for h in hist if lo <= h['date'] < str(start)]
    fig, ax = plt.subplots(figsize=(11, 4))
    for side in ('top', 'right'):
        ax.spines[side].set_visible(False)
    ax.grid(color='#eeeeee')
    ax.plot([h[0] for h in H], [h[1] for h in H], color=BLUE, lw=2, label='Fitness (CTL): actual')
    ax.plot([r[2] for r in rows], [r[7] for r in rows], color=BLUE, lw=2, ls='--', label='Fitness (CTL): planned')
    if goal:
        ax.axhline(goal, color=ORANGE, lw=1.2, ls=':', label=f'Goal CTL {goal}')
    ax.set_title(f"Plan from {start:%d %b %Y}: projected fitness", loc='left', fontweight='bold')
    ax.legend(frameon=False, loc='upper left')
    ax.tick_params(colors=INK2)
    fig.tight_layout(); fig.savefig(os.path.join(folder, 'projected_ctl.png'), dpi=130); plt.close(fig)
