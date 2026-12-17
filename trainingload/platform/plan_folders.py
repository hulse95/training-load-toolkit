"""Which plan is in force: the newest dated folder in 03_Training plan/. One rule for the dashboard and the plan
commands."""
import os, re
from datetime import date


def newest(paths, as_of):
    """The newest plan folder ("YYYY_MM_DD name") dated on or before as_of that has a schedule, or None. A folder whose
    name isn't a real date (2026_13_01) isn't a plan folder."""
    if not os.path.isdir(paths.plans):
        return None
    cands = []
    for name in os.listdir(paths.plans):
        m = re.match(r'(\d{4})_(\d{2})_(\d{2}) ', name)
        try:
            on = date(*map(int, m.groups())) if m else None
        except ValueError:
            on = None
        if on and on <= as_of and os.path.exists(os.path.join(paths.plans, name, 'plan_schedule.csv')):
            cands.append(name)
    return os.path.join(paths.plans, max(cands)) if cands else None
