// efficiency as measured, or with what heat cost taken out (ADR 0089): offered where the athlete's own sessions show a cost
let efCool = false;
const heatOf = (g) => ((DATA.ef_info || {})[g] || {}).heat || null;
const efHeatButtons = document.querySelectorAll('#ef-heat button');
efHeatButtons.forEach((b) => b.addEventListener('click', () => { efCool = b.dataset.cool === '1'; renderEF(); }));
const heatCost = (heat, c) => 100 * (1 - Math.exp(-heat.pct_per_c / 100 * Math.max(0, c - heat.from_c)));   // % of efficiency lost at c degrees
function heatText(heat, g) {
  const cost = heatCost(heat, 28), temp = (c) => (g === 'run' ? `${c} °C on your watch` : `${c} °C on your bike computer`);
  return ` Heat: above ${temp(heat.from_c)}, each degree costs you about ${fmtN(heat.pct_per_c, 1)}% (give or take ${fmtN(2 * heat.error, 1)}), so at 28 °C about ${fmtN(cost)}%. Measured from ${heat.hot} of your warm sessions against those around them.`;
}
function renderEF() {
  const g = sportSwitch($('#ef-sports'), 'ef', CAPS.ef_sports || ['bike'], renderEF);
  const [desc, what, detail] = EF_TEXT[g] || EF_TEXT.bike, info = (DATA.ef_info || {})[g] || {}, base = info.baseline_median;
  const heat = heatOf(g), cool = efCool && !!heat, V = cool ? 5 : 1;   // V: the value shown, in a row of ef
  $('#ef-heat').hidden = !heat; efHeatButtons.forEach((b) => b.setAttribute('aria-pressed', String((b.dataset.cool === '1') === cool)));
  $('#ef-desc').textContent = desc + (heat ? heatText(heat, g) : '');
  const x0 = lo(), x1 = AS_OF, recent = AS_OF - 27 * DAY;
  const sel = ef.filter((r) => r[0] >= x0 && r[2] === g);
  const B = css('--s1'), O = css('--s2');
  // rides split by setting, each with its own baseline (ADR 0039); runs and older analyses: one series
  const split = info.by_setting && sel.some((r) => r[3] === 'indoor') ? ['outdoor', 'indoor'].filter((s) => info.by_setting[s] && sel.some((r) => r[3] === s)) : [];
  const only = !split.length && info.by_setting ? info.by_setting.outdoor : null;
  const parts = split.length ? split.map((s) => ({ name: s === 'indoor' ? 'Indoor' : 'Outdoor', color: s === 'indoor' ? css('--s3') : B, hot: s === 'indoor' ? css('--s3') : B, rows: sel.filter((r) => r[3] === s), base: info.by_setting[s].baseline_median, n: info.by_setting[s].baseline_sessions }))
    : [{ name: what, color: B, hot: O, rows: sel, base: only ? only.baseline_median : base }];
  if (cool) for (const p of parts) if (p.name !== 'Indoor') p.base = heat.baseline_median;
  const baseLabel = (p) => `${DATA.baseline_window.name} median ${split.length ? p.name.toLowerCase() + ' ' : ''}${p.base}${p.n ? ` (${p.n} ride${p.n === 1 ? '' : 's'})` : ''}`;
  if (split.length) $('#ef-desc').textContent += ` Indoor and outdoor rides have their own baselines: compare each with its own. Larger dots: last 28 days.`;
  legend($('#ef-legend'), [...parts.map((p) => [p.name, p.color, 'dotk']), ...(split.length ? [] : [['Last 28 days', O, 'dotk']]),
    ...parts.filter((p) => p.base != null).map((p) => [baseLabel(p), split.length ? p.color : css('--ink2'), 'dash'])]);
  if (!sel.length) { $('#ef').textContent = `No qualifying ${what.toLowerCase().replace('steady ', '')}s in this range.`; return; }
  const v = sel.map((r) => r[V]).concat(parts.map((p) => p.base).filter((x) => x != null));
  const yr = [Math.floor(Math.min(...v) * 10) / 10 - 0.05, Math.ceil(Math.max(...v) * 10) / 10 + 0.05];
  timeChart($('#ef'), { x0, x1, panels: [{ height: 190, y: yr, fmt: (x) => x.toFixed(yr[1] - yr[0] < 0.5 ? 2 : 1), layers: parts.flatMap((p) => [
      p.base != null ? { type: 'hline', y: p.base, color: split.length ? p.color : css('--ink2') } : { type: 'none' },
      { type: 'dots', values: p.rows.filter((r) => r[0] < recent).map((r) => [r[0], r[V]]), color: p.color, r: 3.5, alpha: 0.75 },
      { type: 'dots', values: p.rows.filter((r) => r[0] >= recent).map((r) => [r[0], r[V]]), color: p.hot, r: 5, ring: true } ]) }],
    tooltip: (ms) => { // nearest session within 10 days
      let best = null; for (const r of sel) if (!best || Math.abs(r[0] - ms) < Math.abs(best[0] - ms)) best = r;
      if (!best || Math.abs(best[0] - ms) > 10 * DAY) return null;
      const act = LOG.find((a) => a.group === g && a.start.slice(0, 10) === new Date(best[0]).toISOString().slice(0, 10));
      return { x: best[0], title: fmtD(best[0], { weekday: 'short', day: 'numeric', month: 'short', year: 'numeric' }), rows: [
        { value: best[V].toFixed(2), label: `EF${cool ? ' in the cool' : ''}${split.length ? ' ' + best[3] : ''} (${info.unit || 'W per bpm'})`, color: split.length ? (best[3] === 'indoor' ? css('--s3') : B) : best[0] >= recent ? O : B },
        ...(best[4] == null ? [] : [{ value: `${fmtN(best[4])} °C`, label: heat && best[4] > heat.from_c ? (cool ? `${best[1].toFixed(2)} as measured` : `${best[5].toFixed(2)} in the cool`) : 'temperature' }]),
        ...(act ? [{ value: detail(act), label: act.name }] : [])] }; } });
}
function renderPC() {
  const g = sportSwitch($('#pc-sports'), 'pc', CAPS.power_sports || ['bike'], renderPC);
  const curves = DATA.power_curve.filter((s) => (s.sport || 'bike') === g);
  $('#pc-desc').textContent = g === 'run' ? 'Best average running power by window (log scale). Running power is on its own scale: compare it only with other runs from the same watch or pod.' : 'Best average power by window (log scale).';
  const host = $('#pc'); host.replaceChildren();
  const labs = ['5s', '1min', '5min', '20min', '60min'];
  const palette = ['--neutral', '--s1', '--s2', '--s3', '--s1-light', '--neg', '--ink2'].map(css);
  const series = [], cols = [];   // identical windows are merged so one line never hides another
  curves.forEach((s, i) => {
    const same = series.find((q) => JSON.stringify(q.values) === JSON.stringify(s.values));
    if (same) same.name += ' = ' + s.name; else { series.push({ name: s.name, values: s.values }); cols.push(palette[i % palette.length]); }
  });
  legend($('#pc-legend'), series.map((s, i) => [s.name, cols[i] ?? css('--ink2'), '', 's' + i]), $('#pc'));
  const W = Math.max(240, host.clientWidth), H = 220, ML = 40, MR = 16, MT = 10, MB = 22;
  const svg = el('svg', { width: W, height: H, viewBox: `0 0 ${W} ${H}` }, host);
  const vals = series.flatMap((s) => s.values).filter(Boolean);
  const y0 = Math.log(Math.min(...vals) * 0.85), y1 = Math.log(Math.max(...vals) * 1.1);
  const y = (v) => lin(y0, y1, H - MB, MT)(Math.log(v));
  const x = (i) => ML + 14 + i * (W - ML - MR - 28) / (labs.length - 1);
  for (const v of [25, 50, 75, 100, 150, 200, 300, 400, 600, 800, 1000].filter((v) => Math.log(v) > y0 && Math.log(v) < y1)) {
    el('line', { x1: ML, x2: W - MR, y1: y(v), y2: y(v), stroke: css('--grid') }, svg);
    el('text', { x: ML - 6, y: y(v) + 4, 'text-anchor': 'end' }, svg).textContent = v;
  }
  el('line', { x1: ML, x2: W - MR, y1: H - MB, y2: H - MB, stroke: css('--axis') }, svg);
  labs.forEach((l, i) => { el('text', { x: x(i), y: H - 6, 'text-anchor': 'middle' }, svg).textContent = l; });
  series.forEach((s, si) => {
    const pts = s.values.map((v, i) => v ? [x(i), y(v)] : null).filter(Boolean), g = el('g', { 'data-k': 's' + si }, svg);
    el('path', { d: pts.map((p, i) => (i ? 'L' : 'M') + p[0] + ',' + p[1]).join(''), fill: 'none', stroke: cols[si], 'stroke-width': 2 }, g);
    pts.forEach((p) => el('circle', { cx: p[0], cy: p[1], r: 4, fill: cols[si], stroke: css('--surface'), 'stroke-width': 1.5 }, g));
  });
  applyFocus(host);
  const cross = el('line', { y1: MT, y2: H - MB, stroke: css('--ink2'), opacity: 0 }, svg);
  const hit = el('rect', { x: ML, y: 0, width: W - ML - MR, height: H, fill: 'transparent' }, svg);
  chartPointer(hit, (ev) => {
    const r = svg.getBoundingClientRect(), px = ev.clientX - r.left;
    let i = 0; labs.forEach((_, k) => { if (Math.abs(x(k) - px) < Math.abs(x(i) - px)) i = k; });
    cross.setAttribute('x1', x(i)); cross.setAttribute('x2', x(i)); cross.setAttribute('opacity', 0.6);
    showTip(ev, 'Best ' + labs[i] + ' power', series.map((s, si) => ({ value: s.values[i] ? s.values[i] + ' W' : '–', label: s.name, color: cols[si], k: 's' + si })), focus[host.id]);
  }, () => { hideTip(); cross.setAttribute('opacity', 0); });
  table($('#pc-table'), ['Window', ...labs], curves.map((s) => [s.name, ...s.values.map((v) => v ? String(v) : '–')]), [1, 2, 3, 4, 5]);
}
