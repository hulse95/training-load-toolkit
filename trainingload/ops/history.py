"""The athlete's own files as they were before each change, so any change can be undone (ADR 0071).

ops.changes takes a snapshot of them before an operation writes and hands it to keep(), which stores the files the
operation changed, byte for byte, in history/<id>/: files/<name> as it was, and change.json saying what the change was and the hash
of every file before and after it (None: not there). ops/undo.py puts them back. The files are the ones a backup
calls the athlete's own: settings, events, links, corrections, reviews, your time and the plans.

Leaving activities out, bringing them back and sessions added by hand change none of those files, but the manifest, which
is never put back whole (it also lists the imports since). They are kept as `reverse` in change.json instead:
{count, activities}, whether undoing makes these activities count again, or leaves them out (ADR 0083).

The last KEEP changes are kept. Deleting a plan for good isn't: that is what it was asked to do.
"""
import hashlib, os, re, shutil

from trainingload.ingestion import backup
from trainingload.platform import changelog, clock, files

KEEP = 200
NOT_KEPT = ('plan.delete',)
ID = re.compile(r'\d{4}-\d{2}-\d{2}_\d{6}(_\d+)?')


def tracked(paths):
    """{name relative to the data folder: absolute path} of the files whose versions are kept."""
    return {name.replace(os.sep, '/'): p for p, name in backup.own_files(paths) if p not in (paths.change_log, paths.notes)}


def snapshot(paths):
    """{name: its bytes} now."""
    return {name: files.read_bytes(p) for name, p in tracked(paths).items()}


def sha(data):
    return None if data is None else hashlib.sha256(data).hexdigest()


def keep(paths, before, r):
    """Store what the change r replaced. Returns its id, or None if there is nothing of it to undo."""
    after = snapshot(paths)
    touched = sorted(n for n in {**before, **after} if before.get(n) != after.get(n))
    if not (touched or r.get('reverse')) or r['op'] in NOT_KEPT:
        return None
    ids = _ids(paths)
    base = max([f'{clock.now():%Y-%m-%d_%H%M%S}', *(i[:17] for i in ids[-1:])])   # in order, even if the clock went back
    same = [int(i[18:] or 1) for i in ids if i.startswith(base)]   # never one freed by dropping an old one
    cid = f'{base}_{max(same) + 1}' if same else base
    folder = os.path.join(paths.history, cid)
    try:
        for name in touched:
            if name in before:
                p = os.path.join(folder, 'files', *name.split('/'))
                os.makedirs(os.path.dirname(p), mode=0o700, exist_ok=True)
                with files.atomic_write(p, 'wb') as f:
                    f.write(before[name])
        os.makedirs(folder, mode=0o700, exist_ok=True)
        files.write_json(os.path.join(folder, 'change.json'), dict(   # last: a folder without it isn't a kept change
            id=cid, at=clock.now().isoformat(timespec='seconds'), op=r['op'], via=changelog.front_end(), summary=r['summary'],
            follow_up=r['follow_up'], undo_of=r.get('undo_of'), reverse=r.get('reverse'),
            files={name: dict(before=sha(before.get(name)), after=sha(after.get(name))) for name in touched}))
    except BaseException:
        shutil.rmtree(folder, ignore_errors=True)
        raise
    for old in _ids(paths)[:-KEEP]:
        shutil.rmtree(os.path.join(paths.history, old), ignore_errors=True)
    return cid


def _ids(paths):
    order = lambda name: (name[:17], int(name[18:] or 1))   # 2026-12-22_140301, then _2, _3 in the same second
    return sorted((n for n in (os.listdir(paths.history) if os.path.isdir(paths.history) else []) if ID.fullmatch(n)), key=order)


def entries(paths):
    """The changes kept, oldest first, each with undone: whether an undo since has put its files back (and that undo
    hasn't been undone itself)."""
    out = {}
    for cid in _ids(paths):
        try:
            e = files.read_json(os.path.join(paths.history, cid, 'change.json'))
        except (OSError, ValueError):
            continue
        if isinstance(e, dict) and isinstance(e.get('files'), dict):
            out[cid] = dict(e, id=cid, undone=False)
    for e in reversed(out.values()):   # newest first: an undo that was undone itself no longer counts
        target = out.get(e.get('undo_of'))
        if target and not e['undone']:
            target['undone'] = True
    return list(out.values())


def before(paths, e, name):
    """The bytes of the file `name` before change e, or None if it wasn't there. ValueError if the copy is damaged."""
    want = e['files'][name]['before']
    if want is None:
        return None
    data = files.read_bytes(os.path.join(paths.history, e['id'], 'files', *name.split('/')))
    if sha(data) != want:
        raise ValueError(name)
    return data
