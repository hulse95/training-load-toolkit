// ---------------- comparing devices' recordings of one ride (ADR 0055): charts and tables from a compare result.
// Self-contained (its own element helper and colours), so the same code draws the dashboard's view under tl serve
// and the page tl fit compare --report writes. fcView(result) returns the nodes; nothing here asks the server.
const FC_COLOURS = ['#2a6fdb', '#d9480f', '#2b8a3e', '#9c36b5'];
const FC_NAMES = { power: 'Power', heart_rate: 'Heart rate', cadence: 'Cadence', speed: 'Speed', altitude: 'Altitude', temperature: 'Temperature' };
const FC_SMOOTH = [1, 3, 10, 30];
const fcH = (tag, props = {}, ...kids) => { const e = document.createElement(tag); Object.assign(e, props); for (const k of kids) if (k != null) e.append(k); return e; };
const fcS = (tag, attrs = {}) => { const e = document.createElementNS('http://www.w3.org/2000/svg', tag); for (const [k, v] of Object.entries(attrs)) e.setAttribute(k, v); return e; };
const fcClock = (s) => { s = Math.max(0, Math.round(s)); return `${Math.floor(s / 3600)}:${String(Math.floor(s / 60) % 60).padStart(2, '0')}:${String(s % 60).padStart(2, '0')}`; };
const fcNum = (v, nd = 0) => v == null ? '–' : Number(v).toLocaleString('en-GB', { minimumFractionDigits: nd, maximumFractionDigits: nd });
const fcPct = (v) => v == null ? '–' : `${v > 0 ? '+' : ''}${v.toFixed(1)}%`;

function fcSmooth(vals, n) {
  if (n <= 1) return vals;
  const out = new Array(vals.length).fill(null);
  let sum = 0, cnt = 0;
  for (let i = 0; i < vals.length; i++) {
    if (vals[i] != null) { sum += vals[i]; cnt++; }
    const j = i - n;
    if (j >= 0 && vals[j] != null) { sum -= vals[j]; cnt--; }
    out[i] = cnt && vals[i] != null ? sum / cnt : null;
  }
  return out;
}

function fcInView(r, ch, lo, hi) {
  // average and max per device, and against the reference, over the points in view (the chart's own resolution)
  const S = r.chart.series[ch], names = Object.keys(S), ref = S[names[0]];
  return names.map((d) => {
    const v = S[d].slice(lo, hi + 1).filter((x) => x != null);
    const both = []; for (let i = lo; i <= hi; i++) if (ref[i] != null && S[d][i] != null) both.push([ref[i], S[d][i]]);
    const ma = both.reduce((a, p) => a + p[0], 0) / (both.length || 1), mb = both.reduce((a, p) => a + p[1], 0) / (both.length || 1);
    return { device: d, avg: v.length ? v.reduce((a, b) => a + b, 0) / v.length : null, max: v.length ? Math.max(...v) : null,
      pct: d !== names[0] && both.length && ma ? (mb / ma - 1) * 100 : null };
  });
}

function fcView(r) {
  const step = r.chart.step_s, start = r.chart.start_s, chans = r.channels.filter((c) => r.chart.series[c.channel]);
  const n = chans.length ? Object.values(r.chart.series[chans[0].channel])[0].length : 0;
  const colour = {}; r.files.forEach((f, i) => { colour[f.device] = FC_COLOURS[i % FC_COLOURS.length]; });
  const state = { lo: 0, hi: n - 1, smooth: 3 };
  const head = fcH('div', { className: 'fc-head' });
  const files = fcH('ul', { className: 'fc-files' }, ...r.files.map((f) => fcH('li', {},
    fcH('span', { className: 'fc-key', style: `background:${colour[f.device]}` }), `${f.device}: ${f.name}`,
    fcH('span', { className: 'fc-muted', textContent: f.aligned_by === 'reference' ? ' · the reference'
      : ` · ${f.offset_s > 0 ? '+' : ''}${f.offset_s} s, ${f.aligned_by === 'given' ? 'as given' : f.shared ? `lined up by the same ${(FC_NAMES[f.shared.channel] || f.shared.channel).toLowerCase()} sensor` : `lined up by ${(FC_NAMES[f.aligned_by] || f.aligned_by).toLowerCase()} (r ${f.correlation})`}` }))));
  const notes = (r.notes || []).length ? fcH('ul', { className: 'fc-notes' }, ...r.notes.map((t) => fcH('li', { textContent: t }))) : '';
  const smooth = fcH('select', {}, ...FC_SMOOTH.map((s) => fcH('option', { value: s, textContent: s === 1 ? 'none' : `${s} s`, selected: s === state.smooth })));
  const reset = fcH('button', { type: 'button', className: 'btn', textContent: 'Show it all', hidden: true });
  const tools = fcH('div', { className: 'fc-tools' }, fcH('label', {}, 'Smoothing ', smooth), reset,
    fcH('span', { className: 'fc-muted', textContent: 'Drag across a chart to zoom in: the "In view" table follows.' }));
  const charts = fcH('div', { className: 'fc-charts' }), view = fcH('div', {});
  const W = 1000, H = 170, PAD = 34;
  const draw = () => {
    const span = Math.max(1, state.hi - state.lo), x = (i) => PAD + (i - state.lo) / span * (W - PAD - 4);
    charts.replaceChildren(...chans.map((c) => {
      const S = r.chart.series[c.channel], smoothed = {};
      for (const d in S) smoothed[d] = fcSmooth(S[d], Math.max(1, Math.round(state.smooth / step)));
      const vals = Object.values(smoothed).flatMap((v) => v.slice(state.lo, state.hi + 1)).filter((v) => v != null);
      let lo = Math.min(...vals), hi = Math.max(...vals); if (!(hi > lo)) { hi = lo + 1; }
      const pad = (hi - lo) * 0.05; lo -= pad; hi += pad;
      const y = (v) => 4 + (1 - (v - lo) / (hi - lo)) * (H - 22);
      const svg = fcS('svg', { viewBox: `0 0 ${W} ${H}`, class: 'fc-svg', role: 'img', 'aria-label': `${FC_NAMES[c.channel]} of each device` });
      for (const t of [lo + pad, (lo + hi) / 2, hi - pad]) {
        svg.append(fcS('line', { x1: PAD, x2: W - 4, y1: y(t), y2: y(t), class: 'fc-grid' }));
        const lab = fcS('text', { x: PAD - 4, y: y(t) + 4, class: 'fc-tick', 'text-anchor': 'end' }); lab.textContent = fcNum(t, c.channel === 'speed' ? 1 : 0); svg.append(lab);
      }
      for (const k of [0, 0.25, 0.5, 0.75, 1]) {
        const i = Math.round(state.lo + k * span), lab = fcS('text', { x: x(i), y: H - 4, class: 'fc-tick', 'text-anchor': k === 0 ? 'start' : k === 1 ? 'end' : 'middle' });
        lab.textContent = fcClock(start + i * step); svg.append(lab);
      }
      for (const d in smoothed) {
        let path = '', pen = false;
        for (let i = state.lo; i <= state.hi; i++) {
          const v = smoothed[d][i];
          if (v == null) { pen = false; continue; }
          path += `${pen ? 'L' : 'M'}${x(i).toFixed(1)},${y(v).toFixed(1)}`; pen = true;
        }
        svg.append(fcS('path', { d: path, class: 'fc-line', stroke: colour[d] }));
      }
      const cursor = fcS('line', { y1: 4, y2: H - 18, class: 'fc-cursor', visibility: 'hidden' }), band = fcS('rect', { y: 4, height: H - 22, class: 'fc-band', visibility: 'hidden' });
      svg.append(band, cursor);
      const read = fcH('div', { className: 'fc-read fc-muted', textContent: ' ' });
      const at = (ev) => { const b = svg.getBoundingClientRect(), px = (ev.clientX - b.left) / b.width * W; return Math.max(state.lo, Math.min(state.hi, Math.round(state.lo + (px - PAD) / (W - PAD - 4) * span))); };
      let from = null;
      svg.addEventListener('pointermove', (ev) => {
        const i = at(ev);
        cursor.setAttribute('x1', x(i)); cursor.setAttribute('x2', x(i)); cursor.setAttribute('visibility', 'visible');
        read.textContent = `${fcClock(start + i * step)}  ` + Object.keys(smoothed).map((d) => `${d} ${fcNum(smoothed[d][i], c.channel === 'speed' ? 1 : 0)}`).join(' · ') + ` ${c.unit}`;
        if (from != null) { band.setAttribute('x', Math.min(x(from), x(i))); band.setAttribute('width', Math.abs(x(i) - x(from))); band.setAttribute('visibility', 'visible'); }
      });
      svg.addEventListener('pointerleave', () => { cursor.setAttribute('visibility', 'hidden'); read.textContent = ' '; });
      svg.addEventListener('pointerdown', (ev) => { from = at(ev); svg.setPointerCapture(ev.pointerId); });
      svg.addEventListener('pointerup', (ev) => {
        const to = at(ev), a = Math.min(from, to), b = Math.max(from, to); from = null; band.setAttribute('visibility', 'hidden');
        if (b - a >= Math.max(3, 30 / step)) { state.lo = a; state.hi = b; draw(); }
      });
      return fcH('figure', { className: 'fc-fig' }, fcH('figcaption', {}, fcH('strong', { textContent: FC_NAMES[c.channel] }), ` (${c.unit})`), svg, read);
    }));
    reset.hidden = state.lo === 0 && state.hi === n - 1;
    const rows = chans.flatMap((c) => fcInView(r, c.channel, state.lo, state.hi).map((d, i) => fcH('tr', {},
      fcH('td', { textContent: i ? '' : FC_NAMES[c.channel] }), fcH('td', {}, fcH('span', { className: 'fc-key', style: `background:${colour[d.device]}` }), d.device),
      fcH('td', { className: 'num', textContent: fcNum(d.avg, c.channel === 'speed' ? 1 : 0) }), fcH('td', { className: 'num', textContent: fcNum(d.max, c.channel === 'speed' ? 1 : 0) }),
      fcH('td', { className: 'num', textContent: i ? fcPct(d.pct) : 'reference' }))));
    view.replaceChildren(fcH('h3', { textContent: `In view: ${fcClock(start + state.lo * step)} to ${fcClock(start + state.hi * step)}` }),
      fcH('div', { className: 'scroll' }, fcH('table', {}, fcH('thead', {}, fcH('tr', {}, ...['', 'Device', 'Avg', 'Max', 'Against the reference'].map((t) => fcH('th', { textContent: t })))), fcH('tbody', {}, ...rows))));
  };
  smooth.addEventListener('change', () => { state.smooth = +smooth.value; draw(); });
  reset.addEventListener('click', () => { state.lo = 0; state.hi = n - 1; draw(); });
  head.append(fcH('p', { textContent: `Compared over ${fcClock(r.range.seconds)}, from ${fcClock(r.range.start_s)} after the reference’s start${step > 1 ? `; the charts at one point per ${step} s` : ''}.` }), files, notes);
  const whole = chans.flatMap((c) => c.devices.map((d, i) => fcH('tr', {},
    fcH('td', { textContent: i ? '' : FC_NAMES[c.channel] }), fcH('td', {}, fcH('span', { className: 'fc-key', style: `background:${colour[d.device]}` }), d.device),
    ...[d.avg, d.max].map((v) => fcH('td', { className: 'num', textContent: fcNum(v, c.channel === 'speed' ? 1 : 0) })),
    ...(c.channel === 'power' ? [d.np, d.best_5min, d.best_20min] : [null, null, null]).map((v) => fcH('td', { className: 'num', textContent: fcNum(v) })),
    fcH('td', { className: 'num', textContent: d.gaps_s ? fcNum(d.gaps_s) : '' }),
    fcH('td', { className: 'num', textContent: d.against ? fcPct(d.against.diff_pct) : 'reference' }),
    fcH('td', { className: 'num', textContent: d.against ? fcNum(d.against.median_abs_diff, 1) : '' }),
    fcH('td', { className: 'num', textContent: d.against && d.against.correlation != null ? d.against.correlation.toFixed(3) : '' }))));
  const table = fcH('div', { className: 'scroll' }, fcH('table', {}, fcH('thead', {}, fcH('tr', {},
    ...['', 'Device', 'Avg', 'Max', 'NP', 'Best 5 min', 'Best 20 min', 'Gaps, s', 'Against the reference', 'Typical gap each second', 'Follows it (r)'].map((t) => fcH('th', { textContent: t })))),
  fcH('tbody', {}, ...whole)));
  const out = [head, tools, charts, view, fcH('h3', { textContent: 'The whole stretch' }), table];
  if (r.laps.length) {
    const devs = r.files.map((f) => f.device);
    out.push(fcH('h3', { textContent: `Laps of ${r.laps_from || 'the reference'}` }), fcH('p', { className: 'fc-muted', textContent: `Each lap without its first and last ${r.lap_trim_s || 30} s (a tenth of a short one): a lap pressed by hand is a few seconds off, and the ends hold the ramps between efforts.` }), fcH('div', { className: 'scroll' }, fcH('table', {},
      fcH('thead', {}, fcH('tr', {}, fcH('th', { textContent: 'Lap' }), fcH('th', { textContent: 'Time' }),
        ...['power', 'heart_rate', 'cadence'].flatMap((ch) => devs.filter((d) => r.laps.some((l) => (l[ch] || {})[d] != null)).map((d) => fcH('th', { textContent: `${FC_NAMES[ch]}: ${d}` }))))),
      fcH('tbody', {}, ...r.laps.map((l) => fcH('tr', {}, fcH('td', { textContent: l.lap }), fcH('td', { textContent: fcClock(l.seconds) }),
        ...['power', 'heart_rate', 'cadence'].flatMap((ch) => devs.filter((d) => r.laps.some((x) => (x[ch] || {})[d] != null)).map((d) => fcH('td', { className: 'num', textContent: fcNum((l[ch] || {})[d]) })))))))));
  }
  draw();
  return out;
}
