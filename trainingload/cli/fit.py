"""tl fit (and fittools, the same on its own): tools for your own FIT files (ADR 0051). They work on a file you
name, need no data folder, and never print coordinates or serial numbers.

Look
  info <file>          what the file holds: devices, sessions, laps, which data the records have
  validate <file>      what is wrong with it (sizes, checksums, missing messages, a clock that jumps, laps that
                       don't add up to the session)

Change (shows what it would do; --apply writes a new file, <name>.<tool>.fit beside it or -o; never over it)
  device <file> --device "Edge 830"      or --manufacturer 1 --product 3122 [--serial N]
  sport <file> --sport virtual_ride      or --sport-numbers 2,58
  shift <file> --by 1h | --start 2026-12-18T07:30+01:00 [--utc-offset +01:00]
  power <file> --scale 0.92 | --percent -8
  spikes <file> [--power-max 2000] [--hr-max 220] [--cadence-max 250]
  strip <file> --what gps [--what serial ...]   power, heart_rate, cadence, temperature, gps, serial, developer
  elevation <file> --gain 450 [--height 100] | --offset 25
  trim <file> [--from +2m] [--to 42km]    keep only that part; a place is +10m, -5m, 12.5km or a time
  cut <file> --from 30km --to 31.5km      take that stretch out: a pause there instead
  laps <file> --every 5km | --every 10m | --at +10m,+25m,40km
  join <file> --with <file> [--with ...]  one activity, one after another
  merge <file> --with <file> --take heart_rate,power   channels from a second device on the same ride
  fill-gaps <file> [--over 5]             the stops filled with rest
  repair <file>                           a clock that jumped, a file cut short, a missing lap or session

Compare devices (reads only; --report writes a page with the charts)
  compare <file> --with <file> [--with ...]   one ride as 2 to 4 devices recorded it: lined up by their power (or
                       cadence, speed, heart rate), then each channel against the first file's, second by second and
                       per lap. [--align <name>=<seconds>] [--from +10m --to +40m] [--report [page.html]]

Fetch from Garmin (with the Garmin API key; into fit/ in the data folder, or -o <folder>)
  get <activity>       the original file of an activity (garmin:123, a date, yesterday#2), as the device recorded
                       it, GPS included; of a ride recorded on several devices, each device's. Never over a file.

Another format (shows it; --apply writes <name>.<format> beside it, or -o)
  convert <file> --format tcx | gpx | csv   for a site or app that won't take FIT

A FIT file from a GPX (shows it; --apply writes <name>.fit beside it, or -o)
  from-gpx <file.gpx>                       a recording, with its own times, heart rate and power
  from-gpx <route.gpx> --start 2026-05-16T07:30+02:00 --finish 2026-05-16T15:10 [--stop 40km=30m ...]
                       a route, for a ride whose recording was lost: the times between are estimated from the hills.
                       --moving 6h20m instead of --finish; a stop's place is a distance or a position (--stop=lat,lon=2h)

The laps and the session are worked out again where an edit changes what they summarise. To upload the new file,
delete the original activity on Garmin Connect or Strava first: both refuse a second one with the same start.
"""
import argparse, os, sys

from trainingload.cli import host as host_mod, run, term
from trainingload.connectors import garmin_api
from trainingload.cli.host import TerminalHost
from trainingload.cli.term import emit_json
from trainingload.dashboard import compare_report
from trainingload.fittools import compare as fit_compare, run as fit_run, service as fit_service, tools
from trainingload.fittools.edits import combine, shift
from trainingload.ops import activities as op_activities
from trainingload.platform import files, paths as paths_mod
from trainingload.platform.errors import DataError, ToolkitError
from trainingload.store import extracts

LOOK = ('info', 'validate')
CONVERT = 'convert'
COMPARE = 'compare'
GET = 'get'
FROM_GPX = 'from-gpx'
ROUTE = ('finish', 'moving', 'stops')   # the options only from-gpx takes
MARK = {'error': '✗', 'warning': '!', 'info': '·'}
OPTIONS = sorted({o for _, takes in tools.TOOLS.values() for o in takes})


def add_arguments(p):
    p.add_argument('tool', choices=(*LOOK, COMPARE, *tools.TOOLS, CONVERT, FROM_GPX, GET), metavar='tool',
                   help=f"{', '.join(LOOK)} (look); {COMPARE} (devices on one ride); {', '.join(tools.TOOLS)} (change); "
                        f"{CONVERT} (another format); {FROM_GPX} (a FIT file from a GPX); {GET} (an activity's original from Garmin)")
    p.add_argument('file', help='a .fit file (or .fit.gz); for from-gpx, a .gpx file; for get, an activity: garmin:123, a date, yesterday#2')
    p.add_argument('--json', action='store_true', help='print one JSON result on stdout (messages go to stderr)')
    p.add_argument('--apply', action='store_true', help='change: write the new file (without it, only shown)')
    p.add_argument('-o', '--output', help='change: the new file (default <name>.<tool>.fit beside it)')
    g = p.add_argument_group('change options')
    g.add_argument('--device', help='device: a model name, e.g. "Edge 830" or "Wahoo"')
    g.add_argument('--manufacturer', type=int, help='device: the FIT manufacturer number (1 Garmin)')
    g.add_argument('--product', type=int, help='device: the FIT product number')
    g.add_argument('--serial', type=int, help='device: a serial number (default: keep the one there is)')
    g.add_argument('--sport', help='sport, from-gpx: ride, indoor_ride, virtual_ride, mtb_ride, run, ...')
    g.add_argument('--sport-numbers', help='sport: FIT sport,sub_sport numbers, e.g. 2,58')
    g.add_argument('--by', help='shift: how far, e.g. 1h, -30m, 1d2h')
    g.add_argument('--start', help='shift, from-gpx: when it should start, e.g. 2026-12-18T07:30+01:00 (UTC if no offset)')
    g.add_argument('--utc-offset', help='shift, from-gpx: the time zone it was in, e.g. +01:00 (the times stay)')
    g.add_argument('--finish', help='from-gpx: when it ended, e.g. 2026-05-16T15:10 (in the zone of --start)')
    g.add_argument('--moving', help='from-gpx: how long you were moving, e.g. 6h20m (instead of --finish)')
    g.add_argument('--stop', dest='stops', metavar='PLACE=TIME', action='append',
                   help='from-gpx: a stop, e.g. 40km=30m, or --stop=<lat>,<lon>=2h (repeatable)')
    g.add_argument('--scale', type=float, help='power: multiply by, e.g. 0.92')
    g.add_argument('--percent', type=float, help='power: change by, e.g. -8')
    g.add_argument('--power-max', type=int, help='spikes: remove power above (W)')
    g.add_argument('--hr-max', type=int, help='spikes: remove heart rate above (bpm)')
    g.add_argument('--cadence-max', type=int, help='spikes: remove cadence above (rpm)')
    g.add_argument('--what', action='append', help='strip: what to take out (repeatable)')
    g.add_argument('--height', type=float, help='elevation: the height it starts at, m (default 0)')
    g.add_argument('--gain', type=float, help='elevation: the climb to spread over it, m')
    g.add_argument('--offset', type=float, help='elevation: move the elevation there is up or down, m')
    g.add_argument('--from', dest='begin', metavar='PLACE', help='trim, cut: +10m (after the start), -5m (before the end), 12.5km, or a time')
    g.add_argument('--to', dest='end', metavar='PLACE', help='trim, cut: where it ends (the same forms)')
    g.add_argument('--every', metavar='STEP', help='laps: a distance (5km, 1mi) or a time (10m)')
    g.add_argument('--at', metavar='PLACES', help='laps: where each new lap starts, comma-separated places')
    g.add_argument('--with', dest='others', metavar='FILE', action='append', help='join, merge: another file (repeatable for join)')
    g.add_argument('--take', metavar='CHANNELS', action='append', help=f"merge: what to take: {', '.join(combine.TAKE)}")
    g.add_argument('--format', dest='to_format', metavar='FORMAT', choices=sorted(fit_run.FORMATS),
                   help='convert: tcx, gpx or csv')
    g.add_argument('--over', metavar='SECONDS', type=int, help='fill-gaps: the shortest gap to fill, s (default 5)')
    c = p.add_argument_group('compare options (and --with, --from, --to)')
    c.add_argument('--align', metavar='NAME=SECONDS', action='append',
                   help='compare: move a file by this many seconds instead of lining it up by itself (repeatable)')
    c.add_argument('--laps-from', dest='laps_from', metavar='FILE',
                   help="compare: whose laps to compare on (default the first file's)")
    c.add_argument('--report', metavar='PAGE', nargs='?', const='',
                   help='compare: write a page with the charts (default <name>.compare.html beside the first file)')


def cmd_fit(p, a, host):
    """p is unused: the tools need no data folder (an edit checks it isn't writing into one's raw data)."""
    if a.tool == FROM_GPX:
        return _from_gpx(a, host)
    given = [o for o in ROUTE if getattr(a, o) not in (None, [])]
    if given:
        raise DataError(f"tl fit {a.tool} doesn't take {', '.join(tools.flag(o) for o in given)}: only tl fit from-gpx does.")
    if a.tool in LOOK:
        _refuse_change_options(a)
        return _look(a, host)
    if a.tool == COMPARE:
        return _compare(a, host)
    if a.tool == GET:
        return _get(a, host)
    if a.align is not None or a.report is not None or a.laps_from is not None:
        raise DataError(f'tl fit {a.tool} doesn\'t take --align, --laps-from or --report: they are for tl fit compare.')
    if a.tool == CONVERT:
        return _convert(a, host)
    if a.to_format:
        raise DataError(f"tl fit {a.tool} changes a FIT file: --format is for tl fit convert.")
    options = {o: getattr(a, o) for o in OPTIONS if o != 'others'}
    options['what'] = [w.strip() for x in (a.what or []) for w in x.split(',') if w.strip()] or None
    others = a.others or ()
    if others and a.tool not in tools.TAKES_FILES:
        raise DataError(f"tl fit {a.tool} works on one file: it doesn't take --with.")
    step = lambda apply: fit_run.edit_file(a.file, a.tool, options, output=a.output, apply=apply, others=others)
    r = step(False)
    _not_in_raw_data(r['output'])
    if a.apply:
        r = step(True)
    elif not a.json and term.interactive():
        _show_edit(r, host)
        if not term.confirm(f"Write {r['output']}?"):
            return host.say('Nothing written.')
        r = step(True)
    if a.json:
        return emit_json(dict(ok=True, op=f'fit.{a.tool}', **r))
    _show_edit(r, host)
    host.say(f"Written: {r['output']}" if r['applied'] else 'Nothing written. To write it, run it again with --apply.')


def _slug(text):
    return '-'.join(''.join(c if c.isalnum() else ' ' for c in text.lower()).split()) or 'garmin'


def _get(a, host):
    """tl fit get <activity>: each recording's original file from Garmin, saved as a new file."""
    given = [o for o in (*OPTIONS, 'to_format', 'align', 'laps_from', 'report') if getattr(a, o) not in (None, [])]
    if given or a.apply:
        raise DataError(f"tl fit get takes an activity and -o <folder>: not {', '.join(tools.flag(o) for o in given) or '--apply'}.")
    paths = paths_mod.default()
    found = op_activities.recordings(paths, a.file)
    folder = os.path.abspath(a.output or paths.fit_files)
    _not_in_raw_data(os.path.join(folder, 'x.fit'))
    out, api = [], None
    for r in found:
        row = dict(r, file=None, status='')
        out.append(row)
        if r['source'] != 'garmin':
            row['status'] = f"from {r['source']}: only Garmin's originals can be fetched"
            continue
        dest = os.path.join(folder, f"{r['start'][:10]}_{_slug(r['device'])}_{r['id']}.fit")
        if os.path.exists(dest):
            row.update(file=dest, status='already there')
            continue
        api = api or garmin_api.Api()
        data = garmin_api.original(r['id'], api)
        if data is None:
            row['status'] = 'Garmin has no original file of it'
            continue
        os.makedirs(folder, mode=0o700, exist_ok=True)
        files.write_new(dest, data)
        row.update(file=dest, status='saved', bytes=len(data))
    have = [r['file'] for r in out if r['file']]
    compare = f"tl fit compare {have[0]} --with {' --with '.join(have[1:])}" if len(have) > 1 else None
    if a.json:
        return emit_json(dict(ok=True, op='fit.get', activity=found[0]['uid'], folder=folder, recordings=out, compare=compare))
    for r in out:
        host.say(f"{r['start']} {r['device'] or r['source']} ({r['uid']}): {r['status']}" + (f" -> {r['file']}" if r['file'] else ''))
    if compare:
        host.say(f'Recorded on {len(have)} devices. To compare them: {compare}')
    return None


def _seconds_in(text, what):
    """--from/--to for compare: a time after the reference's start, +10m or 600."""
    t = str(text).strip()
    if t.startswith('-') or t.endswith(('km', 'mi')):
        raise DataError(f'{what} for compare is a time after the start, like +10m or 1h5m: not {text!r}.')
    return shift.seconds(t.lstrip('+'))


def _compare(a, host):
    given = [o for o in OPTIONS if o not in ('others', 'begin', 'end') and getattr(a, o) not in (None, [])]
    given += ['output'] * bool(a.output) + ['to_format'] * bool(a.to_format) + ['apply'] * a.apply
    if given:
        raise DataError(f"tl fit compare doesn't take {', '.join(tools.flag(o) for o in given)}: it reads only; "
                        '--with, --align, --laps-from, --from, --to and --report.')
    if not a.others:
        raise DataError('Compare with what? tl fit compare <file> --with <file> (the same ride on another device).')
    offsets = {}
    for x in a.align or []:
        name, sep, secs = x.partition('=')
        if not sep:
            raise DataError(f'--align is <file name>=<seconds>, e.g. edge.fit=-7: not {x!r}.')
        offsets[os.path.basename(name.strip())] = shift.seconds(secs.strip())
    begin = _seconds_in(a.begin, '--from') if a.begin else None
    end = _seconds_in(a.end, '--to') if a.end else None
    r = fit_run.compare_files([a.file, *a.others], offsets, begin, end,
                              os.path.basename(a.laps_from.strip()) if a.laps_from else None)
    page = None
    if a.report is not None:
        page = a.report or os.path.join(os.path.dirname(os.path.abspath(a.file)), fit_service.stem(os.path.basename(a.file)) + '.compare.html')
        _not_in_raw_data(page)
        fit_run.write_report(page, compare_report.page(r))
    if a.json:
        return emit_json(dict(ok=True, op='fit.compare', report=page, **{k: v for k, v in r.items() if k != 'chart'}))
    _show_compare(r, host)
    if page:
        host.say(f'Report: {page}')
        if not getattr(a, 'no_open', False):   # fittools on its own has no --no-open: it always opens
            host_mod.open_file(page)
    else:
        host.say('With --report, a page with the charts as well.')
    return None


def _show_compare(r, host):
    host.say(f"Compared over {_hms(r['range']['seconds'])}, from {_hms(r['range']['start_s'])} after the start of "
             f"{r['files'][0]['name']} (the reference, {r['reference']}).")
    for f in r['files'][1:]:
        how = ('as given' if f['aligned_by'] == 'given' else
               f"lined up by the same {f['shared']['channel'].replace('_', ' ')} sensor" if f.get('shared') else
               f"lined up by {f['aligned_by'].replace('_', ' ')} (r {f['correlation']})")
        host.say(f"  {f['device']} ({f['name']}): {f['offset_s']:+d} s, {how}")
    for line in r.get('notes', []) + fit_compare.headline(r):
        host.say(f'  {line}')
    for ch in r['channels']:
        host.say(f"{ch['channel'].replace('_', ' ')} ({ch['unit']})")
        for d in ch['devices']:
            extra = f", NP {d['np']}, best 20 min {d.get('best_20min') or '-'}" if ch['channel'] == 'power' else ''
            vs = d.get('against')
            host.say(f"  {d['device']:<18} avg {d['avg']}, max {d['max']}{extra}"
                     + (f", gaps {d['gaps_s']} s" if d['gaps_s'] else '')
                     + (f"  | {vs['diff_pct']:+.1f}%, typical {vs['median_abs_diff']} apart, r {vs['correlation']}"
                        if vs and vs.get('diff_pct') is not None else '  | reference' if not vs else ''))
    if r['laps']:
        host.say(f"{len(r['laps'])} lap(s) of {r['laps_from']}, each without its first and last {r['lap_trim_s']} s "
                 '(a tenth of a short one): in --json or the --report page.')


def _convert(a, host):
    given = [o for o in OPTIONS if getattr(a, o) not in (None, [])]
    if given:
        raise DataError(f"tl fit convert doesn't take {', '.join(tools.flag(o) for o in given)}: only --format and -o.")
    if not a.to_format:
        raise DataError('Say which format: tl fit convert <file> --format tcx (or gpx, csv).')
    step = lambda apply: fit_run.convert_file(a.file, a.to_format, output=a.output, apply=apply)
    r = step(False)
    _not_in_raw_data(r['output'])
    if a.apply:
        r = step(True)
    elif not a.json and term.interactive():
        _show_convert(r, host)
        if not term.confirm(f"Write {r['output']}?"):
            return host.say('Nothing written.')
        r = step(True)
    if a.json:
        return emit_json(dict(ok=True, op='fit.convert', **r))
    _show_convert(r, host)
    host.say(f"Written: {r['output']}" if r['applied'] else 'Nothing written. To write it, run it again with --apply.')
    return None


def _show_convert(r, host):
    host.say(f"  {r['format'].upper()}: {r['points']:,} point(s)" + (f", {r['laps']} lap(s)" if r['laps'] else '')
             + (f", {r['columns']} columns" if r.get('columns') else '') + f", {r['bytes']:,} bytes")
    for w in r['warnings']:
        host.say(f'  ! {w}')
    host.say(f"  -> {r['output']}")


def _from_gpx(a, host):
    takes = ('sport', 'start', 'utc_offset')
    given = [o for o in (*OPTIONS, 'to_format', 'align', 'laps_from', 'report') if o not in takes and getattr(a, o) not in (None, [])]
    if given:
        raise DataError(f"tl fit from-gpx doesn't take {', '.join(tools.flag(o) for o in given)}.")
    options = {o: getattr(a, o) for o in (*takes, *ROUTE)}
    step = lambda apply: fit_run.gpx_file(a.file, options, output=a.output, apply=apply)
    r = step(False)
    _not_in_raw_data(r['output'])
    if a.apply:
        r = step(True)
    elif not a.json and term.interactive():
        _show_from_gpx(r, host)
        if not term.confirm(f"Write {r['output']}?"):
            return host.say('Nothing written.')
        r = step(True)
    if a.json:
        return emit_json(dict(ok=True, op='fit.from-gpx', **r))
    _show_from_gpx(r, host)
    host.say(f"Written: {r['output']}" if r['applied'] else 'Nothing written. To write it, run it again with --apply.')
    return None


def _show_from_gpx(r, host):
    zone = '' if r['utc_offset_s'] is not None else ' UTC'
    host.say(f"  {r['sport']}, {r['start']} to {r['finish']}{zone} ({r['times']} times)")
    host.say(f"  {r['distance_m'] / 1000:.1f} km" + (f", {r['climb_m']:,} m climbed" if r['climb_m'] is not None else '')
             + f", moving {_hms(r['moving_s'])} of {_hms(r['elapsed_s'])}, {r['avg_kmh']} km/h")
    for s in r['stops']:
        host.say(f"  stop at {s['km']} km, {s['at']}: {_hms(s['seconds'])}")
    for w in r['warnings']:
        host.say(f'  ! {w}')
    host.say(f"  -> {r['output']}")


def _refuse_change_options(a):
    given = [o for o in (*OPTIONS, 'output', 'to_format', 'align', 'laps_from', 'report') if getattr(a, o) not in (None, [])] \
        + (['apply'] if a.apply else [])
    if given:
        raise DataError(f"tl fit {a.tool} only reads: it doesn't take {', '.join(tools.flag(o) for o in given)}.")


def _not_in_raw_data(path):
    try:
        p = paths_mod.default()
    except ToolkitError:   # no data folder: nothing to protect
        return
    if extracts.holds(p, path):
        raise DataError(f'{path} is inside the data folder\'s raw data, which only ingest writes: give -o a '
                        'place outside it (tl ingest can take the new file in after).')


def _look(a, host):
    if a.tool == 'info':
        r = fit_run.inspect(a.file)
        return emit_json(dict(ok=True, op='fit.info', **r)) if a.json else _show_info(r, host)
    r = fit_run.check(a.file)
    if a.json:
        return emit_json(dict(ok=True, op='fit.validate', **r))
    _show_findings(r['findings'], host)
    host.say('No problems found.' if not r['findings'] else
             'Sound enough to upload.' if r['valid'] else 'Garmin Connect or Strava will likely refuse it or read it wrong.')
    return None


def _show_edit(r, host):
    for c in r['changes']:
        host.say(f'  {c}')
    for w in r['warnings']:
        host.say(f'  ! {w}')
    for before, after in zip(r['before']['sessions'], r['after']['sessions']):
        diff = {k: (before.get(k), v) for k, v in after.items() if before.get(k) != v}
        diff.update({k: (v, None) for k, v in before.items() if k not in after})
        if diff:
            host.say('  session: ' + '; '.join(f'{k} {_v(x)} -> {_v(y)}' for k, (x, y) in diff.items()))
    host.say(f"  -> {r['output']}")


def _v(x):
    if isinstance(x, float):
        return f'{x:g}'
    return _t(x) if isinstance(x, str) and 'T' in x else '-' if x is None else str(x)


def _show_info(r, host):
    host.say(f"{r['file']}: {r['type'] or 'FIT'} file, {r['bytes']:,} bytes"
             + (f", {r['segments']} files chained" if r['segments'] > 1 else '') + f", created {_t(r['created'])}")
    for d in r['devices']:
        host.say(f"  {d['role']:<10} {d['name'] or 'unknown'}" + (f" · software {d['software']}" if d['software'] else '')
                 + (' · serial number present' if d['serial_number'] else ''))
    for s in r['sessions']:
        km = s.get('total_distance')
        host.say(f"  session    {s['sport'] or '?'} from {_t(s['start'])}: {_hms(s.get('total_elapsed_time'))}"
                 + (f', {km / 1000:.2f} km' if km is not None else '')
                 + (f", {s['avg_power']:.0f} W" if s.get('avg_power') is not None else '')
                 + (f", {s['avg_heart_rate']:.0f} bpm" if s.get('avg_heart_rate') is not None else ''))
    rec = r['records']
    host.say(f"  laps       {r['laps']}")
    host.say(f"  records    {rec['count']:,} from {_t(rec['first'])} to {_t(rec['last'])}: "
             + (', '.join(sorted(rec['channels'])) or 'no data channels')
             + (f"; GPS in {rec['gps_points']:,}" if rec['gps_points'] else '; no GPS'))
    if r['developer_fields']:
        host.say('  developer  ' + ', '.join(str(d['name']) for d in r['developer_fields']))
    _show_findings(r['findings'], host)


def _show_findings(found, host):
    for x in found:
        host.say(f"  {MARK[x['level']]} {x['message']}")


def _t(iso):
    """An ISO time from info as a person reads it: 2026-01-05 06:00:00 UTC."""
    return (iso or '?').replace('T', ' ').replace('+00:00', ' UTC')


def _hms(s):
    if s is None:
        return '?'
    s = int(round(s))
    return f'{s // 3600}:{s // 60 % 60:02d}:{s % 60:02d}'


def main(argv=None):
    """fittools: the FIT tools without the rest of tl."""
    ap = argparse.ArgumentParser(prog='fittools', description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    add_arguments(ap)
    a = ap.parse_args(argv)
    host = TerminalHost(out=sys.stderr if a.json else sys.stdout, open_browser=False, clipboard=False)
    try:
        cmd_fit(None, a, host)
    except Exception as e:
        if a.json:
            term.emit_failure(e)
        raise


def entry():
    """The installed fittools command (pyproject.toml)."""
    run(main)
