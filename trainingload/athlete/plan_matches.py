"""plan_matches.csv in a plan folder: the athlete's corrections of which activity was which planned session (ADR 0026)."""
import os
from datetime import date

from trainingload.platform import files
from trainingload.platform.errors import DataError


def read(folder):
    """plan_matches.csv, if any: date, slot, uid (an activity id; blank = the session was missed), note."""
    path = os.path.join(folder, 'plan_matches.csv')
    if not os.path.exists(path):
        return []
    out = []
    _, rows, lines = files.read_user_csv(path)
    for n, r in zip(lines, rows):
        try:
            date.fromisoformat(r.get('date') or '')
            int(r.get('slot') or 1)
        except ValueError:
            raise DataError(f'plan_matches.csv line {n}: date is YYYY-MM-DD and slot 1 or 2.')
        out.append(dict(date=r['date'], slot=int(r.get('slot') or 1), uid=r.get('uid') or ''))
    return out
