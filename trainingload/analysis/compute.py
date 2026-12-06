"""The analysis itself: master + config + as-of date -> every number a run reports. Pure: no file access.

report.py writes the result to a run folder and charts.py draws it; neither computes anything new.
"""
import collections, statistics
from collections import defaultdict
from dataclasses import dataclass
from datetime import date, datetime, timedelta

from trainingload.domain import combine, load, metrics, schema
from trainingload.platform.errors import ConfigError, DataError

DUR = [5, 60, 300, 1200, 3600]                                       # power-curve durations reported
LBL = {5: '5s', 60: '1min', 300: '5min', 1200: '20min', 3600: '60min'}
EF_MIN_HOURS = 1.25                                                  # EF uses steady rides of 75 min or more
SLEEP_COLS = ['date', 'sleep_score', 'quality', 'total_min', 'deep_min', 'light_min', 'rem_min', 'awake_min',
              'need_min', 'bedtime', 'wake_time', 'avg_hr', 'respiration', 'body_battery_change']


def d(s): return datetime.strptime(s[:10], '%Y-%m-%d').date()


@dataclass
class Thresholds:
    ftp: float
    lthr: float
    rhr: float
    extract: str          # extract the LTHR came from, or "config.json"
    sources: dict         # field -> "config" | source key
    ftp_history: list     # [(date, watts)] sorted


@dataclass
class Result:
    as_of: date
    th: Thresholds
    acts: list            # canonical activities used (after cross-source dedupe, on/before as-of)
    n_master: int         # activities in the master before dedupe and the as-of cut
    merges: list
    rows: list            # one dict per activity: date, type, group, hours, km, tss, method, np, hr, if_, mmp, a
    pmc: list             # one dict per day: date, tss, ctl, atl, tsb, hours, bike_h
    weekly: dict          # Monday -> totals
    pc: dict              # window name -> {seconds: best watts}
    ef: list              # [(date, ef)]
    ef_base: list
    ef_recent: list
    hrv: list             # [(date, last_night, weekly, low, high)]
    rhr: list             # [(date, bpm)]
    sleep: list           # source rows (dicts of strings)
    metrics: dict         # metrics.json

    @property
    def by_date(self):
        return {p['date']: p for p in self.pmc}


# ---------------------------------------------------------------- inputs
def thresholds(snapshots, cfg, as_of):
    """Per field, the latest snapshot pulled on/before as_of that has a value; config.json values win."""
    hist = [p for p in snapshots if (p.get('pulled_at') or '')[:10] <= str(as_of)] or list(snapshots)

    def latest(f):
        p = next((p for p in reversed(hist) if p.get(f)), None)
        return (p[f], p['extract_id'], p.get('source')) if p else (None, None, None)
    th = cfg['thresholds']
    lthr, rhr, ftp = th.get('lthr') or latest('lthr')[0], th.get('resting_hr') or latest('resting_hr')[0], \
        th.get('ftp_override_w') or latest('ftp_w')[0]
    missing = [k for k, v in (('lthr', lthr), ('resting_hr', rhr), ('ftp_override_w', ftp)) if not v]
    if missing:
        raise ConfigError(f'No {missing} from any source; set them under "thresholds" in scripts/config.json.')
    sources = {f: 'config' if th.get(ck) else latest(f)[2]
               for f, ck in (('ftp_w', 'ftp_override_w'), ('lthr', 'lthr'), ('resting_hr', 'resting_hr'))}
    # FTP history for power TSS: dated source snapshots, then config entries (config wins on the same date).
    # Before the first dated entry, the current FTP applies.
    hist_ftp = sorted({**{d(p['ftp_date']): p['ftp_w'] for p in hist if p.get('ftp_date') and p.get('ftp_w')},
                       **{d(e['from']): e['ftp_w'] for e in th.get('ftp_history') or []}}.items())
    return Thresholds(ftp, lthr, rhr, latest('lthr')[1] or 'config.json', sources, hist_ftp)


def daily_rows(master, cfg, name):
    """One row per date for a daily dataset, from the preferred source (config source_priority)."""
    return combine.pick_daily(list(master.daily.get(name, {}).values()), cfg, name)


# ---------------------------------------------------------------- the analysis
def analyse(master, cfg, as_of):
    th = thresholds(master.thresholds, cfg, as_of)
    groups = cfg.get('sport_groups') or {}
    def group(sport): return schema.sport_group(sport, groups)

    # one record per real session: the same ride from two sources is counted once (config.json -> source_priority)
    acts_all = list(master.activities.values())
    kept, merges = combine.dedupe(acts_all, cfg, group)
    acts = [a for a in kept if d(a['start_local']) <= as_of]
    if not acts:
        raise DataError(f'No activities on or before {as_of}; nothing to analyse.')

    rows = activity_rows(acts, th, group, cfg.get('tss_from_np', True))
    pmc = pmc_series(rows, as_of)
    P = {p['date']: p for p in pmc}
    weekly = weekly_totals(rows)
    pc = power_curves(rows, cfg['power_curve_windows'], as_of)
    ef = [(r['date'], r['np'] / r['hr']) for r in rows if r['group'] == 'bike' and r['np'] and r['hr']
          and r['hours'] >= EF_MIN_HOURS and r['type'] in schema.EF_SPORTS]

    hrv, hrv_row_src, hrv_band_src, hrv_nw, hrv_nb = hrv_series(daily_rows(master, cfg, 'hrv'), as_of)
    rhr = [(d(r['date']), float(r['resting_hr'])) for r in daily_rows(master, cfg, 'rhr')
           if r['resting_hr'] and d(r['date']) <= as_of]
    sleep = [r for r in daily_rows(master, cfg, 'sleep') if r['total_min'] and d(r['date']) <= as_of]

    bw = cfg['baseline_window']
    blo, bhi = d(bw['start']), d(bw['end'])
    ef_base = [v for x, v in ef if blo <= x <= bhi]
    ef_recent = [(str(x), round(v, 2)) for x, v in ef if x > as_of - timedelta(days=28)]
    res = Result(as_of, th, acts, len(acts_all), merges, rows, pmc, weekly, pc, ef, ef_base, ef_recent, hrv, rhr, sleep, {})
    res.metrics = headline(res, cfg, master, P, hrv_row_src, hrv_band_src, hrv_nw, hrv_nb)
    return res


def activity_rows(acts, th, group, tss_from_np):
    rows = []
    for a in acts:
        day, g = d(a['start_local']), group(a['sport'])
        ftp_day = load.ftp_on(day, th.ftp_history, th.ftp)
        t, m = load.tss_for(a, g, ftp_day, th.rhr, th.lthr, tss_from_np)
        if_ = a.get('intensity_factor') or (a['np_w'] / ftp_day if a.get('np_w') and g == 'bike' else None)
        rows.append(dict(date=day, type=a['sport'], if_=if_, group=g, hours=(a.get('duration_s') or 0) / 3600,
                         km=(a.get('distance_m') or 0) / 1000, tss=t, method=m, np=a.get('np_w'),
                         hr=a.get('avg_hr'), mmp=a.get('mean_max_power') or {}, a=a))
    return rows


def pmc_series(rows, as_of):
    daily = defaultdict(lambda: dict(tss=0.0, hours=0.0, bike_h=0.0))
    for r in rows:
        daily[r['date']]['tss'] += r['tss']; daily[r['date']]['hours'] += r['hours']
        if r['group'] == 'bike':
            daily[r['date']]['bike_h'] += r['hours']
    start = min(r['date'] for r in rows)
    out = []
    for day, t, ctl, atl, tsb in load.series({k: v['tss'] for k, v in daily.items()}, start, as_of):
        v = daily.get(day) or dict(hours=0.0, bike_h=0.0)
        out.append(dict(date=day, tss=t, ctl=ctl, atl=atl, tsb=tsb, hours=v['hours'], bike_h=v['bike_h']))
    return out


def weekly_totals(rows):
    weekly = defaultdict(lambda: dict(tss=0, hours=0, bike_h=0, km=0, n=0))
    for r in rows:
        W = weekly[r['date'] - timedelta(days=r['date'].weekday())]
        W['tss'] += r['tss']; W['hours'] += r['hours']; W['n'] += 1
        if r['group'] == 'bike':
            W['bike_h'] += r['hours']; W['km'] += r['km']
    return weekly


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
    hrv, nw, nb = metrics.hrv_fill(hrv)
    band_src = {h[0]: row_src.get(h[0]) if h[0] in src_band else 'computed' for h in hrv if h[3] is not None}
    return hrv, row_src, band_src, nw, nb


# ---------------------------------------------------------------- metrics.json
def headline(res, cfg, master, P, hrv_row_src, hrv_band_src, hrv_nw, hrv_nb):
    as_of, rows, pmc, hrv, rhr, sleep, th = res.as_of, res.rows, res.pmc, res.hrv, res.rhr, res.sleep, res.th
    bw = cfg['baseline_window']
    blo, bhi = d(bw['start']), d(bw['end'])
    bdays = [p for p in pmc if blo <= p['date'] <= bhi]
    brows = [r for r in rows if blo <= r['date'] <= bhi]
    l28 = [p for p in pmc if p['date'] > as_of - timedelta(days=28)]
    l28rows = [r for r in rows if r['date'] > as_of - timedelta(days=28)]

    def sleep_mean(col, lo, hi):
        v = [float(r[col]) for r in sleep if r[col] not in ('', None) and lo <= d(r['date']) <= hi]
        return (round(statistics.mean(v), 1), len(v)) if v else (None, 0)

    def rhr_mean(lo, hi):
        v = [x for dd, x in rhr if lo <= dd <= hi]
        return (round(statistics.mean(v), 1), len(v)) if v else (None, 0)

    yearly = {}
    for p in pmc:
        if p['date'].year >= as_of.year - 7 and (p['date'].year not in yearly or p['ctl'] > yearly[p['date'].year][0]):
            yearly[p['date'].year] = (round(p['ctl'], 1), str(p['date']))
    gap = sorted({r['date'] for r in rows})
    longest_gap = max(((b - a).days - 1, str(a), str(b)) for a, b in zip(gap, gap[1:])) if len(gap) > 1 else None
    goal = cfg['goal']
    wk = as_of - timedelta(days=6)
    return dict(
        as_of=str(as_of), thresholds=dict(ftp_w=th.ftp, lthr=th.lthr, resting_hr=th.rhr, source_extract=th.extract,
                                          sources=th.sources),
        now=dict(ctl=round(P[as_of]['ctl'], 1), atl=round(P[as_of]['atl'], 1), tsb=round(P[as_of]['tsb'], 1)),
        markers={mk['name']: round(P[d(mk['date'])]['ctl'], 1) for mk in cfg['markers'] if d(mk['date']) in P},
        # a baseline window outside the data (e.g. a new source with short history) gives empty values, not a crash
        baseline=dict(name=bw['name'], avg_ctl=round(statistics.mean(p['ctl'] for p in bdays), 1) if bdays else None,
                      ctl_at_end=round(P[bhi]['ctl'], 1) if bhi in P else None,
                      weekly_hours=round(sum(r['hours'] for r in brows) / (len(bdays) / 7), 1) if bdays else None,
                      weekly_bike_hours=round(sum(r['hours'] for r in brows if r['group'] == 'bike') / (len(bdays) / 7), 1) if bdays else None,
                      weekly_tss=round(sum(p['tss'] for p in bdays) / (len(bdays) / 7)) if bdays else None,
                      ef_median=round(statistics.median(res.ef_base), 2) if res.ef_base else None),
        last_28d=dict(hours=round(sum(r['hours'] for r in l28rows), 1), tss=round(sum(p['tss'] for p in l28)),
                      sessions=len(l28rows), ef_rides=res.ef_recent),
        hrv_latest=dict(date=str(hrv[-1][0]), weekly_avg=hrv[-1][2], baseline=[hrv[-1][3], hrv[-1][4]],
                        source=hrv_row_src.get(hrv[-1][0]),
                        baseline_source=hrv_band_src.get(hrv[-1][0])) if hrv else None,
        hrv_computed=dict(weekly_avg_days=hrv_nw, band_days=hrv_nb),
        rhr=dict(last_7d_avg=rhr_mean(wk, as_of)[0],
                 baseline_avg=rhr_mean(blo, bhi)[0], last_365d_avg=rhr_mean(as_of - timedelta(days=364), as_of)[0],
                 latest=[str(rhr[-1][0]), rhr[-1][1]]) if rhr else None,
        sleep=dict(last_7d_hours=round((sleep_mean('total_min', wk, as_of)[0] or 0) / 60, 2) or None,
                   last_7d_score=sleep_mean('sleep_score', wk, as_of)[0],
                   nights_7d=sleep_mean('total_min', wk, as_of)[1],
                   baseline_hours=round((sleep_mean('total_min', blo, bhi)[0] or 0) / 60, 2) or None,
                   baseline_score=sleep_mean('sleep_score', blo, bhi)[0],
                   need_hours=round((sleep_mean('need_min', wk, as_of)[0] or 0) / 60, 2) or None,
                   latest={k: sleep[-1][k] for k in SLEEP_COLS}) if sleep else None,
        goal=goal, gap_to_goal_ctl=round(goal['ctl'] - P[as_of]['ctl'], 1),
        power_curve={k: {LBL[s]: v[s] for s in DUR} for k, v in res.pc.items()},
        yearly_peak_ctl=yearly, last_session=str(max(r['date'] for r in rows)), longest_gap_days=longest_gap,
        sources=dict(activities={s: sum(1 for a in res.acts if a['source'] == s) for s in sorted({a['source'] for a in res.acts})},
                     cross_source_duplicates_merged=sum(len(a.get('merged_from', [])) for a in res.acts),
                     **{name: dict(sorted(collections.Counter(r.get('source') for r in daily_rows(master, cfg, name)
                                                              if d(r['date']) <= as_of).items()))
                        for name in ('hrv', 'rhr', 'sleep')}),
        tss_method_counts={mm: sum(1 for r in rows if r['method'] == mm) for mm in load.TSS_METHODS},
    )
