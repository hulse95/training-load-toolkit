"""The first settings (tl setup, ADR 0105): what to suggest, with the athlete's own answers over it, and writing config.json once."""
from datetime import date

from trainingload.analysis import starting
from trainingload.athlete import config
from trainingload.platform import changelog
from trainingload.platform.errors import DataError


def _baseline(text):
    try:
        start, end = (date.fromisoformat(x.strip()) for x in text.split('..'))
    except ValueError:
        raise DataError(f'Baseline {text!r}: give two dates, like 2026-03-01..2026-05-31.', code='invalid_data') from None
    if end <= start:
        raise DataError(f'Baseline {text!r}: the second day must come after the first.', code='invalid_data')
    return f'Baseline ({start:%b %Y} to {end:%b %Y})', start, end


def propose(master, as_of, goal_ctl=None, baseline=None, lthr=None, resting_hr=None, ftp_w=None):
    """starting.suggest, with these answers in place of its suggestions. Raises DataError for one that can't be."""
    s = starting.suggest(master, as_of)
    cfg, why = s['config'], s['why']
    th = dict(cfg['thresholds'])
    for k, v in (('lthr', lthr), ('resting_hr', resting_hr)):
        if v is not None:
            th[k], why[k] = v, 'yours'
    if resting_hr is not None or ftp_w is not None:
        th['estimate'] = [f for f in th.get('estimate', []) if not (f == 'resting_hr' and resting_hr is not None or f == 'ftp_w' and ftp_w is not None)]
        if not th['estimate']:
            del th['estimate']
    if ftp_w is not None:
        th['history'], why['ftp_w'] = [{'from': str(as_of), 'ftp_w': ftp_w}], 'yours'
    span, goal = cfg['baseline_window'], cfg['goal']
    base = (span['name'], span['start'], span['end'])
    if baseline:
        base, why['baseline_window'] = _baseline(baseline), 'yours'
    if goal_ctl is not None:
        goal, why['goal'] = dict(name='My goal', ctl=goal_ctl), 'yours'
    s['config'] = starting.settings(th, base, goal['ctl'], goal['name'])
    wrong = config.problems_of(s['config'])
    if wrong:
        raise DataError("These settings can't be used; nothing written.", wrong, code='invalid_data')
    return s


def write(paths, cfg):
    """Write a first config.json. Refused where there is one: tl setup never replaces the athlete's settings."""
    if config.exists(paths):
        raise DataError(f'{config.file_path(paths)} is there already, so tl setup leaves it as it is.')
    config.write_raw(paths, cfg)
    changelog.record(paths, 'setup', 'Made config.json: goal, baseline and thresholds', [config.file_path(paths)])
