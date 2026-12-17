// ---------------- fitness chart: click a day to pin its details under the chart (Esc or click it again to close)
let pmcDay = null;
function setPMCDay(ms) { pmcDay = ms; renderPMCMain(); renderDayPanel(); }
addEventListener('keydown', (e) => { if (e.key === 'Escape' && pmcDay != null && !e.defaultPrevented) setPMCDay(null); });
function renderDayPanel() {
  const box = $('#pmc-day');
  if (pmcDay == null) { box.hidden = true; box.replaceChildren(); return; }
  const ms = pmcDay, d = dIdx.get(ms), p = pIdx.get(ms), date = new Date(ms).toISOString().slice(0, 10);
  const close = h('button', { type: 'button', className: 'btn', textContent: 'Close ✕', title: 'Close (Esc)' });
  close.addEventListener('click', () => setPMCDay(null));
  const nums = d ? `CTL ${fmtN(d.ctl, 1)} · ATL ${fmtN(d.atl, 1)} · form ${(d.tsb > 0 ? '+' : '') + fmtN(d.tsb, 1)} · ${fmtN(d.tss)} TSS`
    : p ? `planned CTL ${fmtN(p.projected_ctl, 1)} · form ${fmtN(p.projected_tsb, 1)}` : '';
  const parts = [h('div', { className: 'dp-head' }, h('b', { textContent: fmtD(ms, { weekday: 'long', day: 'numeric', month: 'long', year: 'numeric' }) }),
    h('span', { className: 'muted', textContent: (p ? `plan wk ${p.week} · ${p.phase} · ` : '') + nums }), close)];
  // activities done
  const acts = (actsByDay.get(ms) || []).slice().sort((a, b) => a.start.localeCompare(b.start));
  if (d) {
    parts.push(h('h4', { textContent: 'Activities done' }));
    if (acts.length) {
      parts.push(h('ul', {}, ...acts.map((a) => h('li', {},
        h('div', { className: 'dp-row' }, h('span', { textContent: a.name }),
          h('span', { className: 'muted', textContent: [a.start.slice(11, 16), durH(a.hours), Number(a.km) ? `${U.dist(Number(a.km), 1)} ${U.distUnit()}` : ''].filter(Boolean).join(' · ') }),
          (a.links || []).length ? srcLinks(a.links) : '',
          h('span', { className: 'tss', textContent: `${fmtN(Number(a.tss) || 0)} TSS` }))))));
      const go = h('a', { href: '#sec-activities', textContent: 'show this week in Activities ↓' });
      go.addEventListener('click', (ev) => { ev.preventDefault(); setActWeek(weekOf(ms)); $('#sec-activities').scrollIntoView({ behavior: matchMedia('(prefers-reduced-motion: reduce)').matches ? 'auto' : 'smooth' }); });
      parts.push(h('div', { className: 'dp-sub' }, go));
    } else {
      parts.push(h('div', { className: 'dp-sub', textContent: d.tss ? `${fmtN(d.tss)} TSS; the page holds activities for the last 90 days only` : 'None: a rest day.' }));
    }
  }
  // planned session(s)
  const planned = ((DATA.plan_info || {}).sessions || {})[date] || (p && p.session && !/^rest\b/i.test(p.session) ? [{ session: p.session, hours: p.hours, planned_tss: p.planned_tss }] : []);
  if (p || planned.length) {
    parts.push(h('h4', { textContent: planned.length > 1 ? 'Planned sessions' : 'Planned session' }));
    if (planned.length) parts.push(h('ul', {}, ...planned.map((s) => h('li', {},
      h('div', { className: 'dp-row' }, h('span', { textContent: s.session }), s.key ? h('span', { className: 'key', textContent: 'key' }) : '',
        h('span', { className: 'muted', textContent: [s.sport ? sportName(s.sport) : '', s.hours ? durH(s.hours) : ''].filter(Boolean).join(' · ') }),
        h('span', { className: 'tss', textContent: `${fmtN(s.planned_tss)} TSS` })),
      s.structure ? h('div', { className: 'dp-sub', textContent: s.structure }) : '',
      s.why ? h('div', { className: 'dp-sub', textContent: s.why }) : '',
      LIVE && ms >= TODAY_MS ? sessTools(s, ms) : ''))));
    else parts.push(h('div', { className: 'dp-sub', textContent: 'Rest.' }));
  }
  box.replaceChildren(...parts); box.hidden = false;
}
// plan_schedule.csv projects CTL/TSB from the run the plan was built on. Days up to today keep those values (the plan as
// written, to compare with what happened); after today the projection is continued from today's actual CTL/ATL with
// the plan's TSS (same model; days the plan omits are rest), so the dashed line starts at the Today marker.
(() => {
  const d0 = dIdx.get(AS_OF); if (!d0 || !plan.length) return;
  let ctl = d0.ctl, atl = d0.atl;
  for (let ms = AS_OF + DAY; ms <= plan[plan.length - 1].t; ms += DAY) {
    const p = pIdx.get(ms), tsb = ctl - atl, tss = p ? p.planned_tss : 0;
    ctl += (tss - ctl) * MODEL.k_ctl; atl += (tss - atl) * MODEL.k_atl;
    if (p) { p.projected_ctl = Math.round(ctl * 10) / 10; p.projected_tsb = Math.round(tsb * 10) / 10; }
  }
})();
// two dashed segments, never joined: the plan as written up to today, and the plan from the Today marker on
const planSegs = (pts, key) => [pts.filter((p) => p.t <= AS_OF).map((p) => [p.t, p[key]]),
  [...(key === 'projected_ctl' && dIdx.get(AS_OF) ? [[AS_OF, dIdx.get(AS_OF).ctl]] : []), ...pts.filter((p) => p.t > AS_OF).map((p) => [p.t, p[key]])]];
const planGoalHit = plan.find((p) => p.t > AS_OF && p.projected_ctl >= DATA.goal.ctl)?.t ?? null;
