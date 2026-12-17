"""The one place the toolkit reads the clock (tools/check_architecture.py rule 11).

today(paths) is the athlete's date: in config.json -> timezone (an IANA name such as "Europe/London") if set, else
in this computer's own time zone. Everything that decides which day it is ("today's session", the analysis as-of
date, a 28-day window) uses it, so a server or a laptop set to another zone still gives the athlete's day.

now() is the moment, for records of when something happened (an ingest, a run, a backup): this computer's local
time, as it has always been written.

Entry points (the CLI, the web server, the assistant tools) call these and pass the date down; library code takes
`today` as a parameter, so a test or another front-end can choose the day.
"""
from datetime import date, datetime, timezone

from trainingload.platform import files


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


def today(paths=None):
    """The athlete's date (this computer's, without paths or a configured time zone)."""
    tz = zone(paths)
    return datetime.now(tz).date() if tz else date.today()


def now():
    """This computer's local time, naive, for records of when something happened."""
    return datetime.now()


def utc_now():
    """The current time in UTC, aware (for comparing with a service's UTC timestamps)."""
    return datetime.now(timezone.utc)
