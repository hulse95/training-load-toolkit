"""Record a threshold from a date: an entry in config.json's thresholds.history (ADR 0028). Every session from that
date is scored with it at the next analysis; the dashboard shows which value each session used."""
from trainingload.ops import changes, result
from trainingload.platform import config
from trainingload.platform.errors import ConfigError


@changes
def set_(paths, start, values, apply=False):
    """start: a date (YYYY-MM-DD); values: {field: value}, e.g. {"ftp_w": 280}; a value of None removes that field
    from the entry dated `start`."""
    new, before, after, problems = config.prepare_threshold(paths, str(start), values)
    if problems:
        raise ConfigError(f'The threshold has {len(problems)} problem(s):', problems)
    if before == after:
        return result('thresholds.set', f'Nothing to change: thresholds from {start} already have those values.')
    if apply:
        config.write_raw(paths, new)
    vals = ', '.join(f'{k} {v}' for k, v in (after or {}).items() if k != 'from') or 'nothing (entry removed)'
    warnings = []
    if 'ftp_w' in values and values['ftp_w'] is not None:
        warnings.append('Update the FTP in Zwift or on your bike computer as well, so workouts there use it.')
    return result('thresholds.set', f"{'Recorded' if apply else 'Record'} thresholds from {start}: {vals}."
                  + (f" (was {', '.join(f'{k} {v}' for k, v in before.items() if k != 'from')})" if before else ''),
                  changes=[dict(before=before, after=after)], warnings=warnings, applied=apply,
                  written=[config.file_path(paths)] if apply else [], follow_up=['analyse'])
