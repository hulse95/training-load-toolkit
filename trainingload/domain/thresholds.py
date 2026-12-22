"""Thresholds as dated series: the values in force on any day (ADR 0009), per sport (ADR 0013).

Fields: ftp_w (cycling FTP), lthr (LTHR; cycling, and every sport without its own), resting_hr, and the optional
sport-specific run_ftp_w, run_lthr, run_threshold_pace (seconds per km) and swim_css (seconds per 100 m). In config
paces may be written "4:30" (min:sec); they are held as seconds.

Each field's value on a day comes from, in order:
  1. config   thresholds.history entries ({"from": date, <field>: value, ...}; the older
              thresholds.ftp_history is read the same way): the latest one on or before the day
  2. config   the fixed value (thresholds.ftp_override_w, or the field's own name): every day not covered by 1
  3. estimate derived from your data, for the fields named in thresholds.estimate (switched off by default):
              FTP from the previous 90 days' rides, run FTP from the previous 150 days' runs, each by its
              estimate_method (METHODS below: by default 95% of the best 20 minutes for rides, of the best 20-minute
              equivalent for runs), resting HR as the median of daily resting HR over the previous 28 days. A field
              you switch on is estimated in preference to the sources' value; where no estimate exists yet (before
              your first qualifying effort), the source's value applies. Fields in thresholds.compare are estimated
              the same way but only reported beside the source's value (Series.shadow), never used
  4. source   the latest source snapshot in force: a snapshot says "from this date, the value is V". Its date is
              the field's own date when the source gives one (ftp_date), else the day it was observed
  5. backfill before the first dated value of any kind, the earliest one known (marked, so runs can say how much
              of the history rests on it)
thresholds.estimate_window_days ({"run_ftp_w": 120}) changes an FTP estimate's look-back.

After a break (an illness, injury or medical event of BREAK_MIN_DAYS or more, ADR 0027) an FTP estimate restarts:
once an all-out effort (ALL_OUT_*) follows the break, only efforts since it count; until then the estimate from
before it is held, and compared() says so. Separately, likely_high() flags the FTP in force, whatever its basis,
when a recent all-out effort of 15 to 60 minutes implies a lower one.
Pure: no I/O.
"""
import re
from bisect import bisect_right
from dataclasses import dataclass, replace
from datetime import date, datetime, timedelta
from statistics import median
from typing import Any

FIELDS = ('ftp_w', 'lthr', 'resting_hr', 'run_ftp_w', 'run_lthr', 'run_threshold_pace', 'swim_css')
REQUIRED = ('lthr', 'resting_hr')                   # heart rate scores any sport; the rest are optional
PACES = ('run_threshold_pace', 'swim_css')   # held as seconds per km / per 100 m (believable ranges: config_checks.RANGES)
CONFIG_FIXED = dict({f: f for f in FIELDS}, ftp_w='ftp_override_w')
DATE_FIELD = {'ftp_w': 'ftp_date', 'run_ftp_w': 'run_ftp_date'}   # snapshot fields with their own effective date
LABELS = {'ftp_w': 'FTP', 'lthr': 'LTHR', 'resting_hr': 'resting HR', 'run_ftp_w': 'run FTP', 'run_lthr': 'run LTHR',
          'run_threshold_pace': 'run threshold pace', 'swim_css': 'swim CSS'}
FTP_FROM_20MIN = 0.95
WINDOW_DAYS = {'ftp_w': 90, 'run_ftp_w': 150}   # FTP estimates' look-back, per field (config: estimate_window_days)
ESTIMATED = ('ftp_w', 'run_ftp_w', 'resting_hr')   # the fields thresholds.estimate can switch on
# how a power threshold is estimated (config: thresholds.estimate_method), ADR 0019, 0022:
#   '20min'  95% of the best 20 minutes: the cycling convention
#   'riegel' 95% of the best 20-minute equivalent: an effort of 15 to 60 minutes scaled to 20 minutes with Riegel's
#            endurance exponent (time ~ distance^1.06, Riegel 1981), so a 5 km race counts; comparable to an
#            hour-based FTP such as Garmin's
#   'cp'     critical power fitted to the best 2- to 15-minute efforts (Poole et al. 2016), falling back to 'riegel'.
#            CP sits above an hour-based FTP, so it isn't comparable to Garmin's
METHODS = ('riegel', 'cp', '20min')
DEFAULT_METHOD = {'ftp_w': '20min', 'run_ftp_w': 'riegel'}
RIEGEL = 1.06
EQUIV_DURATIONS = (900, 1200, 1800, 3600)   # efforts scaled to 20 minutes ('riegel')
CP_DURATIONS = (120, 300, 600, 900)     # seconds: the bests the critical-power model is fitted to
W_PRIME_J = (2000, 25000)               # a plausible W' (work above CP); outside it, the efforts weren't all-out
# heart-rate check (run FTP): power at run LTHR from steady runs' average power against average heart rate
HR_CHECK_DAYS, HR_CHECK_MIN_RUNS, HR_CHECK_MIN_SPREAD = 90, 4, 8   # look-back; runs needed; bpm of spread needed
STEADY_MIN_S, STEADY_MAX_VI = 1200, 1.05   # a steady run: 20 min or more, NP within 5% of average power
DISAGREE = 0.08                            # estimate and check further apart than this: flagged as uncertain
# an estimate is likely too low when sessions this long score above this IF against it: near race efforts, which
# ordinary training isn't, so the efforts it was estimated from weren't all-out
LOW_MIN_S, LOW_IF, LOW_WINDOW_DAYS = 1800, 1.05, 42   # ...in the last 42 days
RHR_WINDOW_DAYS, RHR_MIN_DAYS = 28, 7
# an all-out effort: 15 to 60 minutes, closing 10-minute heart rate at 98% of the sport's LTHR or more (ADR 0027)
ALL_OUT_S, ALL_OUT_HR = (900, 3600), 0.98
# the FTP in force is likely too high when an all-out effort in the last 42 days implies one more than 3% lower
HIGH_MARGIN, HIGH_WINDOW_DAYS = 0.03, 42
BREAK_MIN_DAYS = 14    # an illness, injury or medical event this long restarts FTP estimates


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
    v = int(round(v))
    return f"{v // 60}:{v % 60:02d}" + ('/km' if field == 'run_threshold_pace' else '/100m')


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


def local_day(ts, tz=None):
    """The local calendar date of an ISO time. A time with an offset (Garmin's pulled_at ends in Z) is converted to
    local time first, so an evening pull west of UTC counts for the day it happened; a naive time is already local.
    tz: the athlete's time zone (config timezone); None: this computer's."""
    s = str(ts).strip().replace('Z', '+00:00')
    if len(s) <= 10:
        return _d(s)
    try:
        t = datetime.fromisoformat(s)
    except ValueError:
        return _d(s)
    return (t.astimezone(tz) if t.tzinfo else t).date()


@dataclass(frozen=True)
class Entry:
    start: date
    value: float
    basis: str      # config | source | estimate
    ref: str = ''   # extract id, 'config.json', or the estimate's rule
    source: str = ''   # the source key, for source entries
    last: date | None = None   # the last day the same value was given again (_sorted), None if it wasn't


class Series:
    """One field's dated entries, by basis. on(day) -> (value, basis, entry)."""

    def __init__(self, field, config_hist=(), fixed=None, source=(), estimate=(), shadow=()):
        self.field, self.fixed = field, fixed
        self.layers = [('config', _sorted(config_hist)), ('source', _sorted(source)), ('estimate', _sorted(estimate))]
        self.shadow = _sorted(shadow)   # an estimate computed for comparison only (thresholds.compare): never used

    def on(self, day):
        cfg_hist, source, estimate = (entries for _, entries in self.layers)
        e = _in_force(cfg_hist, day)
        if e:
            return e.value, 'config', e
        if self.fixed:
            return self.fixed, 'config', Entry(date.min, self.fixed, 'config', 'config.json')
        for entries in (estimate, source):   # estimates exist only for fields switched on: they come first
            e = _in_force(entries, day)
            if e:
                return e.value, e.basis, e
        first = min((es[0] for _, es in self.layers if es), key=lambda e: e.start, default=None)
        return (first.value, 'backfill', first) if first else (None, None, None)

    def latest(self, basis, day):
        """The entry of one basis (source, estimate, config) in force on day, whatever wins; None if there is none."""
        e = _in_force(dict(self.layers)[basis], day)
        return e or (_in_force(self.shadow, day) if basis == 'estimate' else None)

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
    out: list[Any] = []
    for day in sorted(by_day):
        if not out or out[-1].value != by_day[day].value:
            out.append(by_day[day])
        else:
            out[-1] = replace(out[-1], last=day)
    return out


def _in_force(entries, day):
    i = bisect_right([e.start for e in entries], day)
    return entries[i - 1] if i else None


# ---------------------------------------------------------------- estimates from data
def _curve(v):
    """An effort's power curve {seconds: watts}: a bare number is a best 20 minutes."""
    if isinstance(v, dict):
        out = {}
        for k, w in v.items():
            try:
                k, w = int(k), float(w)
            except (TypeError, ValueError):
                continue
            if w > 0:
                out[k] = w
        return out
    try:
        return {1200: float(v)} if v and float(v) > 0 else {}
    except (TypeError, ValueError):
        return {}


def equiv_20min(curve):
    """The best 20-minute equivalent power: each best of 15 to 60 minutes scaled to 20 minutes by Riegel's law. With
    time ~ distance^1.06 and running power ~ speed, power ~ time^-(0.06/1.06). None without such a best."""
    k = (RIEGEL - 1) / RIEGEL
    return max((curve[t] * (t / 1200) ** k for t in EQUIV_DURATIONS if curve.get(t)), default=None)


def fit_cp(curve):
    """(CP watts, W' joules) from bests {seconds: watts} at CP_DURATIONS, by the linear work-time model
    (work = W' + CP x t, least squares); None unless at least 3 durations from 5 min or less to 15 min fit with a
    plausible W' and a CP below the 15-minute power. A fit mixing all-out short bests with an easier long one
    gives a W' too large to accept."""
    pts = [(t, curve[t] * t) for t in CP_DURATIONS if curve.get(t)]
    if len(pts) < 3 or min(t for t, _ in pts) > 300 or max(t for t, _ in pts) < 900:
        return None
    n = len(pts)
    mt, mw = sum(t for t, _ in pts) / n, sum(w for _, w in pts) / n
    cp = sum((t - mt) * (w - mw) for t, w in pts) / sum((t - mt) ** 2 for t, _ in pts)
    wp = mw - cp * mt
    if not (W_PRIME_J[0] <= wp <= W_PRIME_J[1]) or not 0 < cp < curve[900]:
        return None
    return cp, wp


def all_out(secs, hr_close, lthr):
    """An effort of 15 to 60 minutes that closed at ALL_OUT_HR of LTHR or more: as hard as it could be held."""
    try:
        return ALL_OUT_S[0] <= float(secs) <= ALL_OUT_S[1] and float(hr_close) >= ALL_OUT_HR * float(lthr)
    except (TypeError, ValueError):
        return False


def implied_ftp(curve, method):
    """The FTP one effort's power curve implies, by method, as estimate_ftp reads its bests (None if it can't)."""
    c = _curve(curve)
    eq = equiv_20min(c) if method in ('riegel', 'cp') else c.get(1200)
    return round(eq * FTP_FROM_20MIN) if eq else None


def last_break(breaks, day, window):
    """The latest break (dict with start, end dates and name) that ended before day and within window of it."""
    return max((b for b in breaks if b['end'] < day and b['end'] >= day - timedelta(days=window)),
               key=lambda b: b['end'], default=None)


def estimate_ftp(efforts, as_of, window=WINDOW_DAYS['ftp_w'], method='20min', breaks=()):
    """efforts: [(date, power curve {seconds: watts}, or a best 20-minute power[, all-out])] from one sport. Weekly
    entries (Mondays) from the previous `window` days' bests, by method (METHODS; 'cp' falls back to 'riegel' when
    the bests don't fit). A week with no effort in its window has no entry, so the last estimate stays in force.
    breaks: [{start, end, name}]. After one, once an all-out effort follows it, only efforts since count; before
    that, the week has no entry, so the estimate from before the break is held."""
    efforts = sorted(((e[0], c, bool(e[2]) if len(e) > 2 else False) for e in efforts if (c := _curve(e[1]))),
                     key=lambda e: e[0])
    if not efforts:
        return []
    out, day = [], efforts[0][0] - timedelta(days=efforts[0][0].weekday())
    while day <= as_of:
        best: dict[Any, Any] = {}
        since = ''
        b = last_break(breaks, day, window)
        if b and not any(b['end'] < d < day and hard for d, _, hard in efforts):
            day += timedelta(days=7)
            continue
        if b:
            since = f", since {b['name']} ended {b['end']}"
        for d, c, _ in efforts:
            if day - timedelta(days=window) <= d < day and (not b or d > b['end']):
                for t, w in c.items():
                    best[t] = max(best.get(t, 0), w)
        fit = fit_cp(best) if method == 'cp' else None
        eq = equiv_20min(best) if method in ('riegel', 'cp') else best.get(1200)
        if fit:
            out.append(Entry(day, round(fit[0]), 'estimate', f'critical power from 2-15 min bests, {window} days{since}'))
        elif eq:
            rule = (f'95% of best 20 min, {window} days' if method == '20min' else
                    f'95% of best 20-min equivalent (15-60 min efforts, Riegel), {window} days'
                    + (' (too few all-out efforts for critical power)' if method == 'cp' else ''))
            out.append(Entry(day, round(eq * FTP_FROM_20MIN), 'estimate', rule + since))
        day += timedelta(days=7)
    return out


def hr_check(runs, lthr, as_of, window=HR_CHECK_DAYS):
    """Power at LTHR from steady runs: a line through their (average heart rate, average power), read at lthr.
    runs: [(date, avg power, NP, avg HR, seconds)]. Needs no all-out effort, so it follows fitness as it changes.
    Returns dict(value, runs, r2, spread_bpm, lthr), value None (with why) when there aren't enough steady runs."""
    pts = []
    for d, p, np_, hr, secs in runs:
        try:
            p, hr, secs = float(p), float(hr), float(secs)
            np_ = float(np_) if np_ else p
        except (TypeError, ValueError):
            continue
        if as_of - timedelta(days=window) < d <= as_of and secs >= STEADY_MIN_S and p > 0 and hr >= 90 \
                and np_ / p <= STEADY_MAX_VI:
            pts.append((hr, p))
    out = dict(value=None, runs=len(pts), r2=None, spread_bpm=None, lthr=lthr, window_days=window)
    if not lthr:
        return dict(out, why='no run LTHR')
    if len(pts) < HR_CHECK_MIN_RUNS:
        return dict(out, why=f"{len(pts)} steady run{'' if len(pts) == 1 else 's'} in {window} days; "
                             f'{HR_CHECK_MIN_RUNS} needed')
    spread = max(h for h, _ in pts) - min(h for h, _ in pts)
    out['spread_bpm'] = round(spread)
    if spread < HR_CHECK_MIN_SPREAD:
        return dict(out, why=f'steady runs span only {round(spread)} bpm; {HR_CHECK_MIN_SPREAD} needed')
    n = len(pts)
    mh, mp = sum(h for h, _ in pts) / n, sum(p for _, p in pts) / n
    sxx = sum((h - mh) ** 2 for h, _ in pts)
    slope = sum((h - mh) * (p - mp) for h, p in pts) / sxx
    if slope <= 0:
        return dict(out, why='power did not rise with heart rate across these runs')
    ss_tot = sum((p - mp) ** 2 for _, p in pts)
    ss_res = sum((p - (mp + slope * (h - mh))) ** 2 for h, p in pts)
    return dict(out, value=round(mp + slope * (lthr - mh)), r2=round(1 - ss_res / ss_tot, 2) if ss_tot else None)


def behind(entry, efforts, window, method='20min', breaks=()):
    """The ride an FTP estimate rests on: dict(date, setting) for the strongest effort in the window of the latest week
    that gave entry its value (the later of two equals), or None when critical power was fitted to several efforts.
    efforts: [(date, power curve, seconds, closing 10-minute HR, setting)]; window, method, breaks as estimate_ftp had
    them (ADR 0039)."""
    day = entry.last or entry.start
    b = last_break(breaks, day, window)
    hits: list[Any] = []
    best: dict[int, float] = {}
    for e in efforts:
        if day - timedelta(days=window) <= e[0] < day and (not b or e[0] > b['end']):
            c = _curve(e[1])
            for t, w in c.items():
                best[t] = max(best.get(t, 0), w)
            eq = equiv_20min(c) if method in ('riegel', 'cp') else c.get(1200)
            if eq:
                hits.append((eq, e[0], e[4]))
    if not hits or (method == 'cp' and fit_cp(best)):
        return None
    _, on, setting = max(hits, key=lambda h: h[:2])
    return dict(date=str(on), setting=setting)


def settings_apart(efforts, lthr_on, as_of, window, method='20min', breaks=()):
    """{setting: dict(ftp, date)} when all-out efforts indoors and outdoors in the window imply FTPs more than DISAGREE
    apart (the best of each setting), else None. Only all-out efforts: ordinary training differs for other reasons.
    After a break in the window only efforts since it count, so fitness lost over it isn't taken for a setting."""
    b = last_break(breaks, as_of, window)
    best: dict[str, Any] = {}
    for d, curve, secs, hr_close, setting in efforts:
        if not (as_of - timedelta(days=window) < d <= as_of) or not all_out(secs, hr_close, lthr_on(d)) or (b and d <= b['end']):
            continue
        ftp = implied_ftp(curve, method)
        if ftp and (setting not in best or ftp > best[setting]['ftp']):
            best[setting] = dict(ftp=ftp, date=str(d))
    if len(best) < 2:
        return None
    vals = [b['ftp'] for b in best.values()]
    return dict(sorted(best.items())) if max(vals) - min(vals) > DISAGREE * max(vals) else None


def behind_text(c):
    """'from an indoor ride on 2026-03-05', or '' when the estimate's ride isn't known (older runs, critical power)."""
    r = c.get('effort')
    return f"from an {r['setting']} ride on {r['date']}" if r else ''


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


def check_text(c):
    """One line on a compared threshold's heart-rate check (compute.compared), or '' when it has none."""
    low = c.get('likely_low')
    low = (f"likely too low: {low['sessions']} session{'' if low['sessions'] == 1 else 's'} of 30 min or more "
           f"scored up to IF {low['highest_if']} against it, so recent efforts weren't all-out") if low else ''
    held = c.get('held')
    if held:
        low = '; '.join(x for x in (low, held_text(held)) if x)
    apart = c.get('settings_apart')
    if apart:
        low = '; '.join(x for x in (low, 'all-out efforts differ by setting: ' + ', '.join(
            f"{k} implies {v['ftp']} W ({v['date']})" for k, v in apart.items())) if x)
    ck = c.get('hr_check')
    if not ck:
        return low
    if ck.get('value') is None:
        return '; '.join(x for x in (low, f"heart-rate check: not yet ({ck.get('why')})") if x)
    fit = f", r² {ck['r2']}" if ck.get('r2') is not None else ''
    out = f"heart-rate check: {ck['value']} W at LTHR {round(ck['lthr'])} ({ck['runs']} steady runs{fit})"
    if c.get('uncertain'):
        out += f"; more than {round(DISAGREE * 100)}% apart, so treat the estimate as uncertain"
    return '; '.join(x for x in (low, out) if x)


def held_text(h):
    if h.get('effort'):
        return (f"held from before {h['name']} (ended {h['ended']}); the all-out effort on {h['effort']} restarts it "
                "from the next Monday")
    return (f"held from before {h['name']} (ended {h['ended']}): no all-out effort of 15 to 60 minutes since, so it "
            "may be high; a test would update it")


def high_text(field, h):
    scored = f" scored IF {h['if']} against it and" if h.get('if') else ''
    return (f"{LABELS[field]} {h['value']:g} W is likely too high: an all-out {h['minutes']}-minute effort on "
            f"{h['date']}{scored} implies about {h['suggest']} W")


# ---------------------------------------------------------------- building the series
def build(snapshots, th_cfg, as_of, rides=(), daily_rhr=(), runs=(), breaks=(), rank=None, tz=None):
    """{field: Series} from master threshold snapshots (observed on/before as_of), config.json -> thresholds, and
    the data the estimates need (used only for fields named in thresholds.estimate). rides, runs: [(date, power
    curve or best 20-minute power[, seconds, closing 10-minute HR])]; breaks: [{start, end, name}] (ADR 0027). rank: source -> its place in source_priority;
    from the day a better-placed source gives a field, the others' values for it no longer count."""
    th_cfg = th_cfg or {}
    hist: dict[str, list[Any]] = {f: [] for f in FIELDS}
    for e in th_cfg.get('ftp_history') or []:
        hist['ftp_w'].append(Entry(_d(e['from']), e['ftp_w'], 'config', 'config.json'))
    for e in th_cfg.get('history') or []:
        for f in FIELDS:
            if e.get(f):
                hist[f].append(Entry(_d(e['from']), value(f, e[f]), 'config', 'config.json'))
    src: dict[str, list[Any]] = {f: [] for f in FIELDS}
    # the local calendar day it was pulled (observed_at is UTC, which can be a day off from the user's as_of)
    seen_on = lambda p: local_day(p.get('pulled_at') or p.get('observed_at') or as_of, tz)   # in the athlete's zone
    # snapshots observed after as_of aren't known yet on that day, unless nothing earlier is (then use them all)
    usable = [p for p in snapshots if seen_on(p) <= as_of] or list(snapshots)
    for p in sorted(usable, key=lambda p: p.get('observed_at') or p.get('pulled_at') or ''):
        seen = seen_on(p)
        for f in FIELDS:
            if p.get(f):
                start = _d(p[DATE_FIELD[f]]) if p.get(DATE_FIELD.get(f, '')) else seen
                src[f].append(Entry(min(start, seen), value(f, p[f]), 'source', p.get('extract_id') or '',
                                    p.get('source') or ''))
    if rank:
        for f, es in src.items():
            src[f] = [e for e in es if not any(rank(o.source) < rank(e.source) and o.start <= e.start for o in es)]
    want = set(th_cfg.get('estimate') or [])
    shown = set(th_cfg.get('compare') or []) - want   # estimated beside the source's value, not used
    win = dict(WINDOW_DAYS, **(th_cfg.get('estimate_window_days') or {}))
    how = dict(DEFAULT_METHOD, **(th_cfg.get('estimate_method') or {}))
    on = want | shown
    # LTHR is never estimated, so its series is known before the estimates that need it (an all-out effort)
    hr = {f: Series(f, hist[f], value(f, th_cfg.get(CONFIG_FIXED[f])), src[f]) for f in ('lthr', 'run_lthr')}
    lthr_on = lambda f, d: hr[f].on(d)[0] or hr['lthr'].on(d)[0]
    flag = lambda efforts, f: [(e[0], e[1], len(e) > 3 and all_out(e[2], e[3], lthr_on(f, e[0]))) for e in efforts]
    est = {'ftp_w': estimate_ftp(flag(rides, 'lthr'), as_of, win['ftp_w'], how['ftp_w'], breaks) if 'ftp_w' in on else [],
           'run_ftp_w': estimate_ftp(flag(runs, 'run_lthr'), as_of, win['run_ftp_w'], how['run_ftp_w'], breaks)
           if 'run_ftp_w' in on else [],
           'resting_hr': estimate_resting_hr(daily_rhr, as_of) if 'resting_hr' in on else []}
    return {f: Series(f, hist[f], value(f, th_cfg.get(CONFIG_FIXED[f])), src[f],
                      est.get(f, []) if f in want else (), est.get(f, []) if f in shown else ())
            for f in FIELDS}


def likely_low(estimate, efforts, as_of, window):
    """Sessions in the window that score above LOW_IF for LOW_MIN_S or longer against an FTP estimate: a sign it
    was estimated from efforts that weren't all-out. efforts: [(date, NP, seconds)]. None, or dict(sessions,
    highest_if, latest)."""
    hits = []
    for d, np_, secs in efforts:
        try:
            np_, secs = float(np_), float(secs)
        except (TypeError, ValueError):
            continue
        if estimate and as_of - timedelta(days=window) < d <= as_of and secs >= LOW_MIN_S and np_ > LOW_IF * estimate:
            hits.append((d, np_ / estimate))
    if not hits:
        return None
    return dict(sessions=len(hits), highest_if=round(max(i for _, i in hits), 2), latest=str(max(d for d, _ in hits)))


def likely_high(series, efforts, lthr_on, as_of, method, window=HIGH_WINDOW_DAYS):
    """The FTP in force (whatever its basis) against all-out efforts of 15 to 60 minutes in the window: when the
    lowest FTP one implies is more than HIGH_MARGIN below the FTP in force on its day, dict(value, date, minutes,
    if, suggest) for that effort; else None. efforts: [(date, power curve, seconds, closing HR, NP)]; lthr_on(day):
    the sport's LTHR on a day. A flag, never applied: a dated thresholds.history entry applies it (ADR 0027)."""
    best = None
    for d, curve, secs, hr_close, np_ in efforts:
        if not (as_of - timedelta(days=window) < d <= as_of) or not all_out(secs, hr_close, lthr_on(d)):
            continue
        ftp, imp = series.on(d)[0], implied_ftp(curve, method)
        if ftp and imp and imp < (1 - HIGH_MARGIN) * ftp and (best is None or imp < best['suggest']):
            try:
                np_ = float(np_)
            except (TypeError, ValueError):
                np_ = None
            best = dict(value=ftp, date=str(d), minutes=round(float(secs) / 60),
                        **{'if': round(np_ / ftp, 2) if np_ else None}, suggest=imp)
    return best
