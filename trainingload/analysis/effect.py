"""What a change to past sessions' load does to fitness, worked out from a run's own files before anything is written
(ADR 0077). An estimate for a preview and for the Data & tools page: the analysis after the change is what counts."""
from datetime import date

from trainingload.domain import load


def own_tss(run, row):
    """A ride's TSS from its power and the FTP in force that day (a row of the run's activities), or None."""
    history = ((run.metrics.get('thresholds') or {}).get('history') or {}).get('ftp_w')
    ftp, np = load.ftp_on(history, row['start'][:10]), float(row['np'] or 0)
    return load.power_tss(np, ftp, float(row['moving_hours'] or row['hours'] or 0) * 3600)[0] if ftp and np else None


def effect(run, new):
    """new: {uid: (its row in the run, its TSS then)}. See domain.load.effect."""
    moved: dict = {}
    for row, tss in new.values():
        day = date.fromisoformat(row['start'][:10])
        moved[day] = moved.get(day, 0.0) + tss - float(row['tss'] or 0)
    return load.effect({date.fromisoformat(r['date']): float(r['tss'] or 0) for r in run.rows('daily')}, moved)
