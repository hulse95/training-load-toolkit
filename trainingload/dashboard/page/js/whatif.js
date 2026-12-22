// ---------------- CTL what-if
// sessions are spread through the week (Mon = 0); simulation starts the day after the as-of date
const RIDE_DAYS = { 1: [5], 2: [2, 5], 3: [1, 3, 5], 4: [1, 3, 5, 6], 5: [1, 2, 4, 5, 6], 6: [1, 2, 3, 4, 5, 6], 7: [0, 1, 2, 3, 4, 5, 6] };
const WI_KEY = 'training-dashboard-whatif';
// the latest session of your main sport seeds the TSS per session
const lastRide = (DATA.recent || []).find((r) => (r.group ? r.group === MAIN : /bik|cycl|ride/i.test(r.type)) && Number(r.tss) > 0);
const SESSION = { bike: 'ride', run: 'run', swim: 'swim' }[MAIN] || 'session';
const WI_DEFAULT = { tss: lastRide ? Math.round(Number(lastRide.tss)) : 100, n: 5, target: DATA.goal.ctl, ramp: 0 };
let wi = { ...WI_DEFAULT };
try { Object.assign(wi, JSON.parse(localStorage.getItem(WI_KEY) || '{}')); } catch (e) {}
const today0 = () => dIdx.get(AS_OF) || daily[daily.length - 1];
function simulate({ tss, n, target, ramp }, maxDays = 365) {
  let { ctl, atl } = today0(); const out = []; let hit = null, minTsb = Infinity, peakAtl = 0;
  for (let i = 1; i <= maxDays; i++) {
    const ms = AS_OF + i * DAY, wd = (new Date(ms).getUTCDay() + 6) % 7, week = Math.floor((i - 1) / 7);
    const day = RIDE_DAYS[n].includes(wd) ? tss * Math.pow(1 + ramp / 100, week) : 0;
    const tsb = ctl - atl;                 // form = yesterday's CTL − ATL
    ctl += (day - ctl) * MODEL.k_ctl; atl += (day - atl) * MODEL.k_atl;
    out.push({ t: ms, tss: day, ctl, atl, tsb });
    minTsb = Math.min(minTsb, tsb); peakAtl = Math.max(peakAtl, atl);
    if (hit == null && ctl >= target) hit = ms;
  }
  return { out, hit, minTsb, peakAtl };
}
// smallest TSS per session that reaches the target by a given date (bisection)
function tssNeeded(byMs, p) {
  const days = Math.round((byMs - AS_OF) / DAY); if (days < 1) return null;
  let a = 0, b = 2000;
  if (simulate({ ...p, tss: b }, days).hit == null) return null;
  for (let k = 0; k < 30; k++) { const m = (a + b) / 2; if (simulate({ ...p, tss: m }, days).hit != null) b = m; else a = m; }
  return Math.ceil(b);
}
function buildWhatIfInputs() {
  const host = $('#wi-in'); host.replaceChildren();
  const num = (key, label, min, max, step, unit) => {
    const inp = h('input', { type: 'number', min, max, step, value: wi[key], id: 'wi-' + key });
    const rng = h('input', { type: 'range', min, max, step, value: wi[key] }); rng.setAttribute('aria-label', label);
    const set = (v) => { v = Math.min(max, Math.max(min, Number(v) || 0)); wi[key] = v; inp.value = v; rng.value = v; changed(); };
    inp.addEventListener('change', () => set(inp.value)); rng.addEventListener('input', () => set(rng.value));
    const lab = h('label', {}, label, h('div', { className: 'row' }, inp, unit ? h('span', { className: 'muted', textContent: unit }) : null, rng));
    lab.htmlFor = inp.id; return lab;
  };
  const seg = h('div', { className: 'seg' }); seg.setAttribute('role', 'group'); seg.setAttribute('aria-label', 'Sessions per week');
  const paintSeg = () => seg.querySelectorAll('button').forEach((b) => b.setAttribute('aria-pressed', String(Number(b.dataset.n) === wi.n)));
  for (let n = 1; n <= 7; n++) { const b = h('button', { type: 'button', textContent: n }); b.dataset.n = n; b.addEventListener('click', () => { wi.n = n; paintSeg(); changed(); }); seg.append(b); }
  paintSeg();
  const presets = h('div', { className: 'presets' });
  const preset = (label, vals) => { const b = h('button', { className: 'btn', type: 'button', textContent: label }); b.addEventListener('click', () => { Object.assign(wi, vals); buildWhatIfInputs(); changed(); }); presets.append(b); };
  if (lastRide) preset(`Last ${SESSION} (${Math.round(Number(lastRide.tss))} TSS)`, { tss: Math.round(Number(lastRide.tss)), ramp: 0 });
  preset('Reset', WI_DEFAULT);
  host.append(
    num('tss', 'TSS per session', 20, 400, 1, 'TSS'),
    h('label', {}, 'Sessions per week', seg),
    num('target', 'Target CTL', 30, 160, 1, 'CTL'),
    num('ramp', 'Increase session TSS each week', 0, 10, 0.5, '%'),
    presets,
    h('div', { className: 'muted', style: 'font-size:12px', textContent: lastRide ? `Last ${SESSION}: ${lastRide.start.slice(0, 10)}, ${lastRide.name}, ${fmtN(Number(lastRide.hours), 2)} h, IF ${lastRide.if || '–'}, ${Math.round(Number(lastRide.tss))} TSS.` : '' }));
}
let wiTimer;
function changed() { try { localStorage.setItem(WI_KEY, JSON.stringify(wi)); } catch (e) {} clearTimeout(wiTimer); wiTimer = setTimeout(renderWhatIf, 30); }
function renderWhatIf() {
  const S = simulate(wi), weeklyTss = Math.round(wi.tss * wi.n), ceiling = weeklyTss / 7;
  const days = S.hit ? Math.round((S.hit - AS_OF) / DAY) : null;
  const rules = DATA.readiness_rules || {}, tsbMin = rules.tsb_min ?? -30;
  const P = DATA.plan_info, planHit = P && planGoalHit && wi.target === DATA.goal.ctl ? planGoalHit : null;
  const box = (k, v, d, level) => h('div', { className: 'sig' }, h('div', { className: 'k', textContent: k }), h('div', { className: 'v', textContent: v }),
    level ? statusBadge(level[0], level[1]) : null, h('div', { className: 'd', textContent: d }));
  const firstTsb = Math.min(...S.out.slice(0, 28).map((d) => d.tsb));
  $('#wi-out').replaceChildren(
    box(`Reaches CTL ${wi.target}`, S.hit ? fmtD(S.hit, { day: 'numeric', month: 'short' }) : 'Never',
      S.hit ? `${(days / 7).toFixed(1)} weeks${planHit ? ` · plan: ${fmtD(planHit, { day: 'numeric', month: 'short' })}` : ''}` : 'within a year at this pattern',
      S.hit ? null : ['serious', 'Ceiling below target']),
    box('Ceiling CTL', fmtN(ceiling), `${weeklyTss} TSS/week ÷ 7${wi.ramp ? ' (before weekly increases)' : ''}`),
    box('Lowest form, first 4 weeks', (firstTsb > 0 ? '+' : '') + fmtN(firstTsb), `Plan rule: swap hard sessions below ${tsbMin}`,
      firstTsb < tsbMin ? ['serious', 'Below plan rule'] : firstTsb < -20 ? ['warning', 'Heavy load'] : ['good', 'Manageable']),
    box('Peak fatigue (ATL)', fmtN(S.peakAtl), `today ${fmtN(today0().atl)}`));
  // what it would take to hit the plan's date
  const note = $('#wi-note'); note.replaceChildren();
  const by = planHit || (S.hit ? null : AS_OF + 12 * 7 * DAY);
  if (by) {
    const need = tssNeeded(by, wi);
    note.textContent = need ? `To reach CTL ${wi.target} by ${fmtD(by, { day: 'numeric', month: 'short' })} at ${wi.n} sessions a week${wi.ramp ? ` and +${wi.ramp}%/week` : ''}, you'd need about ${need} TSS per session${need > wi.tss ? ` (${need - wi.tss} more than now)` : ' (you already do)'}.` : '';
  }
  // chart: actual last 6 weeks, then what-if vs plan
  const C = css('--s1'), A = css('--s2'), x0 = AS_OF - 42 * DAY;
  const endMs = Math.max(S.hit ? S.hit + 21 * DAY : AS_OF + 26 * 7 * DAY, planEnd);
  const sim = S.out.filter((d) => d.t <= endMs), hist = daily.filter((d) => d.t >= x0);
  const sIdx = new Map(sim.map((d) => [d.t, d]));
  // the training plan from today, to its end (a later plan follows on): the same model, on the plan's sessions
  const ahead = plan.filter((p) => p.t > AS_OF && p.projected_atl != null), planLine = (key, now) => [[AS_OF, now], ...ahead.map((p) => [p.t, p[key]])];
  legend($('#wi-legend'), [['Actual CTL', C], ['What-if CTL', C, 'dash'], ['What-if ATL', A, 'dash'],
    ...(ahead.length ? [['Plan CTL', C, 'dot'], ['Plan ATL', A, 'dot']] : []),
    [`Target ${wi.target}`, css('--ink2'), 'dash'], ['What-if daily TSS', css('--neutral'), 'box']]);
  const yMax = Math.max(wi.target + 10, ...sim.map((d) => Math.max(d.ctl, d.atl)), ...hist.map((d) => Math.max(d.ctl, d.atl)), ...ahead.map((p) => Math.max(p.projected_ctl, p.projected_atl))) * 1.05;
  const tsbs = sim.map((d) => d.tsb).concat(hist.map((d) => d.tsb));
  const tmin = Math.min(-20, ...tsbs), tmax = Math.max(20, ...tsbs);
  const markers = [[AS_OF, today0().ctl, 'Today']]; if (S.hit) markers.push([S.hit, sIdx.get(S.hit).ctl, `CTL ${wi.target}`]);
  timeChart($('#wi-chart'), {
    x0, x1: endMs, events: false,
    panels: [
      { height: 200, y: [0, yMax], layers: [
        { type: 'hline', y: wi.target, color: css('--ink2'), dash: '2 3' },
        { type: 'line', values: hist.map((d) => [d.t, d.atl]), color: A, width: 1.2 },
        { type: 'line', values: [[AS_OF, today0().atl], ...sim.map((d) => [d.t, d.atl])], color: A, width: 1.2, dash: true },
        { type: 'line', values: hist.map((d) => [d.t, d.ctl]), color: C, width: 2.5 },
        { type: 'line', values: [[AS_OF, today0().ctl], ...sim.map((d) => [d.t, d.ctl])], color: C, width: 2.5, dash: true },
        ...(ahead.length ? [{ type: 'line', values: planLine('projected_atl', today0().atl), color: A, width: 2, dash: 'dot' },
          { type: 'line', values: planLine('projected_ctl', today0().ctl), color: C, width: 2.75, dash: 'dot' }] : []),
        { type: 'marker', values: markers, color: C } ] },
      { height: 60, y: [tmin, tmax], label: 'Form (TSB)', ticks: [Math.round(tmin / 10) * 10, 0].filter((v, i, a) => a.indexOf(v) === i), layers: [
        { type: 'hline', y: tsbMin, color: css('--serious'), dash: '3 3' },
        { type: 'area', values: hist.concat(sim).map((d) => [d.t, d.tsb]), pos: css('--s1-light'), neg: css('--neg'), alpha: 0.7 } ] },
      { height: 50, y: [0, Math.max(150, ...sim.map((d) => d.tss))], label: 'Daily TSS', layers: [
        { type: 'bars', values: hist.map((d) => [d.t, d.tss]), color: css('--neutral'), alpha: 0.8 },
        { type: 'bars', values: sim.map((d) => [d.t, d.tss]), color: css('--neutral'), outline: true } ] },
    ],
    tooltip: (ms) => {
      const d = sIdx.get(ms) || dIdx.get(ms), p = pIdx.get(ms), isSim = sIdx.has(ms);
      if (!d) return null;
      const rows = [{ value: fmtN(d.ctl, 1), label: isSim ? 'What-if CTL' : 'Actual CTL', color: C, dash: isSim },
        { value: fmtN(d.atl, 1), label: 'Fatigue (ATL)', color: A, dash: isSim },
        { value: (d.tsb > 0 ? '+' : '') + fmtN(d.tsb, 1), label: 'Form (TSB)' }, { value: fmtN(d.tss), label: 'TSS' }];
      if (p && p.projected_atl != null) rows.push({ value: fmtN(p.projected_ctl, 1), label: 'Plan CTL', color: C, dash: 'dot' }, { value: fmtN(p.projected_atl, 1), label: 'Plan ATL', color: A, dash: 'dot' });
      return { title: fmtD(ms, { weekday: 'short', day: 'numeric', month: 'short', year: 'numeric' }) + (isSim ? ' · what-if' : ''), rows };
    },
  });
}

