const $ = (s) => document.querySelector(s);
const NS = 'http://www.w3.org/2000/svg';
const DAY = 864e5;
const t = (s) => Date.parse(s.slice(0, 10) + 'T00:00:00Z');
const css = (v) => getComputedStyle(document.documentElement).getPropertyValue(v).trim();
const fmtD = (ms, o = { day: 'numeric', month: 'short', year: 'numeric' }) => new Date(ms).toLocaleDateString('en-GB', { timeZone: 'UTC', ...o });
const fmtN = (v, d = 0) => v == null || Number.isNaN(v) ? '–' : Number(v).toFixed(d);
// display units (the data is metric; only rendering converts). Stored per browser, like the theme.
const UNITS_KEY = 'training-dashboard-units';
const UNIT_CHOICES = {   // setting -> [label, [[value, button text], ...]]; the first value is the metric default
  distance: ['Distance and speed', [['km', 'km · km/h'], ['mi', 'mi · mph']]],
  elevation: ['Elevation', [['m', 'm'], ['ft', 'ft']]],
  run_pace: ['Running pace', [['km', 'min/km'], ['mi', 'min/mi']]],
  swim_pace: ['Swimming pace', [['m', '/100 m'], ['yd', '/100 yd']]] };
const METRIC = Object.fromEntries(Object.entries(UNIT_CHOICES).map(([k, [, o]]) => [k, o[0][0]]));
const IMPERIAL = Object.fromEntries(Object.entries(UNIT_CHOICES).map(([k, [, o]]) => [k, o[1][0]]));
let units = { ...METRIC };
try { const saved = JSON.parse(localStorage.getItem(UNITS_KEY) || '{}'); for (const k in METRIC) if (UNIT_CHOICES[k][1].some(([v]) => v === saved[k])) units[k] = saved[k]; } catch (e) {}
const KM_PER_MI = 1.609344, FT_PER_M = 3.28084, M_PER_YD = 0.9144;
const mmss = (s) => { s = Math.round(s); return `${Math.floor(s / 60)}:${String(s % 60).padStart(2, '0')}`; };
const paceBy = (text, k) => { const [m, s] = text.split(':'); return mmss((+m * 60 + +s) * k); };
const U = {
  distUnit: () => units.distance,
  dist: (km, d = 1) => km === '' || km == null || Number.isNaN(Number(km)) ? '–' : fmtN(Number(km) / (units.distance === 'mi' ? KM_PER_MI : 1), d),
  speed: (kmh) => `${fmtN(kmh / (units.distance === 'mi' ? KM_PER_MI : 1), 1)} ${units.distance === 'mi' ? 'mph' : 'km/h'}`,
  elev: (m) => m === '' || m == null ? '–' : fmtN(Number(m) * (units.elevation === 'ft' ? FT_PER_M : 1)),
  elevUnit: () => units.elevation,
  runPaceUnit: () => units.run_pace === 'mi' ? '/mi' : '/km',
  runPaceV: (sPerKm) => mmss(sPerKm * (units.run_pace === 'mi' ? KM_PER_MI : 1)),
  runPace: (sPerKm) => U.runPaceV(sPerKm) + U.runPaceUnit(),
  swimPace: (sPer100m) => mmss(sPer100m * (units.swim_pace === 'yd' ? M_PER_YD : 1)) + (units.swim_pace === 'yd' ? '/100yd' : '/100m'),
  // text written per km or per 100 m ('5:10-4:45/km'), in the units chosen
  text: (s) => String(s ?? '').replace(/(\d{1,2}:\d\d)((?:\s*[-–]\s*)(\d{1,2}:\d\d))?(\s*)\/\s?(km|100\s?m)\b/g, (all, a, rest, b, gap, per) => {
    const run = per === 'km', to = run ? units.run_pace === 'mi' && KM_PER_MI : units.swim_pace === 'yd' && M_PER_YD;
    return to ? paceBy(a, to) + (b ? rest.replace(b, paceBy(b, to)) : '') + gap + (run ? '/mi' : '/100yd') : all;
  }),
  // running paces in a form: shown and typed in the unit chosen, kept per km. One typed with its unit ('4:20/km') is taken as that
  paceOut: (v) => units.run_pace === 'mi' ? String(v ?? '').replace(/\d{1,2}:\d\d/g, (x) => paceBy(x, KM_PER_MI)) : v,
  paceIn: (v) => String(v ?? '').replace(/(\d{1,2}:\d\d)(?!\d)(?:\s*\/\s*(km|mi)\b)?/g, (all, x, per) => (per || units.run_pace) === 'mi' ? paceBy(x, 1 / KM_PER_MI) : x) };
const el = (tag, attrs = {}, parent) => { const e = document.createElementNS(NS, tag); for (const k in attrs) e.setAttribute(k, attrs[k]); if (parent) parent.appendChild(e); return e; };
const h = (tag, props = {}, ...kids) => { const e = document.createElement(tag); Object.assign(e, props); for (const k of kids) if (k != null) e.append(k); return e; };
// Where you were when a change reloaded the page (keepPlace in changes.js), used once: {tab, y, cal, all}.
const PLACE = (() => {
  try {
    const p = JSON.parse(sessionStorage.getItem('training-dashboard-place') || 'null');
    sessionStorage.removeItem('training-dashboard-place');
    return p && Date.now() - p.at < 60000 ? p : {};
  } catch { return {}; }
})();
const AS_OF = t(DATA.as_of);
const MODEL = DATA.model || { k_ctl: 1 - Math.exp(-1 / 42), k_atl: 1 - Math.exp(-1 / 7) };   // trainingload/domain/load.py
// How past sessions' scores used thresholds (Analysis 3.6+): each session uses the values in force on its day.
function scoredWith(sw) {
  if (!sw) return null;   // runs before Analysis 3.6 used today's thresholds for every session
  const word = { config: 'from config.json', source: 'from a source', estimate: 'estimated', backfill: 'back-filled' };
  const name = { ftp_w: 'FTP', lthr: 'LTHR', resting_hr: 'resting HR', run_ftp_w: 'run FTP', run_lthr: 'run LTHR',
    run_threshold_pace: 'run threshold pace', swim_css: 'swim CSS' };
  const parts = Object.entries(sw).filter(([, v]) => Object.keys(v).length)
    .map(([k, v]) => `${name[k] || k}: ${Object.entries(v).map(([b, n]) => `${n} ${word[b] || b}`).join(', ')}`);
  const back = Object.values(sw).reduce((t, v) => t + (v.backfill || 0), 0);
  return h('li', { textContent: `Past sessions are scored with the thresholds in force on their day (${parts.join('; ') || 'none needed'}).`
    + (back ? ' Back-filled means no value is known for that date, so the earliest known one was used; add dated values under config.json → thresholds.history for more accurate history.' : '') });
}
// a plan's working thresholds: " · working FTP 250 W · working run threshold pace 4:15/km"
function workingText(w) {
  const fmt = { ftp_w: ['FTP', (v) => `${v} W`], lthr: ['LTHR', (v) => v], resting_hr: ['resting HR', (v) => v],
    run_ftp_w: ['run FTP', (v) => `${v} W`], run_lthr: ['run LTHR', (v) => v],
    run_threshold_pace: ['run threshold pace', U.runPace], swim_css: ['swim CSS', U.swimPace] };
  return Object.entries(w).filter(([k]) => fmt[k]).map(([k, v]) => ` · working ${fmt[k][0]} ${fmt[k][1](v)}`).join('');
}
// run and swim thresholds in force (Analysis 3.7+), for the provenance line: "run LTHR 176, run threshold pace 4:30/km, "
function sportThresholds(th) {
  return [['run_ftp_w', 'run FTP', (v) => `${v} W`], ['run_lthr', 'run LTHR', (v) => v],
    ['run_threshold_pace', 'run threshold pace', U.runPace], ['swim_css', 'swim CSS', U.swimPace]]
    .filter(([k]) => th[k]).map(([k, n, f]) => `${n} ${f(th[k])}, `).join('');
}
// " · 3.57 W/kg (70.0 kg)": a power per kg of today's weight, when a recent weigh-in gives one (ADR 0037)
const perKg = (w) => { const k = (DATA.tiles || {}).weight_now; return w && k ? ` · ${fmtN(w / k.kg, 2)} W/kg (${fmtN(k.kg, 1)} kg)` : ''; };
const CAPS = DATA.caps || { hrv: true, rhr: true, sleep: true, sleep_need: true, power: true, ef: true, activity_sources: {} };
const NEED_TXT = CAPS.sleep_need ? ' The dashed line is the sleep need your device estimates.' : '';
const STATUS = { good: ['--good', '✓'], warning: ['--warning', '!'], serious: ['--serious', '▲'], critical: ['--critical', '✕'], neutral: ['--neutral', '•'] };

