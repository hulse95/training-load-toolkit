"""event_activities.csv: which activities an event was (ADR 0014). The only module that reads or writes it.

One row per (event_id, uid): the event's id in events.csv, and the activity's key in the master ("garmin:123"), with
an optional note. For an event with links, they are its sessions; without, the analysis matches them itself
(compute.race_sessions). A link to an id events.csv doesn't have is reported and left out. Split from events.py
(ADR 0034).
"""
import csv, io, os, re

from trainingload.platform import files
from trainingload.platform.errors import ConfigError
from trainingload.platform.events import ID_RE

UID_RE = re.compile(r'^[a-z][a-z0-9_]*:\S+$')
LINK_COLUMNS = ['event_id', 'uid', 'note']


def links_path(paths):
    return paths.event_links_file


def read_links(paths):
    """([{event_id, uid, note}], problems) from event_activities.csv; a repeated pair counts once. No file: ([], [])."""
    path = paths.event_links_file
    if not os.path.exists(path):
        return [], []
    try:
        rd = csv.DictReader(io.StringIO(files.read_user_text(path)))
    except ConfigError as e:
        return [], [str(e)]
    head = [h.strip().lower() for h in (rd.fieldnames or [])]
    if 'event_id' not in head or 'uid' not in head:
        return [], ['event_activities.csv: the first line must name the columns (event_id,uid,note)']
    rows = list(rd)
    out, problems, seen = [], [], set()
    for i, r in enumerate(rows, start=2):
        r = {k.strip().lower(): (v or '').strip() for k, v in r.items() if k}
        if not any(r.values()) or r.get('event_id', '').startswith('#'):
            continue
        key = (r.get('event_id', '').lower(), r.get('uid', ''))
        if not ID_RE.match(r.get('event_id', '')):
            problems.append(f'event_activities.csv line {i}: event_id {r.get("event_id")!r} is not an event id')
        elif not UID_RE.match(r.get('uid', '')):
            problems.append(f'event_activities.csv line {i}: uid {r.get("uid")!r} is not an activity id like garmin:123')
        elif key not in seen:
            seen.add(key)
            out.append(dict(event_id=r['event_id'], uid=r['uid'], note=r.get('note', '')))
    return out, problems


def load_links(paths, events):
    """(links whose event exists, problems): format problems and links to an id no event has."""
    links, problems = read_links(paths)
    ids = {e['id'].lower(): e['id'] for e in events}
    good = []
    for ln in links:
        if ln['event_id'].lower() in ids:
            good.append(dict(ln, event_id=ids[ln['event_id'].lower()]))
        else:
            problems.append(f"event_activities.csv: {ln['uid']} is linked to {ln['event_id']!r}, which no event in events.csv has")
    return good, problems


def write_links(paths, links):
    rows = sorted(links, key=lambda ln: (ln['event_id'], ln['uid']))
    files.write_csv(paths.event_links_file, LINK_COLUMNS, [[ln['event_id'], ln['uid'], ln.get('note', '')] for ln in rows],
                    encoding='utf-8-sig')


def link(paths, event_id, uids, note=''):
    """Add (event_id, uid) links; returns the uids that were new. The caller checks the event and uids exist."""
    links, problems = read_links(paths)
    if problems:
        raise ConfigError(f'event_activities.csv has {len(problems)} problem(s); fix them first:', problems)
    have = {(ln['event_id'].lower(), ln['uid']) for ln in links}
    new = [u for u in dict.fromkeys(uids) if (event_id.lower(), u) not in have]
    if new:
        write_links(paths, links + [dict(event_id=event_id, uid=u, note=note) for u in new])
    return new


def unlink(paths, event_id, uids=None):
    """Remove links of event_id (those uids, or all); returns the uids removed."""
    links, problems = read_links(paths)
    if problems:
        raise ConfigError(f'event_activities.csv has {len(problems)} problem(s); fix them first:', problems)
    gone = [ln for ln in links if ln['event_id'].lower() == event_id.lower() and (uids is None or ln['uid'] in uids)]
    if gone:
        write_links(paths, [ln for ln in links if ln not in gone])
    return [ln['uid'] for ln in gone]
