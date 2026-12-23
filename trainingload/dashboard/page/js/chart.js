// ---------------- state
const RANGES = [['6W', 42], ['3M', 91], ['6M', 182], ['1Y', 365], ['2Y', 730], ['All', null]];
let rangeDays = 182;
const firstDate = t(DATA.daily[0][0]);
const lo = () => rangeDays ? AS_OF - (rangeDays - 1) * DAY : firstDate;
const planEnd = [...DATA.plan, ...(DATA.plan_next || []).flatMap((q) => q.rows)].reduce((m, p) => Math.max(m, t(p.date)), AS_OF);   // the last plan's end (ADR 0062)

// ---------------- tooltip
const tip = $('#tip');
function showTip(ev, title, rows, focusKey) {
  tip.replaceChildren(h('div', { className: 't', textContent: title }));
  for (const r of rows) {
    if (r.head) { tip.append(h('div', { className: 'h' + (focusKey && r.k && r.k !== focusKey ? ' faint' : ''), textContent: r.head })); continue; }   // a section heading
    const row = h('div', { className: 'r' + (focusKey && r.k && r.k !== focusKey ? ' faint' : '') });
    if (r.color) { const k = h('i'); k.style.borderTopColor = r.color; if (r.dash) k.style.borderTopStyle = r.dash === 'dot' ? 'dotted' : 'dashed'; row.append(k); }
    row.append(h('b', { textContent: r.value }), h('span', { className: 'l', textContent: r.label }));
    tip.append(row);
  }
  tip.style.display = 'block';
  const w = tip.offsetWidth, hh = tip.offsetHeight;
  let x = ev.clientX + 14, y = ev.clientY + 14;
  if (x + w > innerWidth - 8) x = ev.clientX - w - 14;
  if (y + hh > innerHeight - 8) y = ev.clientY - hh - 14;
  tip.style.left = x + 'px'; tip.style.top = y + 'px';
}
const hideTip = () => { tip.style.display = 'none'; };

// a chart under a finger: a touch shows its values and a drag along it moves them; they stay until a tap elsewhere or a scroll
let touchedChart = null;
function untouch(ev) { if (touchedChart && !(ev && ev.target === touchedChart.hit)) { touchedChart.leave(); touchedChart = null; } }
function chartPointer(hit, move, leave) {
  hit.classList.add('chart-hit');
  hit.addEventListener('pointermove', move);
  hit.addEventListener('pointerdown', (ev) => { if (ev.pointerType === 'touch') { untouch(ev); touchedChart = { hit, leave }; move(ev); } });
  hit.addEventListener('pointerleave', (ev) => { if (ev.pointerType !== 'touch') leave(); });
}
document.addEventListener('pointerdown', untouch, true);
addEventListener('scroll', () => untouch(), { passive: true });

// ---------------- scales & ticks
const lin = (d0, d1, r0, r1) => { const k = (r1 - r0) / ((d1 - d0) || 1); const f = (v) => r0 + (v - d0) * k; f.inv = (p) => d0 + (p - r0) / k; return f; };
function niceTicks(a, b, n = 4) {
  const span = b - a || 1, raw = span / n, mag = 10 ** Math.floor(Math.log10(raw));
  const step = [1, 2, 2.5, 5, 10].map((m) => m * mag).find((s) => span / s <= n + 0.5);
  const out = []; for (let v = Math.ceil(a / step) * step; v <= b + 1e-9; v += step) out.push(+v.toFixed(6)); return out;
}
function timeTicks(a, b, width) {
  const days = (b - a) / DAY, out = [];
  const d = new Date(a);
  if (days > 1100) { const every = days / 365 > width / 48 ? 2 : 1; for (let y = d.getUTCFullYear() + 1; Date.UTC(y, 0, 1) <= b; y += every) out.push([Date.UTC(y, 0, 1), String(y)]); return out; }
  const step = days > 500 ? 3 : days > 200 ? (width < 600 ? 2 : 1) : 1;
  if (days > 70) {
    for (let y = d.getUTCFullYear(), m = d.getUTCMonth() + 1; Date.UTC(y, m, 1) <= b; m++) {
      const ms = Date.UTC(y, m, 1); const mm = new Date(ms).getUTCMonth();
      if (mm % step === 0) out.push([ms, mm === 0 ? `Jan ’${String(new Date(ms).getUTCFullYear()).slice(2)}` : fmtD(ms, { month: 'short' })]);
    }
    return out;
  }
  let s = a + ((8 - new Date(a).getUTCDay()) % 7) * DAY; // Mondays
  for (; s <= b; s += 7 * DAY) out.push([s, fmtD(s, { day: 'numeric', month: 'short' })]);
  return out;
}

// ---------------- generic time chart: stacked panels sharing one x axis and one crosshair
function timeChart(host, { x0, x1, panels, tooltip, events = true, brush, reset, pick }) {
  host.replaceChildren();
  const W = Math.max(240, host.clientWidth), ML = 40, MR = 12, gap = 10;
  const H = panels.reduce((s, p) => s + p.height + gap, 0) + 18;
  const svg = el('svg', { width: W, height: H, viewBox: `0 0 ${W} ${H}`, role: 'img' }, host);
  const x = lin(x0, x1, ML, W - MR);
  let top = 4;
  const geo = [];
  for (const p of panels) {
    const [y0, y1] = p.y;
    const y = (p.log ? ((v) => lin(Math.log(y0), Math.log(y1), top + p.height, top)(Math.log(v))) : lin(y0, y1, top + p.height, top));
    const g = el('g', {}, svg);
    if (events) for (const e of DATA.events) {
      const a = Math.max(t(e.start), x0), b = Math.min(t(e.end) + DAY, x1);
      if (b > a) el('rect', { x: x(a), y: top, width: x(b) - x(a), height: p.height, fill: css(EV_FILL[e.kind] || '--ev-block') }, g);
    }
    for (const v of (p.ticks || niceTicks(y0, y1, p.height < 90 ? 2 : 4))) {
      el('line', { x1: ML, x2: W - MR, y1: y(v), y2: y(v), stroke: css('--grid'), 'stroke-width': 1 }, g);
      el('text', { x: ML - 6, y: y(v) + 4, 'text-anchor': 'end' }, g).textContent = p.fmt ? p.fmt(v) : v;
    }
    if (p.label) el('text', { x: ML, y: top + 10, 'font-size': 11, 'font-weight': 600, fill: css('--ink2') }, g).textContent = '  ' + p.label;
    for (const L of p.layers) drawLayer(g, L, x, y, top, p.height, x0, x1);
    geo.push({ top, h: p.height });
    top += p.height + gap;
  }
  el('line', { x1: ML, x2: W - MR, y1: top - gap, y2: top - gap, stroke: css('--axis') }, svg);
  for (const [ms, lab] of timeTicks(x0, x1, W)) el('text', { x: x(ms), y: top - gap + 14, 'text-anchor': 'middle' }, svg).textContent = lab;
  // crosshair
  const cross = el('line', { y1: 4, y2: top - gap, stroke: css('--ink2'), 'stroke-width': 1, opacity: 0 }, svg);
  const hit = el('rect', { x: ML, y: 0, width: W - ML - MR, height: top, fill: 'transparent', tabindex: 0 }, svg);
  let drag = null;   // brush in progress: { s: start px, c: current px, on: past the drag threshold }
  const move = (ev) => {
    if (drag?.on) return;
    const r = svg.getBoundingClientRect();
    const ms = Math.round((x.inv(ev.clientX - r.left)) / DAY) * DAY;
    const res = tooltip(Math.min(Math.max(ms, x0), x1));
    if (!res) { hideTip(); cross.setAttribute('opacity', 0); return; }
    const cx = x(res.x ?? ms); cross.setAttribute('x1', cx); cross.setAttribute('x2', cx); cross.setAttribute('opacity', 0.6);
    showTip(ev, res.title, res.rows, focus[host.id]);
  };
  chartPointer(hit, move, () => { if (!drag) { hideTip(); cross.setAttribute('opacity', 0); } });
  if (pick) {   // click a date (e.g. a week's bar) to select it
    hit.style.cursor = 'pointer';
    hit.addEventListener('click', (ev) => {
      if (Date.now() - (host._dragEnd || 0) < 400) return;   // the click that ends a drag-to-zoom isn't a pick
      const r = svg.getBoundingClientRect(); pick(Math.min(Math.max(Math.round(x.inv(ev.clientX - r.left) / DAY) * DAY, x0), x1));
    });
  }
  if (brush) {
    // drag horizontally to select a date span; release to zoom, Esc to cancel. A click without dragging stays a hover.
    hit.classList.add('brushable');
    const band = el('rect', { y: 4, height: top - gap - 4, fill: css('--s1'), opacity: 0, 'pointer-events': 'none' }, svg);
    const px = (ev) => Math.min(Math.max(ev.clientX - svg.getBoundingClientRect().left, ML), W - MR);
    const day = (p) => Math.round(x.inv(p) / DAY) * DAY;
    const esc = (e) => { if (e.key === 'Escape') { e.stopPropagation(); end(false); } };
    const end = (commit) => {
      if (!drag) return;
      const d = drag; drag = null;
      band.setAttribute('opacity', 0); hideTip(); removeEventListener('keydown', esc, true);
      if (d.on) host._dragEnd = Date.now();
      if (commit && d.on) brush(day(Math.min(d.s, d.c)), day(Math.max(d.s, d.c)));
    };
    hit.addEventListener('pointerdown', (ev) => {
      if (ev.button !== 0 || (PHONE.matches && ev.pointerType === 'touch')) return;   // on a phone a finger reads values; the strip below zooms
      drag = { s: px(ev), c: px(ev), on: false };
      hit.setPointerCapture(ev.pointerId); addEventListener('keydown', esc, true);
    });
    hit.addEventListener('pointermove', (ev) => {
      if (!drag) return;
      drag.c = px(ev);
      if (!drag.on && Math.abs(drag.c - drag.s) < 5) return;
      drag.on = true; cross.setAttribute('opacity', 0);
      const a = Math.min(drag.s, drag.c), b = Math.max(drag.s, drag.c), da = day(a), db = day(b);
      band.setAttribute('x', a); band.setAttribute('width', b - a); band.setAttribute('opacity', 0.14);
      showTip(ev, `${fmtD(da)} – ${fmtD(db)}`, [{ value: `${Math.round((db - da) / DAY) + 1} days`, label: 'release to zoom · Esc cancels' }]);
    });
    hit.addEventListener('pointerup', () => end(true));
    hit.addEventListener('pointercancel', () => end(false));
    if (reset) hit.addEventListener('dblclick', reset);
  }
  applyFocus(host);
  return svg;
}
function drawLayer(g, L, x, y, top, ph, x0, x1) {
  if (L.key) g = el('g', { 'data-k': L.key }, g);   // a legend key can highlight this layer
  const inR = (d) => d[0] >= x0 - DAY && d[0] <= x1 + DAY;
  const pts = (L.values || []).filter(inR);
  if (L.type === 'line' || L.type === 'area') {
    let d = '', pen = false, area = '';
    for (const p of pts) { if (p[1] == null) { pen = false; continue; } d += (pen ? 'L' : 'M') + x(p[0]).toFixed(1) + ',' + y(p[1]).toFixed(1); pen = true; }
    if (L.type === 'area' && pts.length) {
      const base = y(L.base ?? 0);
      for (const [sign, col] of [[1, L.pos], [-1, L.neg]]) {
        let a = `M${x(pts[0][0])},${base}`;
        for (const p of pts) a += `L${x(p[0]).toFixed(1)},${(sign * p[1] > 0 ? y(p[1]) : base).toFixed(1)}`;
        a += `L${x(pts[pts.length - 1][0])},${base}Z`;
        el('path', { d: a, fill: col, opacity: L.alpha ?? 0.55, stroke: 'none' }, g);
      }
      return;
    }
    el('path', { d, fill: 'none', stroke: L.color, 'stroke-width': L.width ?? 2, 'stroke-dasharray': L.dash === 'dot' ? '0.1 4.5' : L.dash ? '5 4' : 'none', 'stroke-linejoin': 'round', 'stroke-linecap': 'round' }, g);
  } else if (L.type === 'band') {
    const ok = pts.filter((p) => p[1] != null && p[2] != null); if (!ok.length) return;
    let d = ok.map((p, i) => (i ? 'L' : 'M') + x(p[0]).toFixed(1) + ',' + y(p[2]).toFixed(1)).join('');
    d += ok.slice().reverse().map((p) => 'L' + x(p[0]).toFixed(1) + ',' + y(p[1]).toFixed(1)).join('') + 'Z';
    el('path', { d, fill: L.color, opacity: L.alpha ?? 0.15 }, g);
  } else if (L.type === 'dots') {
    for (const p of pts) if (p[1] != null) el('circle', { cx: x(p[0]), cy: y(p[1]), r: L.r ?? 2.5, fill: L.color, opacity: L.alpha ?? 1, stroke: L.ring ? css('--surface') : 'none', 'stroke-width': L.ring ? 1.5 : 0 }, g);
  } else if (L.type === 'bars') {
    // a daily bar is centred on its day, under the lines' point for that day, with a gap of about a quarter of a day
    // between bars; a wider bar (a week's) starts at its date and spans widthDays
    const daily = (L.widthDays ?? 1) <= 1, dayPx = x(x0 + DAY) - x(x0);
    const w = daily ? Math.max(1, dayPx - Math.max(L.gap ?? 1, dayPx * 0.25))
                    : Math.max(3, (x(x0 + L.widthDays * DAY) - x(x0)) - (L.gap ?? 1));
    for (const p of pts) {
      if (!p[1]) continue;
      const yy = y(Math.min(p[1], L.clip ?? Infinity)), h0 = y(L.base ?? 0);
      let bx = daily ? x(p[0]) - w / 2 : x(p[0]) + (L.offsetDays ?? 0) * (w + 1), bw = w;
      if (daily || L.trim) {   // keep bars inside the plot: a centred bar overhangs the first and last day by half
        const left = Math.max(bx, x(x0)), right = Math.min(bx + w, x(x1));
        if (right - left < 0.5) continue;
        bx = left; bw = right - left;
      }
      el('rect', { x: bx, y: Math.min(yy, h0), width: bw, height: Math.abs(h0 - yy), rx: L.rx ?? 0, fill: L.outline ? 'none' : L.color,
        stroke: L.outline ? L.color : 'none', 'stroke-dasharray': L.outline ? '3 2' : 'none', 'stroke-width': L.outline ? 1.5 : 0, opacity: L.alpha ?? 1 }, g);
    }
  } else if (L.type === 'stack') {
    const w = Math.max(3, x(x0 + (L.widthDays ?? 5) * DAY) - x(x0));
    const sg = L.colors.map((_, i) => L.keys?.[i] ? el('g', { 'data-k': L.keys[i] }, g) : g);   // one group per series, for legend focus
    for (const p of pts) {
      let acc = 0;
      p[1].forEach((v, i) => {
        if (!v) return;
        const y0 = y(acc), y1v = y(acc + v);
        el('rect', { x: x(p[0]), y: y1v, width: w, height: Math.max(0, y0 - y1v - (acc ? 0 : 0)), fill: L.colors[i], stroke: css('--surface'), 'stroke-width': 1 }, sg[i]);
        acc += v;
      });
    }
  } else if (L.type === 'flags') {
    // races: a flag at the top (A filled, B outlined, C a small dot). A one-day race also gets a dashed line down the
    // panel; a race over several days is a shaded span instead (drawn with the other events)
    for (const [ms, pri, multiDay] of pts) {
      const fx = x(ms);
      if (!multiDay) el('line', { x1: fx, x2: fx, y1: top + 4, y2: top + ph, stroke: L.color, 'stroke-width': 1, 'stroke-dasharray': '2 3', opacity: pri === 'C' ? 0.35 : 0.6 }, g);
      if (pri === 'C' || !pri) el('circle', { cx: fx, cy: top + 4, r: 3, fill: L.color, opacity: 0.7 }, g);
      else el('path', { d: `M${fx},${top + 12}V${top}L${fx + 10},${top + 4}L${fx},${top + 8}`, fill: pri === 'A' ? L.color : css('--surface'), stroke: L.color, 'stroke-width': 1.5, 'stroke-linejoin': 'round' }, g);
    }
  } else if (L.type === 'posts') {
    // a dotted vertical line at a date, with its label beside it at the top; a label that would run into the one before
    // goes a line lower, and one that would leave the chart goes on the line's left
    const ends = [];
    for (const [ms, label] of pts) {
      if (ms < x0 || ms > x1) continue;
      const px = x(ms);
      el('line', { x1: px, x2: px, y1: top, y2: top + ph, stroke: L.color, 'stroke-width': 1.5, 'stroke-dasharray': '0.1 4', 'stroke-linecap': 'round' }, g);
      if (!L.labels) continue;
      const tx = el('text', { fill: css('--ink'), 'font-size': 11, 'font-weight': 600, stroke: css('--surface'), 'stroke-width': 3, 'paint-order': 'stroke' }, g);
      tx.textContent = label;
      const w = tx.getComputedTextLength(), left = px + 14 + w > x(x1), from = left ? px - 5 - w : px + 5;
      let row = 0; while (ends[row] != null && from < ends[row] + 8) row++;
      ends[row] = from + w;
      tx.setAttribute('x', from); tx.setAttribute('y', top + 22 + 14 * row);
    }
  } else if (L.type === 'hline') {
    el('line', { x1: x(x0), x2: x(x1), y1: y(L.y), y2: y(L.y), stroke: L.color, 'stroke-width': L.width ?? 1, 'stroke-dasharray': L.dash ?? '2 3' }, g);
    if (L.label) el('text', { x: x(x1) - 4, y: y(L.y) - 5, 'text-anchor': 'end', fill: css('--ink') }, g).textContent = L.label;
  } else if (L.type === 'marker') {
    // label only when it won't collide with the previous label (dots always drawn; tooltip has values)
    let lastX = -1e9;
    for (const p of pts) {
      el('circle', { cx: x(p[0]), cy: y(p[1]), r: 4.5, fill: L.color, stroke: css('--surface'), 'stroke-width': 2 }, g);
      if (x(p[0]) - lastX < 70) continue;
      const tx = el('text', { x: x(p[0]), y: y(p[1]) - 10, 'text-anchor': 'middle', fill: css('--ink'), 'font-weight': 600 }, g);
      tx.textContent = p[2]; lastX = x(p[0]);
    }
  }
}
// Legend items are [label, colour, kind, key]. With a chart host, keyed items are buttons: click one to highlight that series
// (the rest fade; click it again or press Esc to clear), hover one to preview. The choice survives re-renders (range, zoom, theme).
const focus = {};   // chart host id -> highlighted key
function applyFocus(chart, k = focus[chart.id]) {
  chart.querySelectorAll('[data-k]').forEach((e) => e.classList.toggle('dim', !!k && e.dataset.k !== k));
}
function legend(host, items, chart) {
  if (chart && focus[chart.id] && !items.some((it) => it[3] === focus[chart.id])) delete focus[chart.id];   // that series left the range
  const paint = () => {
    host.classList.toggle('focused', !!focus[chart.id]);
    host.querySelectorAll('button.lg').forEach((b) => b.setAttribute('aria-pressed', String(b.dataset.k === focus[chart.id])));
  };
  host.replaceChildren(...items.map(([label, color, kind, key]) => {
    const k = h('i', { className: kind || '' }); if (['box', 'dotk', 'flag'].includes(kind)) k.style.background = color; else k.style.borderTopColor = color;
    if (!chart || !key) return h('span', {}, k, label);
    const b = h('button', { type: 'button', className: 'lg', title: 'Highlight ' + label }, k, label); b.dataset.k = key;
    b.addEventListener('click', () => { if (focus[chart.id] === key) delete focus[chart.id]; else focus[chart.id] = key; paint(); applyFocus(chart); });
    b.addEventListener('pointerenter', (e) => { if (e.pointerType === 'mouse') applyFocus(chart, key); });
    b.addEventListener('pointerleave', (e) => { if (e.pointerType === 'mouse') applyFocus(chart); });
    return b;
  }));
  if (chart) paint();
}
addEventListener('keydown', (e) => {
  if (e.key !== 'Escape' || !Object.keys(focus).length) return;
  for (const id of Object.keys(focus)) { delete focus[id]; applyFocus($('#' + id)); }
  document.querySelectorAll('.legend.focused').forEach((l) => { l.classList.remove('focused'); l.querySelectorAll('button.lg').forEach((b) => b.setAttribute('aria-pressed', 'false')); });
});
function table(host, head, body, numCols = []) {
  const tb = h('table');
  tb.append(h('thead', {}, h('tr', {}, ...head.map((c, i) => h('th', { textContent: c, className: numCols.includes(i) ? 'n' : '' })))));
  const b = h('tbody');
  for (const r of body) { const tr = h('tr', { className: r.cls || '' }); (r.cells || r).forEach((c, i) => tr.append(c instanceof Node ? h('td', { className: numCols.includes(i) ? 'n' : '' }, c) : h('td', { textContent: c, className: numCols.includes(i) ? 'n' : '' }))); b.append(tr); }
  tb.append(b); host.replaceChildren(tb);
}
const statusBadge = (level, label) => { const [v, icon] = STATUS[level] || STATUS.neutral; const d = h('span', { className: 'dot ' + level, textContent: icon }); d.style.background = css(v); return h('span', { className: 'badge' }, d, label); };

