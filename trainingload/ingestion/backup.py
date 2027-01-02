"""Backups: one zip of everything that can't be re-derived (ADR 0012).

Included: the raw-data folder's extracts, manifest, connector state and inbox; config.json; events.csv and event_activities.csv;
activity_corrections.csv, data_reviews.csv, availability.csv (your time), injuries.csv, lab_tests.csv, alcohol.csv and dashboard_layout.json; the change log and the versions kept for tl undo; your training plans; races' routes; notes.md. Left out, because `tl data rebuild` and `tl analyse` regenerate them: master/, cache/ and the
dashboard. Analysis runs are left out unless asked (--with-runs): they are re-creatable, though a new run reflects
the code of the day. Personal documents (documents/, or 00_*/ alongside) are never included.

The zip is written under the store lock (so it is one consistent state), checked against the manifest's hashes
after writing, and made readable only by you: it holds health data.
"""
import hashlib, os, zipfile

from trainingload.athlete import activity_corrections, alcohol, availability as your_time, config, dashboard_layout, data_reviews, event_links, events, injuries, lab_tests, \
    personal_calendar
from trainingload.platform import clock, lock as os_lock
from trainingload.platform.paths import REPO_ROOT
from trainingload.platform.errors import DataError
from trainingload.store import extracts, lock

README = """Training-load toolkit backup, made {made}.

Holds: {what}.

To restore into an empty folder (or a fresh clone of the toolkit):
  1. Unzip it there, keeping the folder structure.
  2. With the toolkit's code available (clone the repository if needed), run from that folder:
       TRAININGLOAD_ROOT="$PWD" python3 scripts/tl.py data verify
       TRAININGLOAD_ROOT="$PWD" python3 scripts/tl.py data rebuild
       TRAININGLOAD_ROOT="$PWD" python3 scripts/tl.py analyse
     (inside the toolkit's data folder, or a fresh clone, TRAININGLOAD_ROOT isn't needed).
This file holds personal health data: keep it somewhere private.
"""


def _tree(root, top):
    for dirpath, dirs, names in os.walk(top):
        dirs.sort()
        for n in sorted(names):
            if not n.startswith('.'):
                p = os.path.join(dirpath, n)
                yield p, os.path.relpath(p, root).replace(os.sep, '/')   # zip names always use /


def members(paths, with_runs=False):
    """[(absolute path, name in the zip)], names relative to the toolkit root."""
    raw = extracts.raw_folder_name(paths)
    out = [(p, f'{raw}/{rel}') for p, rel in extracts.backup_members(paths)] + own_files(paths)
    out += list(_tree(paths.root, paths.history))   # so a change can still be undone after a restore
    if with_runs:
        out += list(_tree(paths.root, paths.runs))
    return out


def own_files(paths):
    """[(absolute path, name)] of what the athlete wrote or decided: settings, events, corrections, reviews, the change
    log, plans, races' routes and notes. A backup and an export (ADR 0045) both hold all of them."""
    out = []
    for f in (config.file_path(paths), events.file_path(paths), event_links.links_path(paths),
              activity_corrections.file_path(paths), data_reviews.file_path(paths), your_time.file_path(paths),
              personal_calendar.choices_path(paths), dashboard_layout.file_path(paths), injuries.file_path(paths), lab_tests.file_path(paths), alcohol.file_path(paths),
              paths.change_log):   # yours alone: nothing regenerates them
        if os.path.isfile(f):
            out.append((f, os.path.relpath(f, paths.root).replace(os.sep, '/')))
    if os.path.isfile(paths.notes):
        out.append((paths.notes, os.path.basename(paths.notes)))
    return out + list(_tree(paths.root, paths.plans)) + list(_tree(paths.root, paths.routes))


def _inside(folder, root):
    try:
        return os.path.commonpath([folder, root]) == root
    except ValueError:   # Windows: on different drives
        return False


def destination(paths, dest_dir):
    """The folder a copy of the data goes to: it must exist, outside the data folder and the toolkit's (a git
    repository)."""
    dest_dir = os.path.abspath(os.path.expanduser(dest_dir))
    if not os.path.isdir(dest_dir):
        raise DataError(f'Folder not found: {dest_dir}', code='not_found')
    if any(_inside(os.path.realpath(dest_dir), os.path.realpath(x)) for x in (paths.root, REPO_ROOT)):
        raise DataError('Choose a folder outside the toolkit folder and the data folder (e.g. an external drive), so one mishap '
                        "can't take both.")
    return dest_dir


def backup(paths, dest_dir, with_runs=False, now=None):
    """Write <dest_dir>/training-load-backup_<date>_<time>.zip. Returns {path, files, bytes, extracts}."""
    dest_dir = destination(paths, dest_dir)
    now = now or clock.now()
    target = os.path.join(dest_dir, f"training-load-backup_{now.strftime('%Y-%m-%d_%H%M%S')}.zip")
    tmp = target + '.part'
    # the changes lock first, as every change takes it: a plan or event change can't land half-way into the backup
    with os_lock.held(paths.changes_lock, wait=os_lock.WAIT_S, busy='A change is being written ({who}); try again in a '
                      'moment.'), lock.held(paths, create=False):
        man = extracts.load_manifest(paths)
        items = members(paths, with_runs)
        if not items:
            raise DataError('Nothing to back up yet.')
        what = 'extracts and manifest, connector state, inbox, config, events, change log, plans, notes' + (', analysis runs' if with_runs else '')
        old_umask = os.umask(0o077)   # health data: readable by you only, from the moment it exists
        try:
            try:
                with zipfile.ZipFile(tmp, 'w', zipfile.ZIP_DEFLATED, strict_timestamps=False) as z:   # a file dated before 1980 counts as 1980
                    z.writestr('BACKUP.txt', README.format(made=now.isoformat(timespec='seconds'), what=what))
                    for p, name in items:
                        z.write(p, name)
            finally:
                os.umask(old_umask)
            _verify(tmp, man, extracts.raw_folder_name(paths), len(items))
        except BaseException:   # a failed write or check leaves no partial copy of health data behind
            if os.path.exists(tmp):
                os.remove(tmp)
            raise
    os.replace(tmp, target)
    os.chmod(target, 0o600)
    return dict(path=target, files=len(items), bytes=os.path.getsize(target), extracts=len(man['extracts']))


def _verify(zip_path, man, raw, n_items):
    """Re-read the zip: it must be intact and hold every extract with the hash the manifest records."""
    with zipfile.ZipFile(zip_path) as z:
        bad = z.testzip()
        if bad:
            raise DataError(f'Backup is damaged ({bad}); nothing kept. Try again or another folder.')
        names = set(z.namelist())
        if len(names) != n_items + 1:
            raise DataError('Backup is incomplete; nothing kept.')
        for e in man['extracts']:
            name = raw + '/' + e['path'].replace(os.sep, '/')   # zip names always use /
            if name not in names:
                raise DataError(f"Backup lacks extract {e['id']}; nothing kept.")
            if hashlib.sha256(z.read(name)).hexdigest() != e['sha256']:
                raise DataError(f"Extract {e['id']} doesn't match its manifest hash (run `tl data verify`); nothing kept.")
