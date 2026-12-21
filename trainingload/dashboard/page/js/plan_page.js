// ---------------- the Plan page (ADR 0061): your plan with its phases on a timeline, and every plan
const PLANS = DATA.plans || [];
const PHASE_KIND = (name) => 'ph-' + (/taper|race week/i.test(name) ? 'taper' : /recover|rest/i.test(name) ? 'rec'
  : /specific|peak|race/i.test(name) ? 'spec' : /build/i.test(name) ? 'build' : /base|re-?entry|saddle|prep/i.test(name) ? 'base' : 'other');
const PHASE_WORD = { 'ph-base': 'Base', 'ph-build': 'Build', 'ph-spec': 'Specific', 'ph-taper': 'Taper', 'ph-rec': 'Recovery', 'ph-other': 'Training' };
const dShort = (iso, year) => fmtD(t(iso), year ? { day: 'numeric', month: 'short', year: 'numeric' } : { day: 'numeric', month: 'short' });
function planTitle(p) {
  return p.name || (p.goal ? `Plan for ${p.goal.name}` : `Plan from ${dShort(p.start, true)}`);
}
// phases [{phase, start, end?}] -> a bar of phase segments by length, labelled when there is room, with today and the goal
// marked. A phase without an end runs to the next one's start (the last to end). Used here and in the builder's review.
function phaseKey(kinds) {   // the colours of the phases shown
  return h('div', { className: 'pb-key' }, ...[...new Set(kinds)].map((k) => h('span', { className: k }, h('i'), PHASE_WORD[k])));
}
function phaseBar(phases, end, goal) {
  const s0 = t(phases[0].start), e0 = t(end) + DAY, span = e0 - s0;
  // runs of one kind of phase, so a hand-written plan's week names (Base 1, Base 2...) don't crowd the bar; a run of
  // several names is labelled by its kind
  const segs = [];
  phases.forEach((p, i) => {
    const pe = p.end ? t(p.end) + DAY : i + 1 < phases.length ? t(phases[i + 1].start) : e0;
    const last = segs.at(-1), kind = PHASE_KIND(p.phase);
    if (last && last.kind === kind) { last.e = pe; if (last.phase !== p.phase) last.phase = PHASE_WORD[kind]; } else segs.push({ phase: p.phase, kind, s: t(p.start), e: pe });
  });
  const bar = h('div', { className: 'pb-bar', role: 'img' });
  bar.setAttribute('aria-label', segs.map((x) => `${x.phase} from ${fmtD(x.s, { day: 'numeric', month: 'short' })}`).join(', '));
  const labels = h('div', { className: 'pb-labels' });
  for (const x of segs) {
    const w = 100 * (x.e - x.s) / span, left = 100 * (x.s - s0) / span;
    const seg = h('div', { className: 'pb-seg ' + x.kind, title: `${x.phase}: ${fmtD(x.s, { day: 'numeric', month: 'short' })} – ${fmtD(x.e - DAY, { day: 'numeric', month: 'short' })}` });
    seg.style.left = left + '%'; seg.style.width = w + '%'; bar.append(seg);
    if (w >= 7) {
      const l = h('div', { className: 'pb-lab' }, h('b', { textContent: x.phase }), h('span', { textContent: fmtD(x.s, { day: 'numeric', month: 'short' }) }));
      l.style.left = left + '%'; l.style.width = w + '%'; labels.append(l);
    }
  }
  if (TODAY_MS >= s0 && TODAY_MS < e0) {
    const m = h('div', { className: 'pb-now', title: 'Today' }, h('span', { textContent: 'Today' }));
    m.style.left = (100 * (TODAY_MS - s0) / span) + '%'; bar.append(m);
  }
  const ends = h('div', { className: 'pb-ends' }, h('span'),
    h('span', { textContent: (goal ? `⚑ ${goal.name} · ` : 'End · ') + fmtD(goal && goal.start ? t(goal.start) : e0 - DAY, { day: 'numeric', month: 'short', year: 'numeric' }) }));
  return h('div', { className: 'pb-time' }, bar, labels, ends, phaseKey(segs.map((x) => x.kind)));
}
const STATUS_WORD = { current: 'In force', next: 'Starts later', past: 'Past' };
function settingsLine(st) {
  if (!st) return 'written by hand';
  const wh = st.weekly_hours || {};
  return [st.approach, wh.max ? `${wh.min ? wh.min + '–' : 'up to '}${wh.max} h a week` : null, st.long_day ? `long day ${st.long_day}` : null,
    st.strength ? `strength ${st.strength.sessions === 'auto' ? 'auto' : st.strength.sessions + ' a week'} (${st.strength.equipment})` : null].filter(Boolean).join(' · ');
}
function renderPlanPage() {
  const cur = PLANS.find((p) => p.status === 'current'), next = PLANS.filter((p) => p.status === 'next').at(-1);
  const show = cur || next, acts = $('#plan-acts');
  acts.replaceChildren();
  if (LIVE) {
    if (show && show.generated) acts.append(act('Settings', 'Hours, long day, strength', openSettings), act('Availability', 'The hours you have each day', openAvailability));
    acts.append(act('+ New plan', 'Step by step: goal, schedule, strength, approach', openPlanBuilder));
  }
  if (!show) {
    $('#pl-title').textContent = 'No plan yet';
    $('#pl-desc').textContent = 'A plan lays out the weeks to your goal: phases, hours, a long session and the hard sessions, placed on the days you have.';
    $('#pl-timeline').replaceChildren(LIVE
      ? h('button', { type: 'button', className: 'btn primary pb-create', textContent: 'Create a plan', onclick: openPlanBuilder })
      : h('p', { className: 'muted' }, 'Under ', h('code', { textContent: 'tl serve' }), ' this page has a plan builder; or ', h('code', { textContent: 'tl plan new --goal ftp=320 --end 2027-04-30 --weekday-hours 1.5 --weekend-hours 4' }), '.'));
    $('#pl-stats').replaceChildren();
  } else {
    $('#pl-title').textContent = planTitle(show) + (show === cur ? '' : ' · starts ' + dShort(show.start));
    $('#pl-desc').textContent = [show.goal ? `For ${show.goal.name}${show.goal.target ? ' (' + show.goal.target + ')' : ''}, ${dShort(show.goal.start, true)}` : null,
      `${show.weeks} weeks, ${dShort(show.start)} – ${dShort(show.end, true)}`, settingsLine(show.settings),
      show.until ? `in force until ${dShort(show.until)}, when ${next ? planTitle(next) : 'the next plan'} takes over` : null].filter(Boolean).join(' · ') + '.';
    $('#pl-timeline').replaceChildren(phaseBar(show.phases, show.end, show.goal));
    const nowPhase = show.phases.filter((p) => t(p.start) <= TODAY_MS).at(-1);
    const stat = (k, v, d) => h('div', { className: 'pl-stat' }, h('div', { className: 'k', textContent: k }), h('div', { className: 'v', textContent: v }), d ? h('div', { className: 'd', textContent: d }) : null);
    const left = Math.ceil((t(show.until || (show.goal ? show.goal.start : show.end)) - TODAY_MS) / DAY);
    $('#pl-stats').replaceChildren(
      stat('Phase now', show === cur && nowPhase ? nowPhase.phase : '–', show === cur && nowPhase ? 'since ' + dShort(nowPhase.start) : 'starts ' + dShort(show.start)),
      stat(show.until ? 'Until the next plan' : show.goal ? 'To the goal' : 'To the end', left > 0 ? `${left} days` : 'done', `${Math.max(0, Math.round(left / 7))} weeks`),
      stat('Hours planned', fmtN(show.hours), `about ${fmtN(show.hours / Math.max(1, show.weeks), 1)} h a week`),
      ...(next && cur ? [stat('Next plan', planTitle(next), 'from ' + dShort(next.start))] : []));
  }
  if (!PLANS.length) { $('#plans-list').replaceChildren(h('p', { className: 'muted', textContent: 'No plans yet.' })); return; }
  table($('#plans-list'), ['Plan', 'Status', 'Dates', 'Weeks', 'Goal', 'Hours', 'How'],
    PLANS.map((p) => ({ cls: p.status === 'current' ? 'today' : '', cells: [planTitle(p), STATUS_WORD[p.status], `${dShort(p.start)} – ${dShort(p.end, true)}`, String(p.weeks),
      p.goal ? `${p.goal.name}${p.goal.target ? ' · ' + p.goal.target : ''}` : '–', fmtN(p.hours), settingsLine(p.settings)] })), [3, 5]);
}
