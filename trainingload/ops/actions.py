"""The actions due (ADR 0053): threshold tests and weigh-ins, from the latest analysis, the plans and the events.
Reads only. tl actions, tl status, the dashboard and an assistant show the same list."""
from datetime import date

from trainingload.analysis import runs
from trainingload.athlete import config
from trainingload.dashboard import actions as gather
from trainingload.dashboard.build import read_events
from trainingload.platform import clock
from trainingload.platform.errors import DataError

URGENT = ('overdue', 'due', 'soon')


def listing(paths, today=None):
    """{ok, as_of, actions: [...], due: how many are due or overdue}. The analysis gives what was measured when; the
    plans and events as they are now say what is planned."""
    today = today or clock.today(paths)
    run_dir = runs.latest_run(paths)
    if not run_dir:
        raise DataError('No analysis yet: run tl analyse first.', code='not_found')
    run = runs.Run(run_dir)
    m = run.metrics
    if 'measured' not in m:
        raise DataError('The last analysis is older than actions: run tl analyse.', code='needs_analysis')
    cfg = dict(run.config, **{k: v for k, v in config.load_optional(paths).items() if k in ('goal', 'test_protocol')})
    acts = gather.gather(paths, m, cfg, gather.with_limits(paths, read_events(run_dir, run.config)), max(today, date.fromisoformat(m['as_of'])))
    return dict(ok=True, as_of=m['as_of'], actions=acts, due=sum(1 for a in acts if a['status'] in ('overdue', 'due')))


def headline(a):
    """One line for an action: 'FTP test: due 11 Jan, planned for Mon 11 Jan (FTP ramp test)'."""
    when = date.fromisoformat(a['due'])
    if a['kind'] == 'in_doubt' or a.get('temporary'):
        return f"{a['label']} since {when:%a %d %b}"
    if a['kind'] == 'threshold':
        return f"{a['label']} from your {'run' if a['sport'] == 'run' else 'ride'} on {when:%a %d %b}"
    day = date.fromisoformat(a['day']) if a.get('day') else None
    word = {'overdue': 'overdue since', 'due': 'due', 'soon': 'due', 'planned': 'due', 'ok': 'next due'}[a['status']]
    out = f"{a['label']}: {word} {when:%a %d %b}"
    if a['status'] == 'planned' and day:
        out += f", planned for {day:%a %d %b}" + (f" ({a['planned']})" if a.get('planned') and a['planned'] != a['label'] else '')
    elif day and day != when:
        out += f", best on {day:%a %d %b}"
    return out
