"""Two power meters (ADR 0054): what the rides recorded on both say, and calibrating one to the other.

tl power lists the comparisons of the latest analysis; tl power calibrate writes a scale for one device from a date
into config.json -> power_calibration (previewed first, like every change); tl power uncalibrate takes it out."""
import copy

from trainingload.analysis import runs
from trainingload.athlete import config
from trainingload.domain import power_meters as pm
from trainingload.ops import changes, result
from trainingload.platform.errors import ConfigError, DataError


def _metrics(paths):
    run_dir = runs.latest_run(paths)
    if not run_dir:
        raise DataError('No analysis yet: run tl analyse first.', code='not_found')
    return runs.Run(run_dir).metrics


def listing(paths):
    """{ok, as_of, sessions, summary, calibration, calibrated}: the latest analysis's comparisons and the calibration."""
    m = _metrics(paths)
    pmx = m.get('power_meters') or {}
    return dict(ok=True, as_of=m.get('as_of'), sessions=pmx.get('sessions') or [], summary=pmx.get('summary') or [],
                calibration=(config.raw(paths).get('power_calibration') or {}), calibrated=pmx.get('calibrated', 0))


def _pick(summary, device, against, prefer):
    """The summary row for the two devices, and which is calibrated to which."""
    rows = [r for r in summary if r.get('median_pct') is not None]
    if not rows:
        raise DataError('No ride recorded on two power meters can be compared yet: record a few rides on both first.',
                        code='not_found')
    low = lambda s: (s or '').lower()
    against = against or next((x for x in prefer or () if any(low(x) in map(low, r['devices']) for r in rows)), None)
    match = [r for r in rows if (not device or low(device) in map(low, r['devices']))
             and (not against or low(against) in map(low, r['devices']))]
    if len(match) != 1 or (device and against and low(device) == low(against)):
        pairs = '; '.join(' and '.join(r['devices']) for r in rows)
        raise DataError(f'Which meter, against which? Compared: {pairs}. e.g. tl power calibrate '
                        f"\"{rows[0]['devices'][1]}\" --against \"{rows[0]['devices'][0]}\"", code='invalid_data')
    row = match[0]
    name = lambda want: next(d for d in row['devices'] if low(d) == low(want)) if want else None
    dev, ref = name(device), name(against)
    if not dev and not ref:
        raise DataError(f"Which is right? Name the one to trust: --against \"{row['devices'][0]}\" or "
                        f"--against \"{row['devices'][1]}\" (or list it first in power_preference).", code='invalid_data')
    dev = dev or next(d for d in row['devices'] if d != ref)
    ref = ref or next(d for d in row['devices'] if d != dev)
    return row, dev, ref


@changes
def calibrate(paths, device=None, against=None, start=None, apply=False):
    """Scale device's power onto against's from start (default: the first session the median rests on)."""
    m = _metrics(paths)
    pmx = m.get('power_meters') or {}
    raw = config.raw(paths)
    row, dev, ref = _pick(pmx.get('summary') or [], device, against, raw.get('power_preference'))
    used = [s for s in pmx.get('sessions') or [] if s['comparable'] and s['devices'] == row['devices']][-pm.RECENT:]
    scale = pm.scale_for(row, dev)
    lo, hi = pm.SCALE_LIMITS
    if not lo <= scale <= hi:
        raise DataError(f'{dev} reads {abs(row["median_pct"]):.1f}% off {ref}: too far to be calibration. Check how '
                        'each is set up (crank length, the trainer\'s power source, a meter paired twice) before '
                        'scaling it.', code='invalid_data')
    start = str(start or (used[0]['date'] if used else row['last']))
    new = copy.deepcopy(raw)
    cal = new.setdefault('power_calibration', {})
    if not isinstance(cal, dict):
        raise ConfigError('power_calibration in config.json is not an object: fix it first.')
    key = next((k for k in cal if k.lower() == dev.lower()), dev)
    entries = [e for e in cal.get(key) or [] if e.get('from') != start]
    before = next((e for e in cal.get(key) or [] if e.get('from') == start), None)
    after = dict(**{'from': start}, scale=scale, against=ref, sessions=row['compared'])
    cal[key] = sorted(entries + [after], key=lambda e: e['from'])
    warnings = []
    if row['compared'] < pm.MIN_SESSIONS:
        warnings.append(f"Only {row['compared']} ride(s) compared: the difference may still move. "
                        f'{pm.MIN_SESSIONS} or more on both make it firmer; you can calibrate again then.')
    spread = row['range_pct'][1] - row['range_pct'][0]
    if spread > pm.SPREAD_PCT:
        warnings.append(f"The rides differ by {row['range_pct'][0]:+.1f}% to {row['range_pct'][1]:+.1f}%: not a fixed "
                        'offset. Zero-offset both meters before riding, and check the trainer\'s calibration.')
    later = [e for e in entries if e['from'] > start]
    if later:
        warnings.append(f"A later calibration of {key} from {later[0]['from']} still takes over from then.")
    ftp = [e for e in ((raw.get('thresholds') or {}).get('history') or []) if e.get('ftp_w')]
    if ftp:
        last = max(ftp, key=lambda e: e['from'])
        warnings.append(f"If your FTP ({last['ftp_w']} W from {last['from']}) came from a test on {dev}, on {ref}'s "
                        f"scale it is {round(last['ftp_w'] * scale)} W: tl thresholds set --from {last['from']} "
                        f"--ftp-w {round(last['ftp_w'] * scale)}. Tests on {ref} need nothing.")
    if apply:
        problems = config.problems_of(new)
        if problems:
            raise ConfigError('The calibration would leave config.json with problems:', problems)
        config.write_raw(paths, new)
    pct = (scale - 1) * 100
    summary = (f"{'Calibrated' if apply else 'Calibrate'} {dev} to {ref} from {start}: its power x {scale} "
               f"({pct:+.1f}%), from {row['compared']} ride(s) recorded on both."
               + (f" (was x {before['scale']})" if before else ''))
    return result('power.calibrate', summary, changes=[dict(before=before, after=dict(after, device=key))],
                  warnings=warnings, applied=apply, written=[config.file_path(paths)] if apply else [],
                  follow_up=['analyse'])


@changes
def uncalibrate(paths, device, start=None, apply=False):
    """Take out a device's calibration: the entry from start, or all of them."""
    raw = config.raw(paths)
    cal = raw.get('power_calibration') or {}
    key = next((k for k in cal if k.lower() == (device or '').lower()), None)
    if not key:
        raise DataError(f"No calibration for {device!r}" + (f": calibrated are {', '.join(cal)}." if cal else '.'),
                        code='not_found')
    gone = [e for e in cal[key] if not start or e.get('from') == str(start)]
    if not gone:
        raise DataError(f'No calibration of {key} from {start}.', code='not_found')
    new = copy.deepcopy(raw)
    left = [e for e in cal[key] if e not in gone]
    if left:
        new['power_calibration'][key] = left
    else:
        del new['power_calibration'][key]
        if not new['power_calibration']:
            del new['power_calibration']
    if apply:
        config.write_raw(paths, new)
    return result('power.uncalibrate', f"{'Took out' if apply else 'Take out'} the calibration of {key}"
                  + (f" from {start}" if start else f" ({len(gone)} entr{'y' if len(gone) == 1 else 'ies'})")
                  + ': its power counts as recorded.', changes=[dict(before=dict(e, device=key), after=None) for e in gone],
                  warnings=[], applied=apply, written=[config.file_path(paths)] if apply else [], follow_up=['analyse'])
