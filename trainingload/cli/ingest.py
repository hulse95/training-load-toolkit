"""Extract management for any source: immutable extracts -> manifest -> derived canonical master dataset.

Commands
  status                       show manifest + master summary, per source
  window [--source garmin]     print the incremental pull window (since dates) for that source's puller
  ingest <file> [--source X] [--option k=v ...]
                               validate a raw export or canonical bundle, file it as an immutable extract, merge
  rebuild                      rebuild master/ from every active extract (master is always derivable)
  relabel                      rename extracts to YYYY-MM-DD-HH-MM_<source>_<method>[_mode] (older names still work)
  verify                       re-hash every extract and compare with the manifest

Backup
  backup <folder> [--with-runs]  one zip of everything rebuild can't regenerate (extracts, manifest, connector
                               state, inbox, config, plans, notes), checked after writing; keep it off this machine

Lifecycle (nothing is ever deleted; each is recorded in the manifest and can be undone)
  retire <extract> [--reason]  leave an extract out of the master (a bad file, or superseded); restore <extract> undoes it
  deleted                      activities the latest full pull no longer returned (probably deleted at the source)
  forget <uid>... [--reason]   leave activities out of the master, e.g. ones deleted at the source or a bad recording
  forget --deleted             forget everything `deleted` lists
  unforget <uid>...            bring them back

Sources: a canonical bundle (schema 2, see docs/SCHEMA.md) from anywhere, e.g. an agent using an MCP connector,
or a raw export with an adapter in trainingload/sources/: garmin (garmin_pull.js bundle), strava (Strava API JSON),
garmin_export (Garmin account-export zip), trainingpeaks_export (TrainingPeaks Workout Summary CSV or zip),
strava_export (Strava account-export zip), whoop_export (WHOOP data-export zip),
apple_health_export (Apple Health export.zip), file (one FIT / TCX / GPX file). --source forces the adapter;
otherwise it's detected. --option passes adapter settings (tz=Europe/London, files=no, source=wahoo).

The master keeps every source side by side. Which record represents a session or a night is decided at
analysis time (trainingload/domain/combine.py, config.json -> source_priority), so nothing is lost if you change your mind.

Layout (under "raw/")
  extracts/<YYYY-MM-DD-HH-MM>_<source>_<method>[_full|_incremental][_n]/bundle.json
                                          exactly what was pulled; never edited after ingest. method: browser,
                                          api, export, file or bundle; pulls add full or incremental
  manifest.json                           one entry per extract: source, hash, counts, coverage, merge result
  extracts/<id>/source.<ext>              the same, for non-JSON exports (zip, fit, tcx, gpx)
  master/activities.json                  canonical activities by uid; most recently observed value wins (derived)
  master/hrv.csv, rhr.csv, sleep.csv      one row per date and source, same rule                      (derived)
  master/thresholds.json                  FTP / LTHR / resting HR snapshot per extract               (derived)
  master/master_meta.json                 master schema version and the manifest state it reflects      (derived)
"""
import argparse, json, os, sys

from trainingload.cli import term
from trainingload.ingestion import lifecycle, service
from trainingload.ops import activities
from trainingload.ops.checks import BACKUP_OP
from trainingload.athlete import config
from trainingload.platform import changelog, files, paths as paths_mod
from trainingload.store import layout, lock
from trainingload.platform.errors import DataError


def merge_summary(m):
    """What an ingest changed, in words: '2 new activities, 3 HRV nights' or 'nothing new (2 activities already held)'."""
    parts = [f"{m[k]} {one if m[k] == 1 else many}" for k, one, many in (
        ('activities_new', 'new activity', 'new activities'), ('activities_updated', 'updated activity', 'updated activities'),
        ('activities_removed', 'activity removed (no longer at the source)', 'activities removed (no longer at the source)'),
        ('hrv_rows_written', 'HRV night', 'HRV nights'), ('rhr_rows_written', 'resting HR day', 'resting HR days'),
        ('sleep_rows_written', 'sleep night', 'sleep nights'), ('weight_rows_written', 'weigh-in day', 'weigh-in days'),
        ('weight_rows_removed', 'weigh-in day removed (deleted at the source)', 'weigh-in days removed (deleted at the source)')) if m.get(k)]
    same = m.get('activities_unchanged', 0)
    acts = f"{same} {'activity' if same == 1 else 'activities'}"
    if not parts:
        return f'nothing new ({acts} already held)' if same else 'nothing new'
    return ', '.join(parts) + (f' ({acts} unchanged)' if same else '')


def cmd_ingest(p, a, ui=None):
    ui = ui or term.Reporter(sys.stdout)
    with ui.progress(f'reading {os.path.basename(a.bundle.rstrip(os.sep))}') as prog:
        r = service.ingest(p, a.bundle, a.source, service.parse_options(a.option), a.keep, progress=prog)
    for w in r['warnings']:
        ui.warn(w)
    ui.ok(f"Ingested {r['source']} extract {r['extract_id']} (adapter {r['adapter']}): {merge_summary(r['merge'])}. "
          f"Master {r['before']} -> {r['after']} activities."
          + (' Input file removed (a copy is in extracts/).' if r['removed_input'] else ''))
    return r


def cmd_rebuild(p, a):
    ui = term.Reporter(sys.stdout)
    with ui.progress('rebuilding the master') as prog:
        m, n, removed = service.rebuild(p, progress=prog)
    for f in removed:
        ui.info(f'Removed {f} (replaced by thresholds.json).')
    ui.ok(f"Rebuilt master from {n} extracts: {len(m.activities)} activities, "
          + ', '.join(f'{len(v)} {k.upper()} days' for k, v in m.daily.items()) + '.')


def cmd_verify(p, a):
    from trainingload.store import extracts
    res = extracts.verify(p)
    ui = term.Reporter(sys.stdout)
    ui.checklist([dict(name=eid, level='ok' if good else 'fail', detail='OK' if good else 'HASH MISMATCH') for eid, good in res])
    lost = extracts.unlisted(p, extracts.load_manifest(p))
    if lost:
        ui.warn(f'{len(lost)} extract(s) are not in the manifest: {extracts.RECOVER}')
    raise SystemExit(0 if all(g for _, g in res) and not lost else 1)


def cmd_recover(p, a):
    r = lifecycle.recover(p, apply=a.apply)
    ui = term.Reporter(sys.stdout)
    if not r['needed']:
        ui.ok(f"The manifest is whole: it lists {r['extracts']} extracts. Nothing to recover.")
    else:
        source = {'manifest': 'the manifest, which has lost some', 'previous': 'the manifest before its last change',
                  None: 'the extracts alone'}[r['base']]
        ui.info(f"From {source}: {r['extracts']} extracts" + (f", {len(r['added'])} of them put back" if r['added'] else '') + '.')
        if not r['forgotten_known']:
            ui.warn('Nothing says what you had forgotten, so activities you had forgotten (tl data forget) count again.')
    for name in r['damaged']:
        ui.warn(f"{name}: its file isn't what was stored (the hash differs), so it is left out.")
    for name in r['unknown']:
        ui.warn(f'{name}: nothing says what it is. To read it again: tl data ingest "<the file in extracts/{name}>" --keep')
    for i in r['missing']:
        ui.warn(f'{i}: listed, but its file is gone. A backup may have it.')
    if r['applied']:
        ui.ok(f"Recovered: {r['extracts']} extracts, {r['activities']} activities."
              + (f" The damaged file is kept as {r['aside']}." if r['aside'] else ''))
    elif r['needed']:
        print('Nothing written. To write it and rebuild the master: tl data recover --apply')


def cmd_retire(p, a):
    r = lifecycle.retire(p, a.extract, a.reason or '')
    print(f"Retired {r['extract']} ({r['source']}). Master rebuilt: {r['activities']} activities from "
          f"{r['extracts_active']} active extracts. Undo: tl data restore {r['extract']}")


def cmd_relabel(p, a):
    ui = term.Reporter(sys.stdout)
    done = service.relabel(p)
    if not done:
        ui.info('Every extract is already named YYYY-MM-DD-HH-MM_<source>_<method>.')
        return
    ui.table([[o, '->', n] for o, n in done], head=['was', '', 'now'])
    ui.ok(f'Renamed {len(done)} extracts and rebuilt the master. The old names still work in tl data commands.')


def cmd_trim(p, a):
    if a.garmin == bool(a.extract):
        raise DataError('Name one extract (tl data trim <id>), or --garmin for every Garmin extract with locations.')
    if a.garmin:
        rs = lifecycle.trim_garmin(p, progress=lambda eid: print(f'  trimming {eid} ...', flush=True))
        cut = [r for r in rs if not r['unchanged']]
        if not rs:
            print('No Garmin extract holds locations: nothing to trim.')
            return
        print(f"Took the locations out of {len(cut)} Garmin extract(s); {len(rs) - len(cut)} held none. Every one "
              'converts to the same data, so the master is unchanged.')
        if cut:
            print('Backups made before now still hold them: make a new one (tl data backup <folder>) and delete the '
                  'older backups yourself if you want them gone too.')
        return
    r = lifecycle.trim(p, a.extract)
    if r['unchanged']:
        print(f"{r['extract']} holds no locations; nothing changed.")
    elif r['removed']:
        print(f"Trimmed {r['extract']}: took out {', '.join(r['removed'])}. Same data; the master is unchanged. Backups "
              'made before now still hold them.')
    else:
        print(f"Trimmed {r['extract']}: {r['bytes_before'] / 1e6:.0f} MB -> {r['bytes_after'] / 1e6:.0f} MB, "
              f"{r['files_left_out']} files that weren't activities left out. Same activities; the master is unchanged.")


def cmd_restore(p, a):
    r = lifecycle.restore(p, a.extract)
    print(f"Restored {r['extract']}. Master rebuilt: {r['activities']} activities from {r['extracts_active']} active extracts.")


def cmd_deleted(p, a):
    rows = lifecycle.deleted_at_source(p)
    if not rows:
        print('Nothing: every activity in the master was in its source\'s latest full pull (or there is no full pull yet: '
              'tl pull garmin --full).')
        return
    print(f'{len(rows)} activities the latest full pull no longer returned (probably deleted at the source):')
    for r in rows:
        print(f"  {r['uid']:<22} {r['start_local'][:16]}  {r['name'][:40]}")
    print('Leave them out of the analysis: tl data forget --deleted   (undo any time: tl data unforget <uid>)')


def cmd_forget(p, a):
    uids = list(a.uid)
    if a.deleted:
        uids += [r['uid'] for r in lifecycle.deleted_at_source(p)]
        if not uids:
            print('Nothing to forget.')
            return
    r = activities.forget(p, uids, a.reason or ('deleted at source' if a.deleted else ''), apply=True)['done']
    print(f"Forgot {len(r['forgotten'])} activities" + (f" ({len(r['already'])} already forgotten)" if r['already'] else '')
          + f". Master rebuilt: {r['activities']} activities. Undo: tl undo, or tl data unforget <uid>")


def cmd_unforget(p, a):
    r = activities.bring_back(p, list(dict.fromkeys(a.uid)), apply=True)
    print(f"Restored {len(r['changes'])} activities. Master rebuilt: {r['activities']} activities.")


def cmd_backup(p, a):
    from trainingload.ingestion import backup
    r = backup.backup(p, a.folder, a.with_runs)
    changelog.record(p, BACKUP_OP, f"Backed up {r['files']} files to {os.path.basename(r['path'])}")   # tl status: when
    print(f"Backed up {r['files']} files ({r['extracts']} extracts verified against the manifest), "
          f"{r['bytes'] / 1e6:.1f} MB: {r['path']}")
    print('It holds personal health data and is readable only by you. Restore steps: BACKUP.txt inside it.')


def cmd_migrate(p, a):
    todo = layout.pending(p)
    if not todo:
        print(f'The data folder is in layout {layout.LAYOUT_VERSION}, the one this toolkit uses: nothing to do.')
        return
    for n, what in layout.migrate(p, lambda: lock.held_for_migration(p)):
        print(f'Layout {n}: {what}')
    print('Done. tl data verify checks the result.')


def cmd_private(p, a):
    n = files.make_private(p.root)
    print(f'Made {n} files and folders in {p.root} readable by you only.' if n else
          f'Everything in {p.root} was already readable by you only.')


def cmd_window(p, a):
    print(json.dumps(service.window(p, a.source)))


def cmd_status(p, a):
    s = service.status(p, config.load_optional(p))
    retired = [e for e in s['extracts'] if e.get('retired')]
    print(f"Extracts: {len(s['extracts'])}" + (f" ({len(retired)} retired, left out of the master)" if retired else ''))
    for e in s['extracts']:
        m = e['merge']
        print(f"  {e['id']:<38} {e.get('adapter') or 'garmin':<9} {e['mode'] or '-':<11} since={e.get('since') or '-':<10} "
              f"acts={e['n_activities']:<5} new={m['activities_new']} upd={m['activities_updated']} "
              f"same={m['activities_unchanged']} hrv={e['n_hrv']} rhr={e.get('n_rhr', 0)} sleep={e.get('n_sleep', 0)} weight={e.get('n_weight', 0)}"
              + (f"  RETIRED {e['retired']['at'][:10]}: {e['retired'].get('reason') or ''}" if e.get('retired') else ''))
    if s['forgotten']:
        print(f"Forgotten activities: {s['forgotten']} (left out of the master; tl data unforget <uid> brings one back)")
    c = s['coverage']
    print(f"Master: {s['n_activities']} activities {c['first'] if c else ''} -> {c['last'] if c else ''}")
    for src, (n, cs) in s['by_source'].items():
        print(f"        {src}: {n} activities {cs['first']} -> {cs['last']}")
    for k, by in s['daily'].items():
        for src, ds in by.items():
            print(f"        {k.upper()} {src}: {len(ds)} days {ds[0]} -> {ds[-1]}")
    x = s['cross_source']
    if x:
        print(f"Cross-source: {x['merges']} sessions recorded by more than one source; analysis counts "
              f"{x['kept']} of {s['n_activities']} activities (source_priority: {x['priority']}).")
    t = s['thresholds']
    if t:
        print(f"Latest thresholds ({t['source']}, {t['extract_id']}): FTP {t.get('ftp_w')} W, LTHR {t.get('lthr')}, "
              f"RHR {t.get('resting_hr')}, weight {t.get('weight_kg')} kg")


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sp = ap.add_subparsers(dest='cmd', required=True)
    sp.add_parser('status').set_defaults(f=cmd_status)
    w = sp.add_parser('window'); w.add_argument('--source', default='garmin'); w.set_defaults(f=cmd_window)
    sp.add_parser('rebuild').set_defaults(f=cmd_rebuild)
    sp.add_parser('verify').set_defaults(f=cmd_verify)
    rc = sp.add_parser('recover', help='put a lost or damaged manifest back together from the extracts (ADR 0070)')
    rc.add_argument('--apply', action='store_true', help='write it and rebuild the master (default: only show it)')
    rc.set_defaults(f=cmd_recover)
    r = sp.add_parser('retire', help='leave an extract out of the master'); r.add_argument('extract')
    r.add_argument('--reason'); r.set_defaults(f=cmd_retire)
    r = sp.add_parser('restore', help='undo retire'); r.add_argument('extract'); r.set_defaults(f=cmd_restore)
    sp.add_parser('relabel', help='rename extracts to YYYY-MM-DD-HH-MM_<source>_<method>[_mode]').set_defaults(f=cmd_relabel)
    r = sp.add_parser('trim', help='keep only the activities of an export stored whole (ADR 0016), or take the '
                                   'locations out of Garmin extracts (ADR 0030)')
    r.add_argument('extract', nargs='?')
    r.add_argument('--garmin', action='store_true', help='every Garmin extract that may hold locations')
    r.set_defaults(f=cmd_trim)
    b = sp.add_parser('backup', help='zip everything rebuild cannot regenerate'); b.add_argument('folder')
    b.add_argument('--with-runs', action='store_true', help='include analysis runs (re-creatable; larger)')
    b.set_defaults(f=cmd_backup)
    sp.add_parser('migrate', help='bring the data folder to the layout this toolkit uses').set_defaults(f=cmd_migrate)
    sp.add_parser('private', help='make the project folder and everything in it readable by you only').set_defaults(f=cmd_private)
    sp.add_parser('deleted', help='activities the latest full pull no longer returned').set_defaults(f=cmd_deleted)
    fg = sp.add_parser('forget', help='leave activities out of the master'); fg.add_argument('uid', nargs='*')
    fg.add_argument('--deleted', action='store_true', help='every activity `deleted` lists')
    fg.add_argument('--reason'); fg.set_defaults(f=cmd_forget)
    u = sp.add_parser('unforget', help='undo forget'); u.add_argument('uid', nargs='+'); u.set_defaults(f=cmd_unforget)
    i = sp.add_parser('ingest'); i.add_argument('bundle')
    i.add_argument('--source', help='force an adapter (default: detect from the file)')
    i.add_argument('--option', action='append', metavar='KEY=VALUE', help='adapter setting, e.g. tz=Europe/London')
    k = i.add_mutually_exclusive_group()
    k.add_argument('--keep', dest='keep', action='store_true', default=None,
                   help='keep the input file (default for everything except Garmin bundle downloads)')
    k.add_argument('--remove', dest='keep', action='store_false',
                   help='delete the input file after ingest (default for Garmin bundle downloads); '
                        'a read-only copy is kept in extracts/ either way')
    i.set_defaults(f=cmd_ingest)
    a = ap.parse_args(argv)
    a.f(paths_mod.default(), a)
