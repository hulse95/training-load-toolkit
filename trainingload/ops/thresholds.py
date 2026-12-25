"""Record a threshold from a date: an entry in config.json's thresholds.history (ADR 0028). Every session from that
date is scored with it at the next analysis; the dashboard shows which value each session used. The preview says which
sessions already done change, and what that does to fitness (ADR 0093)."""
from datetime import date

from trainingload.analysis import effect, runs
from trainingload.athlete import config, config_checks
from trainingload.domain import thresholds as domain_thresholds, zone_methods
from trainingload.ingestion import samples
from trainingload.ops import changes, planned_targets, result
from trainingload.platform import clock
from trainingload.platform.errors import ConfigError, DataError, ToolkitError

NAMES = {'ftp_w': 'FTP', 'lthr': 'threshold heart rate', 'resting_hr': 'resting heart rate', 'run_ftp_w': 'run FTP',
         'run_lthr': 'run threshold heart rate', 'run_threshold_pace': 'run threshold pace', 'swim_css': 'swim threshold pace'}


@changes
def set_(paths, start, values, temporary=False, apply=False):
    """start: a date (YYYY-MM-DD); values: {field: value}, e.g. {"ftp_w": 280}; a value of None removes that field
    from the entry dated `start`. temporary: until a test (ADR 0099)."""
    new, before, after, problems = config.prepare_threshold(paths, str(start), values, temporary)
    if problems:
        raise ConfigError(f'The threshold has {len(problems)} problem(s):', problems)
    if before == after:
        return result('thresholds.set', f'Nothing to change: thresholds from {start} already have those values.')
    more: dict = {}
    warnings: list = []
    if not apply:   # once applied, the analysis that follows says
        more, warnings = _rescored(paths, new, str(start), values)
        if back := _date_back(paths, str(start), values):
            more['date_back'] = back
    planned = _targets(paths, new, values)
    if apply:
        planned_targets.write(paths, planned, new)
    if planned['texts']:
        warnings.append(planned_targets.said(planned))
    unit = lambda k, v: '/km' if k == 'run_threshold_pace' and ':' in str(v) and '/' not in str(v) else ''
    shown = lambda e: ', '.join(f'{k} {v}{unit(k, v)}' for k, v in e.items() if k not in ('from', 'temporary'))
    vals = shown(after or {}) or 'nothing (entry removed)'
    if 'ftp_w' in values and values['ftp_w'] is not None:
        warnings.append('Update the FTP in Zwift or on your bike computer as well, so workouts there use it.')
    return result('thresholds.set', f"{'Recorded' if apply else 'Record'} thresholds from {start}: {vals}."
                  + (f' (was {shown(before)})' if before else '') + (' Temporary, until a test.' if temporary else ''),
                  changes=[dict(before=before, after=after)], warnings=warnings, applied=apply,
                  written=[config.file_path(paths), *planned['files']] if apply else [], follow_up=['analyse'],
                  planned=planned['texts'], **more)


def _rescored(paths, new, start, values) -> tuple[dict, list]:
    """({rescored, effect}, warnings) for a preview: what the new thresholds do to the sessions already done."""
    try:
        master, held = samples.recorded(paths)
        if not master.activities:
            return {}, []
        cfg = config.load(paths)
        out, eff = effect.rescored(master, cfg, config.with_thresholds(cfg, new), clock.today(paths), held,
                                   date.fromisoformat(start), list(values))
    except ToolkitError as e:   # the change itself is sound: a problem elsewhere doesn't stop it
        return {}, [f'What this does to the sessions already done could not be worked out: {e}']
    if not out:
        return dict(rescored=dict(sessions=0)), []
    borrowed = out.pop('held')
    warnings = []
    if out['earlier']:
        n = out['earlier']
        text = f"{n} session{'s' if n > 1 else ''} from before {start} would change too."
        for f, (value, first) in borrowed.items():
            shown = f'{int(round(value)) // 60}:{int(round(value)) % 60:02d}{"/100m" if f == "swim_css" else "/km"}' if f in config_checks.PACE_FIELDS else f'{value:g}'
            text += (f' They have no {NAMES[f]} recorded for their own day, so they use the earliest one there is. To keep them '
                     f'about as they are, record the old value first: {shown} from {first}.')
        warnings.append(text)
    return dict(rescored=out, effect=eff), warnings


def _targets(paths, new, values):
    """The planned sessions ahead, with targets from the thresholds in force today once `new` (the config) counts (ADR 0100)."""
    try:
        th = runs.latest(paths).metrics.get('thresholds') or {}
    except DataError:   # no analysis yet, so no targets from one
        return dict(texts=0, files={})
    today, cfg = clock.today(paths), config.raw(paths)

    def in_force(c):
        out = dict(th)
        for f in values:
            entries = [e for e in (c.get('thresholds') or {}).get('history') or [] if e.get(f) and e['from'] <= str(today)]
            if entries:
                out[f] = domain_thresholds.value(f, max(entries, key=lambda e: e['from'])[f])
        return out
    limits = lambda x: {**x, 'zone_limits': zone_methods.limits(cfg.get('zones'), x)}
    was, now = in_force(cfg), in_force(new)
    if now == was:   # dated ahead, or older than one that counts
        return dict(texts=0, files={})
    earlier = [dict(was, **{f: e[1]}) for f in values for e in (th.get('history') or {}).get(f) or []]   # a text may be older than the last change
    return planned_targets.renew(paths, [limits(x) for x in (was, *earlier)], limits(now), today)


def _date_back(paths, start, values):
    """dict(from, sessions, sport) when a value lower than the one a break put in doubt could hold from the first day back: the
    sessions between are scored with the old one (ADR 0099). Else None."""
    try:
        rows = (runs.latest(paths).metrics.get('thresholds') or {}).get('in_doubt') or []
    except DataError:   # no analysis yet
        return None
    for x in rows:
        new = domain_thresholds.value(x['field'], values.get(x['field']))
        n = sum(day < start for day in x['dates'])
        if x['kind'] != 'off' or not new or start <= x['since'] or not n:
            continue
        lower = new > x['value'] if x['field'] in config_checks.PACE_FIELDS else new < x['value']
        if lower or x['temporary']:
            return {'from': x['since'], 'sessions': n, 'sport': x['sport']}
    return None


def date_back_text(r):
    """A preview's `date_back` in a line, for the terminal ('' without one)."""
    x = r.get('date_back')
    if not x:
        return ''
    n, what = x['sessions'], 'ride' if x['sport'] == 'bike' else 'run'
    return (f"{n} {what}{'s' if n > 1 else ''} since your break {'are' if n > 1 else 'is'} still scored with the value before it. To score "
            f"{'them' if n > 1 else 'it'} with this one, use --from {x['from']} instead.")


def rescored_text(r):
    """A preview's `rescored` in a line, for the terminal ('' without one)."""
    x = r.get('rescored')
    if not x:
        return ''
    if not x['sessions']:
        return 'No session already done is scored differently.'
    n = x['sessions']
    return (f"{n} session{'s' if n > 1 else ''} scored differently ({x['first']}{' to ' + x['last'] if x['last'] != x['first'] else ''}): "
            f"{x['tss_before']:,} -> {x['tss_after']:,} TSS.")
