// ---------------- plan calendar: the plan by week or month, a vertical lane per weekday; full screen on request
const CAL_KEY = 'tl-cal-view';
const DOW = ['Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat', 'Sun'];
let calView = (() => { try { return localStorage.getItem(CAL_KEY) === 'month' ? 'month' : 'week'; } catch (e) { return 'week'; } })();
let calAnchor = PLACE.cal ?? AS_OF;
const monthStart = (ms) => { const d = new Date(ms); return Date.UTC(d.getUTCFullYear(), d.getUTCMonth(), 1); };
function plannedOn(ms) {
  const src = planAt(ms);
  if (!src) return [];
  const date = new Date(ms).toISOString().slice(0, 10), p = src.idx.get(ms);
  const ss = (src.sessions || {})[date];
  if (ss) return ss;
  return p && p.session && p.hours && !/^rest\b/i.test(p.session) ? [{ session: p.session, sport: p.sport || src.sport || '', hours: p.hours, planned_tss: p.planned_tss }] : [];
}
const groupOf = (sport) => SPORTS[sport] ? sport : (sport === 'strength' ? 'other' : sport || 'other');
// What became of each session up to today comes with it (did: ADR 0074), from the matching tl plan adapt uses. An activity
// that was a session is in that session's pop-up, not beside it. One is only ever its own day's (ADR 0117).
const BY_UID = new Map(LOG.map((a) => [a.uid, a])), WAS = new Set();   // WAS: the activities that were a session
for (const [day, ss] of Object.entries((PLAN_NOW || {}).sessions || {})) for (const s of ss) if (s.did && s.did.uid && planAt(t(day)) === PLAN_NOW) WAS.add(s.did.uid);
function dayStatus(ms) {
  const acts = (actsByDay.get(ms) || []).slice().sort((a, b) => a.start.localeCompare(b.start));
  const items = plannedOn(ms).map((s) => {
    const did = ms <= AS_OF ? s.did : null, a = (did && BY_UID.get(did.uid)) || null;
    return { s, did, a, st: did ? did.result : null, work: a ? workDone(s.work, [a]) : null };
  });
  return { items, extras: acts.filter((a) => !WAS.has(a.uid)) };
}
const ST = { done: ['✓', 'as planned'], under: ['↓', 'under'], over: ['↑', 'over'], missed: ['✗', 'missed'], pending: ['•', 'today'] };

// ---------------- what was done of a session: a pop-up on its mark. Hovering shows it; a click or Enter keeps it open
let didPop = null, didTimer = 0;
function closeDid(focus) {
  clearTimeout(didTimer);
  if (!didPop) return;
  const { el, btn } = didPop; didPop = null;
  btn.setAttribute('aria-expanded', 'false'); el.remove();
  if (focus) btn.focus();
}
const leaveDid = () => { clearTimeout(didTimer); didTimer = setTimeout(() => { if (didPop && !didPop.pinned) closeDid(); }, 200); };   // time to reach its links
function didBody(o, ms) {
  const { s, did, a } = o, on = t(a.start), tss = Number(a.tss) || 0, part = (k) => did.parts[k] == null ? '–' : did.parts[k] + '%';
  const ratio = s.planned_tss && tss ? `${fmtN(100 * tss / s.planned_tss)}% of the planned TSS` : s.hours ? `${fmtN(100 * a.hours / s.hours)}% of the planned time` : '';
  const row = (name, plan, done, match) => h('tr', {}, h('th', { textContent: name }), ...[plan, done, match].map((x) => h('td', { textContent: x })));
  const rows = [row('Time', s.hours ? durH(s.hours) : '–', durH(a.hours), part('time')), row('TSS', s.planned_tss ? fmtN(s.planned_tss) : '–', tss ? fmtN(tss) : '–', part('tss'))];
  if (o.work) rows.push(row(`${zoneName(o.work.zone)} or harder`, `${fmtN(o.work.planned)} min`, `${fmtN(o.work.done)} min`, part('work')));
  return [h('div', { className: 'did-t' }, h('b', { textContent: a.name }), (a.links || []).length ? srcLinks(a.links) : ''),
    h('div', { className: 'muted', textContent: [fmtD(on, { weekday: 'short', day: 'numeric', month: 'short' }), a.start.slice(11, 16),
      Number(a.km) ? `${U.dist(Number(a.km), 1)} ${U.distUnit()}` : ''].filter(Boolean).join(' · ') }),
    h('div', { className: 'did-r' }, h('span', { className: 'st ' + o.st, textContent: `${ST[o.st][0]} ${did.score == null ? `The ${s.kind} was done` : ST[o.st][1].replace(/^./, (c) => c.toUpperCase())}` }),
      did.score != null && ratio ? ` · ${ratio}` : ''),
    h('table', {}, h('thead', {}, h('tr', {}, ...['', 'Planned', 'Done', 'Match'].map((x) => h('th', { textContent: x })))), h('tbody', {}, ...rows),
      did.score == null ? '' : h('tfoot', {}, h('tr', {}, h('th', { textContent: 'Kept to the session', colSpan: 3 }), h('td', { textContent: did.score + '%' })))),
    ratingText(a) ? h('div', { className: 'did-felt', textContent: `You rated it${ratedIn(a) ? ' in ' + ratedIn(a) : ''}: ${ratingText(a)}` }) : '',
    o.work && o.work.hr ? h('div', { className: 'muted', textContent: 'Hard minutes by heart rate, which lags: not in the match.' }) : ''];
}
function openDid(btn, o, ms, pinned) {
  clearTimeout(didTimer);
  if (didPop && didPop.btn === btn) { didPop.pinned = didPop.pinned || pinned; return; }
  closeDid(); closeSessMenu();
  const el = h('div', { className: 'sess-menu did-pop', tabIndex: -1 }, ...didBody(o, ms));
  el.setAttribute('role', 'dialog'); el.setAttribute('aria-label', `What was done of ${o.s.session}`); el.setAttribute('popover', 'manual');
  el.addEventListener('pointerenter', () => clearTimeout(didTimer)); el.addEventListener('pointerleave', leaveDid);
  el.addEventListener('click', (ev) => ev.stopPropagation());
  (btn.closest('.cal-sec') || document.body).append(el);
  if (el.showPopover) el.showPopover();
  const place = () => {
    if (!el.isConnected) return;
    const r = btn.getBoundingClientRect(), w = el.offsetWidth, tall = el.offsetHeight;
    el.style.left = `${Math.max(8, Math.min(r.left, innerWidth - w - 8))}px`;
    el.style.top = `${r.bottom + 4 + tall > innerHeight - 8 ? Math.max(8, r.top - tall - 4) : r.bottom + 4}px`;
  };
  place();
  if (LIVE && o.s.work) { const box = h('div', { className: 'iv' }); el.append(box); showIntervals(box, o.s, ms, o.did.uid, place); }
  didPop = { el, btn, pinned }; btn.setAttribute('aria-expanded', 'true');
}
document.addEventListener('pointerdown', (ev) => { if (didPop && !didPop.el.contains(ev.target) && !didPop.btn.contains(ev.target)) closeDid(); });
addEventListener('keydown', (ev) => { if (ev.key === 'Escape' && didPop) { ev.preventDefault(); ev.stopPropagation(); closeDid(true); } }, true);
addEventListener('scroll', (ev) => { if (!didPop || !didPop.el.contains(ev.target)) closeDid(); }, true);   // not for the intervals' own list
addEventListener('resize', () => closeDid());
function didMark(o, ms, full) {   // ✓ 96%: a button when there is an activity to show
  const [icon, word] = ST[o.st], score = o.did.score, text = full && score != null ? `${icon} ${score}%` : icon;
  if (!o.a) return h('span', { className: 'st ' + o.st, textContent: text, title: word });
  const b = h('button', { type: 'button', className: 'st ' + o.st, textContent: text });
  b.setAttribute('aria-label', `${o.s.session}: ${word}${score != null ? `, ${score}% kept to` : ''}. Show what was done`);
  b.setAttribute('aria-haspopup', 'dialog'); b.setAttribute('aria-expanded', 'false');
  b.addEventListener('pointerenter', (ev) => { if (ev.pointerType === 'mouse') openDid(b, o, ms, false); });
  b.addEventListener('pointerleave', leaveDid);
  b.addEventListener('keydown', (ev) => { if (ev.key === 'Enter' || ev.key === ' ') ev.stopPropagation(); });   // not the month's day behind it
  b.addEventListener('click', (ev) => {
    ev.stopPropagation();
    if (didPop && didPop.btn === b && didPop.pinned) { closeDid(true); return; }
    openDid(b, o, ms, true);
    if (!ev.detail) didPop.el.focus({ preventScroll: true });   // by keyboard: on to its links
  });
  return b;
}
// a session's structure ('15m 140-190 W (warm up) · 4x(8m 238-255 W / 4m <138 W) · 10m <138 W'), a line for each step
// and a repeat's steps under its count; text that isn't written so stays as it is
function splitTop(text, sep) {   // at `sep`, outside brackets
  const out = []; let depth = 0, from = 0;
  for (let i = 0; i < text.length; i++) {
    if (text[i] === '(') depth++; else if (text[i] === ')') depth--;
    else if (!depth && text.startsWith(sep, i)) { out.push(text.slice(from, i)); from = i + sep.length; i = from - 1; }
  }
  return [...out, text.slice(from)];
}
const keepNote = (text) => text.replace(/\([^()]{1,12}\)/g, (x) => x.replace(/ /g, '\u00a0'));   // '(warm up)' stays on one line
function stepItems(text, sep) {
  return splitTop(text, sep).flatMap((part) => {
    const rep = /^(\d+)x\((.*)\)$/.exec(part);
    if (rep) {
      const inner = stepItems(rep[2], ' / ');
      return rep[1] === '1' ? inner : [h('li', { className: 'rep' }, h('b', { textContent: `${rep[1]} ×` }), h('ul', {}, ...inner))];
    }
    const st = /^(\d+h\d*|\d+m\d*|\d+ ?s) (.+)$/.exec(part);
    return [st ? h('li', { className: 'timed' }, h('b', { textContent: st[1] }), ' ', h('span', { textContent: keepNote(st[2]) })) : h('li', { textContent: keepNote(part) })];
  });
}
const stepList = (text) => h('ul', { className: 'steps' }, ...stepItems(U.text(text), ' · '));
// why a session is there, on one line until it is clicked
function calWhy(text) {
  const b = h('button', { type: 'button', className: 'sub why', textContent: text, title: 'Show the whole note' });
  b.setAttribute('aria-expanded', 'false');
  b.addEventListener('click', (ev) => {
    ev.stopPropagation();
    const open = b.classList.toggle('open');
    b.setAttribute('aria-expanded', String(open)); b.title = open ? 'Show one line' : 'Show the whole note';
  });
  return b;
}
const keyTag = () => h('span', { className: 'key', textContent: 'key' });
// an event or today's readiness says to change this session (ADR 0081): why, and under tl serve what to do about it
function clashNote(s, ms) {
  const n = h('div', { className: 'clash' }, h('span', { textContent: '! ' + s.clash.text }));
  if (LIVE && ms != null) n.append(' ', h('button', { type: 'button', className: 'btn small', textContent: s.clash.about === 'test' ? 'Find another day' : 'Adapt', onclick: (ev) => { ev.stopPropagation(); openAdapt(); } }));
  return n;
}
function calItem(o, full, ms) {
  const s = o.s, g = groupOf(s.sport);
  const it = h('div', { className: 'cal-it', title: [s.session, U.text(s.structure), s.why].filter(Boolean).join('\n') });
  it.style.setProperty('--c', sportColor(g));
  const st = o.st ? didMark(o, ms, full) : '';
  it.append(h('div', { className: 'nm' }, h('span', { textContent: s.session }), !full && s.key ? keyTag() : '', st),
    h('div', { className: 'meta' }, full && s.key ? keyTag() : '', full && s.key ? ' ' : '', [full && s.sport ? sportName(g) : '', s.hours ? durH(s.hours) : '', s.planned_tss ? `${fmtN(s.planned_tss)} TSS` : ''].filter(Boolean).map((x) => x.replace(/ /g, '\u00a0')).join(' · ')));
  if (full && s.structure) it.append(stepList(s.structure));
  if (full && s.clash && (s.clash.about === 'event' || TODAY_MS === AS_OF)) it.append(clashNote(s, ms));
  if (full && s.why) it.append(calWhy(s.why));
  if (LIVE && full && ms != null && ms >= TODAY_MS) {
    it.querySelector('.nm').append(sessTools(s, ms));
    it.draggable = !PHONE.matches;
    it.addEventListener('dragstart', (ev) => { ev.dataTransfer.setData('text/plain', JSON.stringify({ ms, slot: s.slot ?? null })); ev.dataTransfer.effectAllowed = 'move'; });
  }
  return it;
}
function calAct(a, full) {   // an activity that was no session
  const it = h('div', { className: 'cal-it extra', title: `${a.name}\n${durH(a.hours)} · ${fmtN(Number(a.tss) || 0)} TSS` });
  it.style.setProperty('--c', sportColor(a.group || 'other'));
  it.append(h('div', { className: 'nm' }, h('span', { textContent: '+ ' + a.name })),
    h('div', { className: 'meta' }, [a.start.slice(11, 16), durH(a.hours), `${fmtN(Number(a.tss) || 0)} TSS`].filter(Boolean).join(' · ') + ' ', full && (a.links || []).length ? srcLinks(a.links) : ''));
  return it;
}
function calCell(ms, full, inMonth) {
  const dow = (new Date(ms).getUTCDay() + 6) % 7, d = new Date(ms);
  const cell = h('div', { className: `day lane${dow}${dow >= 5 ? ' we' : ''}${ms === AS_OF ? ' today' : ''}${inMonth === false ? ' out' : ''}` });
  const label = d.getUTCDate() === 1 || full ? fmtD(ms, { day: 'numeric', month: 'short' }) : String(d.getUTCDate());
  const p = planAt(ms)?.idx.get(ms);
  cell.append(h('div', { className: 'cal-day-n' }, h('b', { textContent: label }), ms === AS_OF ? h('span', { textContent: 'today' }) : ''));
  for (const e of cal.filter((e) => ms >= e.t && ms <= e.t1)) {
    const kind = e.type === 'race' ? 'race' : ['illness', 'injury', 'medical'].includes(e.type) ? 'medical' : '';
    cell.append(h('span', { className: 'cal-ev ' + kind, textContent: (e.type === 'race' ? '⚑ ' : '') + e.name, title: `${e.name} (${e.type})${e.limits ? ' · ' + e.limits : ''}` }));
  }
  for (const e of DATA.my_calendar || []) {   // chosen from their own calendar (ADR 0076)
    if (e.days.some(([a, b]) => isoDay(ms) >= a && isoDay(ms) <= b)) cell.append(h('span', { className: 'cal-ev mine', textContent: e.title, title: `${e.title} (your calendar: ${e.words})` }));
  }
  const ds = dayStatus(ms);
  for (const o of ds.items) cell.append(calItem(o, full, ms));
  if (LIVE && full && ms >= TODAY_MS) {
    cell.addEventListener('dragover', (ev) => { ev.preventDefault(); cell.classList.add('drop'); });
    cell.addEventListener('dragleave', () => cell.classList.remove('drop'));
    cell.addEventListener('drop', (ev) => {
      ev.preventDefault(); cell.classList.remove('drop');
      try { const d = JSON.parse(ev.dataTransfer.getData('text/plain')); if (d.ms !== ms) openMove(d.ms, d.slot, ms); } catch (e) {}
    });
  }
  for (const a of ds.extras) cell.append(calAct(a, full));
  if (!ds.items.length && !ds.extras.length && (p || full)) cell.append(h('div', { className: 'cal-it', style: 'opacity:.6' }, h('div', { className: 'meta', textContent: 'Rest' })));
  if (!full) {   // a month's day opens its week, by mouse or keyboard
    const open = () => { calView = 'week'; calAnchor = ms; saveCalView(); renderCal(); };
    cell.tabIndex = 0; cell.setAttribute('role', 'button');
    cell.setAttribute('aria-label', `Week of ${fmtD(ms, { weekday: 'long', day: 'numeric', month: 'long' })}`);
    cell.addEventListener('click', open);
    cell.addEventListener('keydown', (ev) => { if (ev.key === 'Enter' || ev.key === ' ') { ev.preventDefault(); open(); } });
  }
  return cell;
}
function weekTotals(mon) {
  let ph = 0, pt = 0, dh = 0, dt = 0, hp = 0, hd = 0;   // hp, hd: hard minutes planned, and done of those
  for (let i = 0; i < 7; i++) {
    const ms = mon + i * DAY;
    for (const s of plannedOn(ms)) { ph += s.hours || 0; pt += s.planned_tss || 0; }
    for (const o of dayStatus(ms).items) if (o.s.work) {
      if (o.work) { hp += o.work.planned; hd += Math.min(o.work.done, o.work.planned); }   // more in one doesn't make up for another
      else if (!o.st || o.st === 'missed' || o.st === 'pending') hp += o.s.work[1];   // to come, or missed; done without samples: nothing to say
    }
    const d = dIdx.get(ms); if (d && ms <= AS_OF) { dh += d.hours || 0; dt += d.tss || 0; }
  }
  return { ph, pt, dh, dt, hp, hd, past: mon <= AS_OF };
}
const saveCalView = () => { try { localStorage.setItem(CAL_KEY, calView); } catch (e) {} };
// the week has clearly left the plan (matching.drift): said once above the calendar, with what brings the two together again
function driftNote() {
  const d = (PLAN_NOW || {}).drift, card = PLAN_NOW && PLANS.find((q) => q.folder === PLAN_NOW.folder), n = (k, one, many) => k ? [`${k} ${k === 1 ? one : many}`] : [];
  $('#cal-drift').replaceChildren(...(d ? [h('div', { className: 'clash' }, h('span', { textContent: `This week has moved away from the plan: ${[...n(d.missed, 'session missed', 'sessions missed'), ...n(d.extra, 'unplanned activity', 'unplanned activities')].join(' and ')} (${fmtN(d.tss)} TSS). ` }),
    ...(LIVE ? [h('button', { type: 'button', className: 'btn small', textContent: 'Adapt', title: 'The coming days, to what you did and readiness', onclick: () => openAdapt() }), ' ',
      ...(card && card.generated && !card.ended ? [h('button', { type: 'button', className: 'btn small', textContent: 'Rebuild', title: 'The plan from this week on, from your fitness now', onclick: () => openRebuild() })] : [])]
      : [h('span', { textContent: 'tl plan adapt or tl plan rebuild brings it up to date.' })]))] : []));
}
function renderCal() {
  if (typeof closeSessMenu === 'function') closeSessMenu();
  closeDid();
  const P = PLAN_NOW || PLAN_NEXT[0], sec = $('#sec-cal');
  if (!P) { sec.hidden = true; return; }
  sec.hidden = false; driftNote();
  const seg = $('#cal-view');
  seg.replaceChildren(...[['week', 'Week'], ['month', 'Month']].map(([v, label]) => {
    const b = h('button', { type: 'button', textContent: label }); b.setAttribute('aria-pressed', String(calView === v));
    b.addEventListener('click', () => { calView = v; saveCalView(); renderCal(); }); return b; }));
  const grid = h('div', { className: 'cal-grid ' + calView });
  const head = (names) => names.forEach((n, i) => grid.append(h('div', { className: `hd lane${i}`, textContent: n })));
  let title, sub = '';
  if (calView === 'week') {
    const mon = weekOf(calAnchor), src = planAt(mon), p = src && (src.idx.get(mon) || src.rows.find((q) => q.t >= mon && q.t < mon + 7 * DAY));
    if (PHONE.matches) grid.append(calCell(calAnchor, true));   // one day, under the week's strip
    else {
      head(DOW.map((n, i) => `${n} ${new Date(mon + i * DAY).getUTCDate()}`));
      for (let i = 0; i < 7; i++) grid.append(calCell(mon + i * DAY, true));
    }
    title = `Week of ${fmtD(mon, { day: 'numeric', month: 'long', year: 'numeric' })}`;
    sub = p ? `${src === PLAN_NOW ? '' : (planLabel(src) + ' · ').replace(/^./, (c) => c.toUpperCase())}Plan week ${p.week} of ${src.weeks} · ${p.phase}` : 'Outside the plan';
    const card = src && PLANS.find((q) => q.folder === src.folder), own = card && card.generated && ((card.settings || {}).weeks || {})[isoDay(mon)];
    if (own) sub += ' · ' + weekWord(own);
    const w = weekTotals(mon), end = src && src.idx.get(mon + 6 * DAY);
    const sum = h('div', { className: 'cal-sum' },
      h('span', {}, 'Planned ', h('b', { textContent: `${fmtN(w.ph, 1)} h · ${fmtN(w.pt)} TSS` })),
      ...(w.past ? [h('span', {}, 'Done so far ', h('b', { textContent: `${fmtN(w.dh, 1)} h · ${fmtN(w.dt)} TSS` }))] : []),
      ...(w.hp ? [h('span', { id: 'cal-hard', title: 'The minutes the sessions’ hard steps hold, at their zone or harder' }, 'Hard minutes ', h('b', { textContent: w.past ? `${fmtN(w.hd)} of ${fmtN(w.hp)}` : `${fmtN(w.hp)} planned` }))] : []),
      ...(end ? [h('span', {}, 'Planned CTL at the week’s end ', h('b', { textContent: fmtN(end.projected_ctl, 1) }))] : []));
    if (LIVE && p && card && card.generated && !card.ended && mon + 6 * DAY >= TODAY_MS) {
      const b = h('button', { type: 'button', className: 'btn sec-btn', id: 'cal-setweek', textContent: 'Set this week', title: 'Its hours, or an easy week' });
      b.addEventListener('click', () => openWeek(mon, { own, hours: w.ph })); sum.append(b);
    }
    $('#cal').replaceChildren(...(PHONE.matches ? [weekStrip(mon, calAnchor)] : []), grid, sum);
  } else {
    const m0 = monthStart(calAnchor), d1 = new Date(m0), m1 = Date.UTC(d1.getUTCFullYear(), d1.getUTCMonth() + 1, 1);
    grid.append(h('div', { className: 'hd lane-wk', textContent: 'Week' })); DOW.forEach((n, i) => grid.append(h('div', { className: `hd lane${i}`, textContent: n })));
    for (let mon = weekOf(m0); mon < m1; mon += 7 * DAY) {
      const w = weekTotals(mon), src = planAt(mon), p = src && src.rows.find((q) => q.t >= mon && q.t < mon + 7 * DAY);
      grid.append(h('div', { className: 'cal-wk lane-wk' }, ...(p ? [h('div', {}, h('b', { textContent: `Wk ${p.week}` }), ' ' + p.phase)] : []),
        h('div', { textContent: `Plan ${fmtN(w.ph, 1)} h · ${fmtN(w.pt)} TSS` }),
        ...(w.past ? [h('div', { textContent: `Done ${fmtN(w.dh, 1)} h · ${fmtN(w.dt)} TSS` })] : [])));
      for (let i = 0; i < 7; i++) { const ms = mon + i * DAY; grid.append(calCell(ms, false, ms >= m0 && ms < m1)); }
    }
    title = fmtD(m0, { month: 'long', year: 'numeric' });
    const chain = [P, ...PLAN_NEXT.filter((q) => q !== P)];   // each until the next takes over
    sub = chain.map((q, i) => `${i ? 'then ' : ''}${q.name || q.folder} · ${fmtD(Math.max(t(q.start), q.t0), { day: 'numeric', month: 'short' })} – ${fmtD(Math.min(t(q.end), chain[i + 1] ? chain[i + 1].t0 - DAY : Infinity), { day: 'numeric', month: 'short', year: 'numeric' })}`).join('; ');
    $('#cal').replaceChildren(grid);
  }
  $('#cal-title').textContent = title; $('#cal-sub').textContent = sub;
  $('#cal-fs').textContent = document.fullscreenElement === sec || sec.classList.contains('fs') ? 'Exit full screen' : 'Full screen';
}
$('#cal-prev').addEventListener('click', () => { if (calView === 'week') calAnchor -= 7 * DAY; else { const d = new Date(monthStart(calAnchor)); calAnchor = Date.UTC(d.getUTCFullYear(), d.getUTCMonth() - 1, 1); } renderCal(); });
$('#cal-next').addEventListener('click', () => { if (calView === 'week') calAnchor += 7 * DAY; else { const d = new Date(monthStart(calAnchor)); calAnchor = Date.UTC(d.getUTCFullYear(), d.getUTCMonth() + 1, 1); } renderCal(); });
$('#cal-today').addEventListener('click', () => { calAnchor = AS_OF; renderCal(); });
$('#cal-fs').addEventListener('click', () => {
  const sec = $('#sec-cal');
  if (document.fullscreenElement === sec) document.exitFullscreen();
  else if (sec.classList.contains('fs')) { sec.classList.remove('fs'); renderCal(); }
  else if (sec.requestFullscreen) sec.requestFullscreen().catch(() => { sec.classList.add('fs'); renderCal(); });
  else { sec.classList.add('fs'); renderCal(); }
});
document.addEventListener('fullscreenchange', renderCal);
addEventListener('keydown', (e) => { if (e.key === 'Escape' && $('#sec-cal').classList.contains('fs')) { $('#sec-cal').classList.remove('fs'); renderCal(); } });
