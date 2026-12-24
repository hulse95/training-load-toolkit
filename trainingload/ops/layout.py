"""The dashboard's layout, for a front-end that shows it (ADR 0085). Saved as it is made, with no preview and no entry in
the change log: it moves tiles on a page, and nothing about training depends on it. The page has its own Undo."""
from trainingload.athlete import dashboard_layout
from trainingload.ops import BUSY, result
from trainingload.platform import lock


def read(paths):
    return dashboard_layout.read(paths)


def save(paths, layout):
    """Under the lock every change holds: one written meanwhile would take the layout for a part of itself, to be undone."""
    with lock.held(paths.changes_lock, wait=lock.WAIT_S, busy=BUSY):
        dashboard_layout.write(paths, layout)
    return result('layout', 'Layout saved.', applied=True, written=[dashboard_layout.file_path(paths)], follow_up=['dashboard'])
