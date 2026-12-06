#!/usr/bin/env python3
"""Garmin extract management: immutable extracts -> manifest -> derived master dataset.

Commands
  status                 show manifest + master summary
  window                 print the incremental pull window (since dates) for scripts/garmin_pull.js
  ingest <bundle.json>   validate a downloaded bundle, file it as a new immutable extract, merge into master
  rebuild                rebuild master/ from every extract in manifest order (master is always derivable)
  verify                 re-hash every extract and compare with the manifest

Layout (under "01_Raw fitness files/")
  extracts/<YYYY_MM_DD>[_n]/bundle.json   exactly what was pulled; never edited after ingest
  manifest.json                           one entry per extract: hash, counts, coverage, merge result
  master/activities.json                  deduped by activityId, latest extract wins   (derived)
  master/hrv.csv                          overnight HRV, one row per date, latest wins  (derived)
  master/rhr.csv                          daily resting HR, one row per date, latest wins (derived)
  master/sleep.csv                        nightly sleep summary, one row per date, latest wins (derived)
  master/profile_history.json             thresholds snapshot per extract               (derived)
"""
import argparse, csv, hashlib, json, os, shutil, sys
from datetime import date, datetime, timedelta

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
RAW = os.path.join(ROOT, '01_Raw fitness files')
EXTRACTS = os.path.join(RAW, 'extracts')
MASTER = os.path.join(RAW, 'master')
MANIFEST = os.path.join(RAW, 'manifest.json')
BUNDLE_SCHEMA = 1
LOOKBACK_DAYS = 14   # re-pull overlap: catches late syncs and edits to recent activities
REQUIRED = ('activityId', 'startTimeLocal', 'activityType', 'duration')
# daily datasets: bundle key -> master CSV columns (one row per date, latest extract wins)
DAILY = {
    'hrv': ['date', 'last_night_avg', 'weekly_avg', 'baseline_low', 'baseline_high', 'status', 'extract_id'],
    'rhr': ['date', 'resting_hr', 'min_avg_hr', 'max_avg_hr', 'extract_id'],
    'sleep': ['date', 'sleep_score', 'quality', 'total_min', 'deep_min', 'light_min', 'rem_min', 'awake_min', 'need_min',
              'bedtime', 'wake_time', 'avg_hr', 'respiration', 'body_battery_change', 'extract_id'],
}
DAILY_FIRST_PULL_DAYS = {'hrv': 365, 'rhr': 3650, 'sleep': 730}   # history requested when a dataset is new
PII_FIELDS = ('ownerDisplayName', 'ownerFullName', 'ownerProfileImageUrlSmall', 'ownerProfileImageUrlMedium',
              'ownerProfileImageUrlLarge', 'userRoles', 'ownerId')


def sha256(path):
    h = hashlib.sha256()
    with open(path, 'rb') as f:
        for chunk in iter(lambda: f.read(1 << 20), b''):
            h.update(chunk)
    return h.hexdigest()


def load_manifest():
    if os.path.exists(MANIFEST):
        return json.load(open(MANIFEST))
    return {'schema': 1, 'description': 'Garmin Connect extracts. Extracts are immutable; master/ is derived.',
            'extracts': []}


def save_json(obj, path):
    tmp = path + '.tmp'
    with open(tmp, 'w') as f:
        json.dump(obj, f, indent=1, sort_keys=False, default=str)
    os.replace(tmp, path)   # atomic: never leaves a half-written file


def load_master():
    p = os.path.join(MASTER, 'activities.json')
    acts = {a['activityId']: a for a in json.load(open(p))} if os.path.exists(p) else {}
    daily = {k: {} for k in DAILY}
    for k in DAILY:
        fp = os.path.join(MASTER, f'{k}.csv')
        if os.path.exists(fp):
            for r in csv.DictReader(open(fp)):
                daily[k][r['date']] = r
    pp = os.path.join(MASTER, 'profile_history.json')
    prof = json.load(open(pp)) if os.path.exists(pp) else []
    return acts, daily, prof


def save_master(acts, daily, prof):
    os.makedirs(MASTER, exist_ok=True)
    save_json(sorted(acts.values(), key=lambda a: (a['startTimeLocal'], a['activityId'])),
              os.path.join(MASTER, 'activities.json'))
    for k, cols in DAILY.items():
        if not daily[k]:
            continue
        tmp = os.path.join(MASTER, f'{k}.csv.tmp')
        with open(tmp, 'w', newline='') as f:
            w = csv.DictWriter(f, fieldnames=cols)
            w.writeheader()
            for d in sorted(daily[k]):
                w.writerow({c: daily[k][d].get(c, '') for c in cols})
        os.replace(tmp, os.path.join(MASTER, f'{k}.csv'))
    save_json(prof, os.path.join(MASTER, 'profile_history.json'))


# ---------------------------------------------------------------- validation
def validate(bundle):
    errs, warns = [], []
    if bundle.get('schema') != BUNDLE_SCHEMA:
        errs.append(f"bundle schema {bundle.get('schema')} != {BUNDLE_SCHEMA}")
    meta, acts = bundle.get('meta', {}), bundle.get('activities')
    if not isinstance(acts, list):
        errs.append('activities missing or not a list')
        return errs, warns
    if meta.get('n_activities') is not None and meta['n_activities'] != len(acts):
        errs.append(f"meta.n_activities={meta['n_activities']} but bundle holds {len(acts)} (truncated download?)")
    ids = [a.get('activityId') for a in acts]
    if len(ids) != len(set(ids)):
        errs.append(f'{len(ids) - len(set(ids))} duplicate activityIds inside bundle')
    for a in acts:
        miss = [k for k in REQUIRED if a.get(k) in (None, '')]
        if miss:
            errs.append(f"activity {a.get('activityId')} missing {miss}")
            break
    since = meta.get('since')
    if since and acts:
        early = [a for a in acts if a['startTimeLocal'][:10] < since]
        if early:
            warns.append(f'{len(early)} activities start before since={since} (kept)')
    for k in DAILY:
        rows = bundle.get(k, [])
        if not isinstance(rows, list):
            errs.append(f'{k} is not a list')
        elif len({r.get('date') for r in rows}) != len(rows):
            warns.append(f'{k}: duplicate dates inside bundle (last one wins)')
    if meta.get('partial'):
        warns.append(f"PARTIAL bundle (pull stopped early: {meta.get('error')}); merged as-is, re-pull to complete")
    fw = meta.get('failed_windows') or []
    if fw:
        warns.append(f'{len(fw)} API windows failed during the pull (data gap; listed in manifest, re-pull those dates): '
                     + ', '.join(x['path'].rsplit('/', 2)[-2] for x in fw[:5]))
    leaked = sorted({k for a in acts for k in PII_FIELDS if k in a})
    if leaked:
        warns.append(f'stripping owner fields at ingest: {leaked}')
    return errs, warns


# ---------------------------------------------------------------- merge
def merge(bundle, extract_id, acts, daily, prof):
    new = upd = same = 0
    for a in bundle['activities']:
        a = {k: v for k, v in a.items() if k not in PII_FIELDS}
        a['_extract_id'] = extract_id
        old = acts.get(a['activityId'])
        if old is None:
            a['_first_seen'] = extract_id
            new += 1
        else:
            a['_first_seen'] = old.get('_first_seen', old.get('_extract_id'))
            strip = lambda x: {k: v for k, v in x.items() if not k.startswith('_')}
            if strip(old) == strip(a):
                same += 1
                continue   # keep the stored record byte-for-byte (field order can differ between pulls)
            upd += 1
        acts[a['activityId']] = a
    counts = {}
    for k in DAILY:
        n = 0
        for r in bundle.get(k, []):
            if not r.get('date'):
                continue
            old = daily[k].get(r['date'])
            if old is not None and all(str(old.get(c, '')) == str(r.get(c, '')) for c in DAILY[k] if c not in ('date', 'extract_id')):
                continue   # unchanged: keep original provenance
            daily[k][r['date']] = dict(r, extract_id=extract_id)
            n += 1
        counts[f'{k}_rows_written'] = n
    pr = bundle.get('profile') or {}
    if pr.get('lthr_cycling') and pr.get('resting_hr'):   # skip incomplete snapshots (failed profile calls)
        prof.append(dict(bundle['profile'], extract_id=extract_id, pulled_at=bundle['meta'].get('pulled_at')))
    return dict(activities_new=new, activities_updated=upd, activities_unchanged=same, **counts)


def coverage(acts):
    if not acts:
        return None
    ds = sorted(a['startTimeLocal'][:10] for a in acts)
    return {'first': ds[0], 'last': ds[-1]}


# ---------------------------------------------------------------- commands
def cmd_ingest(args):
    src = os.path.abspath(args.bundle)
    bundle = json.load(open(src))
    errs, warns = validate(bundle)
    for w in warns:
        print('WARN ', w)
    if errs:
        for e in errs:
            print('ERROR', e)
        sys.exit('Bundle rejected; nothing written.')
    man = load_manifest()
    src_hash = sha256(src)
    dup = [e for e in man['extracts'] if e['sha256'] == src_hash]
    if dup:
        sys.exit(f"Already ingested as extract {dup[0]['id']}; nothing written.")

    pulled = bundle['meta'].get('pulled_at', datetime.now().isoformat())[:10].replace('-', '_')
    eid, n = pulled, 2
    while os.path.exists(os.path.join(EXTRACTS, eid)):
        eid = f'{pulled}_{n}'; n += 1
    dest_dir = os.path.join(EXTRACTS, eid)
    os.makedirs(dest_dir)
    dest = os.path.join(dest_dir, 'bundle.json')
    shutil.copy2(src, dest)
    os.chmod(dest, 0o444)   # read-only: extracts are immutable

    acts, daily, prof = load_master()
    before = len(acts)
    missing = []
    if bundle['meta'].get('mode') == 'full' and acts:
        # full reconcile: activities we hold that Garmin no longer returns (deleted/merged in Connect)
        src_ids = {a['activityId'] for a in bundle['activities']}
        missing = sorted(i for i in acts if i not in src_ids)
        if missing:
            warns.append(f'{len(missing)} master activities absent from this full pull (kept; listed in manifest)')
            print('WARN ', warns[-1])
    res = merge(bundle, eid, acts, daily, prof)
    res['missing_from_source'] = missing
    save_master(acts, daily, prof)
    entry = {
        'id': eid, 'path': os.path.relpath(dest, RAW), 'sha256': src_hash, 'bytes': os.path.getsize(dest),
        'pulled_at': bundle['meta'].get('pulled_at'), 'ingested_at': datetime.now().isoformat(timespec='seconds'),
        'mode': bundle['meta'].get('mode'), 'since': bundle['meta'].get('since'),
        'hrv_since': bundle['meta'].get('hrv_since'), 'rhr_since': bundle['meta'].get('rhr_since'),
        'sleep_since': bundle['meta'].get('sleep_since'),
        'source': bundle['meta'].get('source'),
        'n_activities': len(bundle['activities']), 'n_hrv': len(bundle.get('hrv', [])),
        'n_rhr': len(bundle.get('rhr', [])), 'n_sleep': len(bundle.get('sleep', [])),
        'activity_coverage': coverage(bundle['activities']), 'merge': res,
        'master_after': {'activities': len(acts), 'sha256': sha256(os.path.join(MASTER, 'activities.json'))},
        'failed_windows': bundle['meta'].get('failed_windows', []), 'partial': bool(bundle['meta'].get('partial')),
        'warnings': warns, 'notes': bundle['meta'].get('notes', ''),
    }
    man['extracts'].append(entry)
    save_json(man, MANIFEST)
    if not args.keep:
        os.remove(src)
    print(f"Ingested extract {eid}: {res}. Master {before} -> {len(acts)} activities.")


def cmd_rebuild(args):
    man = load_manifest()
    acts, daily, prof = {}, {k: {} for k in DAILY}, []
    for e in man['extracts']:
        p = os.path.join(RAW, e['path'])
        if sha256(p) != e['sha256']:
            sys.exit(f"Extract {e['id']} hash mismatch; refusing to rebuild.")
        merge(json.load(open(p)), e['id'], acts, daily, prof)
    save_master(acts, daily, prof)
    print(f"Rebuilt master from {len(man['extracts'])} extracts: {len(acts)} activities, "
          + ', '.join(f'{len(v)} {k.upper()} days' for k, v in daily.items()) + '.')


def cmd_verify(args):
    man, ok = load_manifest(), True
    for e in man['extracts']:
        good = sha256(os.path.join(RAW, e['path'])) == e['sha256']
        ok &= good
        print(f"{e['id']:<14} {'OK' if good else 'HASH MISMATCH'}")
    sys.exit(0 if ok else 1)


def cmd_window(args):
    acts, daily, _ = load_master()
    out = {'mode': 'full', 'since': None}
    if acts:
        last = max(a['startTimeLocal'][:10] for a in acts.values())
        out = {'mode': 'incremental', 'last_activity_in_master': last,
               'since': str(datetime.strptime(last, '%Y-%m-%d').date() - timedelta(days=LOOKBACK_DAYS))}
    for k, v in daily.items():
        if v:   # re-pull the last 7 days: overnight values can finalise late
            out[f'{k}_since'] = str(datetime.strptime(max(v), '%Y-%m-%d').date() - timedelta(days=7))
            out[f'last_{k}_in_master'] = max(v)
        else:   # new dataset: backfill history
            out[f'{k}_since'] = str(date.today() - timedelta(days=DAILY_FIRST_PULL_DAYS[k]))
            out[f'last_{k}_in_master'] = None
    print(json.dumps(out))


def cmd_status(args):
    man = load_manifest()
    acts, daily, prof = load_master()
    print(f"Extracts: {len(man['extracts'])}")
    for e in man['extracts']:
        m = e['merge']
        print(f"  {e['id']:<14} {e['mode']:<11} since={e.get('since') or '-':<10} acts={e['n_activities']:<5} "
              f"new={m['activities_new']} upd={m['activities_updated']} same={m['activities_unchanged']} hrv={e['n_hrv']} rhr={e.get('n_rhr', 0)} sleep={e.get('n_sleep', 0)}")
    c = coverage(list(acts.values()))
    print(f"Master: {len(acts)} activities {c['first'] if c else ''} -> {c['last'] if c else ''}")
    for k, v in daily.items():
        print(f"        {len(v)} {k.upper()} days {min(v) if v else ''} -> {max(v) if v else ''}")
    if prof:
        p = prof[-1]
        print(f"Latest profile ({p['extract_id']}): FTP {p.get('ftp_w')} W, LTHR {p.get('lthr_cycling')}, "
              f"weight {p.get('weight_kg')} kg")


if __name__ == '__main__':
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sp = ap.add_subparsers(dest='cmd', required=True)
    sp.add_parser('status').set_defaults(f=cmd_status)
    sp.add_parser('window').set_defaults(f=cmd_window)
    sp.add_parser('rebuild').set_defaults(f=cmd_rebuild)
    sp.add_parser('verify').set_defaults(f=cmd_verify)
    p = sp.add_parser('ingest'); p.add_argument('bundle'); p.add_argument('--keep', action='store_true',
                                                                           help='keep the source file in Downloads')
    p.set_defaults(f=cmd_ingest)
    a = ap.parse_args(); a.f(a)
