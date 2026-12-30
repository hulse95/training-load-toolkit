"""The analysis itself: master + config + as-of date -> every number a run reports. Pure: no file access.

report.py writes the result to a run folder and the dashboard draws it; neither computes anything new.
"""
import collections, statistics
from collections import defaultdict
from dataclasses import dataclass, field
from typing import Optional
from datetime import date, datetime, timedelta, timezone

from trainingload.domain import checks, combine, graded, heart, heat, load, measures, metrics, platforms, power_meters, schema, threshold_breaks, threshold_hints, thresholds as thr, zone_methods, zones
from trainingload.athlete import config, events as events_mod
from trainingload.platform import clock
from trainingload.platform.errors import ConfigError, DataError

DUR = [5, 60, 300, 1200, 3600]                                       # power-curve durations reported
LBL = {5: '5s', 60: '1min', 300: '5min', 1200: '20min', 3600: '60min'}
# aerobic efficiency (EF) per sport group: output per heartbeat on steady, comparable sessions
#   bike  NP (W) / avg HR, rides of 75 min or more
#   run   speed (m/min, moving) / avg HR, flat runs of 30 min or more (pace isn't grade-adjusted)
EF_RULES = {'bike': dict(sports=schema.EF_SPORTS, min_hours=1.25, unit='W per bpm'),
            'run': dict(sports=schema.EF_RUN_SPORTS, min_hours=0.5, unit='m/min per bpm')}
# where a ride was done (ADR 0039). A trainer ride its source calls a plain ride counts as outdoor until its sport is
# corrected.
INDOOR_SPORTS = schema.INDOOR_RIDES
SETTINGS = ('outdoor', 'indoor')
POWER_GROUPS = ('bike', 'run')   # power-duration curves are kept per sport: running power is on another scale
SPORTS_WINDOW_DAYS = 90          # which sports count as yours: hours in this window
SLEEP_COLS = ['date', 'sleep_score', 'quality', 'total_min', 'deep_min', 'light_min', 'rem_min', 'awake_min',
              'need_min', 'bedtime', 'wake_time', 'avg_hr', 'respiration', 'body_battery_change']


def d(s):
    try:
        return date.fromisoformat(s[:10])   # many times faster than strptime
    except ValueError:
        return datetime.strptime(s[:10], '%Y-%m-%d').date()   # 2026-1-5, as config.json may have it


@dataclass
class Thresholds:
    """The values in force on as_of (headline, zones), plus each field's dated series for scoring past days."""
    ftp: Optional[float]  # cycling FTP; None when no source or config gives one (rides are then scored from HR)
    lthr: float
    rhr: float
    extract: str          # extract the LTHR in force came from, or "config.json"
    sources: dict         # field -> where the as_of value came from: "config", a source key, or "estimate"
    series: dict          # field -> domain.thresholds.Series
    values: dict = field(default_factory=dict)   # every field's value on as_of (None when unknown)
    checks: dict = field(default_factory=dict)   # field -> a cross-check of its estimate (run_ftp_w: heart rate)
    efforts: dict = field(default_factory=dict)  # field -> [(date, NP, seconds)] for its likely_low check
    breaks: list = field(default_factory=list)   # [{start, end, name}]: breaks that restart FTP estimates (ADR 0027)
    high: dict = field(default_factory=dict)     # field -> the FTP in force, likely too high (thresholds.likely_high)
    suggested: list = field(default_factory=list)   # thresholds a hard session says have moved (threshold_hints.find, ADR 0098)
    in_doubt: list = field(default_factory=list)    # thresholds a break has put in doubt (threshold_breaks.find, ADR 0099)
    all_out: dict = field(default_factory=dict)  # field -> dates of all-out efforts (thresholds.all_out)
    ftp_settings: dict = field(default_factory=dict)   # the cycling FTP estimate's ride and setting (ftp_settings)


@dataclass
class Result:
    as_of: date
    th: Thresholds
    acts: list            # canonical activities used (after cross-source dedupe, on/before as-of)
    n_master: int         # activities in the master before dedupe and the as-of cut
    merges: list
    rows: list            # one dict per activity: date, type, group, hours, km, tss, method, np, hr, if_, mmp, a
    pmc: list             # one dict per day: date, tss, ctl, atl, tsb, hours, by (sport group -> hours)
    weekly: dict          # Monday -> totals: tss, hours, n, h and km (sport group -> value)
    pc: dict              # sport group -> window name -> {seconds: best watts}; 'bike' always present
    ef: dict              # sport group -> [(date, ef, setting)] (setting: SETTINGS for rides, '' for runs); 'bike' always present
    ef_base: dict         # sport group -> [ef in the baseline window]
    ef_recent: dict       # sport group -> [(date, ef rounded)] in the last 28 days
    hrv: list             # [(date, last_night, weekly, low, high)]
    rhr: list             # [(date, bpm)]
    sleep: list           # source rows (dicts of strings)
    metrics: dict         # metrics.json
    events: list = field(default_factory=list)              # events.csv rows plus what the data says about each
    race_suggestions: list = field(default_factory=list)    # sessions a source tags as a race that no race event covers
    benchmarks: list = field(default_factory=list)          # each past test event's session, measured (benchmarks)
    event_links: list = field(default_factory=list)         # [(event id, uid, matched_by)]: each event's sessions
    link_problems: list = field(default_factory=list)       # event_activities.csv rows that couldn't be used
    corrections: dict = field(default_factory=dict)         # activity_corrections.csv: applied, problems, redundant
    doubles: list = field(default_factory=list)             # recordings left out: the same session on another device
    doubtful: list = field(default_factory=list)            # overlaps too small to call: both count
    meters: list = field(default_factory=list)              # sessions recorded with two power meters (ADR 0054)
    calibrated: int = 0                                     # recordings whose power a calibration scaled (ADR 0054)
    checks: list = field(default_factory=list)              # data that looks wrong (domain/checks.py, ADR 0044)
    across: dict = field(default_factory=dict)              # uid -> records other sources had of it
    weight: list = field(default_factory=list)              # [(date, kg)]: the day's latest weigh-in (ADR 0037)
    weight_rows: list = field(default_factory=list)         # the same days' rows from the master, for weight.csv

    zones: list = field(default_factory=list)               # time in zones per session (zone_rows, ADR 0072)

    ef_heat: dict = field(default_factory=dict)            # sport group -> (heat's cost or None, [(temp, ef in the cool)]) (ADR 0089)
    heat: list = field(default_factory=list)                # days in the heat: [(date, hours, adapted 0-1)] (ADR 0090)
    durability: list = field(default_factory=list)          # long rides' second half against the first (durability_rows, ADR 0086)

    @property
    def by_date(self):
        return {p['date']: p for p in self.pmc}


# ---------------------------------------------------------------- inputs
def _zone(cfg):
    """config timezone as a tzinfo, or None (this computer's): the day a threshold was seen is the athlete's."""
    name = cfg.get('timezone')
    if not clock.zone_ok(name):
        return None
    from zoneinfo import ZoneInfo
    return ZoneInfo(name)


def thresholds(snapshots, cfg, as_of, rides=(), daily_rhr=(), runs=(), breaks=()):
    """Dated threshold series (domain.thresholds), and the values in force on as_of."""
    series = thr.build(snapshots, cfg['thresholds'], as_of, rides, daily_rhr, runs, breaks,
                       rank=combine.priority(cfg, 'thresholds'), tz=_zone(cfg))
    now = {f: series[f].on(as_of) for f in thr.FIELDS}
    missing = [thr.CONFIG_FIXED[f] for f in thr.REQUIRED if not now[f][0]]
    if missing:
        raise ConfigError(f'No {missing} from any source; set them under "thresholds" in config.json.')
    origin = lambda v: 'config' if v[1] == 'config' else 'estimate' if v[2].basis == 'estimate' else (v[2].source or v[2].ref)
    lthr = now['lthr']
    return Thresholds(now['ftp_w'][0], lthr[0], now['resting_hr'][0],
                      lthr[2].ref if lthr[2].basis == 'source' else 'config.json',
                      {f: origin(now[f]) for f in thr.FIELDS if now[f][0]}, series, {f: now[f][0] for f in thr.FIELDS})


def compared(series, day, check=None, efforts=(), breaks=(), window=None, all_out=()):
    """{estimate, estimate_rule, source_value, source} on day for one threshold: what the estimate says and what
    the latest source snapshot says, whichever is in use. check: a heart-rate check (thresholds.hr_check), added
    with `uncertain` when it and the estimate differ by more than thresholds.DISAGREE. efforts: [(date, NP, seconds)]
    of the sport, for `likely_low` (thresholds.likely_low). breaks, window, all_out (dates of all-out efforts): for
    `held`, an estimate from before a break (ADR 0027). in_use: the estimate scores sessions (thresholds.estimate),
    rather than being shown for comparison (thresholds.compare)."""
    e, s = series.latest('estimate', day), series.latest('source', day)
    out = dict(estimate=e.value if e else None, estimate_rule=e.ref if e else None,
               source_value=s.value if s else None, source=(s.source or s.ref) if s else None,
               in_use=series.latest('estimate', day) is not None and not series.shadow)
    if e and series.field in ('ftp_w', 'run_ftp_w'):
        out['likely_low'] = thr.likely_low(e.value, efforts, day, thr.LOW_WINDOW_DAYS)
        b = thr.last_break(breaks, day, window or thr.WINDOW_DAYS[series.field])
        if b and (e.last or e.start) <= b['end']:   # the estimate from before the break is held until an all-out effort since
            since = [x for x in all_out if b['end'] < x <= day]
            out['held'] = dict(name=b['name'], ended=str(b['end']), **({'effort': str(max(since))} if since else {}))
    if check is not None:
        out['hr_check'] = check
        out['uncertain'] = bool(e and check.get('value') and abs(e.value - check['value']) > thr.DISAGREE * check['value'])
    return out


def curves(acts, group, g):
    """[(date, power curve {seconds: watts}, seconds, closing 10-minute HR, NP)] for one sport group."""
    return [(d(a['start_local']), a.get('mean_max_power'), load.moving_seconds(a),
             a.get('hr_close_10min'), a.get('np_w'))
            for a in acts if group(a['sport']) == g and a.get('mean_max_power')]


def setting(sport):
    """'indoor' or 'outdoor' for a ride's sport (INDOOR_SPORTS)."""
    return 'indoor' if sport in INDOOR_SPORTS else 'outdoor'


def ride_settings(acts, group):
    """[(date, power curve, seconds, closing 10-minute HR, setting)] for rides (thresholds.behind, settings_apart)."""
    return [(d(a['start_local']), a['mean_max_power'], load.moving_seconds(a), a.get('hr_close_10min'),
             setting(a['sport'])) for a in acts if group(a['sport']) == 'bike' and a.get('mean_max_power')]


def ftp_settings(th, rides, as_of, cfg, gaps):
    """{effort, settings_apart} for a cycling FTP estimate: the ride it rests on and whether it was indoors, and
    all-out efforts that disagree by setting (ADR 0039). Empty without an estimate."""
    e = th.series['ftp_w'].latest('estimate', as_of)
    if not e:
        return {}
    window = dict(thr.WINDOW_DAYS, **(cfg['thresholds'].get('estimate_window_days') or {}))['ftp_w']
    method = dict(thr.DEFAULT_METHOD, **(cfg['thresholds'].get('estimate_method') or {}))['ftp_w']
    out = dict(effort=thr.behind(e, rides, window, method, gaps),
               settings_apart=thr.settings_apart(rides, lambda x: th.series['lthr'].on(x)[0], as_of, window, method,
                                                  gaps))
    return {k: v for k, v in out.items() if v}


def breaks(cal):
    """Illness, injury and medical events of thresholds.BREAK_MIN_DAYS or more: [{start, end, name}] (ADR 0027)."""
    out = []
    for e in cal:
        if e.get('type') in events_mod.MEDICAL_TYPES and e.get('start'):
            s, t = d(e['start']), d(e.get('end') or e['start'])
            if (t - s).days + 1 >= thr.BREAK_MIN_DAYS:
                out.append(dict(start=s, end=t, name=e.get('name') or e['type']))
    return out


def hard_efforts(acts, group, g):
    """[(date, NP, seconds)] for one sport group's sessions with NP (thresholds.likely_low)."""
    return [(d(a['start_local']), a.get('np_w'), load.moving_seconds(a))
            for a in acts if group(a['sport']) == g and a.get('np_w')]


def hint_efforts(acts, group, samples, as_of, days=threshold_hints.WINDOW_DAYS):
    """The recent rides and runs with what threshold_hints.measure() found in their recordings."""
    out = []
    for a in acts:
        day, g = d(a['start_local']), group(a['sport'])
        found = next((x for u in [a['uid'], *a.get('merged_from', [])] if (x := (samples.get(u) or {}).get('hard'))), None)
        if found and g in ('bike', 'run') and day > as_of - timedelta(days=days):
            out.append(dict(date=day, sport=g, a=a, found=found))
    return out


def steady_runs(acts, group):
    """[(date, avg power, NP, avg HR, seconds)] for runs with power and heart rate (thresholds.hr_check)."""
    return [(d(a['start_local']), a.get('avg_power_w'), a.get('np_w'), a.get('avg_hr'), load.moving_seconds(a))
            for a in acts if group(a['sport']) == 'run' and a.get('avg_power_w') and a.get('avg_hr')]


def daily_rows(master, cfg, name):
    """One row per date for a daily dataset, from the preferred source (config source_priority)."""
    return combine.pick_daily(list(master.daily.get(name, {}).values()), cfg, name)


# ---------------------------------------------------------------- the analysis
def scored(master, cfg, as_of, samples=None):
    """(the sessions as analyse() scores them, the thresholds): a quarter of its work, for a preview (analysis/effect.py)."""
    return analyse(master, cfg, as_of, samples, scores_only=True)


def analyse(master, cfg, as_of, samples=None, scores_only=False):
    """samples: {uid: its recording's spread} (ingestion/samples.py), for time in zones; None: not known."""
    groups = cfg.get('sport_groups') or {}
    def group(sport): return schema.sport_group(sport, groups)

    # one record per real session: the same ride from two sources is counted once (config.json -> source_priority)
    acts_all = list(master.activities.values())
    # the athlete's corrections (ADR 0036) first, so a corrected sport also decides which records are one session
    fixes = {c['uid']: c for c in cfg.get('activity_corrections') or []}
    acts_fixed, report = corrected(acts_all, fixes)
    wrong = [(a, why) for a in acts_fixed if (why := combine.wrong_clock(a))]   # dedupe leaves them out
    kept, merges = combine.dedupe(acts_fixed, cfg, group)
    across = {a['uid']: len(a.get('merged_from', [])) for a in kept}
    before = {a['uid']: a for a in kept}
    kept, doubles, doubtful = combine.one_recording(kept, group, cfg.get('power_preference') or ())   # ADR 0041, 0054
    meters = power_meters.pairs(before, doubles, group)   # two power meters on one ride: do they agree? (ADR 0054)
    kept = corrected_merges(kept, fixes, report)
    kept = power_meters.named(kept, acts_all, cfg.get('power_meter_names'))   # each meter by its own name (ADR 0059)
    kept, calibrated = power_meters.calibrate(kept, cfg.get('power_calibration'))   # one meter on another's scale (ADR 0054)
    acts = [a for a in kept if d(a['start_local']) <= as_of]
    if not acts:
        raise DataError(f'No activities on or before {as_of}; nothing to analyse.')
    rhr = [(d(r['date']), float(r['resting_hr'])) for r in daily_rows(master, cfg, 'rhr')
           if r['resting_hr'] and d(r['date']) <= as_of]
    weight_rows = [r for r in daily_rows(master, cfg, 'weight') if r['weight_kg'] and d(r['date']) <= as_of]
    weight = [(d(r['date']), float(r['weight_kg'])) for r in weight_rows]
    cal = cfg['calendar'] if 'calendar' in cfg else events_mod.merged([], events_mod.from_config(cfg))
    gaps = breaks(cal)
    rides, runs_ = curves(acts, group, 'bike'), curves(acts, group, 'run')
    th = thresholds(master.thresholds, cfg, as_of, rides=rides, daily_rhr=rhr, runs=runs_, breaks=gaps)
    run_lthr = th.series['run_lthr'].on(as_of)[0] or th.lthr
    th.checks['run_ftp_w'] = thr.hr_check(steady_runs(acts, group), run_lthr, as_of)
    th.efforts = {'ftp_w': hard_efforts(acts, group, 'bike'), 'run_ftp_w': hard_efforts(acts, group, 'run')}
    th.breaks = gaps
    th.ftp_settings = ftp_settings(th, ride_settings(acts, group), as_of, cfg, gaps)
    th.all_out = {f: [e[0] for e in es if thr.all_out(e[2], e[3], on(e[0]))]
                  for f, es, on in (('ftp_w', rides, lambda x: th.series['lthr'].on(x)[0]),
                                    ('run_ftp_w', runs_, lambda x: th.series['run_lthr'].on(x)[0] or th.series['lthr'].on(x)[0]))}
    how = dict(thr.DEFAULT_METHOD, **(cfg['thresholds'].get('estimate_method') or {}))
    lthr_on = lambda day: th.series['lthr'].on(day)[0]
    run_lthr_on = lambda day: th.series['run_lthr'].on(day)[0] or lthr_on(day)   # run LTHR, else the general one
    th.high = {f: h for f, h in (('ftp_w', thr.likely_high(th.series['ftp_w'], rides, lthr_on, as_of, how['ftp_w'])),
                                 ('run_ftp_w', thr.likely_high(th.series['run_ftp_w'], runs_, run_lthr_on, as_of,
                                                               how['run_ftp_w']))) if h}

    rows = activity_rows(acts, th, group, cfg.get('tss_from_np', True), samples or {})
    if scores_only:
        return rows, th
    th.suggested = threshold_hints.find(th.series, hint_efforts(acts, group, samples or {}, as_of), as_of)
    pmc = pmc_series(rows, as_of)
    P = {p['date']: p for p in pmc}
    weekly = weekly_totals(rows)
    pc = {g: power_curves([r for r in rows if r['group'] == g], cfg['power_curve_windows'], as_of) for g in POWER_GROUPS}
    pc = {g: v for g, v in pc.items() if g == 'bike' or any(x for w in v.values() for x in w.values())}
    ef = {g: efficiency(rows, g) for g in EF_RULES}
    ef = {g: v for g, v in ef.items() if g == 'bike' or v}

    hrv, hrv_row_src, hrv_band_src, hrv_nw, hrv_nb = hrv_series(daily_rows(master, cfg, 'hrv'), as_of)
    sleep = [r for r in daily_rows(master, cfg, 'sleep') if r['total_min'] and d(r['date']) <= as_of]

    bw = cfg['baseline_window']
    blo, bhi = d(bw['start']), d(bw['end'])
    ef_base = {g: [v for x, v, _ in e if blo <= x <= bhi] for g, e in ef.items()}
    ef_recent = {g: [(str(x), round(v, 2)) for x, v, _ in e if x > as_of - timedelta(days=28)] for g, e in ef.items()}
    res = Result(as_of, th, acts, len(acts_all), merges, rows, pmc, weekly, pc, ef, ef_base, ef_recent, hrv, rhr, sleep, {})
    res.ef_heat = {g: ef_heat(rows, g) for g in ef}
    res.heat = heat.exposure(warm_hours(rows), as_of)
    res.weight, res.weight_rows = weight, weight_rows
    res.doubles, res.doubtful, res.across = doubles, doubtful, across
    res.meters = [p for p in meters if p['date'] <= str(as_of)]
    res.calibrated = calibrated
    res.checks = checks.find(rows, lambda day: {f: th.series[f].on(day)[0] for f in thr.FIELDS},
                             lambda day: th.series['ftp_w'].on(day)[1] not in (None, 'backfill'), wrong, as_of)
    res.events, res.race_suggestions, res.event_links, res.link_problems = event_results(
        cal, rows, P, as_of, cfg.get('event_links') or [])
    res.benchmarks = benchmarks(res.events, res.event_links, rows, th, weight, cfg.get('test_protocol'))
    res.link_problems = list(cfg.get('event_link_problems') or []) + res.link_problems
    res.zones = zone_rows(rows, th, samples or {}, cfg.get('zones'))
    res.durability = durability_rows(rows, samples or {})
    report['problems'] = list(cfg.get('activity_correction_problems') or []) + report['problems']
    res.corrections = report
    th.in_doubt = in_doubt(res, cfg, hint_efforts(acts, group, samples or {}, as_of, threshold_breaks.LOOK_DAYS + threshold_breaks.LESS_DAYS), samples or {})
    res.metrics = headline(res, cfg, master, P, hrv_row_src, hrv_band_src, hrv_nw, hrv_nb)
    return res


# ---------------------------------------------------------------- the athlete's corrections (ADR 0036)
def start_in(a, name):
    """When the activity began by the clocks in the time zone `name` (as its start_local is written), or None without its UTC
    start or a zone this computer knows."""
    at = _zone(dict(timezone=name))
    if not at or not a.get('start_utc'):
        return None
    return datetime.fromisoformat(a['start_utc'][:19]).replace(tzinfo=timezone.utc).astimezone(at) \
        .strftime(f"%Y-%m-%d{(a.get('start_local') or '')[10:11] or ' '}%H:%M:%S")


TSS_KEYS = ('rpe', 'manual_tss', 'rescore')   # what a correction of the load holds
CORRECTABLE = (('sport', 'sport'), ('name', 'name'), ('race', 'race'))   # correction key -> activity field


def _overlay(a, c):
    """a copy of activity a with correction c applied, and the fields it changed. `_corrected` lists them and
    `_source` holds the source's own values, for the run and the dashboard."""
    out, changed, was = dict(a), [], {}
    for key, f in CORRECTABLE:
        if c.get(key) is not None:
            was[key] = a.get(f)
            out[f] = c[key]
            changed.append(key)
    if c.get('rpe') is not None or c.get('manual_tss') is not None:
        was['tss'] = None   # the source's score is computed later; the run shows the method it replaced
        out['rpe'], out['manual_tss'] = c.get('rpe'), c.get('manual_tss')
        changed.append('tss')
    elif c.get('rescore'):   # from its power and the FTP in force here, whatever the source made of it (ADR 0077)
        was['tss'], out['_rescore'] = None, True
        changed.append('tss')
    if c.get('timezone') and start_in(a, c['timezone']):
        was['timezone'] = a.get('start_local')
        out['start_local'] = start_in(a, c['timezone'])
        changed.append('timezone')
    if changed:
        out['_corrected'] = changed
        out['_source'] = {k: v for k, v in was.items() if v is not None}
    return out, changed


def corrected(acts, fixes):
    """(activities with each one's own correction applied, report). report: applied (how many activities),
    problems (a correction to no activity, an unknown sport) and redundant (a correction the source now agrees with).
    A correction to a uid the data doesn't have is kept in the file and left out here."""
    report = dict(applied=0, problems=[], redundant=[])
    have = {a['uid']: a for a in acts}
    for uid, c in fixes.items():
        if uid not in have:
            report['problems'].append(f'activity_corrections.csv: {uid} is not in the data (forgotten, or not '
                                      'ingested yet); its correction is left out')
        elif c.get('sport') and c['sport'] not in schema.SPORTS:
            report['problems'].append(f"activity_corrections.csv: {uid}: {c['sport']!r} is not a sport (docs/SCHEMA.md -> Sports)")
        elif c.get('timezone') and not start_in(have[uid], c['timezone']):
            report['problems'].append(f"activity_corrections.csv: {uid}: its start can't be put in {c['timezone']!r} (not a time zone "
                                      'name, or the source gives no UTC start); that part is left out')
    out = []
    for a in acts:
        c = fixes.get(a['uid'])
        if c is None or (c.get('sport') and c['sport'] not in schema.SPORTS):
            out.append(a)
            continue
        same = [k for k, f in CORRECTABLE if c.get(k) is not None and a.get(f) == c[k]]
        if same and len(same) == len([k for k, _ in CORRECTABLE if c.get(k) is not None]) \
                and c.get('rpe') is None and c.get('manual_tss') is None and not c.get('rescore') and not c.get('timezone'):
            report['redundant'].append(dict(uid=a['uid'], fields=same))
        b, changed = _overlay(a, c)
        report['applied'] += bool(changed)
        out.append(b)
    return out, report


def corrected_merges(kept, fixes, report):
    """A correction to a record that dedupe merged into another applies to the kept one, for the fields the kept
    record's own correction leaves alone; where both correct a field differently, the kept one's wins (reported)."""
    out = []
    for a in kept:
        extra = [fixes[u] for u in a.get('merged_from', []) if u in fixes]
        if not extra:
            out.append(a)
            continue
        b, own = dict(a), list(a.get('_corrected') or [])
        for c in extra:
            for f in ('sport', 'name', 'race', 'tss', 'timezone'):
                theirs = _overlay({'start_utc': b.get('start_utc')} if f == 'timezone' else {},
                                  {k: c.get(k) for k in (TSS_KEYS if f == 'tss' else (f,))})[0]
                if not theirs.get('_corrected'):
                    continue
                if f in own:
                    mine = {k: b.get(k) for k in (TSS_KEYS if f == 'tss' else ('start_local',) if f == 'timezone' else (f,))}
                    if any(mine.get(k) != theirs.get(k) for k in mine):
                        report['problems'].append(f"activity_corrections.csv: {c['uid']} and {a['uid']} are one session "
                                                  f"and correct its {f} differently; {a['uid']}'s is used")
                    continue
                if f == 'sport' and theirs['sport'] not in schema.SPORTS:
                    continue
                src, held = dict(b.get('_source') or {}), 'start_local' if f == 'timezone' else f
                if f != 'tss' and b.get(held) is not None:
                    src[f] = b.get(held)
                b.update({k: v for k, v in theirs.items() if not k.startswith('_')})
                b['_source'] = src
                own.append(f)
                report['applied'] += not a.get('_corrected') and len(own) == 1
        if own:
            b['_corrected'] = own
        out.append(b)
    return out


# ---------------------------------------------------------------- events and races (events.csv, ADR 0014)
RACE_MIN_SHARE = 0.2      # a race's sessions: those at least this share of the longest one (drops warm-ups)
MULTI_MIN_HOURS = 1 / 6   # a multisport race keeps every leg of 10 minutes or more


def race_matches(e, rows):
    """[(session, matched_by)]: the sessions that were this race, on its dates and in its sport. Sessions a source
    tags as a race win (race_tag); else the longest session and any at least RACE_MIN_SHARE of it (part: a 100-mile
    run split in two by a flat watch counts whole, a warm-up jog doesn't). No sport given: the longest session's
    sport. multi: every leg of MULTI_MIN_HOURS or more. DNS: none."""
    if e['status'] == 'dns':
        return []   # did not start: that day's sessions were something else
    lo, hi = d(e['start']), d(e['end'])
    cand = [r for r in rows if lo <= r['date'] <= hi]
    if e['sport'] not in ('', 'multi'):
        cand = [r for r in cand if r['group'] == e['sport']]
    # the athlete says it wasn't a race (a source's own "not a race" only means it wasn't tagged)
    cand = [r for r in cand if not (r['a'].get('race') is False and 'race' in (r['a'].get('_corrected') or ()))]
    tagged = [r for r in cand if r['a'].get('race')]
    if tagged:
        return [(r, 'race_tag') for r in tagged]
    if not cand:
        return []
    if e['sport'] == 'multi':
        return [(r, 'multi') for r in cand if r['hours'] >= MULTI_MIN_HOURS]
    top = max(cand, key=lambda r: r['hours'])
    return [(r, 'longest' if r is top else 'part') for r in cand
            if r['group'] == top['group'] and r['hours'] >= RACE_MIN_SHARE * top['hours']]


RAMP_FTP = 0.75   # a ramp test: FTP is 75% of the best minute (Zwift, TrainerRoad)


def protocol(names, default=None):
    """'ramp' or '20min': how a bike test was done, by its event's or session's name ("ramp", "20 min"), else the
    athlete's test_protocol. A ramp test's best 20 minutes are mostly its easy start, so 95% of them says nothing."""
    text = ' '.join(n.lower() for n in names if n)
    if 'ramp' in text:
        return 'ramp'
    if '20 min' in text or '20min' in text or '20-min' in text:
        return '20min'
    return default or '20min'


def implied_ftp(a, g, proto='20min'):
    """The FTP a session implies: 95% of its best 20-minute equivalent (run; thresholds.equiv_20min) or of its best
    20 minutes (ride), or 75% of its best minute (a ramp test, proto 'ramp'); None without the power for it."""
    mmp = {}
    for k, v in (a.get('mean_max_power') or {}).items():
        try:
            mmp[int(k)] = float(v)
        except (TypeError, ValueError):
            continue
    if g == 'run' and thr.equiv_20min(mmp):
        return round(thr.equiv_20min(mmp) * thr.FTP_FROM_20MIN)
    if g == 'bike' and proto == 'ramp':
        return round(mmp[60] * RAMP_FTP) if mmp.get(60) else None
    if g == 'bike' and mmp.get(1200):
        return round(mmp[1200] * thr.FTP_FROM_20MIN)
    return None


def effort(r):
    """How hard a session was, for picking a test's session among a day's: the FTP it implies, then its IF, then its
    TSS per hour. A warm-up or cool-down is longer, never harder."""
    try:
        if_ = float(r.get('if_') or 0)
    except (TypeError, ValueError):
        if_ = 0.0
    return (implied_ftp(r['a'], r['group']) or 0, if_, r['tss'] / r['hours'] if r['hours'] else 0)


def test_matches(e, rows):
    """[(session, 'hardest')]: the session that was this test, the hardest of its sport on its dates (effort), so a
    warm-up or cool-down recorded on its own isn't picked. No sport given: the hardest of any. DNS: none."""
    if e['status'] == 'dns':
        return []
    lo, hi = d(e['start']), d(e['end'])
    cand = [r for r in rows if lo <= r['date'] <= hi and (e['sport'] in ('', 'multi') or r['group'] == e['sport'])]
    return [(max(cand, key=effort), 'hardest')] if cand else []


def race_sessions(e, rows):
    return [r for r, _ in race_matches(e, rows)]


def by_uid(rows):
    """uid -> session, for every id a session answers to (its own and those of the duplicates merged into it)."""
    out = {}
    for r in rows:
        for u in [r['a']['uid']] + list(r['a'].get('merged_from', [])):
            out[u] = r
    return out


def event_results(cal, rows, P, as_of, links=()):
    """Each event with days_to_go and, once it has started, the form going in (CTL and ATL the day before, TSB on
    the day). An event with links (event_activities.csv) has those sessions; a past race without, the ones
    race_matches finds. Either way the event gets their totals. Returns (events, suggestions, event_links, problems):
    suggestions are sessions a source tags as a race that no race event covers or links; event_links is
    [(event id, uid, matched_by)], uid being the session's key in the master; problems are links to a uid no
    analysed session has."""
    out, pairs, problems = [], [], []
    idx, linked = by_uid(rows), defaultdict(list)
    for ln in links:
        linked[ln['event_id']].append(ln['uid'])
    for e in cal:
        lo = d(e['start'])
        r = dict(e, days_to_go=(lo - as_of).days)
        before, on = P.get(lo - timedelta(days=1)), P.get(lo)
        if lo <= as_of:
            r.update(ctl_before=round(before['ctl'], 1) if before else None, atl_before=round(before['atl'], 1) if before else None,
                     tsb_before=round(on['tsb'], 1) if on else None)
        ss = None
        if linked.get(e['id']):
            ss, seen = [], set()
            for u in linked[e['id']]:
                s = idx.get(u)
                if s is None:
                    problems.append(f"event_activities.csv: {u} (linked to {e['name']}) isn't among the analysed "
                                    'activities: forgotten, not ingested yet, or after the as-of date')
                elif id(s) not in seen:
                    seen.add(id(s))
                    ss.append((s, 'linked'))
        elif e['type'] == 'race' and lo <= as_of:
            ss = race_matches(e, rows)
        elif e['type'] == 'test' and lo <= as_of:   # a benchmark: the hardest session, not the longest
            ss = test_matches(e, rows)
        if ss is not None:
            ss = sorted(ss, key=lambda x: x[0]['a']['start_local'])
            pairs += [(e['id'], s['a']['uid'], how) for s, how in ss]
            ss = [s for s, _ in ss]
            r.update(act_n=len(ss), act_hours=round(sum(s['hours'] for s in ss), 2) if ss else None,
                     act_km=round(sum(s['km'] for s in ss), 1) if ss else None,
                     act_elev_m=round(sum(s['a'].get('elev_gain_m') or 0 for s in ss)) if ss else None,
                     act_tss=round(sum(s['tss'] for s in ss)) if ss else None)
        out.append(r)
    races = [(d(e['start']), d(e['end'])) for e in cal if e['type'] == 'race']
    used = {u for _, u, _ in pairs}
    sugg = [dict(date=str(r['date']), name=r['a'].get('name') or '', sport=r['group'], hours=round(r['hours'], 2),
                 km=round(r['km'], 1), tss=round(r['tss']), uid=r['a']['uid'])
            for r in rows if r['a'].get('race') and r['a']['uid'] not in used
            and not any(lo <= r['date'] <= hi for lo, hi in races)]
    return out, sorted(sugg, key=lambda s: s['date']), pairs, problems


BENCH_FIELD = {'run': 'run_ftp_w', 'bike': 'ftp_w'}


def benchmarks(events, pairs, rows, th, weight=(), test_protocol=None):
    """Each past test event (events.csv type test) with its session (linked, or the hardest in its sport that day:
    test_matches), measured the same way every time, so tests at the start of each block compare:
    duration, distance, pace, power, the FTP it implies (95% of its best 20-minute equivalent, run; 95% of its best
    20 minutes, ride), heart rate (average, and over the closing 10 minutes: at or just above LTHR in a hard
    15-30 minute effort), the FTP and LTHR in force that day, form going in, and the change in implied FTP since
    the previous test of the sport, and the implied FTP per kg where a weigh-in is near the test (weight_near).
    A bike test's protocol (protocol(): ramp or 20 min) says how it implies an FTP."""
    idx, out, last = by_uid(rows), [], {}
    sess = defaultdict(list)
    for eid, uid, _ in pairs:
        if uid in idx:
            sess[eid].append(idx[uid])
    for e in sorted((e for e in events if e['type'] == 'test' and e['days_to_go'] <= 0), key=lambda e: e['start']):
        if not sess.get(e['id']):
            out.append(dict(id=e['id'], name=e['name'], date=e['start'], sport=e['sport'] or None, found=False))
            continue
        r = max(sess[e['id']], key=effort)   # several linked: the hardest
        a, g = r['a'], r['group']
        proto = protocol((e['name'], a.get('name')), (test_protocol or {}).get('bike')) if g == 'bike' else None
        implied = implied_ftp(a, g, proto or '20min')
        hours = float(load.moving_seconds(a)) / 3600   # moving: a watch left running doesn't count
        f = BENCH_FIELD.get(g)
        in_force = th.series[f].on(r['date'])[0] if f else None
        lthr_f = 'run_lthr' if g == 'run' else 'lthr'
        prev = last.get(g)
        km = r['km'] or None
        out.append(dict(
            id=e['id'], name=e['name'], date=e['start'], sport=g, found=True, uid=a['uid'], session=a.get('name') or '',
            hours=round(hours, 3), km=round(km, 2) if km else None,
            pace_s_per_km=round(hours * 3600 / km) if km and g == 'run' else None,
            avg_power_w=a.get('avg_power_w'), np_w=a.get('np_w'), implied_ftp_w=implied, protocol=proto,
            ftp_in_force_w=in_force, vs_in_force=round(implied / in_force - 1, 3) if implied and in_force else None,
            avg_hr=a.get('avg_hr'), hr_close_10min=a.get('hr_close_10min'), max_hr=a.get('max_hr'),
            lthr_in_force=th.series[lthr_f].on(r['date'])[0] or th.series['lthr'].on(r['date'])[0],
            ctl_before=e.get('ctl_before'), tsb_before=e.get('tsb_before'),
            change=round(implied / prev - 1, 3) if implied and prev else None,
            **per_kg(implied, weight_near(weight, r['date']), 'weight')))
        if implied:
            last[g] = implied
    return out


WEIGHT_NEAR_DAYS = 30      # a weigh-in this close to a day stands for the weight that day (a test, an FTP's start)
WEIGHT_CURRENT_DAYS = 90   # the newest weigh-in stands for today's weight if it is no older than this


def weight_near(weight, day, within=WEIGHT_NEAR_DAYS):
    """The weigh-in nearest day, either side, within `within` days: (date, kg), or None. A tie: the earlier."""
    best = min(weight, key=lambda w: (abs((w[0] - day).days), w[0]), default=None)
    return best if best and abs((best[0] - day).days) <= within else None


def per_kg(watts, w, prefix):
    """{prefix_kg, prefix_date, w_per_kg} for a power and a weigh-in (date, kg); {} without either."""
    if not watts or not w:
        return {}
    return {f'{prefix}_kg': w[1], f'{prefix}_date': str(w[0]), 'w_per_kg': round(watts / w[1], 2)}


def meters_metrics(res, cfg):
    """{'power_meters': ...} where a ride was recorded on two power meters or a calibration scaled one (ADR 0054)."""
    if not (res.meters or res.calibrated):
        return {}
    cal = cfg.get('power_calibration') or {}
    return {'power_meters': dict(sessions=res.meters[-20:], summary=power_meters.summary(res.meters, cal),
                                 calibration=cal, calibrated=res.calibrated)}


def weight_metrics(weight, th, as_of):
    """metrics.json -> weight (ADR 0037): the newest weigh-in, the last 28 days' average, and each FTP in force per
    kg, with today's weight (the newest weigh-in, if recent) and with the weight when that FTP took effect."""
    if not weight:
        return None
    last = weight[-1]
    recent = [kg for dd, kg in weight if dd > as_of - timedelta(days=28)]
    week = [kg for dd, kg in weight if dd > as_of - timedelta(days=7)]
    before = [kg for dd, kg in weight if as_of - timedelta(days=56) < dd <= as_of - timedelta(days=28)]
    current = last if (as_of - last[0]).days <= WEIGHT_CURRENT_DAYS else None
    wkg = {}
    for f in ('ftp_w', 'run_ftp_w'):
        v, _, e = th.series[f].on(as_of)
        if not v:
            continue
        start = e.start if e is not None and e.start != date.min else None
        wkg[f] = dict(ftp_w=v, ftp_from=str(start) if start else None,
                      now=per_kg(v, current, 'weight') or None,
                      at_ftp=per_kg(v, weight_near(weight, start), 'weight') or None if start else None)
    return dict(latest=[str(last[0]), last[1]], current=[str(current[0]), current[1]] if current else None,
                first=str(weight[0][0]), weigh_ins=len(weight),
                last_28d_avg=round(statistics.mean(recent), 1) if recent else None, weigh_ins_28d=len(recent),
                last_7d_avg=round(statistics.mean(week), 1) if week else None, weigh_ins_7d=len(week),
                prev_28d_avg=round(statistics.mean(before), 1) if before else None,
                per_kg=wkg)


MEASURED_BY_TEST = {'bike': ('ftp_w',), 'run': ('run_ftp_w', 'run_threshold_pace'), 'swim': ('swim_css',)}


def measured(th, cfg, bench):
    """metrics.json -> measured (ADR 0053): when each threshold was last measured, and how: a value you set
    (thresholds.history), a test event, an all-out effort an estimate in use rests on, or a new value from a source.
    {field: {date, how, value}}, fields with none left out."""
    cands = collections.defaultdict(list)
    stand_in = {(f, e['from']) for e in cfg['thresholds'].get('history') or [] for f in e.get('temporary') or []}   # no measurement (ADR 0099)
    for f in thr.FIELDS:
        for basis, entries in th.series[f].layers:
            if basis == 'config':
                # the same value set again (a test backdated, then confirmed) was measured when last set
                cands[f] += [(max(e.start, e.last or e.start), 'set by you', e.value) for e in entries if (f, str(e.start)) not in stand_in]
            elif basis == 'source':
                cands[f] += [(e.start, f'from {e.source or "a source"}', e.value) for e in entries]
    used = cfg['thresholds'].get('estimate') or []
    for f, days in th.all_out.items():
        if f in used:
            cands[f] += [(x, 'an all-out effort', None) for x in days]
    for b in bench:
        if b.get('found'):
            for f in MEASURED_BY_TEST.get(b.get('sport'), ()):
                cands[f].append((d(b['date']), 'a test', b.get('implied_ftp_w') if f.endswith('ftp_w') else None))
    out = {}
    for f, cs in ((f, cs) for f, cs in cands.items() if cs):
        when, how, value = max(cs, key=lambda c: (c[0], c[1] == 'a test'))
        out[f] = dict(date=str(when), how=how, value=value)
    return out


def sport_gaps(rows, as_of, days=365, least=14):
    """metrics.json -> sport_gaps (ADR 0053): per sport group, the stretches of `least` days or more without it in
    the last `days`, [[first day without, last day without]]; a stretch up to as_of counts too."""
    out = {}
    for g in sorted({r['group'] for r in rows}):
        on = sorted({r['date'] for r in rows if r['group'] == g and r['date'] > as_of - timedelta(days=days)})
        spans = [[str(a + timedelta(days=1)), str(b - timedelta(days=1))] for a, b in zip(on, on[1:]) if (b - a).days - 1 >= least]
        if on and (as_of - on[-1]).days >= least:
            spans.append([str(on[-1] + timedelta(days=1)), str(as_of)])
        if spans:
            out[g] = spans
    return out


def heart_points(rows, samples, lthr):
    """What threshold_breaks compares: each easy session's power or graded speed and the heart rate it took. Not in the heat, and none
    under 20 minutes."""
    out = []
    for r in rows:
        a, hr = r['a'], r['a'].get('avg_hr')
        if r['group'] not in ('bike', 'run') or not hr or hr > 0.95 * lthr[r['group']] or r['hours'] < 1 / 3 or (a.get('avg_temp_c') or 0) >= heat.WARM_C:
            continue
        g = _graded(a, samples) if r['type'] in schema.EF_RUN_SPORTS else None
        v = a.get('np_w') if r['group'] == 'bike' else graded.speed_of(g) if g else None
        if v:
            out.append((r['group'], dict(date=r['date'], v=v, hr=hr, indoor=r['type'] in INDOOR_SPORTS)))
    return out


def in_doubt(res, cfg, efforts, samples):
    """The thresholds a break or a month of little training has put in doubt (threshold_breaks.find)."""
    th, rows, as_of = res.th, res.rows, res.as_of
    gaps, points = sport_gaps(rows, as_of), heart_points(rows, samples, dict(bike=th.lthr, run=th.values.get('run_lthr') or th.lthr))
    sports = {}
    for g in ('bike', 'run'):
        tss: dict = defaultdict(float)
        for r in rows:
            if r['group'] == g:
                tss[r['date']] += r['tss']
        by = 'ftp_w' if g == 'bike' else 'run_threshold_pace'
        sports[g] = dict(tss=tss, scored=[r['date'] for r in rows if r['group'] == g and by in r['basis']], gaps=[(d(a), d(b)) for a, b in gaps.get(g, ())], efforts=[e for e in efforts if e['sport'] == g],
                         points=[p for k, p in points if k == g])
    given = {h['field']: d(s['date']) for s in th.suggested for h in s['hints']}
    return threshold_breaks.find(th.series, sports, {f: d(x['date']) for f, x in measured(th, cfg, res.benchmarks).items()},
                                 {f: d(x) for f, x in config.temporary_since(cfg).items()}, given, th.rhr, as_of)


def to_come(e):
    """A race that hasn't started and that you haven't withdrawn from (status dns)."""
    return e['type'] == 'race' and e['days_to_go'] > 0 and e['status'] != 'dns'


def next_race(events, priority=None):
    """The next race (of that priority) to come, as {name, date, priority, days, sport}; or None."""
    up = [e for e in events if to_come(e) and (priority is None or e['priority'] == priority)]
    e = min(up, key=lambda e: e['start'], default=None)
    return dict(name=e['name'], date=e['start'], priority=e['priority'], days=e['days_to_go'], sport=e['sport']) if e else None


def _graded(a, samples):
    """The run's pace second by second (domain/graded.py), from its own recording or another of it that covers it; or None."""
    least = ZONE_SHARE * load.moving_seconds(a)
    found = ((samples.get(u) or {}).get('graded') for u in [a['uid'], *a.get('merged_from', [])])
    return next((x for x in found if x and x['s'] >= least), None)


def _heart(a, samples):
    """{bpm: seconds} to score the session by (domain/heart.py), from its own recording or another of it that covers it; or None."""
    moving = load.moving_seconds(a)
    found = ((samples.get(u) or {}).get('heart') for u in [a['uid'], *a.get('merged_from', [])])
    return next((c for x in found if x for c in [heart.counted(x, moving)] if c), None)


def activity_rows(acts, th, group, tss_from_np, samples=None):
    rows = []
    for a in acts:
        day, g = d(a['start_local']), group(a['sport'])
        on = {f: th.series[f].on(day) for f in thr.FIELDS}
        ftp_basis = on['run_ftp_w' if g == 'run' else 'ftp_w'][1]
        s = load.tss_for(a, g, {f: v[0] for f, v in on.items()}, tss_from_np,
                         ftp_known=ftp_basis != 'backfill', ftp_own=ftp_basis == 'config',
                         graded=_graded(a, samples or {}) if g == 'run' else None, heart=_heart(a, samples or {}))
        set_aside = s.method == 'np' and bool(a.get('vendor_tss'))   # its IF rests on another FTP too
        # the source's IF belongs to the source's score: not to one set aside, or to a corrected sport or load
        own_if = set_aside or (g == 'run' and s.method == 'pace') or {'sport', 'tss'} & set(a.get('_corrected') or ())
        rows.append(dict(date=day, type=a['sport'], if_=s.if_ if own_if else a.get('intensity_factor') or s.if_, group=g,
                         set_aside=set_aside,
                         hours=(a.get('duration_s') or 0) / 3600,
                         # which thresholds this score rests on, and how each was known on that day
                         basis={f: on[f][1] for f in s.uses},
                         km=(a.get('distance_m') or 0) / 1000, tss=s.tss, method=s.method, np=a.get('np_w'),
                         hr=a.get('avg_hr'), mmp=a.get('mean_max_power') or {}, a=a))
    return rows


ZONE_SHARE = 0.8   # another record's samples stand in for the kept one's when they cover this much of the session


def zone_rows(rows, th, samples, zones_cfg=None):
    """[dict(uid, date, sport, basis, anchor, minutes)]: minutes in each zone of every session with samples, by
    the thresholds in force that day and the athlete's way of setting zones (config.json -> zones,
    ADR 0095). Rides by power, runs by speed where pace says what the effort was (load.pace_counts), either by heart rate otherwise, as every other sport is."""
    out = []
    for r in rows:
        a, g = r['a'], r['group']
        on = lambda f: th.series[f].on(r['date'])[0]   # noqa: B023 - used within this round only
        pace = on('run_threshold_pace') if g == 'run' and load.pace_counts(a) else None
        lthr = (on('run_lthr') if g == 'run' else None) or on('lthr')
        # a power meter on another's scale (ADR 0054): the samples are as recorded, so FTP goes onto theirs
        first = ('power', (on('ftp_w') or 0) / a.get('_calibrated', 1)) if g == 'bike' else ('speed', 1000 / pace if pace else 0)
        for basis, anchor in (first, ('hr', lthr)):
            counts = _samples_of(a, basis, samples) if anchor else None
            if counts:
                tops = zone_methods.tops(zones_cfg, g, basis, lthr, on('resting_hr'))
                out.append(dict(uid=a['uid'], date=r['date'], sport=g, basis=basis, anchor=anchor,
                                minutes=zones.minutes_done(counts, anchor, basis, tops)))
                break
    return sorted(out, key=lambda z: (z['date'], z['uid']))


def _samples_of(a, channel, samples):
    """The session's spread for a channel: its own recording's, or another record's of it that covers the session."""
    moving = load.moving_seconds(a)
    own = zones.of(samples.get(a['uid']), channel, moving)
    if own:
        return own
    least = ZONE_SHARE * moving
    return next((c for u in a.get('merged_from', []) for c in [zones.of(samples.get(u), channel, moving)]
                 if c and sum(c.values()) >= least), None)


STEADY_HALVES = 0.10   # drift is judged where the halves' power is this close: an easier second half looks like drift too


def durability_rows(rows, samples):
    """[dict(uid, date, setting, kj, best {seconds: [fresh, tired]}, drift or None)] of every ride long enough with power
    (domain/durability.py), on the trusted meter's scale. drift: only where both halves were ridden alike."""
    out = []
    for r in rows:
        a = r['a']
        if r['group'] != 'bike':
            continue
        least = ZONE_SHARE * load.moving_seconds(a)
        m = next((x for u in [a['uid'], *a.get('merged_from', [])] for x in [(samples.get(u) or {}).get('late')] if x and x['s'] >= least), None)
        if not m:
            continue
        k, d = a.get('_calibrated', 1), m['drift']
        out.append(dict(uid=a['uid'], date=r['date'], setting=setting(r['type']), kj=round(m['kj'] * k),
                        best={int(s): [v and round(v * k) for v in pair] for s, pair in m['best'].items()},
                        drift=dict(d, np=[round(v * k) for v in d['np']]) if d and abs(d['np'][1] / d['np'][0] - 1) <= STEADY_HALVES else None))
    return sorted(out, key=lambda x: (x['date'], x['uid']))


def zone_totals(res, days=28):
    """metrics.json -> zones: per sport, sessions and minutes in each zone over the last `days`, and how many sessions
    of that sport have no samples."""
    since = res.as_of - timedelta(days=days)
    out = {}
    for g in schema.GROUPS:
        mine = [z for z in res.zones if z['sport'] == g and z['date'] > since]
        n = sum(1 for r in res.rows if r['group'] == g and r['date'] > since)
        if mine:
            out[g] = dict(sessions=len(mine), without=n - len(mine),
                          minutes={k: round(sum(z['minutes'][k] for z in mine)) for k in zones.ZONES})
    return out


def _by_group():
    return {g: 0.0 for g in schema.GROUPS}


def pmc_series(rows, as_of):
    daily = defaultdict(lambda: dict(tss=0.0, hours=0.0, by=_by_group()))
    for r in rows:
        D = daily[r['date']]
        D['tss'] += r['tss']; D['hours'] += r['hours']; D['by'][r['group']] += r['hours']
    start = min(r['date'] for r in rows)
    out = []
    for day, t, ctl, atl, tsb in load.series({k: v['tss'] for k, v in daily.items()}, start, as_of):
        v = daily.get(day) or dict(hours=0.0, by=_by_group())
        out.append(dict(date=day, tss=t, ctl=ctl, atl=atl, tsb=tsb, hours=v['hours'], by=v['by']))
    return out


def weekly_totals(rows):
    weekly = defaultdict(lambda: dict(tss=0, hours=0, n=0, h=_by_group(), km=_by_group()))
    for r in rows:
        W = weekly[r['date'] - timedelta(days=r['date'].weekday())]
        W['tss'] += r['tss']; W['hours'] += r['hours']; W['n'] += 1
        W['h'][r['group']] += r['hours']; W['km'][r['group']] += r['km']
    return weekly


def efficient(rows, group):
    """[(row, ef, setting)]: the group's steady, comparable sessions (EF_RULES); setting '' for runs."""
    rule, out = EF_RULES[group], []
    for r in rows:
        if r['group'] != group or not r['hr'] or r['hours'] < rule['min_hours'] or r['type'] not in rule['sports']:
            continue
        if group == 'bike' and r['np']:
            out.append((r, r['np'] / r['hr'], setting(r['type'])))
        elif group == 'run':
            a = r['a']
            secs, dist = load.moving_seconds(a), a.get('distance_m')
            if secs and dist and (a.get('elev_gain_m') or 0) / (dist / 1000) <= load.PACE_MAX_CLIMB_M_PER_KM:
                out.append((r, dist / (secs / 60) / r['hr'], ''))
    return out


def efficiency(rows, group):
    """[(date, ef, setting)] of efficient()."""
    return [(r['date'], v, s) for r, v, s in efficient(rows, group)]


def ef_heat(rows, group):
    """(what heat costs this athlete, or None; [(temperature or None, ef as it would be in the cool, or None)], one for each of
    efficiency()). Outdoor sessions only: a room's fan and still air are another matter (domain/heat.py, ADR 0089)."""
    got = [(r, v, None if s == 'indoor' else r['a'].get('avg_temp_c')) for r, v, s in efficient(rows, group)]
    effect = heat.fit([(r['date'].toordinal(), v, c, r['hours']) for r, v, c in got if c is not None])
    return effect, [(c, heat.adjusted(v, c, effect) if effect and c is not None else None) for _, v, c in got]


def _outside(r):
    return r['group'] in EF_RULES and r['type'] not in {*INDOOR_SPORTS, 'treadmill_run', 'virtual_run'}


def warm_hours(rows):
    """{date: hours of the outdoor rides and runs that averaged heat.WARM_C or more}. Not other sports: a watch worn still
    reads the wrist."""
    out: dict = defaultdict(float)
    for r in rows:
        if _outside(r) and (r['a'].get('avg_temp_c') or 0) >= heat.WARM_C:
            out[r['date']] += r['hours']
    return dict(out)


def exposure_metrics(res):
    """metrics.json -> heat: time in the heat over the last 14 days, how adapted that leaves the average athlete, now and a week
    ago (0-1), and the outdoor sessions of those days that have no temperature; None without a day of it."""
    if not res.heat:
        return None
    since, at = res.as_of - timedelta(days=14), {x: a for x, _, a in res.heat}
    last = [h for x, h, _ in res.heat if x > since and h]
    return dict(warm_c=heat.WARM_C, days_14=len(last), hours_14=round(sum(last), 1), adapted=round(at.get(res.as_of, 0), 2),
                adapted_week_ago=round(at.get(res.as_of - timedelta(days=7), 0), 2), last=str(max(x for x, h, _ in res.heat if h)),
                unknown_14=sum(1 for r in res.rows if r['date'] > since and _outside(r) and r['a'].get('avg_temp_c') is None))


def heat_metrics(res, g, blo, bhi):
    """metrics.json -> ef.<sport>.heat: what heat costs, and the baseline median (outdoor) with it taken out; None if not measurable."""
    effect, cool = res.ef_heat[g]
    if not effect:
        return None
    base = [v if c is None else c for (x, v, s), (_, c) in zip(res.ef[g], cool, strict=True) if s != 'indoor' and blo <= x <= bhi]
    return dict(effect, baseline_median=round(statistics.median(base), 2) if base else None)


def ef_by_setting(series, blo, bhi, as_of):
    """{setting: {sessions, baseline_median, baseline_sessions, recent}} for the settings with rides: indoor rides are
    steadier and cooled differently, so each setting is compared with its own baseline (ADR 0039)."""
    out = {}
    for s in SETTINGS:
        e = [(x, v) for x, v, where in series if where == s]
        base = [v for x, v in e if blo <= x <= bhi]
        if e:
            out[s] = dict(sessions=len(e), baseline_median=round(statistics.median(base), 2) if base else None,
                          baseline_sessions=len(base),
                          recent=[(str(x), round(v, 2)) for x, v in e if x > as_of - timedelta(days=28)])
    return out


def by_sport(rows, weeks=1):
    """{group: hours (per week if weeks given)} for groups with any, in schema.GROUPS order."""
    h = collections.Counter()
    for r in rows:
        h[r['group']] += r['hours']
    return {g: round(h[g] / weeks, 1) for g in schema.GROUPS if h[g]}


def sports(rows, as_of):
    """Your sports: groups with hours in the last SPORTS_WINDOW_DAYS, most first: [{group, hours, share}]."""
    lo = as_of - timedelta(days=SPORTS_WINDOW_DAYS - 1)
    hours = collections.Counter()
    for r in rows:
        if lo <= r['date'] <= as_of:
            hours[r['group']] += r['hours']
    total = sum(hours.values())
    return [dict(group=g, hours=round(h, 1), share=round(h / total, 3)) for g, h in hours.most_common() if h > 0]


def window(spec, as_of):
    if 'days' in spec:
        return as_of - timedelta(days=spec['days'] - 1), as_of
    return d(spec['start']), d(spec['end']) if spec.get('end') else as_of


def power_curves(rows, windows, as_of):
    pc = {}
    for spec in windows:
        lo, hi = window(spec, as_of)
        pc[spec['name']] = {s: max([r['mmp'][str(s)] for r in rows if lo <= r['date'] <= hi
                                    and r['mmp'].get(str(s))], default=None) for s in DUR}
    return pc


def hrv_series(source_rows, as_of):
    hrv, row_src = [], {}
    f_ = lambda x: float(x) if x not in ('', None) else None
    for r in source_rows:
        if d(r['date']) <= as_of:
            row_src[d(r['date'])] = r.get('source')
            hrv.append((d(r['date']), f_(r['last_night_avg']), f_(r['weekly_avg']), f_(r['baseline_low']),
                        f_(r['baseline_high'])))
    # sources without a 7-day average or a baseline band get ones computed from the nightly values
    src_band = {h[0] for h in hrv if h[3] is not None and h[4] is not None}
    hrv, nw, nb = metrics.hrv_fill(hrv, row_src)
    band_src = {h[0]: row_src.get(h[0]) if h[0] in src_band else 'computed' for h in hrv if h[3] is not None}
    return hrv, row_src, band_src, nw, nb


# ---------------------------------------------------------------- metrics.json
RHR_LATELY_DAYS, RHR_LATELY_MIN = 60, 21   # the days before this week, and how many of them need a reading


def rhr_metrics(rhr, as_of, blo, bhi, sources=None):
    """Resting HR: this week, the weeks before it (what readiness judges it against, ADR 0081), the baseline window and
    the last year, all from this week's device. sources: {date: device}. A baseline window that device has no reading
    in is averaged from the others, with baseline_from naming the one most are from (ADR 0102)."""
    src = sources or {}
    device = platforms.of_the_week(src, as_of)
    mine = [x for x in rhr if src.get(x[0]) == device]
    others = collections.Counter(src.get(day) for day, _ in rhr if blo <= day <= bhi)
    elsewhere = others.most_common(1)[0][0] if others and device not in others else None

    def mean(lo, hi, least=1, among=mine):
        v = [x for day, x in among if lo <= day <= hi]
        return round(statistics.mean(v), 1) if len(v) >= least else None
    wk = as_of - timedelta(days=6)
    return dict(last_7d_avg=mean(wk, as_of),
                recent_avg=mean(wk - timedelta(days=RHR_LATELY_DAYS), wk - timedelta(days=1), RHR_LATELY_MIN),
                baseline_avg=mean(blo, bhi, among=rhr if elsewhere else mine),
                **({'baseline_from': elsewhere} if elsewhere else {}), last_365d_avg=mean(as_of - timedelta(days=364), as_of),
                latest=[str(rhr[-1][0]), rhr[-1][1]])


def sleep_metrics(sleep, as_of, blo, bhi):
    """Sleep: this week, the baseline window and the newest night. A score is each maker's own sum, so only those of
    this week's device are averaged (ADR 0102)."""
    device = platforms.of_the_week({d(r['date']): r.get('source') for r in sleep if r['sleep_score'] not in ('', None)}, as_of)

    def mean(col, lo, hi, only=None):
        v = [float(r[col]) for r in sleep if r[col] not in ('', None) and lo <= d(r['date']) <= hi
             and (only is None or r.get('source') == only)]
        return (round(statistics.mean(v), 1), len(v)) if v else (None, 0)
    wk = as_of - timedelta(days=6)
    hours = lambda *a: round((mean(*a)[0] or 0) / 60, 2) or None
    return dict(last_7d_hours=hours('total_min', wk, as_of), last_7d_score=mean('sleep_score', wk, as_of, device)[0],
                nights_7d=mean('total_min', wk, as_of)[1], baseline_hours=hours('total_min', blo, bhi),
                baseline_score=mean('sleep_score', blo, bhi, device)[0], need_hours=hours('need_min', wk, as_of),
                latest={k: sleep[-1][k] for k in SLEEP_COLS})


def vo2max_series(snapshots, as_of, tz=None):
    """{sport: [[date, value]]}: the source's own VO2max estimates, a point each time one changed. Shown, never used."""
    out: dict = {}
    when = lambda s: str(s.get('observed_at') or s.get('pulled_at') or '')
    for s in sorted((s for s in snapshots if s.get('vendor') and when(s)), key=when):
        day = thr.local_day(s.get('pulled_at') or s['observed_at'], tz)
        for g, k in (('bike', 'vo2max_cycling'), ('run', 'vo2max_running')):
            v = s['vendor'].get(k)
            if v and day <= as_of and (g not in out or out[g][-1][1] != v):
                out.setdefault(g, []).append([str(day), v])
    return out


def headline(res, cfg, master, P, hrv_row_src, hrv_band_src, hrv_nw, hrv_nb):
    as_of, rows, pmc, hrv, rhr, sleep, th = res.as_of, res.rows, res.pmc, res.hrv, res.rhr, res.sleep, res.th
    bw = cfg['baseline_window']
    blo, bhi = d(bw['start']), d(bw['end'])
    bdays = [p for p in pmc if blo <= p['date'] <= bhi]
    brows = [r for r in rows if blo <= r['date'] <= bhi]
    l28 = [p for p in pmc if p['date'] > as_of - timedelta(days=28)]
    l28rows = [r for r in rows if r['date'] > as_of - timedelta(days=28)]

    yearly = {}
    for p in pmc:
        if p['date'].year >= as_of.year - 7 and (p['date'].year not in yearly or p['ctl'] > yearly[p['date'].year][0]):
            yearly[p['date'].year] = (round(p['ctl'], 1), str(p['date']))
    gap = sorted({r['date'] for r in rows})
    longest_gap = max(((b - a).days - 1, str(a), str(b)) for a, b in zip(gap, gap[1:])) if len(gap) > 1 else None
    goal = cfg['goal']
    # recovery rows per source up to as_of: counts, and each source's first and last date (a card can mix devices)
    recovery = {name: [r for r in daily_rows(master, cfg, name) if d(r['date']) <= as_of] for name in measures.DAILY}
    spans = {name: {} for name in recovery}
    for name, rs in recovery.items():
        for r in rs:
            sp = spans[name].setdefault(r.get('source'), [r['date'], r['date']])
            sp[0], sp[1] = min(sp[0], r['date']), max(sp[1], r['date'])
    # the newest night with a 7-day average: a night without the watch leaves a blank row, which says nothing
    night = next((h for h in reversed(hrv) if h[2] is not None), hrv[-1] if hrv else None)
    aside = [r['date'] for r in rows if r['set_aside']]
    return dict(
        as_of=str(as_of), thresholds=dict(
            ftp_w=th.ftp, lthr=th.lthr, resting_hr=th.rhr, source_extract=th.extract, sources=th.sources,
            **{f: th.values.get(f) for f in thr.FIELDS if f not in ('ftp_w', 'lthr', 'resting_hr')},
            **({'zone_limits': mine} if (mine := zone_methods.limits(cfg.get('zones'), th.values)) else {}),
            # past sessions are scored with the thresholds in force on their day (ADR 0009)
            history={f: th.series[f].entries() for f in thr.FIELDS},
            # each field estimated (thresholds.estimate, used) or compared (thresholds.compare, shown only): the
            # estimate and the source's own value, side by side, with any check on the estimate
            compared={f: compared(th.series[f], as_of, th.checks.get(f), th.efforts.get(f, ()), th.breaks,
                                  dict(thr.WINDOW_DAYS, **(cfg['thresholds'].get('estimate_window_days') or {})).get(f),
                                  th.all_out.get(f, ())) | (th.ftp_settings if f == 'ftp_w' else {})
                      for f in thr.ESTIMATED
                      if f in (cfg['thresholds'].get('estimate') or []) + (cfg['thresholds'].get('compare') or [])},
            scored_with={f: dict(sorted(collections.Counter(r['basis'][f] for r in rows if f in r['basis']).items()))
                         for f in thr.FIELDS},
            # the FTP in force, likely too high: an all-out effort implies a lower one (ADR 0027)
            likely_high=th.high,
            suggested=th.suggested,   # a hard session says it has moved, for the athlete to record or not (ADR 0098)
            in_doubt=th.in_doubt,     # measured before a break or a month of little training, and not since (ADR 0099)
            # runs scored from heart rate with the general (cycling) LTHR, for want of a run-specific threshold
            runs_on_general_lthr=sum(1 for r in rows if r['group'] == 'run' and 'lthr' in r['basis'])),
        now=dict(ctl=round(P[as_of]['ctl'], 1), atl=round(P[as_of]['atl'], 1), tsb=round(P[as_of]['tsb'], 1)),
        markers={mk['name']: round(P[d(mk['date'])]['ctl'], 1) for mk in cfg['markers'] if d(mk['date']) in P},
        # races (events.csv): the next one, the next A race, and sessions tagged as races that no event covers
        # test events (events.csv type test), measured alike: see benchmarks()
        benchmarks=res.benchmarks,
        races=dict(next=next_race(res.events), next_a=next_race(res.events, 'A'),
                   past=sum(1 for e in res.events if e['type'] == 'race' and e['days_to_go'] <= 0),
                   upcoming=sum(1 for e in res.events if to_come(e)),
                   suggestions=res.race_suggestions, link_problems=res.link_problems),
        # a baseline window outside the data (e.g. a new source with short history) gives empty values, not a crash
        baseline=dict(name=bw['name'], avg_ctl=round(statistics.mean(p['ctl'] for p in bdays), 1) if bdays else None,
                      ctl_at_end=round(P[bhi]['ctl'], 1) if bhi in P else None,
                      weekly_hours=round(sum(r['hours'] for r in brows) / (len(bdays) / 7), 1) if bdays else None,
                      weekly_bike_hours=round(sum(r['hours'] for r in brows if r['group'] == 'bike') / (len(bdays) / 7), 1) if bdays else None,
                      weekly_hours_by_sport=by_sport(brows, len(bdays) / 7) if bdays else {},
                      weekly_tss=round(sum(p['tss'] for p in bdays) / (len(bdays) / 7)) if bdays else None,
                      ef_median=round(statistics.median(res.ef_base['bike']), 2) if res.ef_base['bike'] else None),
        last_28d=dict(hours=round(sum(r['hours'] for r in l28rows), 1), tss=round(sum(p['tss'] for p in l28)),
                      sessions=len(l28rows), ef_rides=res.ef_recent['bike'], hours_by_sport=by_sport(l28rows)),
        sports=sports(rows, as_of),
        **({'vo2max': vo2} if (vo2 := vo2max_series(master.thresholds, as_of, _zone(cfg))) else {}),
        **({'zones': dict(last_28d=zone_totals(res))} if res.zones else {}),   # only with samples (ADR 0072)
        # when each threshold was last measured, and the breaks from each sport: what actions are due (ADR 0053)
        measured=measured(th, cfg, res.benchmarks), sport_gaps=sport_gaps(rows, as_of),
        # aerobic efficiency per sport (EF_RULES): bike in W per bpm, run in m/min per bpm; not comparable across
        ef={g: dict(unit=EF_RULES[g]['unit'], sessions=len(res.ef[g]),
                    baseline_median=round(statistics.median(res.ef_base[g]), 2) if res.ef_base[g] else None,
                    recent=res.ef_recent[g],
                    **({'by_setting': ef_by_setting(res.ef[g], blo, bhi, as_of)} if g == 'bike' else {}), heat=heat_metrics(res, g, blo, bhi)) for g in res.ef},
        **({'heat': exposure_metrics(res)} if res.heat else {}),   # only with a day in the heat (ADR 0090)
        hrv_latest=dict(date=str(night[0]), weekly_avg=night[2], baseline=[night[3], night[4]],
                        source=hrv_row_src.get(night[0]), baseline_source=hrv_band_src.get(night[0])) if night else None,
        hrv_computed=dict(weekly_avg_days=hrv_nw, band_days=hrv_nb),
        rhr=rhr_metrics(rhr, as_of, blo, bhi, {d(r['date']): r.get('source') for r in recovery['rhr']}) if rhr else None,
        **({'weight': weight_metrics(res.weight, th, as_of)} if res.weight else {}),   # only with weigh-ins (ADR 0037)
        sleep=sleep_metrics(sleep, as_of, blo, bhi) if sleep else None,
        goal=goal, gap_to_goal_ctl=round(goal['ctl'] - P[as_of]['ctl'], 1),
        power_curve={k: {LBL[s]: v[s] for s in DUR} for k, v in res.pc['bike'].items()},
        power_curve_by_sport={g: {k: {LBL[s]: v[s] for s in DUR} for k, v in pcs.items()} for g, pcs in res.pc.items()},
        yearly_peak_ctl=yearly, last_session=str(max(r['date'] for r in rows)), longest_gap_days=longest_gap,
        sources=dict(activities={s: sum(1 for a in res.acts if a['source'] == s) for s in sorted({a['source'] for a in res.acts})},
                     cross_source_duplicates_merged=sum(res.across.get(a['uid'], 0) for a in res.acts),
                     **{name: dict(sorted(collections.Counter(r.get('source') for r in rs).items()))
                        for name, rs in recovery.items()},
                     spans={name: {k: [str(a), str(b)] for k, (a, b) in sorted(sp.items(), key=lambda kv: str(kv[1][0]))}
                            for name, sp in spans.items()}),
        # manual and rpe (ADR 0036) only when some session uses them, so a run without corrections reads as before
        # sessions whose source TSS rested on an FTP far from ours, scored from NP instead (ADR 0040)
        **({'source_tss_set_aside': dict(sessions=len(aside), first=str(min(aside)), last=str(max(aside)))} if aside else {}),
        # several recordings of one session from one source (ADR 0041); only when there are any
        **({'same_source_recordings': dict(left_out=len(res.doubles), doubtful=res.doubtful,
                                           **({'speed_sensor': n} if (n := sum('why' in x for x in res.doubles)) else {}))}
           if res.doubles or res.doubtful else {}),
        # two power meters on one ride, compared (ADR 0054); only when there are any
        **meters_metrics(res, cfg),
        tss_method_counts={mm: n for mm in load.TSS_METHODS
                           for n in [sum(1 for r in rows if r['method'] == mm)] if n or mm not in ('manual', 'rpe')},
        **({'corrections': res.corrections} if res.corrections.get('applied') or res.corrections.get('problems')
           or res.corrections.get('redundant') else {}),
    )
