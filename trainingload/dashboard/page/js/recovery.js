function renderHRV() {
  const x0 = Math.max(lo(), hrv.length ? hrv[0][0] : lo()), x1 = AS_OF;
  const sel = hrv.filter((r) => r[0] >= x0);
  const B = css('--s1'), band = css('--s3');
  legend($('#hrv-legend'), [['Nightly', css('--neutral'), 'dotk'], ['7-day average', B], ...(CAPS.hrv_band ? [['Baseline band', band, 'box']] : [])]);
  if (!sel.length) { $('#hrv').textContent = 'No HRV data in this range.'; return; }
  const vals = sel.flatMap((r) => [r[1], r[2], r[3], r[4]]).filter((v) => v != null);
  timeChart($('#hrv'), { x0, x1, panels: [{ height: 190, y: [Math.floor(Math.min(...vals) / 5) * 5 - 5, Math.ceil(Math.max(...vals) / 5) * 5 + 5], layers: [
      { type: 'band', values: sel.map((r) => [r[0], r[3], r[4]]), color: band, alpha: 0.18 },
      { type: 'dots', values: sel.map((r) => [r[0], r[1]]), color: css('--neutral'), r: 2.5 },
      { type: 'line', values: sel.map((r) => [r[0], r[2]]), color: B, width: 2.2 } ] }],
    tooltip: (ms) => { const r = hIdx.get(ms); if (!r) return null; return { title: fmtD(ms, { weekday: 'short', day: 'numeric', month: 'short', year: 'numeric' }), rows: [
      { value: fmtN(r[2]) + ' ms', label: '7-day average', color: B }, { value: fmtN(r[1]) + ' ms', label: 'last night' }, { value: `${fmtN(r[3])}–${fmtN(r[4])}`, label: 'baseline band' }] }; } });
}
function renderRHR() {
  const x0 = Math.max(lo(), rhr.length ? rhr[0][0] : lo()), x1 = AS_OF;
  const sel = rhr.filter((r) => r[0] >= x0), sel7 = rhr7.filter((r) => r[0] >= x0);
  const B = css('--s1');
  legend($('#rhr-legend'), [['Daily', css('--neutral'), 'dotk'], ['7-day average', B], ...(DATA.rhr_baseline != null ? [[`${DATA.baseline_window.name} avg ${fmtN(DATA.rhr_baseline, 1)}`, css('--ink2'), 'dash']] : [])]);
  if (!sel.length) { $('#rhr').textContent = 'No resting HR data in this range.'; return; }
  const v = sel.map((r) => r[1]);
  timeChart($('#rhr'), { x0, x1, panels: [{ height: 190, y: [Math.floor(Math.min(...v, DATA.rhr_baseline ?? 99) / 5) * 5 - 2, Math.ceil(Math.max(...v, DATA.rhr_baseline ?? 0) / 5) * 5 + 2], fmt: (x) => x, layers: [
      DATA.rhr_baseline ? { type: 'hline', y: DATA.rhr_baseline, color: css('--ink2') } : { type: 'none' },
      { type: 'dots', values: sel, color: css('--neutral'), r: 2.3 },
      { type: 'line', values: sel7, color: B, width: 2.2 } ] }],
    tooltip: (ms) => { const r = rIdx.get(ms); if (!r) return null; return { title: fmtD(ms, { weekday: 'short', day: 'numeric', month: 'short', year: 'numeric' }), rows: [
      { value: fmtN(r[1], 1) + ' bpm', label: '7-day average', color: B }, { value: fmtN(r[0]) + ' bpm', label: 'that day' },
      ...(DATA.rhr_baseline ? [{ value: (r[1] - DATA.rhr_baseline > 0 ? '+' : '') + fmtN(r[1] - DATA.rhr_baseline, 1), label: 'vs baseline' }] : [])] }; } });
}
function renderWeight() {
  const x0 = lo(), x1 = AS_OF, B = css('--s1');
  const sel = wt.filter((r) => r[0] >= x0), sel28 = wt28.filter((r) => r[0] >= x0);
  legend($('#weight-legend'), [['Weigh-in', css('--neutral'), 'dotk'], ['28-day average', B]]);
  if (!sel.length) {
    const last = wt[wt.length - 1];
    $('#weight').textContent = `No weigh-ins in this range. The last: ${fmtN(last[1], 1)} kg on ${fmtD(last[0], { day: 'numeric', month: 'short', year: 'numeric' })}.`;
    return;
  }
  const v = sel.map((r) => r[1]);
  timeChart($('#weight'), { x0, x1, panels: [{ height: 190, y: [Math.floor(Math.min(...v)) - 1, Math.ceil(Math.max(...v)) + 1], fmt: (x) => x, layers: [
      { type: 'dots', values: sel, color: css('--neutral'), r: 2.8 },
      { type: 'line', values: sel28.map((r) => [r[0], r[1]]), color: B, width: 2.2 } ] }],
    tooltip: (ms) => { const r = wIdx.get(ms); if (!r) return null; return { title: fmtD(ms, { weekday: 'short', day: 'numeric', month: 'short', year: 'numeric' }), rows: [
      { value: fmtN(r[0], 1) + ' kg', label: 'weigh-in' },
      { value: fmtN(r[1], 1) + ' kg', label: `28-day average (${r[2]} weigh-in${r[2] > 1 ? 's' : ''})`, color: B }] }; } });
}
// ---------------- sleep
const hm = (min) => { if (min == null) return '–'; const m = Math.round(min); return `${Math.floor(m / 60)}h ${String(m % 60).padStart(2, '0')}m`; };   // rounded first: never 7h 60m
const sleepRows = (DATA.sleep || []).map((r) => ({ t: t(r[0]), score: r[1], total: r[2], deep: r[3], light: r[4], rem: r[5], awake: r[6], need: r[7],
  bed: r[8], wake: r[9], hr: r[10], resp: r[11], bb: r[12], quality: r[13] }));
const slIdx = new Map(sleepRows.map((r) => [r.t, r]));
const sl7 = sleepRows.map((r) => { const w = sleepRows.filter((q) => q.t > r.t - 7 * DAY && q.t <= r.t && q.score != null);
  return [r.t, w.length ? w.reduce((s, q) => s + q.score, 0) / w.length : null]; });
const sl7Idx = new Map(sl7);
function renderSleep() {
  const x0 = Math.max(lo(), sleepRows.length ? sleepRows[0].t : lo()), x1 = AS_OF + DAY;
  const sel = sleepRows.filter((r) => r.t >= x0);
  // deep = full blue, light = the same blue at low opacity (one hue, two depths), REM = green, awake = orange
  const D = css('--s1'), L = css('--s1') + '59', R = css('--s3'), A = css('--s2'), B = css('--s1');
  // a night with a total but no stage breakdown is drawn grey (total only). Movement-only pre-2023 nights are excluded upstream
  // (config dashboard_sleep_start); nights with zero REM but deep/light are real staged nights and keep their colours
  const U = css('--neutral') + '80', unstaged = (r) => r.deep == null && r.light == null && r.rem == null;
  legend($('#sl-legend'), [...(CAPS.sleep_stages ? [['Deep', D, 'box', 'deep'], ['REM', R, 'box', 'rem'], ['Light', L, 'box', 'light'], ['Awake', A, 'box', 'awake']] : []),
    ...(sel.some(unstaged) ? [[CAPS.sleep_stages ? 'No stage data' : 'Asleep', U, 'box', 'unst']] : []), ...(CAPS.sleep_need ? [['Sleep need', css('--ink2'), 'dash', 'need']] : [])], $('#sl-stages'));
  const base = DATA.sleep_summary?.baseline_score;
  if (!sel.length) { $('#sl-stages').textContent = $('#sl-score').textContent = 'No sleep data in this range.'; return; }
  const tipFor = (ms) => { const r = slIdx.get(ms); if (!r) return null;
    return { title: `Night ending ${fmtD(ms, { weekday: 'short', day: 'numeric', month: 'short', year: 'numeric' })}`, rows: [
      { value: hm(r.total), label: `asleep · ${r.bed}–${r.wake}` }, { value: fmtN(r.score), label: `score${r.quality ? ' · ' + r.quality.toLowerCase() : ''}`, color: B },
      { value: hm(r.deep), label: 'deep', color: D, k: 'deep' }, { value: hm(r.rem), label: 'REM', color: R, k: 'rem' }, { value: hm(r.light), label: 'light', color: L, k: 'light' },
      { value: hm(r.awake), label: 'awake', color: A, k: 'awake' }, { value: hm(r.need), label: 'need', color: css('--ink2'), dash: true, k: 'need' },
      { value: `${fmtN(r.hr)} bpm · ${fmtN(r.resp, 1)} br/min`, label: 'avg HR · breathing' }] }; };
  // ranges over a year: one bar per Monday-week (average of the nights recorded), so bars stay readable
  const span = (x1 - x0) / DAY, weeklyMode = span > 370, monthly = span > 800;   // > 2 years: one bar per month
  const bucket = (ms) => { if (monthly) { const d = new Date(ms); return Date.UTC(d.getUTCFullYear(), d.getUTCMonth(), 1); } return ms - ((new Date(ms).getUTCDay() + 6) % 7) * DAY; };
  const half = monthly ? 15 : 3.5;
  const avg = (a) => { const v = a.filter((x) => x != null); return v.length ? v.reduce((s, x) => s + x, 0) / v.length : null; };
  let bars = sel;
  if (weeklyMode) {
    const g = new Map();
    for (const r of sel) { const wk = bucket(r.t); if (!g.has(wk)) g.set(wk, []); g.get(wk).push(r); }
    bars = [...g].map(([wk, rs]) => ({ t: wk, n: rs.length, week: true, total: avg(rs.map((r) => r.total)), score: avg(rs.map((r) => r.score)),
      ...(() => { const st = rs.filter((r) => !unstaged(r)), k = st.length / rs.length;   // stage averages over all nights, legacy nights count as total only
        return { deep: k ? avg(st.map((r) => r.deep)) * k : 0, rem: k ? avg(st.map((r) => r.rem)) * k : 0, light: k ? avg(st.map((r) => r.light)) * k : 0 }; })(),
      awake: avg(rs.map((r) => r.awake)),
      need: avg(rs.map((r) => r.need)), unst: avg(rs.map((r) => unstaged(r) ? r.total : 0)) }));
  }
  const bIdx = new Map(bars.map((b) => [b.t, b]));
  const weekTip = (ms) => { const b = bIdx.get(bucket(ms)); if (!b) return null;
    return { x: b.t + half * DAY, title: `${monthly ? fmtD(b.t, { month: 'long', year: 'numeric' }) : 'Week of ' + fmtD(b.t, { day: 'numeric', month: 'short', year: 'numeric' })} · ${b.n} night${b.n > 1 ? 's' : ''} recorded (averages)`, rows: [
      { value: hm(b.total), label: 'asleep' }, { value: fmtN(b.score), label: 'score', color: B },
      { value: hm(b.deep), label: 'deep', color: D, k: 'deep' }, { value: hm(b.rem), label: 'REM', color: R, k: 'rem' }, { value: hm(b.light), label: 'light', color: L, k: 'light' },
      { value: hm(b.awake), label: 'awake', color: A, k: 'awake' }, ...(b.unst ? [{ value: hm(b.unst), label: 'no stage data', color: U, k: 'unst' }] : []),
      { value: hm(b.need), label: 'need', color: css('--ink2'), dash: true, k: 'need' }] }; };
  const CAP = 12;   // hours; a few nights log 14-15 h (watch left on overnight off-wrist). Taller bars are clipped; hover for values
  const yMax = Math.min(CAP, Math.ceil(Math.max(9, ...bars.map((r) => ((r.total || 0) + (r.awake || 0)) / 60), ...bars.map((r) => (r.need || 0) / 60)) + 0.5));
  const stackVals = bars.map((r) => { const legacy = !r.week && unstaged(r);
    const v = legacy ? [0, 0, 0, (r.awake || 0) / 60, r.total / 60] : [r.deep / 60, r.rem / 60, r.light / 60, (r.awake || 0) / 60, (r.week ? r.unst : 0) / 60];
    let acc = 0; return [r.t, v.map((x) => { const room = Math.max(0, yMax - acc); const c = Math.min(x || 0, room); acc += c; return c; })]; });
  timeChart($('#sl-stages'), { x0, x1, panels: [{ height: 190, y: [0, yMax], fmt: (v) => v + 'h', ticks: [0, 2, 4, 6, 8, 10, 12].filter((v) => v <= yMax), layers: [
      { type: 'stack', values: stackVals, colors: [D, R, L, A, U], keys: ['deep', 'rem', 'light', 'awake', 'unst'], widthDays: weeklyMode ? (monthly ? 28 : 6) : 0.8 },
      { type: 'line', values: bars.filter((r) => r.need).map((r) => [r.t + DAY * (weeklyMode ? half : 0.4), r.need / 60]), color: css('--ink2'), width: 1.2, dash: true, key: 'need' } ] }],
    tooltip: weeklyMode ? weekTip : tipFor });
  $('#sl-stages').previousElementSibling.previousElementSibling.textContent = weeklyMode
    ? `${monthly ? 'Monthly' : 'Weekly'} averages of the nights recorded (ranges over ${monthly ? 'two years' : 'a year'}). Grey is nights with no stage data.`
      + ' Deep, REM and light sleep, with time awake on top.' + NEED_TXT
    : 'Time asleep each night split into deep, REM and light sleep, with time awake on top.' + NEED_TXT;
  const sc = sel.filter((r) => r.score != null), v = sc.map((r) => r.score);
  if (!sc.length) { $('#sl-score').textContent = 'No sleep scores in this range.'; return; }
  const scoreLine = weeklyMode ? bars.filter((b) => b.score != null).map((b) => [b.t + half * DAY, b.score]) : sl7.filter((r) => r[0] >= x0 && r[1] != null);
  legend($('#ss-legend'), [...(weeklyMode ? [] : [['Nightly', css('--neutral'), 'dotk']]), [weeklyMode ? (monthly ? 'Monthly average' : 'Weekly average') : '7-day average', B],
    ...(base ? [[`${DATA.baseline_window.name} avg ${fmtN(base)}`, css('--ink2'), 'dash']] : [])]);
  const lo2 = weeklyMode ? Math.min(...scoreLine.map((p) => p[1]), base ?? 100) : Math.min(...v, base ?? 100);
  timeChart($('#sl-score'), { x0, x1, panels: [{ height: 190, y: [Math.max(0, Math.floor(lo2 / 10) * 10 - 5), 100], layers: [
      base ? { type: 'hline', y: base, color: css('--ink2') } : { type: 'none' },
      weeklyMode ? { type: 'none' } : { type: 'dots', values: sc.map((r) => [r.t, r.score]), color: css('--neutral'), r: 2.5 },
      { type: 'line', values: scoreLine, color: B, width: weeklyMode ? 1.6 : 2.2 } ] }],
    tooltip: weeklyMode ? weekTip : (ms) => { const r = slIdx.get(ms); if (!r) return null; return { title: `Night ending ${fmtD(ms, { weekday: 'short', day: 'numeric', month: 'short', year: 'numeric' })}`, rows: [
      { value: fmtN(sl7Idx.get(ms)), label: '7-day average', color: B }, { value: fmtN(r.score), label: `that night${r.quality ? ' · ' + r.quality.toLowerCase() : ''}` },
      { value: hm(r.total), label: 'asleep' }, ...(base && sl7Idx.get(ms) != null ? [{ value: (sl7Idx.get(ms) - base > 0 ? '+' : '') + fmtN(sl7Idx.get(ms) - base), label: 'vs baseline' }] : [])] }; } });
  table($('#sl-table'), ['Night ending', 'Score', 'Asleep', 'Deep', 'REM', 'Light', 'Awake', 'Need', 'Bed', 'Wake', 'Avg HR'],
    sel.slice(-30).reverse().map((r) => [fmtD(r.t, { weekday: 'short', day: 'numeric', month: 'short' }), fmtN(r.score), hm(r.total), hm(r.deep), hm(r.rem), hm(r.light), hm(r.awake), hm(r.need), r.bed, r.wake, fmtN(r.hr)]),
    [1, 2, 3, 4, 5, 6, 7, 10]);
}

