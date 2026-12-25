// ---------------- long rides (ADR 0086): the best power after a lot of work beside the best while fresh, and heart-rate drift
const durRides = (DATA.durability || []).map((r) => ({ uid: r[0], t: t(r[1]), setting: r[2], kj: r[3], fresh: { 300: r[4], 1200: r[6] }, tired: { 300: r[5], 1200: r[7] }, drift: r[8], np: [r[9], r[10]], hr: [r[11], r[12]] }));
// fresh bests of every ride: a test or a short hard one is often the best there is. A long ride's own count only if started fresh
const durLong = new Set(durRides.map((r) => r.uid));
const freshRides = [...durRides, ...LOG.filter((a) => a.group === 'bike' && !durLong.has(a.uid)).map((a) => ({ t: t(a.start.slice(0, 10)), fresh: { 300: Math.round(a.best_300s_w) || null, 1200: Math.round(a.best_1200s_w) || null } }))];
const DUR_DAYS = 90, DUR_LEAST = 3, DRIFT_OK = 5;   // the window a best or a middle value is taken over, and the rides it needs
const durBefore = (ms, ok, rides = durRides) => rides.filter((r) => r.t <= ms && r.t > ms - DUR_DAYS * DAY && ok(r));
const middle = (v) => { const s = [...v].sort((a, b) => a - b), n = s.length; return n ? (s[(n - 1) >> 1] + s[n >> 1]) / 2 : null; };
// the best fresh and tired over the 90 days up to a day; null where too few rides went far enough to compare
function durBest(ms, s) {
  const late = durBefore(ms, (r) => r.tired[s]), all = durBefore(ms, (r) => r.fresh[s], freshRides);
  if (late.length < DUR_LEAST || !all.length) return null;
  return { fresh: Math.max(...all.map((r) => r.fresh[s])), tired: Math.max(...late.map((r) => r.tired[s])), n: late.length };
}
const driftMid = (ms) => { const v = durBefore(ms, (r) => r.drift != null).map((r) => r.drift); return v.length < DUR_LEAST ? null : middle(v); };
const weekSteps = (x0, x1) => { const out = []; for (let ms = x1; ms >= x0; ms -= 7 * DAY) out.unshift(ms); return out; };
const nearestRide = (rides, ms) => { const r = rides.reduce((a, b) => (!a || Math.abs(b.t - ms) < Math.abs(a.t - ms) ? b : a), null); return r && Math.abs(r.t - ms) <= 10 * DAY ? r : null; };
const rideName = (r) => (LOG.find((a) => a.uid === r.uid) || {}).name || 'Ride';
const longDate = (ms) => fmtD(ms, { weekday: 'short', day: 'numeric', month: 'short', year: 'numeric' });
const held = (b) => `${Math.round(100 * b.tired / b.fresh)}%`;

let durSecs = 1200;
const durButtons = document.querySelectorAll('#dur-by button');
durButtons.forEach((b) => b.addEventListener('click', () => { durSecs = Number(b.dataset.s); renderDurability(); }));
function renderDurability() {
  if ($('#sec-durability').hidden) return;
  const s = durSecs, x0 = Math.max(lo(), durRides[0].t), x1 = AS_OF, F = css('--s1'), T = css('--s2');
  durButtons.forEach((b) => b.setAttribute('aria-pressed', String(Number(b.dataset.s) === s)));
  const now = durBest(AS_OF, s), then = durBest(AS_OF - 365 * DAY, s), say = (b) => `${b.fresh} W fresh and ${b.tired} W tired (${held(b)})`;
  $('#dur-desc').textContent = `Best ${s / 60} minutes started fresh (before 1,000 kJ, or on a shorter ride) and tired (after 1,500 kJ), over the 90 days up to each date. `
    + (now ? `Now: ${say(now)}.${then ? ` A year ago: ${say(then)}.` : ''} ` : 'Too few long rides in the last 90 days to compare. ')
    + (now && now.tired >= now.fresh ? 'You went as hard late in a ride as fresh, so you probably have more in you fresh.' : 'It only knows the efforts you made: a gap can mean you never went hard late in a ride.');
  legend($('#dur-legend'), [['Fresh', F, ''], ['Tired', T, ''], ['One ride, tired', T, 'dotk']]);
  const steps = weekSteps(x0, x1).map((ms) => [ms, durBest(ms, s)]), dots = durRides.filter((r) => r.t >= x0 && r.tired[s]);
  const v = [...dots.map((r) => r.tired[s]), ...steps.flatMap(([, b]) => (b ? [b.fresh, b.tired] : []))];
  table($('#dur-table'), ['Date', 'Ride', 'Work', 'Fresh', 'Tired'], dots.slice(-26).reverse().map((r) => [fmtD(r.t), rideName(r), `${fmtN(r.kj)} kJ`, r.fresh[s] ? `${r.fresh[s]} W` : '–', `${r.tired[s]} W`]), [2, 3, 4]);
  if (!v.length) { $('#dur').textContent = 'No ride in this range went past 1,500 kJ with an effort this long after it.'; return; }
  timeChart($('#dur'), { x0, x1, panels: [{ height: 190, y: [Math.floor(Math.min(...v) / 20) * 20, Math.ceil(Math.max(...v) / 20) * 20 + 5], layers: [
    { type: 'dots', values: dots.map((r) => [r.t, r.tired[s]]), color: T, r: 3, alpha: 0.4 },
    { type: 'line', values: steps.map(([ms, b]) => [ms, b && b.fresh]), color: F }, { type: 'line', values: steps.map(([ms, b]) => [ms, b && b.tired]), color: T }] }],
  tooltip: (ms) => {
    const b = durBest(ms, s), r = nearestRide(dots, ms);
    if (!b && !r) return null;
    return { title: longDate(ms), rows: [...(b ? [{ value: `${b.fresh} W`, label: 'fresh, best in 90 days', color: F }, { value: `${b.tired} W`, label: `tired, best of ${b.n} rides · ${held(b)}`, color: T }] : []),
      ...(r ? [{ value: `${r.tired[s]} W`, label: `${clip(rideName(r), 30)}, ${fmtD(r.t)} · ${fmtN(r.kj)} kJ` }] : [])] };
  } });
}
function renderDrift() {
  if ($('#sec-drift').hidden) return;
  const rides = durRides.filter((r) => r.drift != null), x0 = Math.max(lo(), rides[0].t), x1 = AS_OF, C = css('--s1');
  const now = driftMid(AS_OF), sel = rides.filter((r) => r.t >= x0), pct = (x) => `${fmtN(x, 1)}%`;
  $('#drift-desc').textContent = 'How much less power each heartbeat gives in the second half of a ride. Lower is better; under about 5% is usually taken as a solid endurance base. '
    + 'Only rides of 75 minutes or more whose halves were within 10% on power. Heat, too little drink and coffee stops raise it too. '
    + (now == null ? 'Too few steady rides in the last 90 days for a middle value.' : `Middle of the last 90 days: ${pct(now)}.`);
  legend($('#drift-legend'), [['Steady ride', C, 'dotk'], ['Middle of 90 days', C, ''], ['5%', css('--ink2'), 'dash']]);
  table($('#drift-table'), ['Date', 'Ride', 'Drift', 'Power, by half', 'Heart rate, by half'], sel.slice(-26).reverse().map((r) => [fmtD(r.t), rideName(r), pct(r.drift), `${r.np.join(' → ')} W`, `${r.hr.join(' → ')} bpm`]), [2, 3, 4]);
  if (!sel.length) { $('#drift').textContent = 'No steady long rides in this range.'; return; }
  const v = sel.map((r) => r.drift);
  timeChart($('#drift'), { x0, x1, panels: [{ height: 190, y: [Math.min(-5, Math.floor(Math.min(...v))), Math.max(10, Math.ceil(Math.max(...v)))], fmt: (x) => x + '%', layers: [
    { type: 'hline', y: DRIFT_OK, color: css('--ink2') }, { type: 'dots', values: sel.map((r) => [r.t, r.drift]), color: C, r: 3.5, alpha: 0.5 },
    { type: 'line', values: weekSteps(x0, x1).map((ms) => [ms, driftMid(ms)]), color: C }] }],
  tooltip: (ms) => {
    const r = nearestRide(sel, ms);
    if (!r) return null;
    const mid = driftMid(r.t);
    return { x: r.t, title: longDate(r.t), rows: [{ value: pct(r.drift), label: `${clip(rideName(r), 30)}${r.setting === 'indoor' ? ' (indoor)' : ''}`, color: C },
      { value: `${r.np.join(' → ')} W`, label: 'normalised power, by half' }, { value: `${r.hr.join(' → ')} bpm`, label: 'heart rate, by half' }, ...(mid == null ? [] : [{ value: pct(mid), label: 'middle of the 90 days before' }])] };
  } });
}
