// ---------------- data prep
const daily = DATA.daily.map((r) => ({ t: t(r[0]), tss: r[1], ctl: r[2], atl: r[3], tsb: r[4], hours: r[5] }));
const dIdx = new Map(daily.map((d) => [d.t, d]));
const plan = DATA.plan.map((p) => ({ ...p, t: t(p.date) }));
const pIdx = new Map(plan.map((p) => [p.t, p]));
// the fitness chart's pop-up lists a day's activities (the last 90 days the page holds) and its planned session
const actsByDay = new Map();
for (const a of DATA.recent || []) { const k = t(a.start); if (!actsByDay.has(k)) actsByDay.set(k, []); actsByDay.get(k).push(a); }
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

