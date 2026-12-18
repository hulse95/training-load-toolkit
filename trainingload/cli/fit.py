"""tl fit (and fittools, the same on its own): tools for the athlete's own FIT files (ADR 0051). They work on a
file you name, need no data folder, and never print coordinates or serial numbers.

  info <file>        what the file holds: devices, sessions, laps, which data the records have
  validate <file>    what is wrong with it (sizes, checksums, missing messages, a clock that jumps, laps that
                     don't add up to the session)
"""
import argparse, sys

from trainingload.cli import run, term
from trainingload.cli.host import TerminalHost
from trainingload.cli.term import emit_json
from trainingload.fittools import run as fit_run

TOOLS = ('info', 'validate')
MARK = {'error': '✗', 'warning': '!', 'info': '·'}


def add_arguments(p):
    p.add_argument('tool', choices=TOOLS, help='info: what the file holds; validate: what is wrong with it')
    p.add_argument('file', help='a .fit file (or .fit.gz)')
    p.add_argument('--json', action='store_true', help='print one JSON result on stdout (messages go to stderr)')


def cmd_fit(p, a, host):
    """p is unused: the tools need no data folder."""
    if a.tool == 'info':
        r = fit_run.inspect(a.file)
        return emit_json(dict(ok=True, op='fit.info', **r)) if a.json else _show_info(r, host)
    r = fit_run.check(a.file)
    if a.json:
        return emit_json(dict(ok=True, op='fit.validate', **r))
    _show_findings(r['findings'], host)
    host.say('No problems found.' if not r['findings'] else
             'Sound enough to upload.' if r['valid'] else 'Garmin Connect or Strava will likely refuse it or read it wrong.')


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
