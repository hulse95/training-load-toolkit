"""Extract management for any source: immutable extracts -> manifest -> derived canonical master dataset.

Commands
  status                       show manifest + master summary, per source
  window [--source garmin]     print the incremental pull window (since dates) for that source's puller
  ingest <file> [--source X] [--option k=v ...]
                               validate a raw export or canonical bundle, file it as an immutable extract, merge
  rebuild                      rebuild master/ from every extract in manifest order (master is always derivable)
  verify                       re-hash every extract and compare with the manifest

Sources: a canonical bundle (schema 2, see SCHEMA.md) from anywhere, e.g. an agent using an MCP connector,
or a raw export with an adapter in trainingload/sources/: garmin (garmin_pull.js bundle), strava (Strava API JSON),
strava_export (Strava account-export zip), file (one FIT / TCX / GPX file). --source forces the adapter;
otherwise it's detected. --option passes adapter settings (tz=Europe/London, files=no, source=wahoo).

The master keeps every source side by side. Which record represents a session or a night is decided at
analysis time (trainingload/domain/combine.py, config.json -> source_priority), so nothing is lost if you change your mind.

Layout (under "01_Raw fitness files/")
  extracts/<YYYY_MM_DD>[_n]/bundle.json   exactly what was pulled; never edited after ingest
  manifest.json                           one entry per extract: source, hash, counts, coverage, merge result
  extracts/<id>/source.<ext>              the same, for non-JSON exports (zip, fit, tcx, gpx)
  master/activities.json                  canonical activities, deduped by uid, latest extract wins (derived)
  master/hrv.csv, rhr.csv, sleep.csv      one row per date and source, latest extract wins         (derived)
  master/thresholds.json                  FTP / LTHR / resting HR snapshot per extract               (derived)
  master/master_meta.json                 master schema version                                     (derived)
"""
import argparse, json

from trainingload.ingestion import service
from trainingload.platform import config, paths as paths_mod


def cmd_ingest(p, a):
    r = service.ingest(p, a.bundle, a.source, service.parse_options(a.option), a.keep)
    for w in r['warnings']:
        print('WARN ', w)
    print(f"Ingested {r['source']} extract {r['extract_id']} (adapter {r['adapter']}): {r['merge']}. "
          f"Master {r['before']} -> {r['after']} activities."
          + (' Input file removed (a copy is in extracts/).' if r['removed_input'] else ''))


def cmd_rebuild(p, a):
    m, n, removed = service.rebuild(p)
    for f in removed:
        print(f'Removed {f} (replaced by thresholds.json).')
    print(f"Rebuilt master from {n} extracts: {len(m.activities)} activities, "
          + ', '.join(f'{len(v)} {k.upper()} days' for k, v in m.daily.items()) + '.')


def cmd_verify(p, a):
    from trainingload.store import extracts
    res = extracts.verify(p)
    for eid, good in res:
        print(f"{eid:<14} {'OK' if good else 'HASH MISMATCH'}")
    raise SystemExit(0 if all(g for _, g in res) else 1)


def cmd_window(p, a):
    print(json.dumps(service.window(p, a.source)))


def cmd_status(p, a):
    s = service.status(p, config.load_optional(p))
    print(f"Extracts: {len(s['extracts'])}")
    for e in s['extracts']:
        m = e['merge']
        print(f"  {e['id']:<14} {e.get('adapter') or 'garmin':<9} {e['mode'] or '-':<11} since={e.get('since') or '-':<10} "
              f"acts={e['n_activities']:<5} new={m['activities_new']} upd={m['activities_updated']} "
              f"same={m['activities_unchanged']} hrv={e['n_hrv']} rhr={e.get('n_rhr', 0)} sleep={e.get('n_sleep', 0)}")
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


if __name__ == "__main__":
    from trainingload.cli import run
    run(main)
