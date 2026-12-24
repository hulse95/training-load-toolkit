"""dashboard_layout.json: how the athlete arranged the dashboard's tiles (ADR 0085). The only module that reads or writes
it. {"v": 1, "tabs": {page: [tiles in order]} or null, "w": {tile: columns of 12}}; without the file, the layout is the one
the page is made with. Which pages, tiles and widths there are only the page knows: it leaves out what it doesn't have."""
import os, re

from trainingload.platform import files
from trainingload.platform.errors import DataError

NAME = re.compile(r'[a-z][a-z0-9-]{0,40}')
MOST = 200   # tiles


def file_path(paths):
    return paths.dashboard_layout_file


def _name(x):
    return isinstance(x, str) and bool(NAME.fullmatch(x))


def clean(got):
    """The layout in got with what can't be one left out, or None where nothing is changed from the default."""
    if not isinstance(got, dict):
        return None
    tabs, w = got.get('tabs'), got.get('w')
    tabs = {k: [x for x in v if _name(x)][:MOST] for k, v in list(tabs.items())[:MOST]
            if _name(k) and isinstance(v, list)} if isinstance(tabs, dict) else None
    w = {k: v for k, v in list(w.items())[:MOST] if _name(k) and type(v) is int and 1 <= v <= 12} if isinstance(w, dict) else {}
    return dict(v=1, tabs=tabs or None, w=w) if tabs or w else None


def read(paths):
    """The athlete's layout, or None for the default: also when the file can't be read, as a dashboard matters more than
    its order."""
    try:
        return clean(files.read_json(paths.dashboard_layout_file))
    except (OSError, ValueError, RecursionError):
        return None


def write(paths, layout):
    """Keep the layout; None takes the file away, for the default."""
    if layout is not None and not isinstance(layout, dict):
        raise DataError('layout: expected an object, or null for the default')
    keep = clean(layout)
    if keep:
        files.write_json(paths.dashboard_layout_file, keep)
    elif os.path.exists(paths.dashboard_layout_file):
        os.remove(paths.dashboard_layout_file)
    return keep
