"""Two power meters on one session (ADR 0054): a ride recorded on two devices, such as Zwift on the trainer and a bike
computer reading power pedals, is one session (combine.one_recording, ADR 0041); this compares their power.

Whole-ride averages differ when one device starts a minute earlier, so the meters are compared on their best efforts
of 5 minutes and longer, which happen at the same moment on both (mean_max_power); without those, on the work each
recorded (average power x time). Per pair of devices, the median of the comparable sessions says whether they agree.

Calibration: once the meters differ, one can be brought onto the other's scale. tl power calibrate takes the median
of those sessions and writes a scale for the device from a date; from then on every recording of that model (its
own rides too, not only those recorded on both) has its power, power curve and so its TSS multiplied by it. The
comparison itself is always of the recordings as they were.

config.json
  "power_preference": ["Edge 840"]     which device's power counts on such a session, by model name (a part of it
                                       will do); unlisted devices after. Without it the usual rule picks (ADR 0041).
  "power_calibration": {"Zwift": [{"from": "2026-12-20", "scale": 0.971, "against": "Edge 840", "sessions": 4}]}
                                       a device's power x scale from a date (its model name, whole, case ignored).
  "power_meter_names": {"a3f9": "P2M gravel bike"}
                                       your names for your meters, by power_meter_id (ADR 0059)
"""
import statistics

from trainingload.domain import devices

COMPARE_FROM_S = 300   # efforts this long or longer: shorter peaks catch one meter's smoothing, not its scale
COMPARABLE = 0.9       # recordings this close in length, overlapping this much: their numbers describe one ride
AGREE_PCT = 2.0        # meters within this of each other agree: about two meters' stated accuracy together
CHECK_PCT = 5.0        # this far apart: one of them needs a zero offset or calibration
RECENT = 10            # the summary rests on the last this many comparable sessions
MIN_SESSIONS = 3       # a calibration on fewer may still move
SPREAD_PCT = 3.0       # sessions further apart than this: the meters don't differ by a fixed amount
SCALE_LIMITS = (0.8, 1.25)   # further out than this, a meter is faulty or set up wrongly: fix it, don't scale it
SIMILAR = 0.7          # the shorter at least this share of the longer: two recordings of one ride, not a part of one


def named(acts, every, names=None):
    """acts with power_meter as the meter's own name (ADR 0059): yours (config power_meter_names, by id), else the make
    it gave on any recording in `every`. A meter that never gave a make keeps its kind and shows its id, to name it by."""
    unnamed = (devices.BLUETOOTH_METER, devices.ANT_METER)
    makes = {a['power_meter_id']: a['power_meter'] for a in sorted(every, key=lambda a: a['start_local'])
             if a.get('power_meter_id') and a.get('power_meter') and a['power_meter'] not in unnamed}
    yours, out = {str(k).lower(): v for k, v in (names or {}).items()}, []
    for a in acts:
        k, label = a.get('power_meter_id'), a.get('power_meter')
        if k and label:
            own = yours.get(k) or makes.get(k)
            a = dict(a, power_meter=own or f'{label} {k}')
        out.append(a)
    return out


def _label(a):
    return a.get('device') or a['source']


def _diff(x, y):
    """y against x, in percent; None without both."""
    return round((y / x - 1) * 100, 1) if x and y else None


def compare(a, b):
    """(b against a in percent, on what). Best efforts of 5 minutes and longer that both have, else the work."""
    ma, mb = a.get('mean_max_power') or {}, b.get('mean_max_power') or {}
    common = sorted(int(k) for k in ma if k in mb and int(k) >= COMPARE_FROM_S and ma[k] and mb[k])
    if common:
        return round(statistics.median((mb[str(k)] / ma[str(k)] - 1) * 100 for k in common), 1), 'best efforts'
    work = [(x.get('avg_power_w') or 0) * (x.get('duration_s') or 0) for x in (a, b)]
    return (_diff(*work), 'work') if all(work) else (None, None)


def pairs(by_uid, dropped, group):
    """The sessions in one_recording's dropped list where two named devices recorded one ride, of similar length, both
    with power, oldest first: date,
    devices and uids (in device-name order), avg_w, np_w, minutes, diff_pct (the second device against the first),
    basis, comparable (similar recordings of one ride) and counted (the uid whose power counts)."""
    out = []
    for x in dropped:
        if x.get('why') or x['kept'] not in by_uid or x['dropped'] not in by_uid:
            continue
        a, b = sorted((by_uid[x['kept']], by_uid[x['dropped']]), key=lambda r: (_label(r), r['uid']))
        if group(a['sport']) != 'bike' or group(b['sport']) != 'bike' or not (a.get('avg_power_w') and b.get('avg_power_w')):
            continue
        if not (a.get('device') and b.get('device')) or a['device'] == b['device']:
            continue   # two named devices: two recordings of one model, or of unknown ones, can't be told apart
        if min(a['duration_s'] or 0, b['duration_s'] or 0) < SIMILAR * max(a['duration_s'] or 0, b['duration_s'] or 0):
            continue   # a part of a long ride inside its whole recording
        diff, basis = compare(a, b)
        la, lb = a.get('duration_s') or 0, b.get('duration_s') or 0
        out.append(dict(date=a['start_local'][:10], devices=[_label(a), _label(b)], uids=[a['uid'], b['uid']],
                        avg_w=[round(a['avg_power_w']), round(b['avg_power_w'])],
                        np_w=[round(a['np_w']) if a.get('np_w') else None, round(b['np_w']) if b.get('np_w') else None],
                        minutes=[round(la / 60), round(lb / 60)], diff_pct=diff, basis=basis,
                        comparable=bool(diff is not None and min(la, lb) >= COMPARABLE * max(la, lb)
                                        and x['share'] >= COMPARABLE),
                        counted=x['kept']))
    return sorted(out, key=lambda p: (p['date'], p['uids']))


def summary(found, cal=None):
    """Per pair of devices: sessions, the median difference of the last RECENT comparable ones, their range, the last
    date, a level (ok, info, warn) and what it means; with cal (power_calibration), the calibration of either in
    force now (calibrated: {device, scale, from})."""
    by: dict = {}
    for p in found:
        by.setdefault(tuple(p['devices']), []).append(p)
    out = []
    for (one, two), ps in sorted(by.items()):
        used = [p['diff_pct'] for p in ps if p['comparable']][-RECENT:]
        row = dict(devices=[one, two], sessions=len(ps), compared=len(used), last=ps[-1]['date'])
        now = [dict(device=k, scale=es[-1]['scale'], **{'from': es[-1]['from']})
               for k, es in ((k, sorted(v, key=lambda e: e['from'])) for k, v in (cal or {}).items() if v)
               if k.lower() in (one.lower(), two.lower())]
        if now:
            row['calibrated'] = now[0]
        if not used:
            out.append(dict(row, level='info', text=f'{one} and {two}: no session yet whose recordings match closely '
                                                     'enough to compare.'))
            continue
        med = round(statistics.median(used), 1)
        level = 'ok' if abs(med) <= AGREE_PCT else 'warn' if abs(med) > CHECK_PCT else 'info'
        if level == 'ok':
            text = f'{two} and {one} agree: {two} reads {med:+.1f}% against {one}'
        else:
            text = f"{two} reads {abs(med):.1f}% {'higher' if med > 0 else 'lower'} than {one}"
        text += f" (median of {len(used)} session{'s' if len(used) > 1 else ''}"
        text += f', {min(used):+.1f}% to {max(used):+.1f}%)' if len(used) > 1 else ')'
        if now:
            c = now[0]
            text += f"; {c['device']} is calibrated x {c['scale']} from {c['from']}, so its rides count on the other's scale"
        elif level == 'warn':
            text += ': zero-offset both before the next ride; if it stays, calibrate one to the other (tl power calibrate)'
        elif level == 'info':
            text += ': within what two meters often differ, but a TSS from one is not quite one from the other'
        out.append(dict(row, median_pct=med, range_pct=[min(used), max(used)], level=level, text=text + '.',
                        # what the second device's power is multiplied by to read as the first's (tl power calibrate)
                        scale=round(1 / (1 + med / 100), 3)))
    return out


def scale_for(row, device):
    """The scale that puts device, one of a summary row's two, on the other's: x scale."""
    return row["scale"] if device == row["devices"][1] else round(1 / row["scale"], 3)


def calibrate(acts, cal):
    """acts with each recording's power x the scale in force for its device on its day (config power_calibration):
    average power, NP and the power curve; the source's TSS and IF are dropped so it is scored from the new NP and
    your FTP. Each changed one carries _calibrated (the scale). Returns (acts, how many changed)."""
    by = {str(k).lower(): sorted(v, key=lambda e: e['from']) for k, v in (cal or {}).items() if v}
    if not by:
        return acts, 0
    out, n = [], 0
    for a in acts:
        entries = by.get((a.get('_power_device') or a.get('device') or '').lower()) or []   # power lent: its device's
        e = next((e for e in reversed(entries) if e['from'] <= a['start_local'][:10]), None)
        if not e or e['scale'] == 1 or not (a.get('avg_power_w') or a.get('np_w') or a.get('mean_max_power')):
            out.append(a)
            continue
        k, b = e['scale'], dict(a)
        for f in ('avg_power_w', 'np_w'):
            if b.get(f):
                b[f] = b[f] * k
        if b.get('mean_max_power'):
            b['mean_max_power'] = {d: (w * k if w else w) for d, w in b['mean_max_power'].items()}
        b.pop('vendor_tss', None)
        b.pop('intensity_factor', None)
        b['_calibrated'] = k
        out.append(b)
        n += 1
    return out, n
