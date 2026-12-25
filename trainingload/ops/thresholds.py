"""Record a threshold from a date: an entry in config.json's thresholds.history (ADR 0028). Every session from that
date is scored with it at the next analysis; the dashboard shows which value each session used. The preview says which
sessions already done change, and what that does to fitness (ADR 0093)."""
from datetime import date

from trainingload.analysis import effect
from trainingload.athlete import config, config_checks
from trainingload.ingestion import samples
from trainingload.ops import changes, result
from trainingload.platform import clock
from trainingload.platform.errors import ConfigError, ToolkitError

NAMES = {'ftp_w': 'FTP', 'lthr': 'threshold heart rate', 'resting_hr': 'resting heart rate', 'run_ftp_w': 'run FTP',
         'run_lthr': 'run threshold heart rate', 'run_threshold_pace': 'run threshold pace', 'swim_css': 'swim threshold pace'}


@changes
def set_(paths, start, values, apply=False):
    """start: a date (YYYY-MM-DD); values: {field: value}, e.g. {"ftp_w": 280}; a value of None removes that field
    from the entry dated `start`."""
    new, before, after, problems = config.prepare_threshold(paths, str(start), values)
    if problems:
        raise ConfigError(f'The threshold has {len(problems)} problem(s):', problems)
    if before == after:
        return result('thresholds.set', f'Nothing to change: thresholds from {start} already have those values.')
    more: dict = {}
    warnings: list = []
    if not apply:   # once applied, the analysis that follows says
        more, warnings = _rescored(paths, new, str(start), values)
    if apply:
        config.write_raw(paths, new)
    vals = ', '.join(f'{k} {v}' for k, v in (after or {}).items() if k != 'from') or 'nothing (entry removed)'
    if 'ftp_w' in values and values['ftp_w'] is not None:
        warnings.append('Update the FTP in Zwift or on your bike computer as well, so workouts there use it.')
    return result('thresholds.set', f"{'Recorded' if apply else 'Record'} thresholds from {start}: {vals}."
                  + (f" (was {', '.join(f'{k} {v}' for k, v in before.items() if k != 'from')})" if before else ''),
                  changes=[dict(before=before, after=after)], warnings=warnings, applied=apply,
                  written=[config.file_path(paths)] if apply else [], follow_up=['analyse'], **more)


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
            shown = f'{int(round(value)) // 60}:{int(round(value)) % 60:02d}' if f in config_checks.PACE_FIELDS else f'{value:g}'
            text += (f' They have no {NAMES[f]} recorded for their own day, so they use the earliest one there is. To keep them '
                     f'about as they are, record the old value first: {shown} from {first}.')
        warnings.append(text)
    return dict(rescored=out, effect=eff), warnings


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
