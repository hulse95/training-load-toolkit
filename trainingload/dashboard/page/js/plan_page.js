// ---------------- the Plan page (ADR 0061): your plan with its phases on a timeline, and every plan
const PLANS = DATA.plans || [];
const PHASE_KIND = (name) => 'ph-' + (/taper|race week/i.test(name) ? 'taper' : /recover|rest/i.test(name) ? 'rec'
  : /specific|peak|race/i.test(name) ? 'spec' : /build/i.test(name) ? 'build' : /base|re-?entry|saddle|prep/i.test(name) ? 'base' : 'other');
const PHASE_WORD = { 'ph-base': 'Base', 'ph-build': 'Build', 'ph-spec': 'Specific', 'ph-taper': 'Taper', 'ph-rec': 'Recovery', 'ph-other': 'Training' };
const PHASE_WHY = { 'ph-base': 'Aerobic base: mostly easy hours, with the long session growing week by week.',
  'ph-build': 'Harder work on top of the volume: threshold and VO2max sessions raise what you can hold.',
  'ph-spec': 'Training like the goal: sessions shaped by what it demands, at its intensity and length.',
  'ph-taper': 'Less volume with some intensity kept, so you arrive fresh.', 'ph-rec': 'Easier weeks to absorb the training.',
  'ph-other': 'Training as planned.' };
const dShort = (iso, year) => fmtD(t(iso), year ? { day: 'numeric', month: 'short', year: 'numeric' } : { day: 'numeric', month: 'short' });
function planTitle(p) {
  return p.name || (p.goal ? `Plan for ${p.goal.name}` : `Plan from ${dShort(p.start, true)}`);
}
// phases [{phase, start, end?}] -> a bar of phase segments by length, labelled when there is room, with today and the goal
// marked. A phase without an end runs to the next one's start (the last to end). Used here and in the builder's review.
// detail {rows, sessions} (a plan's days and sessions): each phase is a button that opens what is in it below the bar.
function phaseKey(kinds) {   // the colours of the phases shown
  return h('div', { className: 'pb-key' }, ...[...new Set(kinds)].map((k) => h('span', { className: k }, h('i'), PHASE_WORD[k])));
}
function phaseBar(phases, end, goal, detail) {
  const s0 = t(phases[0].start), e0 = t(end) + DAY, span = e0 - s0;
  // runs of one kind of phase, so a hand-written plan's week names (Base 1, Base 2...) don't crowd the bar; a run of
  // several names is labelled by its kind
  const segs = [];
  phases.forEach((p, i) => {
    const pe = p.end ? t(p.end) + DAY : i + 1 < phases.length ? t(phases[i + 1].start) : e0;
    const last = segs.at(-1), kind = PHASE_KIND(p.phase);
    if (last && last.kind === kind) { last.e = pe; if (last.phase !== p.phase) last.phase = PHASE_WORD[kind]; } else segs.push({ phase: p.phase, kind, s: t(p.start), e: pe });
  });
  const bar = h('div', { className: 'pb-bar' + (detail ? ' live' : ''), role: detail ? 'group' : 'img' });
  bar.setAttribute('aria-label', (detail ? 'Phases; choose one to see its weeks. ' : '') + segs.map((x) => `${x.phase} from ${fmtD(x.s, { day: 'numeric', month: 'short' })}`).join(', '));
  const labels = h('div', { className: 'pb-labels' }), panel = h('div', { className: 'pb-panel', hidden: true }), els = [];
  let open = null;
  const pick = (i) => {
    open = open === i ? null : i;
    els.forEach((el, j) => { el.classList.toggle('on', j === open); el.classList.toggle('dim', open != null && j !== open); el.setAttribute('aria-pressed', String(j === open)); });
    panel.hidden = open == null;
    if (open != null) panel.replaceChildren(...phasePanel(segs[open], detail, () => pick(open)));
  };
  segs.forEach((x, i) => {
    const w = 100 * (x.e - x.s) / span, left = 100 * (x.s - s0) / span;
    const tip = `${x.phase}: ${fmtD(x.s, { day: 'numeric', month: 'short' })} – ${fmtD(x.e - DAY, { day: 'numeric', month: 'short' })}`;
    const seg = detail ? h('button', { type: 'button', className: 'pb-seg ' + x.kind, title: tip + ' · click for its weeks' }) : h('div', { className: 'pb-seg ' + x.kind, title: tip });
    if (detail) { seg.setAttribute('aria-label', tip); seg.setAttribute('aria-pressed', 'false'); seg.addEventListener('click', () => pick(i)); els.push(seg); }
    seg.style.left = left + '%'; seg.style.width = w + '%'; bar.append(seg);
    if (w >= 7) {
      const l = h('div', { className: 'pb-lab' }, h('b', { textContent: x.phase }), h('span', { textContent: fmtD(x.s, { day: 'numeric', month: 'short' }) }));
      l.style.left = left + '%'; l.style.width = w + '%'; labels.append(l);
      if (detail) { l.classList.add('live'); l.addEventListener('click', () => pick(i)); }
    }
  });
  if (TODAY_MS >= s0 && TODAY_MS < e0) {
    const m = h('div', { className: 'pb-now', title: 'Today' }, h('span', { textContent: 'Today' }));
    m.style.left = (100 * (TODAY_MS - s0) / span) + '%'; bar.append(m);
  }
  const ends = h('div', { className: 'pb-ends' }, h('span'),
    h('span', { textContent: (goal ? `⚑ ${goal.name} · ` : 'End · ') + fmtD(goal && goal.start ? t(goal.start) : e0 - DAY, { day: 'numeric', month: 'short', year: 'numeric' }) }));
  return h('div', { className: 'pb-time' }, bar, labels, ends, phaseKey(segs.map((x) => x.kind)), panel);
}
// what one phase holds: its dates, what it is for, its weeks' hours (each opens that week in the calendar) and its hard sessions
function phasePanel(x, { rows, sessions }, close) {
  const d = (ms) => fmtD(ms, { day: 'numeric', month: 'short' });
  const weeks = [];
  for (const p of rows) {
    if (p.t < x.s || p.t >= x.e) continue;
    let w = weeks.at(-1);
    if (!w || w.week !== p.week) weeks.push(w = { week: p.week, t: p.t - ((new Date(p.t).getUTCDay() + 6) % 7) * DAY, hours: 0, tss: 0 });
    w.hours += p.hours || 0; w.tss += p.planned_tss || 0;
  }
  const maxH = Math.max(1, ...weeks.map((w) => w.hours)), hours = weeks.reduce((a, w) => a + w.hours, 0);
  const bars = h('div', { className: 'pb-weeks' }, ...weeks.map((w, i) => {
    const easier = i > 0 && w.hours < 0.75 * weeks[i - 1].hours;
    const fill = h('i', { className: x.kind });
    fill.style.height = Math.max(4, 100 * w.hours / maxH) + '%';
    const b = h('button', { type: 'button', className: 'pb-wbar' + (easier ? ' easier' : ''), title: `Week ${w.week}, from ${d(w.t)}: ${fmtN(w.hours, 1)} h, ${fmtN(w.tss)} TSS${easier ? ' · an easier week' : ''}. Click to see it in the calendar.` },
      h('div', { className: 'col' }, fill), h('b', { textContent: fmtN(w.hours, 1) + ' h' }), h('span', { textContent: 'Wk ' + w.week }));
    b.addEventListener('click', () => { calView = 'week'; calAnchor = w.t; saveCalView(); renderCal(); goSection('sec-cal'); });
    return b;
  }));
  const keys = Object.entries(sessions || {}).filter(([day]) => t(day) >= x.s && t(day) < x.e)
    .flatMap(([day, list]) => list.filter((s) => s.key).map((s) => ({ ms: t(day), s }))).sort((a, b) => a.ms - b.ms);
  return [h('div', { className: 'pb-ph-head' }, h('b', { textContent: x.phase }),
    h('span', { className: 'muted', textContent: ` · ${d(x.s)} – ${d(x.e - DAY)} · ${weeks.length} week${weeks.length === 1 ? '' : 's'} · ${fmtN(hours, 1)} h planned` }),
    h('button', { type: 'button', className: 'btn pb-close', textContent: 'Close', onclick: close })),
    h('p', { className: 'desc', textContent: PHASE_WHY[x.kind] }), bars,
    keys.length ? h('div', { className: 'pb-keys' }, h('div', { className: 'k', textContent: `Hard sessions (${keys.length})` }),
      h('ul', {}, ...keys.slice(0, 8).map(({ ms, s }) => h('li', { textContent: `${fmtD(ms, { weekday: 'short', day: 'numeric', month: 'short' })} · ${s.session}` })),
        keys.length > 8 ? h('li', { className: 'muted', textContent: `and ${keys.length - 8} more` }) : null))
      : h('p', { className: 'muted', textContent: 'No hard sessions: all easy.' })];
}
// the plan's days and sessions, for its phase bar: the plan in force's, or a later one's
function planDetail(p) {
  const q = p.status === 'current' ? PLAN_NOW : PLAN_NEXT.find((x) => x.folder === p.folder);
  return q && q.rows.length ? { rows: q.rows, sessions: q.sessions } : null;
}
// a note when the plan needs you: one that still runs into the next (ADR 0063), or fitness off from what the plan expected
function planNote(cur, next) {
  if (cur && cur.until) return h('div', { className: 'pl-note' }, `${planTitle(cur)} still has sessions after ${next ? planTitle(next) : 'the next plan'} takes over on ${dShort(next ? next.start : cur.until)}. One plan holds each day: end it on ${dShort(cur.until)}. `,
    LIVE ? h('button', { type: 'button', className: 'btn', textContent: 'End it', onclick: openEndPlan }) : h('code', { textContent: 'tl plan end' }));
  const d0 = dIdx.get(AS_OF), p0 = PLAN_NOW && PLAN_NOW.idx.get(AS_OF);
  if (!cur || !cur.generated || cur.ended || !d0 || !p0 || p0.projected_ctl == null) return null;
  const off = d0.ctl - p0.projected_ctl;
  if (Math.abs(off) < 5) return null;
  return h('div', { className: 'pl-note' }, `Your fitness (CTL ${fmtN(d0.ctl)}) is ${fmtN(Math.abs(off))} ${off < 0 ? 'below' : 'above'} where the plan expected it today (${fmtN(p0.projected_ctl)}). A rebuild starts the weeks ahead from where you are. `,
    LIVE ? h('button', { type: 'button', className: 'btn', textContent: 'Rebuild from this week', onclick: openRebuild }) : h('code', { textContent: 'tl plan rebuild' }));
}
// how likely the goal is, and what the plan leaves out (ADR 0082): the same words as in the plan builder
const GOAL_LEVEL = { likely: 'Within reach', ambitious: 'Ambitious goal', 'very ambitious': 'Very ambitious goal' };
function goalOutlook(o) {
  if (!o || !(o.check || o.notes.length)) return null;
  const c = o.check;
  return h('div', { className: 'pb-goal ' + (c ? c.level.replace(' ', '-') : 'ambitious') }, h('b', { textContent: c ? GOAL_LEVEL[c.level] : 'Worth knowing' }),
    c ? h('span', { textContent: U.text(c.text) }) : null, ...o.notes.map((n) => h('span', { textContent: n })));
}
function openRebuild() {
  tlDialog({ title: 'Rebuild the plan', intro: 'Builds the plan again from this week: from your fitness and recent training now, for its goal, with its settings, availability and pinned sessions. The weeks before this one stay; nothing is written until you apply it.', op: 'plan.rebuild', auto: true });
}
function openEndPlan() {
  tlDialog({ title: 'End the plan', intro: 'One plan holds each day: this ends the plan the day before the next one starts. Its later sessions are kept in its revisions, so an undo can bring them back once the next plan is gone.', op: 'plan.end', auto: true });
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
    if (show && show.generated && !show.ended) acts.append(act('Rebuild', 'From your fitness now and the goal', openRebuild),
      act('Settings', 'Hours, long day, strength', openSettings), act('Availability', 'The hours you have each day', openAvailability));
    acts.append(act('+ New plan', 'Step by step: goal, schedule, strength, approach', openPlanBuilder));
  }
  if (!show) {
    $('#pl-title').textContent = 'No plan yet';
    $('#pl-desc').textContent = 'A plan lays out the weeks to your goal: phases, hours, a long session and the hard sessions, placed on the days you have.';
    $('#pl-timeline').replaceChildren(LIVE
      ? h('button', { type: 'button', className: 'btn primary pb-create', textContent: 'Create a plan', onclick: openPlanBuilder })
      : h('p', { className: 'muted' }, 'Under ', h('code', { textContent: 'tl serve' }), ' this page has a plan builder; or ', h('code', { textContent: 'tl plan new --goal ftp=320 --end 2027-04-30 --weekday-hours 1.5 --weekend-hours 4' }), '.'));
    $('#pl-stats').replaceChildren(); $('#pl-note').replaceChildren();
  } else {
    planCard('#pl', show, cur, next);
  }
  const kept = DATA.plans_archived || [], box = $('#plans-archived');
  box.hidden = !kept.length;
  box.replaceChildren(h('summary', { textContent: `Archived (${kept.length})` }), h('ul', { className: 'pl-arch' }, ...kept.map((f) => h('li', {}, h('span', { textContent: f }),
    ...(LIVE ? [planBtn('Bring back', () => tlDialog({ title: 'Bring back a plan', intro: 'Refused if another plan holds some of its days.', op: 'plan.restore', extra: { plan: f }, auto: true })),
      planBtn('Delete', () => tlDialog({ title: 'Delete an archived plan', intro: 'Deletes its folder for good.', op: 'plan.delete', extra: { plan: f }, auto: true }))] : [])))));
  if (!PLANS.length) { $('#plans-list').replaceChildren(h('p', { className: 'muted', textContent: 'No plans yet.' })); return; }
  table($('#plans-list'), ['Plan', 'Status', 'Dates', 'Weeks', 'Goal', 'Hours', 'How', ...(LIVE ? [''] : [])],
    PLANS.map((p) => ({ cls: p.status === 'current' ? 'today' : '', cells: [planTitle(p), STATUS_WORD[p.status] + (p.ended && p.replaced_by ? ` · ${p.status === 'past' ? 'ended' : 'ends'} ${dShort(p.ended)}` : ''), `${dShort(p.start)} – ${dShort(p.end, true)}`, String(p.weeks),
      p.goal ? `${p.goal.name}${p.goal.target ? ' · ' + U.text(p.goal.target) : ''}` : '–', fmtN(p.hours), settingsLine(p.settings),
      ...(LIVE ? [planBtn('Archive', () => tlDialog({ title: 'Archive a plan', intro: 'Takes the plan off the dashboard and out of force. It is kept whole, and can be brought back.', op: 'plan.archive', extra: { plan: p.folder }, auto: true }))] : [])] })), [3, 5]);
}
function planBtn(text, onclick) { return h('button', { type: 'button', className: 'btn small', textContent: text, onclick }); }
// the card of the plan in force (or the next one): its phases, dates and what is left; at the top of the Plan page
function planCard(at, show, cur, next) {
  const P = (show === cur && DATA.plan_info) || {}, tests = (P.tests || []).map((x) => dShort(x.date)).join(', ');
  $(`${at}-title`).textContent = planTitle(show) + (show === cur ? (P.finished ? ' · finished' : '') : ' · starts ' + dShort(show.start));
  $(`${at}-desc`).textContent = [show.goal ? `For ${show.goal.name}${show.goal.target ? ' (' + U.text(show.goal.target) + ')' : ''}, ${dShort(show.goal.start, true)}` : null,
    `${show.weeks} weeks, ${dShort(show.start)} – ${dShort(show.end, true)}`, settingsLine(show.settings),
    show.until ? `in force until ${dShort(show.until)}, when ${next ? planTitle(next) : 'the next plan'} takes over` : null,
    show.ended ? `ends ${dShort(show.ended)}` + (show.replaced_by ? `, when ${next ? planTitle(next) : show.replaced_by} takes over` : '') : null,
    show.rebuilt_from ? `rebuilt from ${dShort(show.rebuilt_from)}` : null, tests ? `tests ${tests}` : null].filter(Boolean).join(' · ')
    + workingText(P.working || (P.working_ftp ? { ftp_w: P.working_ftp } : {})) + '.';
  $(`${at}-note`).replaceChildren(...[planNote(cur, next), goalOutlook(P.outlook)].filter(Boolean));
  $(`${at}-timeline`).replaceChildren(phaseBar(show.phases, show.end, show.goal, planDetail(show)));
  const nowPhase = show.phases.filter((p) => t(p.start) <= TODAY_MS).at(-1);
  const stat = (k, v, d) => h('div', { className: 'pl-stat' }, h('div', { className: 'k', textContent: k }), h('div', { className: 'v', textContent: v }), d ? h('div', { className: 'd', textContent: d }) : null);
  const stop = show.until || (show.replaced_by && show.ended);
  const left = Math.ceil((t(stop || (show.goal ? show.goal.start : show.end)) - TODAY_MS) / DAY);
  $(`${at}-stats`).replaceChildren(
    stat('Phase now', show === cur && nowPhase ? nowPhase.phase : '–', show === cur && nowPhase ? 'since ' + dShort(nowPhase.start) : 'starts ' + dShort(show.start)),
    stat(stop ? 'Until the next plan' : show.goal ? 'To the goal' : 'To the end', left > 0 ? `${left} days` : 'done', `${Math.max(0, Math.round(left / 7))} weeks`),
    stat('Hours planned', fmtN(show.hours), `about ${fmtN(show.hours / Math.max(1, show.weeks), 1)} h a week`),
    ...(next && cur ? [stat('Next plan', planTitle(next), 'from ' + dShort(next.start))] : []));
}
