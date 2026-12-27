// ---------------- time in zones (ADR 0072): each week's hours by zone, and a planned session's work against what was done
const ZKEYS = ['z1', 'z2', 'z3', 'z4', 'z5', 'z6'], ZONES_BY = DATA.zones || {};   // uid -> [basis, minutes in z1 to z6]
const zoneName = (k) => `${k.toUpperCase()} ${(DATA.zone_names || {})[k] || ''}`.trim();
const zoneRow = (a) => ZONES_BY[a.uid];
const minsFrom = (z, k) => z.slice(1 + ZKEYS.indexOf(k)).reduce((x, v) => x + v, 0);   // minutes in zone k or above
// a session's work ([zone, planned minutes]) and the minutes its activities spent at that zone or above, or null
const ZONE_BASIS = { power: 'power', speed: 'pace', hr: 'heart rate' };
function workDone(work, acts) {
  const zs = acts.map(zoneRow).filter(Boolean);
  if (!work || !zs.length) return null;
  return { zone: work[0], planned: work[1], done: zs.reduce((x, z) => x + minsFrom(z, work[0]), 0), hr: minsFrom(zs.filter((z) => z[0] === 'hr').reduce((x, z) => x.map((v, i) => i ? v + z[i] : v), ['', 0, 0, 0, 0, 0, 0]), 'z1') > 0.2 * zs.reduce((x, z) => x + minsFrom(z, 'z1'), 0) };   // not for a commute beside the ride
}
// the bars: hours, or each zone's share of the week's zoned time; this browser remembers it
const ZN_KEY = 'trainingload-zones-by';
let zonesBy = (() => { try { return localStorage.getItem(ZN_KEY) === 'share' ? 'share' : 'hours'; } catch (e) { return 'hours'; } })();
const znButtons = document.querySelectorAll('#zn-by button');
znButtons.forEach((b) => b.addEventListener('click', () => {
  zonesBy = b.dataset.by;
  try { localStorage.setItem(ZN_KEY, zonesBy); } catch (e) {}
  renderZones();
}));
const zoneSport = (a) => (a.group === 'bike' || a.group === 'run' ? a.group : 'other');   // every sport but these two goes by heart rate
function renderZones() {
  const withZ = LOG.filter(zoneRow);
  if (!withZ.length) return;   // no card then (app.js)
  renderZoneSets();
  const sports = ['bike', 'run', 'other'].filter((s) => withZ.some((a) => zoneSport(a) === s));
  const g = sportSwitch($('#zn-sports'), 'zones', sports.length > 1 ? ['all', ...sports] : sports, renderZones, 'all'), all = g === 'all';
  const x0 = Math.max(lo(), firstDate) - 6 * DAY, x1 = weekEnd(AS_OF), weeks = new Map();
  for (const a of withZ) {
    const wk = weekOf(t(a.start)), z = zoneRow(a);
    if ((!all && zoneSport(a) !== g) || wk < x0) continue;
    const w = weeks.get(wk) || { t: wk, z: ZKEYS.map(() => 0), n: 0, hr: 0, by: {} };
    ZKEYS.forEach((_, i) => { w.z[i] += z[i + 1]; }); w.n++; w.by[zoneSport(a)] = (w.by[zoneSport(a)] || 0) + minsFrom(z, 'z1'); if (z[0] === 'hr') w.hr++;
    weeks.set(wk, w);
  }
  const sel = [...weeks.values()].sort((a, b) => a.t - b.t), colors = ZKEYS.map((k) => css('--' + k));
  const total = (w) => w.z.reduce((x, v) => x + v, 0), share = zonesBy === 'share', pct = (w, i) => 100 * w.z[i] / (total(w) || 1);
  znButtons.forEach((b) => b.setAttribute('aria-pressed', String(b.dataset.by === zonesBy)));
  $('#zn-desc').textContent = `${share ? 'Share of each Monday-week’s time' : 'Hours per Monday-week'} in each zone, ${all ? 'all activities together, by power or pace where a ride or run has it and by heart rate otherwise' : g === 'other' ? 'everything but rides and runs, by heart rate' : g === 'run' ? 'by pace on flat runs and by heart rate on trails, hills and runs without a threshold pace' : 'by power where the ride has it and by heart rate otherwise'}, against your thresholds${all ? ' for that sport' : ''} on the day.${all || g === 'other' ? ' A session recorded without any of these is left out.' : ''} Heart rate lags, so it shows less of short hard efforts. Click a zone in the key to highlight it.`;
  legend($('#zn-legend'), ZKEYS.map((k, i) => [zoneName(k), colors[i], 'box', k]), $('#zones'));
  if (!sel.length) { $('#zones').textContent = 'No sessions with samples in this range.'; $('#zn-table').replaceChildren(); return; }
  timeChart($('#zones'), { x0, x1,
    panels: [{ height: 220, y: [0, share ? 100 : Math.max(1, ...sel.map((w) => total(w) / 60)) * 1.1], fmt: (v) => v + (share ? '%' : 'h'), layers: [
      { type: 'stack', values: sel.map((w) => [w.t, w.z.map((v, i) => share ? pct(w, i) : v / 60)]), colors, keys: ZKEYS, widthDays: 5 } ] }],
    tooltip: (ms) => {
      const w = weeks.get(weekOf(ms));
      if (!w) return null;
      return { x: w.t + 2.5 * DAY, title: 'Week of ' + fmtD(w.t, { day: 'numeric', month: 'short', year: 'numeric' }), rows: [
        { value: durH(total(w) / 60), label: `${w.n} session${w.n === 1 ? '' : 's'}${w.hr ? ` · ${w.hr} by heart rate` : ''}` },
        ...(all ? sports.filter((s) => w.by[s]).map((s) => ({ value: durH(w.by[s] / 60), label: sportName(s) })) : []),
        ...ZKEYS.map((k, i) => ({ value: share ? fmtN(pct(w, i)) + '%' : durH(w.z[i] / 60), label: `${zoneName(k)} · ${share ? durH(w.z[i] / 60) : fmtN(pct(w, i)) + '%'}`, color: colors[i], k })).reverse()] };
    } });
  table($('#zn-table'), ['Week of', ...ZKEYS.map(zoneName), 'Sessions'],
    sel.slice(-26).reverse().map((w) => [fmtD(w.t), ...w.z.map((v, i) => share ? fmtN(pct(w, i)) + '%' : durH(v / 60)), String(w.n)]), [1, 2, 3, 4, 5, 6, 7]);
}
// ---------------- how the zones are set (ADR 0095): each set in the athlete's units, and a form to choose another method or own limits
const ZSET_SPORT = { bike: 'Cycling', run: 'Running', other: 'Other sports' }, ZSET_UNIT = { power: 'W', hr: 'bpm' };
const zsetPace = (v) => `${Math.floor(v / 60)}:${String(Math.round(v % 60)).padStart(2, '0')}`;
const zsetVal = (ch, v) => v == null ? '' : ch === 'speed' ? zsetPace(v) : String(v);
function zsetRange(ch, r) {   // paces in the unit chosen for running, the faster first
  if (!r) return 'not used';
  const [lo, hi] = r, pace = ch === 'speed', u = pace ? '' : ` ${ZSET_UNIT[ch]}`, v = (x) => pace ? U.runPace(x) : String(x);
  if (pace) return lo == null ? `slower than ${v(hi)}` : hi == null ? `faster than ${v(lo)}` : `${v(hi).split('/')[0].trim()}–${v(lo)}`;
  return lo == null ? `under ${v(hi)}${u}` : hi == null ? `${v(lo)}+${u}` : `${v(lo)}–${v(hi)}${u}`;
}
const zsetEdges = (tops) => ZKEYS.map((_, i) => i && tops[i - 1] == null ? null : [i ? tops[i - 1] : null, i < tops.length ? tops[i] : null]);
const zsetTable = (heads, rows) => h('div', { className: 'scroll' }, h('table', {}, h('thead', {}, h('tr', {}, ...heads.map((c) => h('th', { textContent: c })))),
  h('tbody', {}, ...rows.map((r) => h('tr', {}, ...r.map((c) => h('td', { textContent: c })))))));
function renderZoneSets() {
  const sets = DATA.zone_tables || [];
  $('#zn-set').hidden = !sets.length;
  $('#zn-sets').replaceChildren(...sets.map((s) => h('div', { className: 'zn-one' }, h('h3', { textContent: `${ZSET_SPORT[s.sport]} by ${ZONE_BASIS[s.channel]}` }),
    h('p', { className: 'desc', textContent: s.name + (s.max_hr ? `, from a maximum of ${s.max_hr} bpm` : '') + '.' }),
    zsetTable(ZKEYS.map(zoneName), [zsetEdges(s.tops).map((r) => zsetRange(s.channel, r))]),
    LIVE ? h('button', { type: 'button', className: 'btn small', textContent: 'Change', ariaLabel: `Change the zones for ${ZSET_SPORT[s.sport].toLowerCase()} by ${ZONE_BASIS[s.channel]}`, onclick: () => openZones(s) }) : null)),
    h('p', { className: 'desc', textContent: 'They follow your thresholds. Changing them changes time in zones, past sessions too, and the targets of planned sessions; no session’s TSS changes.' }));
}
function goZones() {
  if ($('#sec-zones').hidden) {   // no session has samples yet: the form without the card
    const s = (DATA.zone_tables || [])[0];
    if (s) openZones(s);
    return;
  }
  goSection('sec-zones');
  $('#zn-set').open = true;
}
function openZones(s) {
  const pace = s.channel === 'speed', unit = ZSET_UNIT[s.channel];
  const prep = (b) => {
    const own = b.method === 'own', needs = (DATA.zone_methods[s.channel].find((m) => m[0] === b.method) || [])[2];
    return { sport: s.sport, by: s.channel, method: b.method, ...(needs ? { max_hr: b.max_hr } : {}), ...(own ? { tops: [1, 2, 3, 4, 5].map((i) => b['top' + i]).filter(Boolean) } : {}) };
  };
  tlDialog({ title: `${ZSET_SPORT[s.sport]} zones by ${ZONE_BASIS[s.channel]}`, op: 'zones.set', prep,
    intro: `Worked out from your threshold (${pace ? U.runPace(s.anchor) : `${s.anchor} ${unit}`}), so they move when it does. The preview shows the zones before and after.`, fields: [
      { name: 'method', label: 'Method', type: 'select', wide: true, value: s.method, options: DATA.zone_methods[s.channel].map(([id, name]) => [id, name]) },
      ...(s.channel === 'hr' ? [{ name: 'max_hr', label: 'Maximum heart rate, bpm', type: 'number', value: s.max_hr || '', hint: 'The highest you have really seen, not 220 minus your age' }] : []),
      ...[1, 2, 3, 4, 5].map((i) => ({ name: 'top' + i, label: `Z${i} up to` + (pace ? '' : `, ${unit}`), type: pace ? 'pace' : 'number', value: zsetVal(s.channel, s.tops[i - 1]),
        ...(i === 5 && s.channel === 'hr' ? { hint: 'Blank: five zones' } : {}) }))] });
  const form = $('#tl-dlg form'), method = form.elements.method, show = () => {
    const needs = (DATA.zone_methods[s.channel].find((m) => m[0] === method.value) || [])[2];
    for (const el of form.elements) if (el.name === 'max_hr') el.closest('label').hidden = !needs; else if (el.name.startsWith('top')) el.closest('label').hidden = method.value !== 'own';
  };
  method.addEventListener('change', show); show();
}
function zoneChange(r) {   // the preview: the zones before and after, and the time in each
  const ch = r.zones.channel, m = r.time, out = [zsetTable(['Zone', 'Now', 'New', ...(m ? ['Time now', 'New time'] : [])], r.zones.rows.map((x) =>
    [zoneName(x.zone), zsetRange(ch, x.before), zsetRange(ch, x.after), ...(m ? [durH(m.before[x.zone] / 60), durH(m.after[x.zone] / 60)] : [])]))];
  if (m) out.push(h('div', { className: 'muted', textContent: `Time is the last ${m.days} days’. ${fmtN(m.sessions)} session${m.sessions === 1 ? '' : 's'} in all change; no session’s TSS does.` }));
  return out;
}
