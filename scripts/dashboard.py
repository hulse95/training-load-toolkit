#!/usr/bin/env python3
"""Build a self-contained HTML dashboard for one analysis run.

Usage
  python3 scripts/dashboard.py                              # latest run in "02_Fitness analysis"
  python3 scripts/dashboard.py "02_Fitness analysis/2026_12_06 analysis (2)"

Writes <run>/dashboard.html and copies it to fitness/Dashboard.html (always the latest build).
Called automatically at the end of analyse.py. Reads only the run folder plus the newest plan folder
dated on or before the run's as-of date; all data is embedded, so the page works offline.
"""
import csv, json, os, re, shutil, statistics, sys
from datetime import date, datetime, timedelta

DASHBOARD_VERSION = '1.4.0'   # bump with every dashboard change and add a CHANGELOG.md entry
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TEMPLATE = os.path.join(ROOT, 'scripts', 'dashboard_template.html')
PLANS = os.path.join(ROOT, '03_Training plan')
RUNS = os.path.join(ROOT, '02_Fitness analysis')


def rows(path):
    return list(csv.DictReader(open(path))) if os.path.exists(path) else []


def num(x):
    try:
        return float(x)
    except (TypeError, ValueError):
        return None


def latest_run():
    runs = [os.path.join(RUNS, r) for r in os.listdir(RUNS) if os.path.exists(os.path.join(RUNS, r, 'run_meta.json'))]
    return max(runs, key=lambda r: json.load(open(os.path.join(r, 'run_meta.json')))['run_at'])


def find_plan(as_of):
    if not os.path.isdir(PLANS):
        return None
    cands = []
    for name in os.listdir(PLANS):
        m = re.match(r'(\d{4})_(\d{2})_(\d{2}) ', name)
        if m and os.path.exists(os.path.join(PLANS, name, 'plan_schedule.csv')):
            dd = date(*map(int, m.groups()))
            if dd <= as_of:
                cands.append((dd, name))
    return os.path.join(PLANS, max(cands)[1]) if cands else None


def status(level, label, detail=''):
    return {'level': level, 'label': label, 'detail': detail}


def build(run_dir):
    run_dir = os.path.abspath(run_dir)
    m = json.load(open(os.path.join(run_dir, 'metrics.json')))
    meta = json.load(open(os.path.join(run_dir, 'run_meta.json')))
    cfg = json.load(open(os.path.join(run_dir, 'config_used.json')))
    as_of = datetime.strptime(m['as_of'], '%Y-%m-%d').date()

    daily = [[r['date'], num(r['tss']), num(r['ctl_fitness']), num(r['atl_fatigue']), num(r['tsb_form']),
              num(r['hours'])] for r in rows(os.path.join(run_dir, 'daily_load.csv'))]
    weekly = [[r['week_start'], num(r['hours']), num(r['bike_hours']), num(r['tss']), num(r['bike_km']),
               int(r['activities'])] for r in rows(os.path.join(run_dir, 'weekly_summary.csv'))]
    pc = [{'name': r['window'], 'values': [num(r[k]) for k in ('5s', '1min', '5min', '20min', '60min')]}
          for r in rows(os.path.join(run_dir, 'power_curve.csv'))]
    ef = [[r['date'], num(r['ef'])] for r in rows(os.path.join(run_dir, 'ef.csv'))]
    hrv = [[r['date'], num(r['last_night_avg']), num(r['weekly_avg']), num(r['baseline_low']), num(r['baseline_high'])]
           for r in rows(os.path.join(run_dir, 'hrv.csv'))]
    rhr = [[r['date'], num(r['resting_hr'])] for r in rows(os.path.join(run_dir, 'rhr.csv'))]
    sleep = [[r['date'], num(r['sleep_score']), num(r['total_min']), num(r['deep_min']), num(r['light_min']), num(r['rem_min']),
              num(r['awake_min']), num(r['need_min']), r['bedtime'], r['wake_time'], num(r['avg_hr']), num(r['respiration']),
              num(r['body_battery_change']), r['quality']] for r in rows(os.path.join(run_dir, 'sleep.csv'))]
    # display-only setting: the run's config snapshot wins, else the live config (so a rebuild picks it up without a new run)
    lp = os.path.join(ROOT, 'scripts', 'config.json')
    live = json.load(open(lp)) if os.path.exists(lp) else {}
    sleep_start = cfg.get('dashboard_sleep_start') or live.get('dashboard_sleep_start') or ''
    sleep = [r for r in sleep if r[0] >= sleep_start]   # earlier nights: movement-only tracking, not comparable
    recent = rows(os.path.join(run_dir, 'recent_activities.csv'))

    # ---------------- plan
    plan_dir = find_plan(as_of)
    plan, plan_info = [], None
    if plan_dir:
        plan = [dict(r, hours=num(r['hours']), planned_tss=num(r['planned_tss']), projected_ctl=num(r['projected_ctl']),
                     projected_tsb=num(r['projected_tsb']), week=int(r['week'])) for r in rows(os.path.join(plan_dir, 'plan_schedule.csv'))]
        # working FTP: plan.json (scripts/plan.py format), else a FTP0 = ... line in a hand-written plan.py
        pj = os.path.join(plan_dir, 'plan.json')
        src = open(os.path.join(plan_dir, 'plan.py')).read() if os.path.exists(os.path.join(plan_dir, 'plan.py')) else ''
        ftp0 = re.search(r'FTP0\s*=\s*(\d+)', src)
        if os.path.exists(pj) and json.load(open(pj)).get('working_ftp'):
            ftp0 = re.match(r'(\d+)', str(json.load(open(pj))['working_ftp']))
        upcoming = [p for p in plan if p['date'] >= str(as_of)]
        cur_week = upcoming[0]['week'] if upcoming else plan[-1]['week']
        plan_info = dict(folder=os.path.basename(plan_dir), working_ftp=int(ftp0.group(1)) if ftp0 else None,
                         start=plan[0]['date'], end=plan[-1]['date'], weeks=plan[-1]['week'], current_week=cur_week,
                         started=plan[0]['date'] <= str(as_of),
                         tests=[p for p in plan if 'test' in p['session'].lower()],
                         goal_ctl_date=next((p['date'] for p in plan if p['projected_ctl'] >= cfg['goal']['ctl']), None))

    # ---------------- readiness (mirrors the plan's adjust rules in config.readiness_rules)
    rules = cfg.get('readiness_rules', {})
    sig = []
    h = m.get('hrv_latest')
    if h and h.get('weekly_avg') is not None:
        lo, hi = h['baseline']
        v = h['weekly_avg']
        if v < rules.get('hrv_7d_min_ms', 0):
            sig.append(dict(key='HRV 7-day', value=f'{v:.0f} ms', **status('warning', 'Below plan threshold',
                        f"< {rules['hrv_7d_min_ms']} ms: keep hard sessions at sweet spot or below. Garmin band {lo:.0f}–{hi:.0f}.")))
        elif lo and v < lo:
            sig.append(dict(key='HRV 7-day', value=f'{v:.0f} ms', **status('warning', 'Below Garmin baseline', f'Band {lo:.0f}–{hi:.0f} ms')))
        else:
            sig.append(dict(key='HRV 7-day', value=f'{v:.0f} ms', **status('good', 'Within baseline', f'Band {lo:.0f}–{hi:.0f} ms')))
    r = m.get('rhr')
    if r and r.get('last_7d_avg') is not None:
        v, base = r['last_7d_avg'], r['baseline_avg']
        last = rhr[-1][1] if rhr else None
        delta = f"{v - base:+.1f} bpm vs {cfg['baseline_window']['name']} ({base:.1f})" if base else ''
        if v >= rules.get('rhr_7d_max_bpm', 999) or (last and last >= rules.get('rhr_single_day_max_bpm', 999)):
            sig.append(dict(key='Resting HR 7-day', value=f'{v:.1f} bpm', **status('serious', 'Above plan threshold',
                        f"≥ {rules['rhr_7d_max_bpm']} (7-day) or ≥ {rules['rhr_single_day_max_bpm']} (single day): swap hard session for Z2 or rest. {delta}")))
        elif base and v - base > 3:
            sig.append(dict(key='Resting HR 7-day', value=f'{v:.1f} bpm', **status('warning', 'Elevated vs baseline', delta)))
        else:
            sig.append(dict(key='Resting HR 7-day', value=f'{v:.1f} bpm', **status('good', 'Normal', delta)))
    sl = m.get('sleep')
    if sl and sl.get('last_7d_hours') is not None:
        hrs, score, need = sl['last_7d_hours'], sl.get('last_7d_score'), sl.get('need_hours')
        short = round(need - hrs, 1) if need else None
        val = f"{int(hrs)}h {round(hrs % 1 * 60):02d}m"
        ctx = f"score {score:.0f}" if score is not None else ''
        ctx += f" · need {int(need)}h {round(need % 1 * 60):02d}m" if need else ''
        ctx += f" · {cfg['baseline_window']['name']}: {sl['baseline_hours']} h, score {sl['baseline_score']}" if sl.get('baseline_hours') else ''
        if score is not None and score < rules.get('sleep_7d_min_score', 0):
            sig.append(dict(key='Sleep 7-day', value=val, **status('warning', 'Poor sleep score', f"< {rules['sleep_7d_min_score']}: {ctx}")))
        elif short is not None and short > rules.get('sleep_7d_max_shortfall_h', 99):
            sig.append(dict(key='Sleep 7-day', value=val, **status('warning', f'{short} h short of need', ctx)))
        else:
            sig.append(dict(key='Sleep 7-day', value=val, **status('good', 'Adequate', ctx)))
    tsb = m['now']['tsb']
    zones = [(25, 'Transition', 'Very fresh: fitness is fading. Fine after a break, not for long.'),
             (5, 'Fresh', 'Ready for a key session or event.'),
             (-10, 'Neutral', 'Maintaining.'),
             (-30, 'Productive', 'Building fitness. Typical training load.'),
             (-999, 'Overreaching risk', 'High fatigue. Plan rule: swap the hard session.')]
    zname, zdesc = next((n, d) for t, n, d in zones if tsb > t)
    tsb_level = 'serious' if tsb < rules.get('tsb_min', -999) else 'neutral'
    sig.append(dict(key='Form (TSB)', value=f'{tsb:+.0f}', **status(tsb_level, zname, zdesc)))
    worst = 'serious' if any(s['level'] == 'serious' for s in sig) else 'warning' if any(s['level'] == 'warning' for s in sig) else 'good'
    verdict = {'good': ('Green light', 'Do the planned session as written.'),
               'warning': ('Train, cap intensity', 'Ride as planned but keep quality at sweet spot or below, and keep an eye on recovery.'),
               'serious': ('Recovery first', 'Swap any hard session for Z1–Z2 or rest today.')}[worst]

    # ---------------- tiles
    by_date = {d[0]: d for d in daily}
    wk_ago = by_date.get(str(as_of - timedelta(days=7)))
    best20_recent = next((p['values'][3] for p in pc if p['name'].startswith('Last 28')), None)
    tiles = dict(
        ctl=m['now']['ctl'], ctl_delta_7d=round(m['now']['ctl'] - wk_ago[2], 1) if wk_ago else None,
        atl=m['now']['atl'], atl_delta_7d=round(m['now']['atl'] - wk_ago[3], 1) if wk_ago else None,
        tsb=tsb, tsb_zone=zname, goal_ctl=cfg['goal']['ctl'], goal_name=cfg['goal']['name'],
        ftp_garmin=m['thresholds']['ftp_w'], ftp_working=plan_info['working_ftp'] if plan_info else None,
        ftp_goal=cfg['goal'].get('ftp_w'), best20_recent=best20_recent,
        last28=m['last_28d'], baseline=m['baseline'],
    )

    data = dict(
        as_of=m['as_of'], generated=datetime.now().isoformat(timespec='minutes'), run=meta['run_folder'],
        analysis_version=meta['analysis_version'], dashboard_version=DASHBOARD_VERSION, extracts=meta['extracts_in_master'],
        master_sha=meta['master_activities_sha256'][:12], script_sha=meta['script_sha256'][:12],
        tss_counts=m['tss_method_counts'], thresholds=m['thresholds'],
        events=cfg['events'], markers=cfg['markers'], baseline_window=cfg['baseline_window'], goal=cfg['goal'],
        readiness=dict(verdict=verdict[0], advice=verdict[1], level=worst, signals=sig),
        readiness_rules={k: v for k, v in rules.items() if not k.startswith('_')},
        tiles=tiles, daily=daily, weekly=weekly, power_curve=pc, ef=ef, hrv=hrv, rhr=rhr, sleep=sleep, sleep_summary=sl,
        ef_baseline=m['baseline']['ef_median'], rhr_baseline=(m.get('rhr') or {}).get('baseline_avg'),
        recent=recent[:20], plan=plan, plan_info=plan_info,
        coverage=dict(activities=[daily[0][0] if daily else None, m['last_session']],
                      hrv=[hrv[0][0], hrv[-1][0]] if hrv else None, rhr=[rhr[0][0], rhr[-1][0]] if rhr else None,
                      sleep=[sleep[0][0], sleep[-1][0]] if sleep else None),
    )
    payload = json.dumps(data, separators=(',', ':'), default=str).replace('</', '<\\/')
    html = open(TEMPLATE).read().replace('/*__DATA__*/null', payload)
    out = os.path.join(run_dir, 'dashboard.html')
    open(out, 'w').write(html)
    shutil.copy2(out, os.path.join(ROOT, 'Dashboard.html'))
    return out


if __name__ == '__main__':
    print(build(sys.argv[1] if len(sys.argv) > 1 else latest_run()))
