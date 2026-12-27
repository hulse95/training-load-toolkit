"""Write an analysis Result to a run folder: CSV series, metrics.json, summary.md, run_meta.json.

Formats are a contract with the dashboard and plan builder (see docs/RUNBOOK.md "Outputs"); change them with a
version bump and a CHANGELOG entry.
"""
import glob, hashlib, os
from datetime import timedelta

from trainingload.analysis.compute import DUR, LBL, SLEEP_COLS, SPORTS_WINDOW_DAYS, to_come
from trainingload.analysis.runs import (ACTIVITY_COLUMNS, CHECK_COLUMNS, COLUMNS, EVENT_COLUMNS, EVENT_LINK_COLUMNS, HEAT_COLUMNS, OTHER_GROUPS, RUN_FORMAT, SESSION_FIELDS, SESSION_PEAKS,
                                       WEIGHT_COLUMNS, DURABILITY_COLUMNS, ZONE_COLUMNS)
from trainingload.domain import load, thresholds as thr
from trainingload.platform import clock, files

ANALYSIS_VERSION = '3.67'   # bump when outputs or method change and add a CHANGELOG.md entry
PACKAGE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TSS_METHOD = ('The athlete\'s own TSS or session RPE where given (manual, rpe: activity_corrections.csv or a manual '
              'activity); else per sport, the first that applies, with the thresholds in force on the day: flat runs with samples by '
              'hill-adjusted, normalised pace vs run_threshold_pace, unless a power meter recorded them; the source\'s own TSS '
              '(bike, run, swim); NP x FTP (bike: ftp_w; run: run_ftp_w); pace vs threshold pace (flat runs: '
              'run_threshold_pace; swims: swim_css, IF cubed); hrTSS from HR reserve vs LTHR (run_lthr for runs when '
              'known), capped for low-intensity sessions; else a flat rate per hour for the sport group, '
              'lower for rides over 6 h')



def bench_lines(bs):
    """summary.md: the latest benchmark per sport (test events, compute.benchmarks)."""
    out, seen = [], set()
    for b in reversed(bs):
        if not b.get('found') or b['sport'] in seen:
            continue
        seen.add(b['sport'])
        pct = lambda v: f"{'+' if v > 0 else ''}{100 * v:.1f}%"
        bits = [f"implied FTP {b['implied_ftp_w']} W" if b.get('implied_ftp_w') else None,
                f"FTP in force {b['ftp_in_force_w']:.0f} W ({pct(b['vs_in_force'])})" if b.get('vs_in_force') is not None else None,
                f"{pct(b['change'])} since the previous test" if b.get('change') is not None else None,
                f"closing HR {b['hr_close_10min']:.0f} (LTHR {b['lthr_in_force']:.0f})" if b.get('hr_close_10min') and b.get('lthr_in_force') else None,
                f"{b['w_per_kg']} W/kg at {b['weight_kg']} kg ({b['weight_date']})" if b.get('w_per_kg') else None]
        bits = [x for x in bits if x]
        if not bits:   # no power or closing HR (a swim, a short run): what it was
            secs = round(b['hours'] * 3600)
            bits = [f"{secs // 60}:{secs % 60:02d}" + (f" for {b['km']} km" if b.get('km') else '')]
        out.append(f"- **Benchmark ({b['sport']}):** {b['name']}, {b['date']}: " + '; '.join(bits) + '.')
    return out

def ef_baseline_text(ef):
    """The cycling EF baseline per setting ('1.50 outdoor (20 rides), 1.45 indoor (6)'), or None (ADR 0039)."""
    parts = [f"{v['baseline_median']} {s} ({v['baseline_sessions']} ride{'' if v['baseline_sessions'] == 1 else 's'})"
             for s, v in ef['by_setting'].items() if v['baseline_median'] is not None]
    return ', '.join(parts) or None


def ef_lines(res):
    """summary.md rows: EF on recent steady sessions, rides split into outdoor and indoor."""
    out = []
    for g, e in res.metrics['ef'].items():
        split = [(f'{s} rides', v['recent']) for s, v in (e.get('by_setting') or {}).items()]
        for name, recent in split or [(EF_NAMES[g], e['recent'])]:
            out.append(f"| EF on recent steady {name} ({e['unit']}) | "
                       f"{', '.join(f'{v} ({x[5:]})' for x, v in recent) or 'none'} |")
    return out


def zone_lines(z):
    """Time in zones over the last 28 days, a row per sport."""
    return [f"| Time in zones, last 28 days: {SPORT_NAMES[g]} | "
            + ', '.join(f"{k.upper()} {v['minutes'][k] / 60:.1f} h" for k in v['minutes'])
            + (f" ({v['without']} session(s) without samples)" if v['without'] else '') + ' |'
            for g, v in ((z or {}).get('last_28d') or {}).items()]


def weight_lines(w):
    """summary.md headline rows: the newest weigh-in and FTP per kg (ADR 0037); none without weigh-ins."""
    if not w:
        return []
    avg = f", last 28 days {w['last_28d_avg']} kg ({w['weigh_ins_28d']} weigh-ins)" if w.get('last_28d_avg') else ''
    out = [f"| Weight | {w['latest'][1]} kg on {w['latest'][0]}{avg} |"]
    for f, p in (w.get('per_kg') or {}).items():
        name = 'FTP' if f == 'ftp_w' else 'Running FTP'
        bits = [f"{p['now']['w_per_kg']} W/kg now ({p['now']['weight_kg']} kg)" if p.get('now') else None,
                f"{p['at_ftp']['w_per_kg']} W/kg when set ({p['at_ftp']['weight_kg']} kg, {p['at_ftp']['weight_date']})"
                if p.get('at_ftp') else None]
        bits = [b for b in bits if b]
        if bits:
            out.append(f"| {name} per kg | {p['ftp_w']} W: {'; '.join(bits)} |")
    return out


def code_sha256():
    """One hash over the toolkit's code (every .py in the package, and the dashboard page's .html, .css and .js),
    recorded so a run can be traced to the exact code that produced it."""
    h = hashlib.sha256()
    found = [p for ext in ('*.py', '*.html', '*.css', '*.js') for p in glob.glob(os.path.join(PACKAGE, '**', ext), recursive=True)]
    for p in sorted(found):
        h.update(os.path.relpath(p, PACKAGE).encode())
        h.update(files.read_bytes(p))
    return h.hexdigest()


def new_run_folder(runs_dir, as_of, label):
    """'<runs>/<YYYY_MM_DD> <label>', suffixed (2), (3)... if taken."""
    base = f"{as_of.strftime('%Y_%m_%d')} {label}"
    out, n = os.path.join(runs_dir, base), 2
    while os.path.exists(out):
        out = os.path.join(runs_dir, f'{base} ({n})'); n += 1
    os.makedirs(out)
    return out


def write_data(res, out):
    """Everything except the summary and provenance."""
    as_of, P = res.as_of, res.by_date
    files.write_csv(os.path.join(out, 'daily_load.csv'),
                    COLUMNS['daily_load.csv'],
                    [[p['date'], round(p['tss'], 1), round(p['ctl'], 1), round(p['atl'], 1), round(p['tsb'], 1),
                      round(p['hours'], 2), round(p['by']['bike'], 2)] + [round(p['by'][g], 2) for g in OTHER_GROUPS]
                     for p in res.pmc])
    week_rows = []
    for wk in sorted(res.weekly):
        W, end = res.weekly[wk], min(wk + timedelta(days=6), as_of)
        week_rows.append([wk, W['n'], round(W['hours'], 1), round(W['h']['bike'], 1), round(W['km']['bike']), round(W['tss']),
                          round(P[end]['ctl'], 1)] + [x for g in OTHER_GROUPS for x in (round(W['h'][g], 1), round(W['km'][g]))])
    files.write_csv(os.path.join(out, 'weekly_summary.csv'),
                    COLUMNS['weekly_summary.csv'], week_rows)
    files.write_csv(os.path.join(out, 'power_curve.csv'), ['window'] + [LBL[s] for s in DUR] + ['sport'],
                    [[k] + [v[s] or '' for s in DUR] + [g] for g, pcs in res.pc.items() for k, v in pcs.items()])
    files.write_json(os.path.join(out, 'metrics.json'), res.metrics)
    files.write_csv(os.path.join(out, 'ef.csv'), COLUMNS['ef.csv'],
                    sorted(((x, round(v, 3), g, s, '' if c is None else round(c, 1), '' if cool is None else round(cool, 3))
                            for g, e in res.ef.items() for (x, v, s), (c, cool) in zip(e, res.ef_heat[g][1], strict=True)), key=lambda r: r[:4]))
    files.write_csv(os.path.join(out, 'hrv.csv'), COLUMNS['hrv.csv'],
                    [(h[0], *['' if v is None else v for v in h[1:]]) for h in res.hrv])
    files.write_csv(os.path.join(out, 'rhr.csv'), COLUMNS['rhr.csv'], res.rhr)
    files.write_csv(os.path.join(out, 'sleep.csv'), SLEEP_COLS, [[r[c] for c in SLEEP_COLS] for r in res.sleep])
    files.write_csv(os.path.join(out, 'weight.csv'), WEIGHT_COLUMNS,   # weigh-ins (ADR 0037); runs before 3.22 lack it
                    [[r.get(c, '') for c in WEIGHT_COLUMNS] for r in res.weight_rows])
    recent = sorted((r for r in res.rows if r['date'] > as_of - timedelta(days=90)),
                    key=lambda r: r['a']['start_local'], reverse=True)
    files.write_csv(os.path.join(out, 'recent_activities.csv'),
                    COLUMNS['recent_activities.csv'],
                    [(started(r['a']), r['a'].get('name') or '', r['type'], round(r['hours'], 2),
                      round(r['km'], 1), round(r['tss']), r['method'], _plain(r['np']), _plain(r['a'].get('avg_power_w')),
                      _plain(r['hr']), round(r['if_'], 2) if r['if_'] else '',
                      round(r['a'].get('elev_gain_m') or 0),
                      '+'.join([r['a']['source']] + sorted({u.split(':', 1)[0] for u in r['a'].get('merged_from', [])})),
                      ' '.join([r['a']['uid']] + sorted(r['a'].get('merged_from', []))),
                      round(load.moving_seconds(r['a']) / 3600, 3) if r['a'].get('moving_s') else '',
                      ' '.join(r['a'].get('recorded') or []), r['a'].get('device') or '',
                      r['a'].get('power_meter') or '',
                      *session_fields(r['a']))
                     for r in recent])
    blank = lambda v: '' if v is None else f'{v:g}' if isinstance(v, float) else v
    files.write_csv(os.path.join(out, 'events.csv'), EVENT_COLUMNS,
                    [[blank(e.get(c)) for c in EVENT_COLUMNS] for e in res.events])
    files.write_csv(os.path.join(out, 'activities.csv'), ACTIVITY_COLUMNS,
                    [activity_row(r) for r in sorted(res.rows, key=lambda r: r['a']['start_local'])])
    files.write_csv(os.path.join(out, 'data_checks.csv'), CHECK_COLUMNS,
                    [[f['id'], f['check'], f['date'], ' '.join(f['uids']), f['message']] for f in res.checks])
    files.write_csv(os.path.join(out, 'zones.csv'), ZONE_COLUMNS,
                    [[z['uid'], z['date'], z['sport'], z['basis'], round(z['anchor'], 2), *(round(v, 1) for v in z['minutes'].values())]
                     for z in res.zones])
    files.write_csv(os.path.join(out, 'durability.csv'), DURABILITY_COLUMNS,
                    [[d['uid'], d['date'], d['setting'], d['kj'], *(_plain(v) for sec in (300, 1200) for v in d['best'][sec]),
                      *([d['drift']['pct'], *d['drift']['np'], *d['drift']['hr']] if d['drift'] else [''] * 5)]
                     for d in res.durability])
    files.write_csv(os.path.join(out, 'heat.csv'), HEAT_COLUMNS, [[x, round(h, 2), round(a, 3)] for x, h, a in res.heat])
    files.write_csv(os.path.join(out, 'event_activities.csv'), EVENT_LINK_COLUMNS, res.event_links)


def _plain(v):
    """156.0 -> 156 and 168.1207 -> 168.1: sources differ in how they write a number."""
    v = round(v, 1) if isinstance(v, float) else v
    return int(v) if isinstance(v, float) and v.is_integer() else v or ''


def started(a):
    """'2026-01-05 07:30', or the day alone where the source gives no time (ADR 0105)."""
    return a['start_local'][:10 if a.get('day_only') else 16]


def activity_row(r):
    """One session for activities.csv (runs.ACTIVITY_COLUMNS)."""
    a = r['a']
    return [a['uid'], started(a), a.get('name') or '', r['type'], r['group'], round(r['hours'], 3),
            round(load.moving_seconds(a) / 3600, 3) if a.get('moving_s') else '', round(r['km'], 2), round(a.get('elev_gain_m') or 0),
            round(r['tss'], 1), r['method'], _plain(r['np']), _plain(a.get('avg_power_w')), _plain(r['hr']),
            round(r['if_'], 2) if r['if_'] else '', 'true' if a.get('race') else '',
            '+'.join([a['source']] + sorted({u.split(':', 1)[0] for u in a.get('merged_from', [])})),
            ' '.join([a['uid']] + sorted(a.get('merged_from', []))), ' '.join(a.get('_corrected') or []),
            ' '.join(a.get('recorded') or []), a.get('device') or '', a.get('power_meter') or '', *session_fields(a)]


def session_fields(a):
    """The rest of what an activity stores: runs.SESSION_FIELDS, then its best powers (SESSION_PEAKS)."""
    return [*(_plain(a.get(k)) for k in SESSION_FIELDS),
            *(_plain((a.get('mean_max_power') or {}).get(k)) for k in SESSION_PEAKS.values())]


def scored_with(counts):
    """'FTP: 19 from a source, 11 back-filled; ...' from metrics.thresholds.scored_with."""
    word = {'config': 'from config.json', 'source': 'from a source', 'estimate': 'estimated', 'backfill': 'back-filled'}
    parts = [f"{thr.LABELS.get(k, k)}: " + ', '.join(f'{n} {word[b]}' for b, n in v.items()) for k, v in counts.items() if v]
    return '; '.join(parts) or 'no session needed them'


SPORT_NAMES = {'bike': 'cycling', 'run': 'running', 'swim': 'swimming', 'low': 'light activity', 'other': 'other'}
EF_NAMES = {'bike': 'rides', 'run': 'runs'}


def hours_by_sport(h):
    """{'bike': 20.1, 'run': 3.0} -> 'cycling 20.1 h, running 3.0 h'."""
    return ', '.join(f'{SPORT_NAMES[g]} {v} h' for g, v in h.items())


def sports_line(sports):
    """metrics.sports -> 'cycling 85%, running 12%, light activity 3%'."""
    return ', '.join(f"{SPORT_NAMES[s['group']]} {s['share']:.0%}" for s in sports) or 'none'


def races_summary(res):
    """## Races: upcoming ones, the last few, and sessions tagged as races that events.csv doesn't have."""
    races = [e for e in res.events if e['type'] == 'race']
    sugg = res.race_suggestions
    if not races and not sugg and not res.link_problems:
        return []
    pri = lambda e: f" ({e['priority']})" if e['priority'] else ''
    up = sorted((e for e in races if to_come(e)), key=lambda e: e['start'])
    past = sorted((e for e in races if e['days_to_go'] <= 0), key=lambda e: e['start'], reverse=True)[:5]
    lines = ['## Races', '']
    lines += [f"- **{e['start']}** {e['name']}{pri(e)}: in {e['days_to_go']} days"
              + (f", target {e['target']}" if e['target'] else '') for e in up]
    lines += [f"- {e['start']} {e['name']}{pri(e)}: " + ', '.join(x for x in (
        e['result'] or (e['status'].upper() if e['status'] in ('dnf', 'dns') else ''),
        f"{e['act_hours']} h, {round(e['act_km'])} km, {e['act_tss']} TSS" if e.get('act_n')
        else '' if e['status'] == 'dns' else 'no matching session',
        f"CTL {e['ctl_before']} / TSB {e['tsb_before']} going in" if e.get('ctl_before') is not None else '') if x)
        for e in past]
    if sugg:
        lines.append("- Tagged as a race at the source but not in events.csv: "
                     + ', '.join(f"{s['date']} {s['name'] or s['sport']}" for s in sugg[-5:])
                     + (f" (and {len(sugg) - 5} more)" if len(sugg) > 5 else ''))
    lines += [f'- Not used: {x}' for x in res.link_problems]
    return lines + ['']


def corrections_summary(res):
    """## Corrections: how many sessions the athlete corrected, and corrections that couldn't be used (ADR 0036)."""
    c = res.corrections or {}
    if not (c.get('applied') or c.get('problems') or c.get('redundant')):
        return []
    lines = ['## Corrections', '', f"- {c.get('applied', 0)} session(s) corrected in activity_corrections.csv"]
    lines += [f'- Not used: {x}' for x in c.get('problems') or []]
    lines += [f"- {x['uid']}: the source now says the same {' and '.join(x['fields'])}; the correction can go "
              f"(tl activities uncorrect {x['uid']})" for x in c.get('redundant') or []]
    return lines + ['']


def write_summary(res, cfg, out):
    m, as_of, rows, hrv, rhr, sleep, th, pc = res.metrics, res.as_of, res.rows, res.hrv, res.rhr, res.sleep, res.th, res.pc
    used_from = ', '.join(thr.LABELS.get(k, k) + ': ' + str(v) for k, v in th.sources.items())
    sport_th = ', '.join(f"{thr.LABELS[f]} {thr.fmt(f, th.values[f])}" for f in thr.FIELDS
                         if f not in ('ftp_w', 'lthr', 'resting_hr') and th.values.get(f))
    goal, bw = cfg['goal'], cfg['baseline_window']
    tc, aside = m['tss_method_counts'], m.get('source_tss_set_aside')
    twice = m.get('same_source_recordings')
    lines = [f"# Fitness snapshot: {as_of:%d %b %Y}", '',
             f"Auto-generated by `tl analyse` (analysis v{ANALYSIS_VERSION}). Narrative commentary, if any, is in a separate .md in this folder.", '',
             '## Data coverage', '',
             f"- **Activities:** {len(res.acts)} summaries, {min(r['date'] for r in rows)} – {m['last_session']} "
             f"(TSS from the source {tc['power']}, from NP and FTP {tc['np']}, from pace {tc['pace']}, from HR {tc['hr']}, "
             f"flat-rate estimate {tc['est']}{', your own TSS ' + str(tc['manual']) if tc.get('manual') else ''}"
             f"{', your RPE ' + str(tc['rpe']) if tc.get('rpe') else ''}).",
             *([f"- **Recorded on two devices:** {twice['left_out']} recording(s) left out, as another from the same source covers "
                "the same time" + (f", {twice['speed_sensor']} of them only recognised as a speed sensor's own copy (speed and distance, "
                                    "its clock off)" if twice.get('speed_sensor') else '')
                + (f"; {len(twice['doubtful'])} pair(s) overlap too little to tell and both count: "
                                   + ', '.join(' + '.join(x['uids']) for x in twice['doubtful'][-5:]) if twice['doubtful'] else '')
                + '.'] if twice else []),
             *([f"- **Two power meters:** {x['text']} Last {x['last']}, {x['sessions']} session(s) recorded on both."
                for x in (m.get('power_meters') or {}).get('summary', [])]),
             *([f"- **Source TSS not used:** {aside['sessions']} session(s), {aside['first']} – {aside['last']}: the source's FTP was "
                "off from yours (by over 3% from one you set, or a third from one estimated), so they are scored from NP "
                "and your FTP."] if aside else []),
             f"- **Overnight HRV and baseline band:** {len(hrv)} nights, {hrv[0][0] if hrv else '-'} – {hrv[-1][0] if hrv else '-'}.",
             f"- **Daily resting HR:** {len(rhr)} days, {rhr[0][0] if rhr else '-'} – {rhr[-1][0] if rhr else '-'}.",
             f"- **Nightly sleep (summary: score, duration, stages, timing):** {len(sleep)} nights, "
             f"{sleep[0]['date'] if sleep else '-'} – {sleep[-1]['date'] if sleep else '-'}.",
             *([f"- **Weigh-ins:** {len(res.weight)} days, {res.weight[0][0]} – {res.weight[-1][0]}."] if res.weight else []),
             f"- **Thresholds:** each session is scored with its sport's thresholds in force on its day "
             f"({scored_with(m['thresholds']['scored_with'])}).",
             *[f"- **{thr.LABELS[f]} estimated:** {c['estimate']} ({c['estimate_rule']}{', ' + thr.behind_text(c) if thr.behind_text(c) else ''})"
               + (f"; the source says {c['source_value']} ({c['source']})" if c['source_value'] else '')
               + ('' if th.sources.get(f) == 'estimate' else
                  '; shown for comparison, not used' if not c.get('in_use') else '; not in use (a config value applies)')
               + (f'; {thr.check_text(c)}' if thr.check_text(c) else '') + '.'
               for f, c in (m['thresholds'].get('compared') or {}).items() if c['estimate'] is not None],
             *[f'- **{thr.LABELS[f]} check:** {thr.high_text(f, h)}.'
               for f, h in (m['thresholds'].get('likely_high') or {}).items()],
             *bench_lines(m.get('benchmarks') or []),
             '- **Not included:** minute-by-minute sleep stages, all-day stress and SpO2, and a platform\'s own readiness or status scores. See docs/RUNBOOK.md → Foreword.', '',
             '## Headline numbers', '',
             '| Metric | Value |', '|---|---|',
             f"| CTL / ATL / TSB | {m['now']['ctl']} / {m['now']['atl']} / {m['now']['tsb']} |",
             f"| Goal CTL ({goal['name']}) | {goal['ctl']} (gap {m['gap_to_goal_ctl']}) |",
             f"| Baseline: {bw['name']} | avg CTL {m['baseline']['avg_ctl']}, {m['baseline']['weekly_hours']} h/wk, "
             f"{m['baseline']['weekly_tss']} TSS/wk, EF {ef_baseline_text(m['ef']['bike'])} |",
             f"| Last 28 days | {m['last_28d']['sessions']} sessions, {m['last_28d']['hours']} h, {m['last_28d']['tss']} TSS"
             f"{' (' + hours_by_sport(m['last_28d']['hours_by_sport']) + ')' if len(m['last_28d']['hours_by_sport']) > 1 else ''} |",
             f"| Your sports, last {SPORTS_WINDOW_DAYS} days | {sports_line(m['sports'])} |"]
    lines += zone_lines(m.get('zones'))
    lines += ef_lines(res)
    lines += [
             f"| Resting HR, 7-day avg | {m['rhr']['last_7d_avg'] if rhr else '-'} bpm (baseline window {m['rhr']['baseline_avg'] if rhr else '-'}, last 365 d {m['rhr']['last_365d_avg'] if rhr else '-'}) |",
             f"| Sleep, 7-day avg | {m['sleep']['last_7d_hours'] if sleep else '-'} h, score {m['sleep']['last_7d_score'] if sleep else '-'} (baseline window {m['sleep']['baseline_hours'] if sleep else '-'} h, score {m['sleep']['baseline_score'] if sleep else '-'}) |",
             f"| HRV 7-day avg | {m['hrv_latest']['weekly_avg'] if hrv else '-'} ms (baseline {m['hrv_latest']['baseline'] if hrv else '-'}) |",
             *weight_lines(m.get('weight')),
             f"| Thresholds used | FTP {f'{th.ftp} W' if th.ftp else 'none'}, LTHR {th.lthr}, RHR {th.rhr}"
             f"{', ' + sport_th if sport_th else ''} on {as_of} ({used_from}) |",
             '']
    lines += races_summary(res)
    lines += corrections_summary(res)
    for g, pcs in pc.items():
        name = 'Power' if g == 'bike' else SPORT_NAMES[g].capitalize() + ' power'
        lines += [f"## {name} curve (best W)", '', '| Window | ' + ' | '.join(LBL[s] for s in DUR) + ' |',
                  '|---' * (len(DUR) + 1) + '|']
        lines += [f"| {k} | " + ' | '.join(str(pcs[k][s] or '-') for s in DUR) + ' |' for k in pcs] + ['']
    lines += ['The charts are in dashboard.html.']
    files.write_text(os.path.join(out, 'summary.md'), '\n'.join(lines) + '\n')


def write_provenance(res, cfg, out, prov):
    """prov: config_sha256, master_activities_sha256, extracts_in_master (from the store and config owners), and
    back_dated: made for a day already past (tl analyse --as-of), so it doesn't become the current run."""
    files.write_json(os.path.join(out, 'run_meta.json'), dict(
        run_folder=os.path.basename(out), as_of=str(res.as_of), run_at=clock.now().isoformat(timespec='seconds'),
        run_at_utc=clock.utc_now().isoformat(timespec='seconds'), back_dated=prov.get('back_dated', False),
        analysis_version=ANALYSIS_VERSION, run_format=RUN_FORMAT, code_sha256=code_sha256(),
        config_sha256=prov['config_sha256'], config=cfg,
        master_activities_sha256=prov['master_activities_sha256'], extracts_in_master=prov['extracts_in_master'],
        activities_used=len(res.acts), activities_in_master=res.n_master, cross_source_merges=len(res.merges),   # each is in activities.csv: source_ids
        same_source_recordings=res.doubles,
        tss_method=TSS_METHOD, fallback_tss_per_hour=load.FALLBACK_TSS_PER_H,
    ))
