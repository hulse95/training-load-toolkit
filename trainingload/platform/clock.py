"""The one place the toolkit reads the clock (tools/check_architecture.py rule 11).

today(paths) is the athlete's date: in config.json -> timezone (an IANA name such as "Europe/London") if set, else
in this computer's own time zone; on the days of a trip in events.csv with a timezone, in that trip's zone (where the
athlete is: at 17:00 in Los Angeles it is still that day, though it is past midnight at home). Everything that decides which day it is ("today's session", the analysis as-of
date, a 28-day window) uses it, so a server or a laptop set to another zone still gives the athlete's day.

now() is the moment, for records of when something happened (an ingest, a run, a backup): this computer's local
time, as it has always been written.

Entry points (the CLI, the web server, the assistant tools) call these and pass the date down; library code takes
`today` as a parameter, so a test or another front-end can choose the day.
"""
import csv, io
from datetime import date, datetime, timezone, tzinfo

from trainingload.platform import files, windows

TRIP_TYPES = ('race', 'travel', 'holiday', 'camp', 'block')   # of athlete.events.ZONE_TYPES: the rows whose timezone counts


def zone_ok(name):
    """Whether this is a time zone name this computer knows."""
    if not isinstance(name, str) or not name.strip():
        return False
    try:
        from zoneinfo import ZoneInfo
        ZoneInfo(name)
        return True
    except (ValueError, KeyError, OSError, ImportError):   # unknown name, or no time zone data on this system
        return False


def zone_name(paths):
    """config.json -> timezone if it is set and valid, else None (this computer's own zone). Never raises: a bad value
    is reported by athlete.config, and the clock falls back meanwhile. The one setting read here: every layer needs the
    date, so this can't depend on the module that reads the rest."""
    try:
        cfg = files.read_json(paths.config_file)
    except (OSError, ValueError):
        return None
    name = cfg.get('timezone') if isinstance(cfg, dict) else None
    return name if name and zone_ok(name) else None


def zone(paths=None):
    """The athlete's time zone (a tzinfo), or None for this computer's own."""
    name = zone_name(paths) if paths is not None else None
    if not name:
        return None
    from zoneinfo import ZoneInfo
    return ZoneInfo(name)


def trips(paths):
    """[(first day, last day, ZoneInfo)] of events.csv's trips and races with a valid timezone, races first: where one is
    within a trip, its zone is the one that counts on its days. Never raises: events.csv's
    problems are athlete.events' to report. Read here, not through athlete.events, for the reason zone_name says."""
    from zoneinfo import ZoneInfo
    out, races = [], []
    try:
        text = files.read_bytes(paths.events_file).decode('utf-8-sig')
    except (OSError, UnicodeDecodeError, AttributeError):
        return out
    for r in csv.DictReader(io.StringIO(text)):
        r = {(k or '').strip().lower(): (v or '').strip() for k, v in r.items() if isinstance(v, str)}
        name = r.get('timezone', '')
        if r.get('type', '').lower() not in TRIP_TYPES or not zone_ok(name):
            continue
        try:
            first = date.fromisoformat(r.get('start', ''))
            last = date.fromisoformat(r.get('end') or r['start'])
        except ValueError:
            continue
        (races if r['type'].lower() == 'race' else out).append((first, last, ZoneInfo(name)))
    return races + out


class Travelling(tzinfo):
    """The athlete's zone at each moment: a trip's on its days (dated where the athlete was), else home's (None: this
    computer's). For astimezone(): its result carries the zone that applied, so its offset and date are that place's."""

    def __init__(self, home, trips):
        self.home, self.trips = home, trips

    def where(self, utc):
        """The zone at this aware moment."""
        for first, last, z in self.trips:
            if first <= utc.astimezone(z).date() <= last:
                return z
        return self.home

    def fromutc(self, dt):
        u = dt.replace(tzinfo=timezone.utc)
        z = self.where(u)
        return u.astimezone(z) if z else u.astimezone()

    def utcoffset(self, dt):
        return None

    def dst(self, dt):
        return None

    def tzname(self, dt):
        return None

    def __repr__(self):
        return f'Travelling({self.home!r}, {len(self.trips)} trips)'


def here(paths=None, at=None):
    """The zone the athlete is in at `at` (aware; default now): a trip's, the configured one, or None (this
    computer's)."""
    home = zone(paths)
    ts = trips(paths) if paths is not None else []
    if not ts:
        return home
    return Travelling(home, ts).where(at or utc_now())


def today(paths=None):
    """The athlete's date where they are (this computer's, without paths, a configured time zone or a trip)."""
    tz = here(paths)
    return utc_now().astimezone(tz).date() if tz else date.today()


def zone_text(paths):
    """The zone file times are read in, as text for an adapter's options (recorded in the manifest): the home zone's
    name, then each trip's "first..last=Zone", e.g. "Europe/London;2026-12-26..2027-01-08=America/Los_Angeles". None
    without a configured zone or trips, when an adapter finds this computer's itself (which on Windows it can't: named here)."""
    home, ts = zone_name(paths) or windows.zone_name(), trips(paths)
    if not ts:
        return home
    return ';'.join([home or ''] + [f'{a}..{b}={z.key}' for a, b, z in ts])


def from_text(text, fallback=None):
    """zone_text's text -> a tzinfo (a ZoneInfo, or Travelling with trips); the home part blank: fallback. Raises
    ValueError for a bad part."""
    from zoneinfo import ZoneInfo
    home, *parts = text.split(';')
    try:
        base = ZoneInfo(home) if home else fallback
        if not parts:
            if base is None:
                raise ValueError('no zone')
            return base
        ts = []
        for p in parts:
            span, name = p.split('=')
            a, b = span.split('..')
            ts.append((date.fromisoformat(a), date.fromisoformat(b), ZoneInfo(name)))
    except (KeyError, OSError) as e:
        raise ValueError(str(e)) from None
    return Travelling(base, ts)


def now():
    """This computer's local time, naive, for records of when something happened."""
    return datetime.now()


def utc_now():
    """The current time in UTC, aware (for comparing with a service's UTC timestamps)."""
    return datetime.now(timezone.utc)
