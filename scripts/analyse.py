#!/usr/bin/env python3
"""TrainingPeaks-style analysis of the master Garmin dataset, written as one dated, self-contained run.

Usage
  python3 scripts/analyse.py                    # as of today
  python3 scripts/analyse.py --as-of 2026-12-06 # reproduce a past run (activities after that date are ignored)

Output: "02_Fitness analysis/<YYYY_MM_DD> analysis/"  (suffix _2, _3 ... if that date already has a run)
  summary.md          auto-generated headline numbers (narrative commentary goes in a separate .md)
  metrics.json        all headline numbers, machine readable
  daily_load.csv      date, TSS, CTL, ATL, TSB, hours
  weekly_summary.csv  per Monday-week totals
  power_curve.csv     best 5s..60min power per configured window
  charts/*.png
  ef.csv, hrv.csv, rhr.csv, sleep.csv, recent_activities.csv   series used by the dashboard
  dashboard.html      self-contained interactive dashboard for this run (also copied to fitness/Dashboard.html)
  run_meta.json       provenance: as-of date, master + config + script hashes, extracts included, TSS method
"""
import argparse, csv, hashlib, json, math, os, shutil, statistics
from collections import defaultdict
from datetime import date, datetime, timedelta

ANALYSIS_VERSION = '2.4'   # bump when outputs or method change and add a CHANGELOG.md entry
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
RAW = os.path.join(ROOT, '01_Raw fitness files')
MASTER = os.path.join(RAW, 'master')
OUTROOT = os.path.join(ROOT, '02_Fitness analysis')
CONFIG = os.path.join(ROOT, 'scripts', 'config.json')

BIKE = {'cycling', 'road_biking', 'virtual_ride', 'indoor_cycling', 'mountain_biking', 'gravel_cycling'}
RUN = {'running', 'track_running', 'trail_running', 'treadmill_running'}
LOW = {'yoga', 'pilates', 'breathwork', 'walking', 'hiking', 'horseback_riding', 'other'}
FALLBACK_TSS_PER_H = {'bike': 50, 'run': 60, 'low': 20, 'other': 40}
DUR = [5, 60, 300, 1200, 3600]
LBL = {5: '5s', 60: '1min', 300: '5min', 1200: '20min', 3600: '60min'}


def d(s): return datetime.strptime(s[:10], '%Y-%m-%d').date()
def sha(p): return hashlib.sha256(open(p, 'rb').read()).hexdigest()
def group(t): return 'bike' if t in BIKE else 'run' if t in RUN else 'low' if t in LOW else 'other'


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--as-of', default=str(date.today()))
    ap.add_argument('--label', default='analysis', help='folder suffix, e.g. "analysis" -> "2026_12_06 analysis"')
    args = ap.parse_args()
    AS_OF = d(args.as_of)

    if not os.path.exists(CONFIG):
        raise SystemExit('No scripts/config.json. Copy scripts/config.example.json to scripts/config.json and edit it (see RUNBOOK.md).')
    cfg = json.load(open(CONFIG))
    if not os.path.exists(os.path.join(MASTER, 'activities.json')):
        raise SystemExit('No data yet. Pull and ingest first: python3 scripts/garmin.py window, then garmin_pull.js, then garmin.py ingest (see RUNBOOK.md).')
    acts_all = json.load(open(os.path.join(MASTER, 'activities.json')))
    prof_hist = json.load(open(os.path.join(MASTER, 'profile_history.json')))
    # thresholds: latest snapshot pulled on/before the as-of date
    prof = [p for p in prof_hist if (p.get('pulled_at') or '')[:10] <= str(AS_OF)] or prof_hist
    prof = prof[-1]
    th = cfg['thresholds']
    LTHR = th.get('lthr') or prof['lthr_cycling']
    RHR = th.get('resting_hr') or prof['resting_hr']
    FTP = th.get('ftp_override_w') or prof['ftp_w']

    acts = [a for a in acts_all if d(a['startTimeLocal']) <= AS_OF]

    # ------------------------------------------------------------ output folder
    base = f"{AS_OF.strftime('%Y_%m_%d')} {args.label}"
    out, n = os.path.join(OUTROOT, base), 2
    while os.path.exists(out):
        out = os.path.join(OUTROOT, f'{base} ({n})'); n += 1
    CH = os.path.join(out, 'charts')
    os.makedirs(CH)

    # ------------------------------------------------------------ TSS per activity
    def tss_for(a):
        hrs = (a.get('movingDuration') or a.get('duration') or 0) / 3600
        g = group(a['activityType']['typeKey'])
        if g == 'bike' and a.get('trainingStressScore'):
            return a['trainingStressScore'], 'power'
        hr = a.get('averageHR')
        if hr and hr > RHR + 10:
            t = hrs * 100 * ((hr - RHR) / (LTHR - RHR)) ** 2
            return (min(t, hrs * 30) if g == 'low' else t), 'hr'
        return hrs * FALLBACK_TSS_PER_H[g], 'est'

    rows = []
    for a in acts:
        t, m = tss_for(a)
        rows.append(dict(date=d(a['startTimeLocal']), type=a['activityType']['typeKey'],
                         group=group(a['activityType']['typeKey']), hours=(a.get('duration') or 0) / 3600,
                         km=(a.get('distance') or 0) / 1000, tss=t, method=m, np=a.get('normPower'),
                         hr=a.get('averageHR'), a=a))

    # ------------------------------------------------------------ PMC
    start = min(r['date'] for r in rows)
    daily = defaultdict(lambda: dict(tss=0.0, hours=0.0, bike_h=0.0))
    for r in rows:
        daily[r['date']]['tss'] += r['tss']; daily[r['date']]['hours'] += r['hours']
        if r['group'] == 'bike':
            daily[r['date']]['bike_h'] += r['hours']
    kc, ka = 1 - math.exp(-1 / 42), 1 - math.exp(-1 / 7)
    ctl = atl = 0.0
    pmc = []
    for i in range((AS_OF - start).days + 1):
        day = start + timedelta(days=i)
        tsb = ctl - atl
        t = daily[day]['tss']
        ctl += (t - ctl) * kc; atl += (t - atl) * ka
        pmc.append(dict(date=day, tss=t, ctl=ctl, atl=atl, tsb=tsb, hours=daily[day]['hours'], bike_h=daily[day]['bike_h']))
    P = {p['date']: p for p in pmc}
    with open(os.path.join(out, 'daily_load.csv'), 'w', newline='') as f:
        w = csv.writer(f)
        w.writerow(['date', 'tss', 'ctl_fitness', 'atl_fatigue', 'tsb_form', 'hours', 'bike_hours'])
        for p in pmc:
            w.writerow([p['date'], round(p['tss'], 1), round(p['ctl'], 1), round(p['atl'], 1), round(p['tsb'], 1),
                        round(p['hours'], 2), round(p['bike_h'], 2)])

    # ------------------------------------------------------------ weekly
    weekly = defaultdict(lambda: dict(tss=0, hours=0, bike_h=0, km=0, n=0))
    for r in rows:
        W = weekly[r['date'] - timedelta(days=r['date'].weekday())]
        W['tss'] += r['tss']; W['hours'] += r['hours']; W['n'] += 1
        if r['group'] == 'bike':
            W['bike_h'] += r['hours']; W['km'] += r['km']
    with open(os.path.join(out, 'weekly_summary.csv'), 'w', newline='') as f:
        w = csv.writer(f)
        w.writerow(['week_start', 'activities', 'hours', 'bike_hours', 'bike_km', 'tss', 'ctl_end_of_week'])
        for wk in sorted(weekly):
            end = min(wk + timedelta(days=6), AS_OF)
            W = weekly[wk]
            w.writerow([wk, W['n'], round(W['hours'], 1), round(W['bike_h'], 1), round(W['km']), round(W['tss']),
                        round(P[end]['ctl'], 1)])

    # ------------------------------------------------------------ power curve windows
    def window(spec):
        if 'days' in spec:
            return AS_OF - timedelta(days=spec['days'] - 1), AS_OF
        return d(spec['start']), d(spec['end']) if spec.get('end') else AS_OF

    pc = {}
    for spec in cfg['power_curve_windows']:
        lo, hi = window(spec)
        pc[spec['name']] = {s: max([r['a'].get(f'maxAvgPower_{s}') for r in rows if lo <= r['date'] <= hi
                                    and r['a'].get(f'maxAvgPower_{s}')], default=None) for s in DUR}
    with open(os.path.join(out, 'power_curve.csv'), 'w', newline='') as f:
        w = csv.writer(f)
        w.writerow(['window'] + [LBL[s] for s in DUR])
        for k, v in pc.items():
            w.writerow([k] + [v[s] or '' for s in DUR])

    # ------------------------------------------------------------ efficiency factor
    ef = [(r['date'], r['np'] / r['hr']) for r in rows if r['group'] == 'bike' and r['np'] and r['hr']
          and r['hours'] >= 1.25 and r['type'] in ('road_biking', 'cycling', 'virtual_ride', 'indoor_cycling')]

    # ------------------------------------------------------------ HRV
    hrv = []
    for r in csv.DictReader(open(os.path.join(MASTER, 'hrv.csv'))):
        if d(r['date']) <= AS_OF:
            f_ = lambda x: float(x) if x not in ('', None) else None
            hrv.append((d(r['date']), f_(r['last_night_avg']), f_(r['weekly_avg']), f_(r['baseline_low']),
                        f_(r['baseline_high'])))

    # ------------------------------------------------------------ resting HR (daily)
    rhr = []
    rp = os.path.join(MASTER, 'rhr.csv')
    if os.path.exists(rp):
        rhr = [(d(r['date']), float(r['resting_hr'])) for r in csv.DictReader(open(rp))
               if r['resting_hr'] and d(r['date']) <= AS_OF]
    # ------------------------------------------------------------ sleep (nightly summary)
    SLEEP_COLS = ['date', 'sleep_score', 'quality', 'total_min', 'deep_min', 'light_min', 'rem_min', 'awake_min',
                  'need_min', 'bedtime', 'wake_time', 'avg_hr', 'respiration', 'body_battery_change']
    sleep = []
    sp = os.path.join(MASTER, 'sleep.csv')
    if os.path.exists(sp):
        sleep = [r for r in csv.DictReader(open(sp)) if r['total_min'] and d(r['date']) <= AS_OF]
    def sleep_mean(col, lo, hi):
        v = [float(r[col]) for r in sleep if r[col] not in ('', None) and lo <= d(r['date']) <= hi]
        return (round(statistics.mean(v), 1), len(v)) if v else (None, 0)

    def rhr_mean(lo, hi):
        v = [x for dd, x in rhr if lo <= dd <= hi]
        return (round(statistics.mean(v), 1), len(v)) if v else (None, 0)

    # ------------------------------------------------------------ metrics
    bw = cfg['baseline_window']; blo, bhi = d(bw['start']), d(bw['end'])
    bdays = [p for p in pmc if blo <= p['date'] <= bhi]
    brows = [r for r in rows if blo <= r['date'] <= bhi]
    l28 = [p for p in pmc if p['date'] > AS_OF - timedelta(days=28)]
    l28rows = [r for r in rows if r['date'] > AS_OF - timedelta(days=28)]
    ef_base = [v for x, v in ef if blo <= x <= bhi]
    ef_recent = [(str(x), round(v, 2)) for x, v in ef if x > AS_OF - timedelta(days=28)]
    yearly = {}
    for p in pmc:
        if p['date'].year >= AS_OF.year - 7 and (p['date'].year not in yearly or p['ctl'] > yearly[p['date'].year][0]):
            yearly[p['date'].year] = (round(p['ctl'], 1), str(p['date']))
    last_session = max(r['date'] for r in rows)
    gap = sorted({r['date'] for r in rows})
    longest_gap = max(((b - a).days - 1, str(a), str(b)) for a, b in zip(gap, gap[1:])) if len(gap) > 1 else None
    goal = cfg['goal']
    m = dict(
        as_of=str(AS_OF), thresholds=dict(ftp_w=FTP, lthr=LTHR, resting_hr=RHR, source_extract=prof['extract_id']),
        now=dict(ctl=round(P[AS_OF]['ctl'], 1), atl=round(P[AS_OF]['atl'], 1), tsb=round(P[AS_OF]['tsb'], 1)),
        markers={mk['name']: round(P[d(mk['date'])]['ctl'], 1) for mk in cfg['markers'] if d(mk['date']) in P},
        baseline=dict(name=bw['name'], avg_ctl=round(statistics.mean(p['ctl'] for p in bdays), 1),
                      ctl_at_end=round(P[bhi]['ctl'], 1),
                      weekly_hours=round(sum(r['hours'] for r in brows) / (len(bdays) / 7), 1),
                      weekly_bike_hours=round(sum(r['hours'] for r in brows if r['group'] == 'bike') / (len(bdays) / 7), 1),
                      weekly_tss=round(sum(p['tss'] for p in bdays) / (len(bdays) / 7)),
                      ef_median=round(statistics.median(ef_base), 2) if ef_base else None),
        last_28d=dict(hours=round(sum(r['hours'] for r in l28rows), 1), tss=round(sum(p['tss'] for p in l28)),
                      sessions=len(l28rows), ef_rides=ef_recent),
        hrv_latest=dict(date=str(hrv[-1][0]), weekly_avg=hrv[-1][2], baseline=[hrv[-1][3], hrv[-1][4]]) if hrv else None,
        rhr=dict(last_7d_avg=rhr_mean(AS_OF - timedelta(days=6), AS_OF)[0],
                 baseline_avg=rhr_mean(blo, bhi)[0], last_365d_avg=rhr_mean(AS_OF - timedelta(days=364), AS_OF)[0],
                 latest=[str(rhr[-1][0]), rhr[-1][1]]) if rhr else None,
        sleep=dict(last_7d_hours=round((sleep_mean('total_min', AS_OF - timedelta(days=6), AS_OF)[0] or 0) / 60, 2) or None,
                   last_7d_score=sleep_mean('sleep_score', AS_OF - timedelta(days=6), AS_OF)[0],
                   nights_7d=sleep_mean('total_min', AS_OF - timedelta(days=6), AS_OF)[1],
                   baseline_hours=round((sleep_mean('total_min', blo, bhi)[0] or 0) / 60, 2) or None,
                   baseline_score=sleep_mean('sleep_score', blo, bhi)[0],
                   need_hours=round((sleep_mean('need_min', AS_OF - timedelta(days=6), AS_OF)[0] or 0) / 60, 2) or None,
                   latest={k: sleep[-1][k] for k in SLEEP_COLS}) if sleep else None,
        goal=goal, gap_to_goal_ctl=round(goal['ctl'] - P[AS_OF]['ctl'], 1),
        power_curve={k: {LBL[s]: v[s] for s in DUR} for k, v in pc.items()},
        yearly_peak_ctl=yearly, last_session=str(last_session), longest_gap_days=longest_gap,
        tss_method_counts={mm: sum(1 for r in rows if r['method'] == mm) for mm in ('power', 'hr', 'est')},
    )
    json.dump(m, open(os.path.join(out, 'metrics.json'), 'w'), indent=1, default=str)

    # ------------------------------------------------------------ series for the dashboard
    def write_csv(name, header, data):
        with open(os.path.join(out, name), 'w', newline='') as f:
            w = csv.writer(f); w.writerow(header); w.writerows(data)
    write_csv('ef.csv', ['date', 'ef'], [(x, round(v, 3)) for x, v in ef])
    write_csv('hrv.csv', ['date', 'last_night_avg', 'weekly_avg', 'baseline_low', 'baseline_high'],
              [(h[0], *['' if v is None else v for v in h[1:]]) for h in hrv])
    write_csv('rhr.csv', ['date', 'resting_hr'], rhr)
    write_csv('sleep.csv', SLEEP_COLS, [[r[c] for c in SLEEP_COLS] for r in sleep])
    recent = sorted((r for r in rows if r['date'] > AS_OF - timedelta(days=90)),
                    key=lambda r: r['a']['startTimeLocal'], reverse=True)
    write_csv('recent_activities.csv',
              ['start', 'name', 'type', 'hours', 'km', 'tss', 'tss_method', 'np', 'avg_power', 'avg_hr', 'if', 'elev_m'],
              [(r['a']['startTimeLocal'][:16], r['a'].get('activityName') or '', r['type'], round(r['hours'], 2),
                round(r['km'], 1), round(r['tss']), r['method'], r['np'] or '', r['a'].get('avgPower') or '',
                r['hr'] or '', round(r['a']['intensityFactor'], 2) if r['a'].get('intensityFactor') else '',
                round(r['a'].get('elevationGain') or 0)) for r in recent])

    # ------------------------------------------------------------ charts
    charts(out, CH, cfg, AS_OF, pmc, P, weekly, pc, ef, ef_base, hrv, rhr)

    # ------------------------------------------------------------ summary.md
    pcn = list(pc)
    lines = [f"# Fitness snapshot: {AS_OF:%d %b %Y}", '',
             f"Auto-generated by `scripts/analyse.py` v{ANALYSIS_VERSION}. Narrative commentary, if any, is in a separate .md in this folder.", '',
             '## Data coverage', '',
             f"- **Activities:** {len(acts)} summaries, {min(r['date'] for r in rows)} – {last_session} "
             f"(TSS from power {m['tss_method_counts']['power']}, from HR {m['tss_method_counts']['hr']}, "
             f"flat-rate estimate {m['tss_method_counts']['est']}).",
             f"- **Overnight HRV and baseline band:** {len(hrv)} nights, {hrv[0][0] if hrv else '-'} – {hrv[-1][0] if hrv else '-'}.",
             f"- **Daily resting HR:** {len(rhr)} days, {rhr[0][0] if rhr else '-'} – {rhr[-1][0] if rhr else '-'}.",
             f"- **Nightly sleep (summary: score, duration, stages, timing):** {len(sleep)} nights, "
             f"{sleep[0]['date'] if sleep else '-'} – {sleep[-1]['date'] if sleep else '-'}.",
             f"- **Thresholds:** profile snapshot from extract {prof['extract_id']}.",
             '- **Not included:** minute-by-minute sleep stages, all-day Body Battery/stress/SpO2, Training Readiness/Status, '
             'second-by-second FIT data. See RUNBOOK.md → Foreword.', '',
             '## Headline numbers', '',
             '| Metric | Value |', '|---|---|',
             f"| CTL / ATL / TSB | {m['now']['ctl']} / {m['now']['atl']} / {m['now']['tsb']} |",
             f"| Goal CTL ({goal['name']}) | {goal['ctl']} (gap {m['gap_to_goal_ctl']}) |",
             f"| Baseline: {bw['name']} | avg CTL {m['baseline']['avg_ctl']}, {m['baseline']['weekly_hours']} h/wk, "
             f"{m['baseline']['weekly_tss']} TSS/wk, EF {m['baseline']['ef_median']} |",
             f"| Last 28 days | {m['last_28d']['sessions']} sessions, {m['last_28d']['hours']} h, {m['last_28d']['tss']} TSS |",
             f"| EF on recent steady rides | {', '.join(f'{v} ({x[5:]})' for x, v in ef_recent) or 'none'} |",
             f"| Resting HR, 7-day avg | {m['rhr']['last_7d_avg'] if rhr else '-'} bpm (baseline window {m['rhr']['baseline_avg'] if rhr else '-'}, last 365 d {m['rhr']['last_365d_avg'] if rhr else '-'}) |",
             f"| Sleep, 7-day avg | {m['sleep']['last_7d_hours'] if sleep else '-'} h, score {m['sleep']['last_7d_score'] if sleep else '-'} (baseline window {m['sleep']['baseline_hours'] if sleep else '-'} h, score {m['sleep']['baseline_score'] if sleep else '-'}) |",
             f"| HRV 7-day avg | {m['hrv_latest']['weekly_avg'] if hrv else '-'} ms (baseline {m['hrv_latest']['baseline'] if hrv else '-'}) |",
             f"| Thresholds used | FTP {FTP} W, LTHR {LTHR}, RHR {RHR} (profile from extract {prof['extract_id']}) |",
             '', '## Power curve (best W)', '', '| Window | ' + ' | '.join(LBL[s] for s in DUR) + ' |',
             '|---' * (len(DUR) + 1) + '|']
    lines += [f"| {k} | " + ' | '.join(str(pc[k][s] or '-') for s in DUR) + ' |' for k in pcn]
    lines += ['', '## Charts', ''] + [f'![{c}](charts/{c})' for c in sorted(os.listdir(CH))]
    open(os.path.join(out, 'summary.md'), 'w').write('\n'.join(lines) + '\n')

    # ------------------------------------------------------------ provenance
    man = json.load(open(os.path.join(RAW, 'manifest.json')))
    meta = dict(
        run_folder=os.path.basename(out), as_of=str(AS_OF), run_at=datetime.now().isoformat(timespec='seconds'),
        analysis_version=ANALYSIS_VERSION, script_sha256=sha(os.path.abspath(__file__)),
        config_sha256=sha(CONFIG), config=cfg,
        master_activities_sha256=sha(os.path.join(MASTER, 'activities.json')),
        extracts_in_master=[e['id'] for e in man['extracts']],
        activities_used=len(acts), activities_in_master=len(acts_all),
        tss_method='Garmin power TSS; else hrTSS from HR reserve vs LTHR; else duration x fallback rate',
        fallback_tss_per_hour=FALLBACK_TSS_PER_H,
    )
    json.dump(meta, open(os.path.join(out, 'run_meta.json'), 'w'), indent=1, default=str)
    shutil.copy2(CONFIG, os.path.join(out, 'config_used.json'))
    import dashboard
    dashboard.build(out)
    print(f'Wrote {out}')
    print(json.dumps(dict(now=m['now'], gap_to_goal_ctl=m['gap_to_goal_ctl'], hrv=m['hrv_latest']), default=str))


def charts(out, CH, cfg, AS_OF, pmc, P, weekly, pc, ef, ef_base, hrv, rhr):
    import matplotlib
    matplotlib.use('Agg')
    import matplotlib.pyplot as plt, matplotlib.dates as mdates, matplotlib.ticker as mticker
    BLUE, ORANGE, AQUA, RED, GREY, INK, INK2 = '#257de0', '#f47230', '#00b894', '#ec4646', '#c9c9c9', '#191919', '#666666'
    plt.rcParams.update({'font.size': 10, 'axes.edgecolor': GREY, 'axes.labelcolor': INK2, 'xtick.color': INK2,
                         'ytick.color': INK2, 'axes.spines.top': False, 'axes.spines.right': False, 'axes.grid': True,
                         'grid.color': '#eeeeee', 'grid.linewidth': 0.8, 'figure.dpi': 130})
    EV = [(d(e['start']), d(e['end']), ORANGE if e['kind'] == 'block' else RED) for e in cfg['events']]

    def shade(ax, lo):
        for a, b, c in EV:
            if b >= lo:
                ax.axvspan(max(a, lo), min(b, AS_OF), color=c, alpha=0.07, lw=0)

    def title(ax, t): ax.set_title(t, loc='left', fontsize=13, color=INK, fontweight='bold')

    def pmc_chart(lo, fname, label, annotate):
        sel = [p for p in pmc if p['date'] >= lo]
        x = [p['date'] for p in sel]
        fig, (a1, a2, a3) = plt.subplots(3, 1, figsize=(11, 7.6), sharex=True, gridspec_kw={'height_ratios': [3, 1.3, 1.1]})
        a1.plot(x, [p['ctl'] for p in sel], color=BLUE, lw=2, label='Fitness (CTL, 42d)')
        a1.plot(x, [p['atl'] for p in sel], color=ORANGE, lw=1.2, alpha=0.85, label='Fatigue (ATL, 7d)')
        a1.axhline(cfg['goal']['ctl'], color=INK2, lw=0.8, ls=':')
        a1.set_ylabel('TSS / day'); title(a1, label); a1.legend(loc='upper left', frameon=False)
        top = max(p['atl'] for p in sel) * 1.05
        a1.set_ylim(0, top)
        if annotate:
            mks = [(d(mk['date']), mk['name']) for mk in cfg['markers'] if d(mk['date']) >= lo] + [(AS_OF, 'Today')]
            for i, (dd, txt) in enumerate(mks):
                if dd in P:
                    v = P[dd]['ctl']
                    a1.plot([dd], [v], 'o', color=BLUE, ms=6, mec='white', mew=1.5, zorder=5)
                    a1.annotate(f'{txt}\nCTL {v:.0f}', (dd, v), textcoords='offset points',
                                xytext=(-40 if i % 2 == 0 else 6, -36 if i % 2 == 0 else 22), fontsize=9,
                                color=INK, fontweight='bold')
        tsb = [p['tsb'] for p in sel]
        a2.fill_between(x, tsb, 0, where=[t >= 0 for t in tsb], color=AQUA, alpha=0.5, lw=0)
        a2.fill_between(x, tsb, 0, where=[t < 0 for t in tsb], color=RED, alpha=0.45, lw=0)
        a2.axhline(0, color=GREY, lw=0.8); a2.set_ylabel('Form (TSB)')
        a3.bar(x, [p['tss'] for p in sel], width=1 if len(sel) < 400 else 2, color=INK2, alpha=0.7)
        a3.set_ylabel('Daily TSS'); a3.set_ylim(0, 450)
        if annotate:
            for ax in (a1, a2, a3):
                shade(ax, lo)
        a3.xaxis.set_major_formatter(mdates.DateFormatter('%b %y'))
        fig.tight_layout(); fig.savefig(os.path.join(CH, fname)); plt.close(fig)

    cs = d(cfg['chart_start'])
    pmc_chart(cs, 'pmc_recent.png', f'Performance Management Chart: {cs:%b %Y} to {AS_OF:%d %b %Y}', True)
    pmc_chart(date(AS_OF.year - 7, 1, 1), 'pmc_long_term.png', 'Performance Management Chart: long term', False)

    # weekly hours
    wk0 = cs - timedelta(days=cs.weekday())
    allw, w = [], wk0
    while w <= AS_OF:
        allw.append(w); w += timedelta(days=7)
    bike = [weekly[w]['bike_h'] if w in weekly else 0 for w in allw]
    oth = [(weekly[w]['hours'] - weekly[w]['bike_h']) if w in weekly else 0 for w in allw]
    fig, ax = plt.subplots(figsize=(11, 3.6))
    ax.bar(allw, bike, width=5, color=BLUE, label='Bike hours')
    ax.bar(allw, oth, width=5, bottom=bike, color=AQUA, label='Other', edgecolor='white', lw=1)
    title(ax, 'Weekly training hours'); ax.legend(frameon=False, loc='upper left')
    ax.set_ylim(0, max(b + o for b, o in zip(bike, oth)) * 1.1 + 1); shade(ax, cs)
    ax.xaxis.set_major_formatter(mdates.DateFormatter('%b %y'))
    fig.tight_layout(); fig.savefig(os.path.join(CH, 'weekly_hours.png')); plt.close(fig)

    # power curve (first 3 windows + last28 if present; fixed colour order)
    fig, ax = plt.subplots(figsize=(8, 4.2))
    cols = [GREY, BLUE, ORANGE, AQUA]
    for (k, v), col in zip(pc.items(), cols):
        xx = [i for i, s in enumerate(DUR) if v[s]]
        yy = [v[s] for s in DUR if v[s]]
        if not yy:
            continue
        ax.plot(xx, yy, '-o', color=col, lw=2, ms=6, mec='white', mew=1.2, label=k)
        if col in (BLUE, ORANGE):
            for i, y in zip(xx, yy):
                ax.annotate(str(y), (i, y), textcoords='offset points', xytext=(0, 8 if col == BLUE else -14),
                            ha='center', fontsize=8.5, color=INK)
    ax.set_xticks(range(len(DUR))); ax.set_xticklabels([LBL[s] for s in DUR]); ax.set_yscale('log')
    ax.yaxis.set_minor_formatter(mticker.NullFormatter())
    ax.set_yticks([150, 200, 300, 500, 800, 1200]); ax.set_yticklabels(['150', '200', '300', '500', '800', '1200'])
    ax.set_ylabel('Best average power (W)'); title(ax, 'Power-duration curve'); ax.legend(frameon=False)
    fig.tight_layout(); fig.savefig(os.path.join(CH, 'power_curve.png')); plt.close(fig)

    # EF
    lo = AS_OF - timedelta(days=540)
    e = [(x, v) for x, v in ef if x >= lo]
    recent = AS_OF - timedelta(days=28)
    fig, ax = plt.subplots(figsize=(11, 3.6))
    ax.plot([x for x, v in e if x <= recent], [v for x, v in e if x <= recent], 'o', color=BLUE, ms=5, alpha=0.75,
            label='Steady rides ≥75 min')
    ax.plot([x for x, v in e if x > recent], [v for x, v in e if x > recent], 'o', color=ORANGE, ms=8, mec='white',
            mew=1.2, label='Last 28 days')
    if ef_base:
        med = statistics.median(ef_base)
        ax.axhline(med, color=BLUE, lw=1, ls='--')
        ax.text(lo, med + 0.03, f"  {cfg['baseline_window']['name']} median {med:.2f}", fontsize=9, color=INK2)
    ax.set_ylabel('EF (NP ÷ avg HR)'); title(ax, 'Aerobic efficiency: watts per heartbeat')
    ax.legend(frameon=False, loc='upper left', bbox_to_anchor=(0.62, 1.16), ncol=2); shade(ax, lo)
    ax.xaxis.set_major_formatter(mdates.DateFormatter('%b %y'))
    fig.tight_layout(); fig.savefig(os.path.join(CH, 'efficiency_factor.png')); plt.close(fig)

    # HRV
    if hrv:
        h = [x for x in hrv if x[0] >= AS_OF - timedelta(days=180)]
        fig, ax = plt.subplots(figsize=(11, 3.4))
        ax.fill_between([x[0] for x in h], [x[3] or 0 for x in h], [x[4] or 0 for x in h], color=AQUA, alpha=0.15,
                        lw=0, label='Garmin baseline band')
        ax.plot([x[0] for x in h if x[1]], [x[1] for x in h if x[1]], 'o', color=GREY, ms=3.5, label='Nightly HRV')
        ax.plot([x[0] for x in h if x[2]], [x[2] for x in h if x[2]], color=BLUE, lw=2, label='7-day average')
        ax.set_ylabel('HRV (ms)'); title(ax, 'Overnight HRV: recovery status')
        ax.legend(frameon=False, loc='lower left', ncol=3); shade(ax, h[0][0])
        ax.xaxis.set_major_formatter(mdates.DateFormatter('%d %b'))
        fig.tight_layout(); fig.savefig(os.path.join(CH, 'hrv.png')); plt.close(fig)

    # resting HR: last 365 days, daily dots + 7-day rolling mean, baseline-window mean as reference
    if rhr:
        lo = AS_OF - timedelta(days=364)
        r = [(dd, v) for dd, v in rhr if dd >= lo]
        roll = []
        for i, (dd, _) in enumerate(r):
            win = [v for d2, v in r if dd - timedelta(days=6) <= d2 <= dd]
            roll.append((dd, statistics.mean(win)))
        fig, ax = plt.subplots(figsize=(11, 3.4))
        ax.plot([x[0] for x in r], [x[1] for x in r], 'o', color=GREY, ms=3, label='Daily resting HR')
        ax.plot([x[0] for x in roll], [x[1] for x in roll], color=BLUE, lw=2, label='7-day average')
        bw = cfg['baseline_window']
        bv = [v for dd, v in rhr if d(bw['start']) <= dd <= d(bw['end'])]
        if bv:
            ax.axhline(statistics.mean(bv), color=BLUE, lw=1, ls='--')
            ax.text(lo, statistics.mean(bv) - 1.2, f"  {bw['name']} avg {statistics.mean(bv):.1f}", fontsize=9,
                    color=INK2, va='top')
        ax.set_ylabel('bpm'); title(ax, 'Resting heart rate (lower = fitter / better recovered)')
        ax.legend(frameon=False, loc='upper left', ncol=2); shade(ax, lo)
        ax.xaxis.set_major_formatter(mdates.DateFormatter('%b %y'))
        fig.tight_layout(); fig.savefig(os.path.join(CH, 'resting_hr.png')); plt.close(fig)


if __name__ == '__main__':
    main()
