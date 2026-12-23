// ---------------- charts (range-dependent)
// the training plans on the chart: where each one starts, and where the last ends (its goal, if it has one)
function planPosts() {
  const live = PLANS.filter((p) => p.status !== 'past').sort((a, b) => a.start.localeCompare(b.start)), last = live.at(-1);
  if (!last) return [];
  const goal = last.goal && !last.ended ? last.goal : null;
  return [...live.map((p) => [t(p.start), clip(planTitle(p), 34), `${planTitle(p)} starts`]),
    [t(goal ? goal.start : last.ended || last.end), clip(goal ? goal.name : 'Plan ends', 34), goal ? `${planTitle(last)}: its goal` : `${planTitle(last)} ends`]];
}
function renderPMC() { renderPMCMain(); renderPMCNav(); zoomLabel(); }
function renderPMCMain() {
  const [x0, x1] = pmcWin();
  const sel = daily.filter((d) => d.t >= x0 && d.t <= x1), planIn = plan.filter((p) => p.t >= x0 && p.t <= x1);
  const C = css('--s1'), A = css('--s2');
  const maxY = Math.max(40, ...sel.map((d) => Math.max(d.ctl, d.atl)), ...planIn.map((p) => p.projected_ctl)) * (planPosts().length ? 1.18 : 1.05);   // room for the plans' labels
  const tsbs = sel.map((d) => d.tsb).concat(planIn.map((p) => p.projected_tsb));
  const tmin = Math.min(-20, ...tsbs), tmax = Math.max(20, ...tsbs);
  const sorted = sel.map((d) => d.tss).filter((v) => v > 0).sort((a, b) => a - b);
  const tssCap = Math.max(200, Math.ceil((sorted[Math.floor(sorted.length * 0.98)] ?? 200) * 1.15 / 50) * 50);
  const markers = DATA.markers.map((m) => [t(m.date), dIdx.get(t(m.date))?.ctl, m.name]).filter((m) => m[1] != null && m[0] >= x0 && m[0] <= x1);
  if (AS_OF >= x0 && AS_OF <= x1) markers.push([AS_OF, dIdx.get(AS_OF)?.ctl, 'Today']);
  const posts = planPosts().filter((p) => p[0] >= x0 && p[0] <= x1), post = (labels) => ({ type: 'posts', values: posts, color: css('--ink2'), labels, key: 'post' });
  legend($('#pmc-legend'), [['Fitness (CTL)', C, '', 'ctl'], ['Fatigue (ATL)', A, '', 'atl'], ['Planned CTL', C, 'dash', 'plan'],
    ...(posts.length ? [['Training plans', css('--ink2'), 'post', 'post']] : []),
    ['Form +', css('--s1-light'), 'box', 'form'], ['Form −', css('--neg'), 'box', 'form'], ['Daily TSS (actual / planned)', css('--neutral'), 'box', 'tss'],
    ...(races.length ? [['Races (A · B · C)', css('--ink'), 'flag', 'race']] : [])], $('#pmc'));
  timeChart($('#pmc'), {
    x0, x1,
    panels: [
      { height: 230, y: [0, maxY], layers: [
        ...dayMark(0, maxY),
        { type: 'line', values: sel.map((d) => [d.t, d.atl]), color: A, width: 1.5, key: 'atl' },
        { type: 'line', values: sel.map((d) => [d.t, d.ctl]), color: C, width: 2.5, key: 'ctl' },
        ...planSegs(planIn, 'projected_ctl').map((values, i) => ({ type: 'line', values, color: i ? C : css('--ink2'), width: i ? 2 : 1.2, dash: true, key: 'plan' })),
        { type: 'marker', values: markers, color: C, key: 'ctl' },
        { type: 'flags', values: races.map((e) => [e.t, e.priority, e.t1 > e.t]), color: css('--ink'), key: 'race' }, post(true) ] },
      { height: 80, y: [tmin, tmax], label: 'Form (TSB)', ticks: [Math.round(tmin / 10) * 10 + 0, 0, Math.round(tmax / 10) * 10].filter((v, i, a) => a.indexOf(v) === i), layers: [
        ...dayMark(tmin, tmax), post(false),
        { type: 'area', values: sel.map((d) => [d.t, d.tsb]), pos: css('--s1-light'), neg: css('--neg'), alpha: 0.7, key: 'form' },
        ...planSegs(planIn, 'projected_tsb').map((values) => ({ type: 'line', values, color: css('--ink2'), width: 1.2, dash: true, key: 'plan' })) ] },
      { height: 70, y: [0, tssCap], label: PHONE.matches ? 'Daily TSS (tall bars are clipped)' : 'Daily TSS (bars above the scale are clipped; hover for value)', layers: [
        ...dayMark(0, tssCap), post(false),
        { type: 'bars', values: sel.map((d) => [d.t, d.tss]), color: css('--neutral'), alpha: 0.8, clip: tssCap, trim: true, key: 'tss' },
        { type: 'bars', values: planIn.map((p) => [p.t, p.planned_tss]), color: css('--neutral'), outline: true, clip: tssCap, trim: true, key: 'tss' } ] },
    ],
    tooltip: (ms) => {
      const d = dIdx.get(ms), p = pIdx.get(ms);
      const rr = racesOn(ms).map((e) => ({ value: e.priority ? PRI_TEXT[e.priority] : 'Race', label: e.name + (e.act_tss ? ` · ${fmtN(e.act_tss)} TSS` : ''), k: 'race' }));
      rr.push(...posts.filter((q) => q[0] === ms).map((q) => ({ value: 'Plan', label: q[2], k: 'post' })));
      const res = pmcTip(ms, d, p);
      if (!res) return rr.length ? { title: fmtD(ms, { weekday: 'short', day: 'numeric', month: 'short', year: 'numeric' }), rows: rr } : null;
      res.rows.unshift(...rr); return res;
    },
    brush: (a, b) => setPMCView(a, b),
    reset: () => setPMCView(...pmcDefault()),
    pick: (ms) => setPMCDay(ms === pmcDay || (!dIdx.has(ms) && !pIdx.has(ms)) ? null : ms),
  });
  function dayMark(lo, hi) {   // the picked day: a column behind the lines
    return pmcDay != null && pmcDay >= x0 && pmcDay <= x1
      ? [{ type: 'bars', values: [[pmcDay, hi]], base: lo, color: css('--s1'), alpha: 0.14, gap: 0 }] : [];
  }
  function pmcTip(ms, d, p) {
      if (d) return { title: fmtD(ms, { weekday: 'short', day: 'numeric', month: 'short', year: 'numeric' }), rows: [
        { value: fmtN(d.ctl, 1), label: 'Fitness (CTL)', color: C, k: 'ctl' }, { value: fmtN(d.atl, 1), label: 'Fatigue (ATL)', color: A, k: 'atl' },
        { value: (d.tsb > 0 ? '+' : '') + fmtN(d.tsb, 1), label: 'Form (TSB)', k: 'form' }, { value: fmtN(d.tss), label: `TSS · ${fmtN(d.hours, 1)} h`, k: 'tss' },
        ...(p ? [{ value: fmtN(p.projected_ctl, 1), label: 'Plan as written (CTL)', color: css('--ink2'), dash: true, k: 'plan' }] : []),
        ...dayRows(ms, p)] };
      if (p) return { title: `${fmtD(ms, { weekday: 'short', day: 'numeric', month: 'short' })} · ${p.of ? p.of + ', ' : ''}plan wk ${p.week}`, rows: [
        { value: fmtN(p.projected_ctl, 1), label: 'Planned CTL', color: C, dash: true }, { value: fmtN(p.projected_tsb, 1), label: 'Planned TSB' },
        ...(p.session ? dayRows(ms, p) : [{ value: '0', label: 'Rest day' }])] };
      return null;
  }
}

// ---------------- fitness chart zoom: brush on the chart; the navigator below shows all history and pans/resizes the view
const MIN_VIEW = 7 * DAY;
let pmcView = null;                                   // [from, to] while zoomed; null follows the range buttons
let pmcFrame = 0, navSync = null;
// the chart runs to the plan's end, or to the next A race (within 26 weeks) so the target is in view
const nextA = races.filter((e) => e.t > AS_OF && e.status !== 'dns' && e.priority === 'A' && e.t - AS_OF <= 182 * DAY).sort((a, b) => a.t - b.t)[0];
const pmcEnd = Math.max(AS_OF, planEnd, nextA ? nextA.t1 + 3 * DAY : 0);
const pmcStart = Math.min(firstDate, pmcEnd - MIN_VIEW);   // at least a week, however new the data
const pmcFull = () => [pmcStart, pmcEnd];
const pmcDefault = () => [Math.max(lo(), pmcStart), pmcEnd];   // a range longer than the history shows the history
const pmcWin = () => pmcView || pmcDefault();
function clampView(a, b) {
  const [f0, f1] = pmcFull(), snap = (v) => Math.round(v / DAY) * DAY;
  a = snap(a); b = snap(b);
  if (b - a < MIN_VIEW) { a = snap((a + b) / 2 - MIN_VIEW / 2); b = a + MIN_VIEW; }
  const w = Math.min(b - a, f1 - f0);
  if (a < f0) { a = f0; b = f0 + w; }
  if (b > f1) { b = f1; a = f1 - w; }
  return [a, b];
}
function setPMCView(a, b, live = false) {
  const v = clampView(a, b), d = pmcDefault();
  pmcView = v[0] === d[0] && v[1] === d[1] ? null : v;
  navSync?.();
  cancelAnimationFrame(pmcFrame); pmcFrame = requestAnimationFrame(renderPMCMain);
  if (!live) zoomLabel();
}
function zoomLabel() {
  const [a, b] = pmcWin();
  $('#pmc-zoom-label').textContent = `Showing ${fmtD(a)} – ${fmtD(b)} · ${Math.round((b - a) / DAY) + 1} days`;
  $('#pmc-reset').hidden = !pmcView;
}
$('#pmc-reset').addEventListener('click', () => setPMCView(...pmcDefault()));
function renderPMCNav() {
  const host = $('#pmc-nav'); host.replaceChildren();
  const [f0, f1] = pmcFull(), C = css('--s1');
  const W = Math.max(240, host.clientWidth), ML = 40, MR = 12, TH = 40;   // same margins as the chart, so dates line up
  const svg = el('svg', { width: W, height: TH + 18, viewBox: `0 0 ${W} ${TH + 18}` }, host);
  const x = lin(f0, f1, ML, W - MR);
  el('rect', { x: ML, y: 0, width: W - ML - MR, height: TH, rx: 4, fill: css('--wash') }, svg);
  for (const e of DATA.events) {
    const a = Math.max(t(e.start), f0), b = Math.min(t(e.end) + DAY, f1);
    if (b > a) el('rect', { x: x(a), y: 0, width: x(b) - x(a), height: TH, fill: css(EV_FILL[e.kind] || '--ev-block') }, svg);
  }
  const vmax = Math.max(...daily.map((d) => d.ctl), ...plan.map((p) => p.projected_ctl)) * 1.1;
  const y = lin(0, vmax, TH - 3, 4);
  drawLayer(svg, { type: 'line', values: daily.map((d) => [d.t, d.ctl]), color: C, width: 1.25 }, x, y, 0, TH, f0, f1);
  for (const values of planSegs(plan, 'projected_ctl')) drawLayer(svg, { type: 'line', values, color: C, width: 1.25, dash: true }, x, y, 0, TH, f0, f1);
  for (const [ms, lab] of timeTicks(f0, f1, W)) el('text', { x: x(ms), y: TH + 13, 'text-anchor': 'middle' }, svg).textContent = lab;
  // the window: everything outside it is faded; handles mark both edges
  const fade = () => el('rect', { y: 0, height: TH, fill: css('--surface'), opacity: 0.72, 'pointer-events': 'none' }, svg);
  const fadeL = fade(), fadeR = fade();
  const win = el('rect', { y: 0.75, height: TH - 1.5, rx: 4, fill: 'transparent', stroke: C, 'stroke-width': 1.5, class: 'nav-win', tabindex: 0, role: 'slider',
    'aria-label': 'Dates shown in the performance chart. Left and right arrows move, up and down zoom, Home and End jump, Escape resets.',
    'aria-valuemin': 0, 'aria-valuemax': Math.round((f1 - f0) / DAY) }, svg);
  const grip = () => {
    const g = el('g', { 'pointer-events': 'none' }, svg);
    el('rect', { x: -4, y: TH / 2 - 10, width: 8, height: 20, rx: 2, fill: css('--surface'), stroke: C, 'stroke-width': 1.25 }, g);
    for (const dx of [-1.25, 1.25]) el('line', { x1: dx, x2: dx, y1: TH / 2 - 5, y2: TH / 2 + 5, stroke: C, 'stroke-width': 1 }, g);
    return g;
  };
  const gripL = grip(), gripR = grip();
  const hit = el('rect', { x: ML - 10, y: 0, width: W - ML - MR + 20, height: TH, fill: 'transparent', class: 'nav-hit' }, svg);
  navSync = () => {
    const [a, b] = pmcWin(), xa = x(a), xb = x(b);
    fadeL.setAttribute('x', ML); fadeL.setAttribute('width', Math.max(0, xa - ML));
    fadeR.setAttribute('x', xb); fadeR.setAttribute('width', Math.max(0, W - MR - xb));
    win.setAttribute('x', xa); win.setAttribute('width', Math.max(2, xb - xa));
    gripL.setAttribute('transform', `translate(${xa},0)`); gripR.setAttribute('transform', `translate(${xb},0)`);
    for (const g of [gripL, gripR]) g.setAttribute('opacity', xb - xa < 24 ? 0 : 1);   // too narrow: no handles, drag it whole
    win.setAttribute('aria-valuenow', Math.round((a - f0) / DAY));
    win.setAttribute('aria-valuetext', `${fmtD(a)} to ${fmtD(b)}`);
  };
  navSync();
  // pointer: edges resize, inside pans, outside drags out a new window (or a click moves the window there)
  const PX = (ev) => ev.clientX - svg.getBoundingClientRect().left;
  const mode = (p) => {
    const [a, b] = pmcWin(), xa = x(a), xb = x(b);
    if (xb - xa < 24) return p >= xa - 10 && p <= xb + 10 ? 'pan' : 'new';     // too narrow for handles: grab it whole
    const dl = Math.abs(p - xa), dr = Math.abs(p - xb);
    if (Math.min(dl, dr) <= 9) return dl <= dr ? 'l' : 'r';
    return p > xa && p < xb ? 'pan' : 'new';
  };
  const CURSOR = { l: 'ew-resize', r: 'ew-resize', pan: 'grab', new: 'crosshair' };
  let nd = null;
  const esc = (e) => { if (e.key === 'Escape' && nd) { e.stopPropagation(); setPMCView(nd.a, nd.b); finish(); } };
  const finish = () => { nd = null; hit.style.cursor = ''; removeEventListener('keydown', esc, true); zoomLabel(); };
  hit.addEventListener('pointerdown', (ev) => {
    if (ev.button !== 0) return;
    const p = PX(ev), [a, b] = pmcWin();
    nd = { m: mode(p), p0: p, a, b, moved: false };
    hit.setPointerCapture(ev.pointerId); addEventListener('keydown', esc, true);
    if (nd.m === 'pan') hit.style.cursor = 'grabbing';
    win.focus({ preventScroll: true }); ev.preventDefault();
  });
  hit.addEventListener('pointermove', (ev) => {
    const p = PX(ev);
    if (!nd) { hit.style.cursor = CURSOR[mode(p)]; return; }
    if (!nd.moved && Math.abs(p - nd.p0) < 3) return;
    nd.moved = true;
    const dt = x.inv(p) - x.inv(nd.p0);
    if (nd.m === 'pan') setPMCView(nd.a + dt, nd.b + dt, true);
    else if (nd.m === 'l') setPMCView(Math.min(nd.a + dt, nd.b - MIN_VIEW), nd.b, true);
    else if (nd.m === 'r') setPMCView(nd.a, Math.max(nd.b + dt, nd.a + MIN_VIEW), true);
    else { const s = x.inv(nd.p0), c = x.inv(Math.min(Math.max(p, ML), W - MR)); setPMCView(Math.min(s, c), Math.max(s, c), true); }
  });
  hit.addEventListener('pointerup', (ev) => {
    if (!nd) return;
    if (!nd.moved && nd.m === 'new') { const c = x.inv(PX(ev)), w = nd.b - nd.a; setPMCView(c - w / 2, c + w / 2); }
    finish();
  });
  hit.addEventListener('pointercancel', () => { if (nd) { setPMCView(nd.a, nd.b); finish(); } });
  hit.addEventListener('dblclick', () => setPMCView(...pmcDefault()));
  win.addEventListener('keydown', (e) => {
    const [a, b] = pmcWin(), w = b - a, [g0, g1] = pmcFull();
    const step = e.shiftKey ? w : Math.max(DAY, Math.round(w / 10 / DAY) * DAY);
    const k = e.key;
    let v;
    if (k === 'ArrowLeft') v = [a - step, b - step];
    else if (k === 'ArrowRight') v = [a + step, b + step];
    else if (k === 'ArrowUp' || k === '+' || k === '=') v = [a + w * 0.1, b - w * 0.1];
    else if (k === 'ArrowDown' || k === '-') v = [a - w * 0.125, b + w * 0.125];
    else if (k === 'Home') v = [g0, g0 + w];
    else if (k === 'End') v = [g1 - w, g1];
    else if (k === 'Escape' && pmcView) v = pmcDefault();
    else return;
    e.preventDefault(); e.stopPropagation(); setPMCView(...v);
  });
}
