// ---------------- activities: picked week (from the weekly chart), sort, show all
const weekOf = (ms) => ms - ((new Date(ms).getUTCDay() + 6) % 7) * DAY;   // Monday of that week
let actWeek = null, actSort = { col: 'date', dir: -1 }, actAll = false;
const ACT_ROWS = 20;   // rows shown before "Show all"
function setActWeek(wk) { actWeek = wk; renderWeekly(); renderRecent(); }
const clearLink = () => { const a = h('a', { href: '#', textContent: 'clear' }); a.addEventListener('click', (ev) => { ev.preventDefault(); setActWeek(null); }); return a; };
function renderWeekly() {
  const x0 = Math.max(lo(), firstDate) - 6 * DAY, x1 = Math.max(AS_OF, planEnd) + DAY;
  const sel = weekly.filter((w) => w.t >= x0);
  const groups = Object.keys(SPORTS).filter((g) => sel.some((w) => w.by[g]));
  const pw = planWeeks.filter((w) => w.t >= x0);
  const maxY = Math.max(5, ...sel.map((w) => w.hours), ...pw.map((w) => w.hours)) * 1.1;
  legend($('#wk-legend'), [...groups.map((g) => [sportName(g), sportColor(g), 'box', g]), ['Planned', css('--ink2'), 'dash', 'planned']], $('#weekly'));
  timeChart($('#weekly'), { x0, x1,
    panels: [{ height: 250, y: [0, maxY], fmt: (v) => v + 'h', layers: [
      ...(actWeek != null ? [{ type: 'bars', values: [[actWeek, maxY]], color: css('--s1'), alpha: 0.12, widthDays: 5, gap: 0 }] : []),   // the picked week
      { type: 'stack', values: sel.map((w) => [w.t, groups.map((g) => (w.by[g] || [0])[0] || 0)]), colors: groups.map(sportColor), keys: groups, widthDays: 5 },
      { type: 'bars', values: pw.map((w) => [w.t, w.hours]), color: css('--ink2'), outline: true, widthDays: 5, key: 'planned' } ] }],
    pick: (ms) => { const wk = weekOf(ms); setActWeek(wk === actWeek || !weekly.some((q) => q.t === wk) ? null : wk); },
    tooltip: (ms) => {
      const wk = weekOf(ms);
      const w = weekly.find((q) => q.t === wk), p = planWeeks.find((q) => q.t === wk);
      if (!w && !p) return null;
      const rows = [];
      if (w) rows.push({ value: fmtN(w.hours, 1) + ' h', label: `total · ${w.n} activities` },
        ...groups.filter((g) => w.by[g]).map((g) => ({ value: fmtN(w.by[g][0], 1) + ' h', label: sportName(g).toLowerCase() + (w.by[g][1] ? ` · ${U.dist(w.by[g][1], 0)} ${U.distUnit()}` : ''), color: sportColor(g), k: g })),
        { value: fmtN(w.tss), label: 'TSS' });
      if (p) rows.push({ value: fmtN(p.hours, 1) + ' h', label: `planned · wk ${p.week} ${p.phase}`, color: css('--ink2'), dash: true, k: 'planned' }, { value: fmtN(p.tss), label: 'planned TSS', k: 'planned' });
      return { x: wk + 2.5 * DAY, title: 'Week of ' + fmtD(wk, { day: 'numeric', month: 'short', year: 'numeric' }), rows };
    } });
  const pickNote = $('#wk-pick');
  if (actWeek == null) pickNote.replaceChildren();
  else {
    const n = DATA.recent.filter((a) => weekOf(t(a.start)) === actWeek).length;
    const go = h('a', { href: '#sec-activities', textContent: n ? `show ${n} ${n > 1 ? 'activities' : 'activity'} ↓` : 'none in the activities table (it holds the last 90 days)' });
    go.addEventListener('click', (ev) => { ev.preventDefault(); $('#sec-activities').scrollIntoView({ behavior: matchMedia('(prefers-reduced-motion: reduce)').matches ? 'auto' : 'smooth' }); });
    pickNote.replaceChildren(`Week of ${fmtD(actWeek)} selected: `, go, ' · ', clearLink());
  }
  const rows = sel.slice(-26).reverse().map((w) => [fmtD(w.t), fmtN(w.hours, 1), ...groups.map((g) => w.by[g] ? fmtN(w.by[g][0], 1) : '–'), fmtN(w.tss), String(w.n)]);
  table($('#wk-table'), ['Week of', 'Hours', ...groups.map((g) => sportName(g) + ' h'), 'TSS', 'Activities'], rows, [...Array(groups.length + 3).keys()].slice(1));
}
