"""Thresholds as dated series: the values in force on any day (ADR 0009), per sport (ADR 0013).

Fields: ftp_w (cycling FTP), lthr (LTHR; cycling, and every sport without its own), resting_hr, and the optional
sport-specific run_ftp_w, run_lthr, run_threshold_pace (seconds per km) and swim_css (seconds per 100 m). In config
paces may be written "4:30" (min:sec); they are held as seconds.

Each field's value on a day comes from, in order:
  1. config   thresholds.history entries ({"from": date, <field>: value, ...}; the older
              thresholds.ftp_history is read the same way): the latest one on or before the day
  2. config   the fixed value (thresholds.ftp_override_w, or the field's own name): every day not covered by 1
  3. source   the latest source snapshot in force: a snapshot says "from this date, the value is V". Its date is
              the field's own date when the source gives one (ftp_date), else the day it was observed
  4. estimate derived from your data, only if switched on (thresholds.estimate): FTP as 95% of the best 20-minute
              power in the previous 90 days, resting HR as the median of daily resting HR over the previous 28 days
  5. backfill before the first dated value of any kind, the earliest one known (marked, so runs can say how much
              of the history rests on it)
Pure: no I/O.
"""
import re
from bisect import bisect_right
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from statistics import median

FIELDS = ('ftp_w', 'lthr', 'resting_hr', 'run_ftp_w', 'run_lthr', 'run_threshold_pace', 'swim_css')
REQUIRED = ('lthr', 'resting_hr')                   # heart rate scores any sport; the rest are optional
PACES = {'run_threshold_pace': (120, 900), 'swim_css': (40, 360)}   # seconds per km / per 100 m, plausible range
CONFIG_FIXED = dict({f: f for f in FIELDS}, ftp_w='ftp_override_w')
DATE_FIELD = {'ftp_w': 'ftp_date', 'run_ftp_w': 'run_ftp_date'}   # snapshot fields with their own effective date
LABELS = {'ftp_w': 'FTP', 'lthr': 'LTHR', 'resting_hr': 'resting HR', 'run_ftp_w': 'run FTP', 'run_lthr': 'run LTHR',
          'run_threshold_pace': 'run threshold pace', 'swim_css': 'swim CSS'}
BASES = ('config', 'source', 'estimate', 'backfill')
FTP_FROM_20MIN, FTP_WINDOW_DAYS = 0.95, 90
RHR_WINDOW_DAYS, RHR_MIN_DAYS = 28, 7


def _d(s):
    return s if isinstance(s, date) else datetime.strptime(str(s)[:10], '%Y-%m-%d').date()


def seconds(v):
    """A pace as seconds: a number, or "m:ss" (optionally followed by a unit, e.g. "4:30/km"). None if unreadable."""
    if isinstance(v, bool):
        return None
    if isinstance(v, (int, float)):
        return float(v) if v > 0 else None
    m = re.match(r'^\s*(\d+):([0-5]\d)(?:\.\d+)?\s*(?:/\s*\w+)?\s*$', str(v))
    return float(int(m.group(1)) * 60 + int(m.group(2))) if m else None


def value(field, v):
    """A config or snapshot value as the number scoring uses (paces in seconds)."""
    return seconds(v) if field in PACES else v


def fmt(field, v):
    """For people: paces as m:ss, the rest as given."""
    if v is None or field not in PACES:
        return v
    return f"{int(v // 60)}:{int(round(v % 60)):02d}" + ('/km' if field == 'run_threshold_pace' else '/100m')


def working(plan):
    """A plan's working thresholds: plan.json "working" ({field: value}; paces as "m:ss" or seconds) plus the older
    "working_ftp". Returns ({field: number}, [problems])."""
    out, problems = {}, []
    w = plan.get('working') or {}
    if not isinstance(w, dict):
        return {}, [f'working: expected {{"ftp_w": 250}} or {{"run_threshold_pace": "4:15"}}, got {w!r}']
    if plan.get('working_ftp') is not None and 'ftp_w' not in w:
        w = dict(w, ftp_w=plan['working_ftp'])
    for f, v in w.items():
        if f not in FIELDS:
            problems.append(f'working.{f}: not a threshold field (one of {", ".join(FIELDS)})')
            continue
        n = value(f, v)
        if isinstance(n, str):   # "250 W" as some hand-written plans had it
            m = re.match(r'\s*(\d+(?:\.\d+)?)', n)
            n = float(m.group(1)) if m else None
        if isinstance(n, bool) or not isinstance(n, (int, float)) or n <= 0:
            problems.append(f'working.{f}: expected {"a pace like 4:15" if f in PACES else "a positive number"}, got {v!r}')
        else:
            out[f] = n
    return out, problems


def local_day(ts):
    """The local calendar date of an ISO time. A time with an offset (Garmin's pulled_at ends in Z) is converted to
    local time first, so an evening pull west of UTC counts for the day it happened; a naive time is already local."""
    s = str(ts).strip().replace('Z', '+00:00')
    if len(s) <= 10:
        return _d(s)
    try:
        t = datetime.fromisoformat(s)
    except ValueError:
        return _d(s)
    return (t.astimezone() if t.tzinfo else t).date()


@dataclass(frozen=True)
class Entry:
    start: date
    value: float
    basis: str      # config | source | estimate
    ref: str = ''   # extract id, 'config.json', or the estimate's rule
    source: str = ''   # the source key, for source entries


class Series:
    """One field's dated entries, by basis. on(day) -> (value, basis, entry)."""

    def __init__(self, field, config_hist=(), fixed=None, source=(), estimate=()):
        self.field, self.fixed = field, fixed
        self.layers = [('config', _sorted(config_hist)), ('source', _sorted(source)), ('estimate', _sorted(estimate))]

    def on(self, day):
        cfg_hist, source, estimate = (entries for _, entries in self.layers)
        e = _in_force(cfg_hist, day)
        if e:
            return e.value, 'config', e
        if self.fixed:
            return self.fixed, 'config', Entry(date.min, self.fixed, 'config', 'config.json')
        for entries in (source, estimate):
            e = _in_force(entries, day)
            if e:
                return e.value, e.basis, e
        first = min((es[0] for _, es in self.layers if es), key=lambda e: e.start, default=None)
        return (first.value, 'backfill', first) if first else (None, None, None)

    def entries(self):
        """Every entry, for reporting: [[from, value, basis, ref]] by date."""
        out = [[str(e.start), e.value, e.basis, e.ref] for _, es in self.layers for e in es]
        if self.fixed:
            out.insert(0, [None, self.fixed, 'config', 'config.json (fixed)'])
        return sorted(out, key=lambda r: r[0] or '')


def _sorted(entries):
    """By date; on the same date the later entry wins; consecutive repeats of a value collapse."""
    by_day = {}
    for e in entries:
        by_day[e.start] = e
    out = []
    for day in sorted(by_day):
        if not out or out[-1].value != by_day[day].value:
            out.append(by_day[day])
    return out


def _in_force(entries, day):
    i = bisect_right([e.start for e in entries], day)
    return entries[i - 1] if i else None


# ---------------------------------------------------------------- estimates from data
def estimate_ftp(rides, as_of):
    """rides: [(date, best 20-minute power)]. Weekly entries (Mondays): 95% of the best in the previous 90 days."""
    rides = sorted((d, w) for d, w in rides if w)
    if not rides:
        return []
    out, day = [], rides[0][0] - timedelta(days=rides[0][0].weekday())
    while day <= as_of:
        best = max((w for d, w in rides if day - timedelta(days=FTP_WINDOW_DAYS) <= d < day), default=None)
        if best:
            out.append(Entry(day, round(best * FTP_FROM_20MIN), 'estimate', f'95% of best 20 min, {FTP_WINDOW_DAYS} days'))
        day += timedelta(days=7)
    return out


def estimate_resting_hr(daily, as_of):
    """daily: [(date, bpm)]. Weekly entries: the median of the previous 28 days, given at least 7 days of data."""
    daily = sorted((d, v) for d, v in daily if v)
    if not daily:
        return []
    out, day = [], daily[0][0] - timedelta(days=daily[0][0].weekday())
    while day <= as_of:
        vals = [v for d, v in daily if day - timedelta(days=RHR_WINDOW_DAYS) <= d < day]
        if len(vals) >= RHR_MIN_DAYS:
            out.append(Entry(day, round(median(vals), 1), 'estimate', f'median daily RHR, {RHR_WINDOW_DAYS} days'))
        day += timedelta(days=7)
    return out


# ---------------------------------------------------------------- building the series
def build(snapshots, th_cfg, as_of, rides_20min=(), daily_rhr=()):
    """{field: Series} from master threshold snapshots (observed on/before as_of), config.json -> thresholds, and
    the data the estimates need (used only for fields named in thresholds.estimate)."""
    th_cfg = th_cfg or {}
    hist = {f: [] for f in FIELDS}
    for e in th_cfg.get('ftp_history') or []:
        hist['ftp_w'].append(Entry(_d(e['from']), e['ftp_w'], 'config', 'config.json'))
    for e in th_cfg.get('history') or []:
        for f in FIELDS:
            if e.get(f):
                hist[f].append(Entry(_d(e['from']), value(f, e[f]), 'config', 'config.json'))
    src = {f: [] for f in FIELDS}
    # the local calendar day it was pulled (observed_at is UTC, which can be a day off from the user's as_of)
    seen_on = lambda p: local_day(p.get('pulled_at') or p.get('observed_at') or as_of)
    # snapshots observed after as_of aren't known yet on that day, unless nothing earlier is (then use them all)
    usable = [p for p in snapshots if seen_on(p) <= as_of] or list(snapshots)
    for p in sorted(usable, key=lambda p: p.get('observed_at') or p.get('pulled_at') or ''):
        seen = seen_on(p)
        for f in FIELDS:
            if p.get(f):
                start = _d(p[DATE_FIELD[f]]) if p.get(DATE_FIELD.get(f, '')) else seen
                src[f].append(Entry(min(start, seen), value(f, p[f]), 'source', p.get('extract_id') or '',
                                    p.get('source') or ''))
    want = set(th_cfg.get('estimate') or [])
    est = {'ftp_w': estimate_ftp(rides_20min, as_of) if 'ftp_w' in want else [],
           'resting_hr': estimate_resting_hr(daily_rhr, as_of) if 'resting_hr' in want else []}
    return {f: Series(f, hist[f], value(f, th_cfg.get(CONFIG_FIXED[f])), src[f], est.get(f, [])) for f in FIELDS}
