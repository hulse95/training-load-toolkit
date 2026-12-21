// ---------------- data prep
const daily = DATA.daily.map((r) => ({ t: t(r[0]), tss: r[1], ctl: r[2], atl: r[3], tsb: r[4], hours: r[5] }));
const dIdx = new Map(daily.map((d) => [d.t, d]));
const plan = DATA.plan.map((p) => ({ ...p, t: t(p.date) }));
const pIdx = new Map(plan.map((p) => [p.t, p]));
// the plans that start later (ADR 0062): from its date (a Monday) each holds the calendar's days, as tl serve's changes do
const PLAN_NEXT = (DATA.plan_next || []).map((q) => { const rows = q.rows.map((p) => ({ ...p, t: t(p.date) }));
  return { ...q, t0: t(q.from), rows, idx: new Map(rows.map((p) => [p.t, p])) }; });
const PLAN_NOW = DATA.plan_info ? { ...DATA.plan_info, rows: plan, idx: pIdx, t0: -Infinity } : null;
function planAt(ms) {   // the plan holding a day: the latest to have started by then
  for (let i = PLAN_NEXT.length - 1; i >= 0; i--) if (ms >= PLAN_NEXT[i].t0) return PLAN_NEXT[i];
  return PLAN_NOW;
}
const planLabel = (q) => q.name || `the plan from ${fmtD(q.t0, { day: 'numeric', month: 'short' })}`;
// every session, newest first: the last 90 days, then the older ones, which come as rows of values (ADR 0060)
const OLDER = DATA.older || { cols: [], rows: [] };   // a run before Analysis 3.11 has none
const LOG = [...(DATA.recent || []), ...OLDER.rows.map((r) => {
  const a = Object.fromEntries(OLDER.cols.map((c, i) => [c, r[i] ?? '']));
  a.corrected = a.corrected ? a.corrected.split(' ') : [];
  a.links = (a.source_ids || '').split(' ').map((uid) => uid.split(':')).filter(([src, id]) => DATA.activity_pages[src] && /^\d+$/.test(id))
    .map(([source, id]) => ({ source, url: DATA.activity_pages[source].replace('{id}', id) }));
  return a;
})];
const LOG_FROM = OLDER.rows.length ? -Infinity : AS_OF - 89 * DAY;   // the first day whose sessions the page holds
// the fitness chart's pop-up lists a day's activities and its planned session
const actsByDay = new Map();
for (const a of LOG) { const k = t(a.start); if (!actsByDay.has(k)) actsByDay.set(k, []); actsByDay.get(k).push(a); }
const durH = (h) => { const m = Math.round(Number(h) * 60); return m < 60 ? `${m} min` : `${Math.floor(m / 60)} h${m % 60 ? ' ' + String(m % 60).padStart(2, '0') : ''}`; };
const clip = (s, n = 44) => (s || '').length > n ? s.slice(0, n - 1) + '…' : (s || '');
const TIP_ACTS = 6;
function dayRows(ms, p) {
  const acts = (actsByDay.get(ms) || []).slice().sort((a, b) => a.start.localeCompare(b.start));
  const rows = acts.length ? [{ head: 'Activities done', k: 'tss' }] : [];
  rows.push(...acts.slice(0, TIP_ACTS).map((a) => ({ value: fmtN(Number(a.tss) || 0), label: `${clip(a.name)} · ${durH(a.hours)}`, k: 'tss' })));
  if (acts.length > TIP_ACTS) rows.push({ value: `+${acts.length - TIP_ACTS}`, label: 'more (Activities table)', k: 'tss' });
  if (p && p.session) rows.push({ head: 'Planned session', k: 'tss' },
    { value: fmtN(p.planned_tss), label: `${clip(p.session)}${p.hours ? ' · ' + durH(p.hours) : ''}`, color: css('--neutral'), dash: true, k: 'tss' });
  return rows;
}

