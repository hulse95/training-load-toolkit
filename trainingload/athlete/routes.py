"""An event's routes (ADR 0113): GPX files the athlete gives a race, in routes/<event id>/, each with a summary beside it (its length,
climbing and profile, worked out once by ops/events.py). The only module that reads or writes them. A route can be a paid file or
start at someone's door: it stays in the data folder, like everything else there."""
import os, re, shutil

from trainingload.platform import files

MAX_FILE = 32 << 20


def folder(paths, event_id):
    return os.path.join(paths.routes, event_id)


def clean_name(name):
    """A name for the file from the one it came with, without its ending: letters, digits, spaces and - _ . ( ) only."""
    base = re.sub(r'\.gpx$', '', re.split(r'[\\/]', str(name or ''))[-1].strip(), flags=re.I)
    return re.sub(r'\s+', ' ', re.sub(r'[^\w .()-]', '_', base)).strip(' .')[:60].strip(' .') or 'route'


def read(paths, event_id):
    """The summaries of an event's routes, by name. One without its GPX, or that can't be read, is left out."""
    top, out = folder(paths, event_id), []
    for n in sorted(os.listdir(top)) if os.path.isdir(top) else ():
        if not n.endswith('.json') or not os.path.isfile(os.path.join(top, n[:-5] + '.gpx')):
            continue
        try:
            got = files.read_json(os.path.join(top, n))
        except (OSError, ValueError):
            continue
        if isinstance(got, dict) and isinstance(got.get('km'), (int, float)):
            out.append(dict(got, name=n[:-5]))
    return out


def save(paths, event_id, name, data, summary):
    """Write a route and its summary. Returns the files written."""
    top = folder(paths, event_id)
    os.makedirs(top, mode=0o700, exist_ok=True)
    gpx, about = os.path.join(top, name + '.gpx'), os.path.join(top, name + '.json')
    with files.atomic_write(gpx, 'wb') as f:
        f.write(data)
    files.write_json(about, summary)
    return [gpx, about]


def remove(paths, event_id, name=None):
    """Remove one route of an event, or all of them. Returns the files that went."""
    top = folder(paths, event_id)
    gone = [os.path.join(top, n) for n in (sorted(os.listdir(top)) if os.path.isdir(top) else ())
            if name is None or n in (name + '.gpx', name + '.json')]
    if name is None:
        shutil.rmtree(top, ignore_errors=True)
        return gone
    for f in gone:
        os.remove(f)
    if os.path.isdir(top) and not os.listdir(top):
        os.rmdir(top)
    return gone
