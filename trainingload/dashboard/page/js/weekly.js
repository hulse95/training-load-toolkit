// ---------------- weekly volume; a week picked in it can be opened in the activity log
const weekOf = (ms) => ms - ((new Date(ms).getUTCDay() + 6) % 7) * DAY;   // Monday of that week
const weekEnd = (ms) => weekOf(ms) + 7 * DAY - 1;   // its last moment: a chart by week ends there, so its last bar fits
let actWeek = null;
function setActWeek(wk) { actWeek = wk; renderWeekly(); }
function showWeek(wk) { actFilter.set({ from: wk, to: wk + 6 * DAY }); goSection('sec-activities'); }   // in the activity log
const clearLink = () => { const a = h('a', { href: '#', textContent: 'clear' }); a.addEventListener('click', (ev) => { ev.preventDefault(); setActWeek(null); }); return a; };
// what the bars measure: hours or TSS (a distance says little across sports); this browser remembers it
const WK_KEY = 'trainingload-week-by';
let weekBy = (() => { try { return localStorage.getItem(WK_KEY) === 'tss' ? 'tss' : 'hours'; } catch (e) { return 'hours'; } })();
const wkButtons = document.querySelectorAll('#wk-by button');
wkButtons.forEach((b) => b.addEventListener('click', () => {
  weekBy = b.dataset.by;
  try { localStorage.setItem(WK_KEY, weekBy); } catch (e) {}
  renderWeekly();
}));
// each week's TSS by sport, from its activities; what they don't explain (a run that doesn't list them all) is other
const weekTss = new Map(weekly.map((w) => [w.t, {}]));
for (const a of LOG) {
  const by = weekTss.get(weekOf(t(a.start))), g = SPORTS[a.group] ? a.group : 'other';
  if (by) by[g] = (by[g] || 0) + (Number(a.tss) || 0);
}
for (const w of weekly) {
  const by = weekTss.get(w.t), rest = (w.tss || 0) - Object.values(by).reduce((x, v) => x + v, 0);
  if (rest > Math.max(2, w.n)) by.other = (by.other || 0) + rest;   // more than rounding
}
function renderWeekly() {
  const tss = weekBy === 'tss', sportHours = (w, g) => (w.by[g] || [0])[0] || 0, sportTss = (w, g) => weekTss.get(w.t)[g] || 0;
  const of = tss ? sportTss : sportHours, hText = (v) => fmtN(v, 1) + ' h', tText = (v) => fmtN(v) + ' TSS';
  wkButtons.forEach((b) => b.setAttribute('aria-pressed', String(b.dataset.by === weekBy)));
  $('#wk-desc').textContent = `${tss ? 'Training load (TSS)' : 'Hours'} per Monday-week by sport. Outlined bars are planned weeks. Click a sport in the key to highlight it, or a week to list its activities.`;
  const x0 = Math.max(lo(), firstDate) - 6 * DAY, x1 = weekEnd(Math.max(AS_OF, planEnd));
  const sel = weekly.filter((w) => w.t >= x0);
  const groups = Object.keys(SPORTS).filter((g) => sel.some((w) => w.by[g] || sportTss(w, g)));
  const pw = planWeeks.filter((w) => w.t >= x0);
  const maxY = Math.max(tss ? 100 : 5, ...sel.map((w) => w[weekBy]), ...pw.map((w) => w[weekBy])) * 1.1;
  legend($('#wk-legend'), [...groups.map((g) => [sportName(g), sportColor(g), 'box', g]), ['Planned', css('--ink2'), 'dash', 'planned']], $('#weekly'));
  timeChart($('#weekly'), { x0, x1,
    panels: [{ height: 250, y: [0, maxY], fmt: (v) => tss ? fmtN(v) : v + 'h', layers: [
      ...(actWeek != null ? [{ type: 'bars', values: [[actWeek, maxY]], color: css('--s1'), alpha: 0.12, widthDays: 5, gap: 0 }] : []),   // the picked week
      { type: 'stack', values: sel.map((w) => [w.t, groups.map((g) => of(w, g))]), colors: groups.map(sportColor), keys: groups, widthDays: 5 },
      { type: 'bars', values: pw.map((w) => [w.t, w[weekBy]]), color: css('--ink2'), outline: true, widthDays: 5, key: 'planned' } ] }],
    pick: (ms) => { const wk = weekOf(ms); setActWeek(wk === actWeek || !weekly.some((q) => q.t === wk) ? null : wk); },
    tooltip: (ms) => {
      const wk = weekOf(ms);
      const w = weekly.find((q) => q.t === wk), p = planWeeks.find((q) => q.t === wk);
      if (!w && !p) return null;
      const rows = [];
      const both = (hrs, load) => tss ? [tText(load), hText(hrs)] : [hText(hrs), tText(load)];   // the bars' measure first
      if (w) rows.push({ value: both(w.hours, w.tss)[0], label: `total · ${both(w.hours, w.tss)[1]} · ${w.n} activit${w.n === 1 ? 'y' : 'ies'}` },
        ...groups.filter((g) => w.by[g] || sportTss(w, g)).map((g) => {
          const [first, second] = both(sportHours(w, g), sportTss(w, g)), km = (w.by[g] || [])[1];
          return { value: first, label: `${sportName(g).toLowerCase()} · ${second}${km ? ` · ${U.dist(km, 0)} ${U.distUnit()}` : ''}`, color: sportColor(g), k: g };
        }));
      if (p) rows.push({ value: both(p.hours, p.tss)[0], label: `planned · ${both(p.hours, p.tss)[1]} · wk ${p.week} ${p.phase}`, color: css('--ink2'), dash: true, k: 'planned' });
      return { x: wk + 2.5 * DAY, title: 'Week of ' + fmtD(wk, { day: 'numeric', month: 'short', year: 'numeric' }), rows };
    } });
  const pickNote = $('#wk-pick');
  if (actWeek == null) pickNote.replaceChildren();
  else {
    const n = LOG.filter((a) => weekOf(t(a.start)) === actWeek).length;
    const go = h('a', { href: '#sec-activities', textContent: n ? `show ${n} ${n > 1 ? 'activities' : 'activity'} in the activity log` : 'this page doesn’t hold its activities' });
    go.addEventListener('click', (ev) => { ev.preventDefault(); showWeek(actWeek); });
    pickNote.replaceChildren(`Week of ${fmtD(actWeek)} selected: `, go, ' · ', clearLink());
  }
  const rows = sel.slice(-26).reverse().map((w) => [fmtD(w.t), fmtN(w.hours, 1), ...groups.map((g) => of(w, g) ? fmtN(of(w, g), tss ? 0 : 1) : '–'), fmtN(w.tss), String(w.n)]);
  table($('#wk-table'), ['Week of', 'Hours', ...groups.map((g) => sportName(g) + (tss ? ' TSS' : ' h')), 'TSS', 'Activities'], rows, [...Array(groups.length + 3).keys()].slice(1));
}
