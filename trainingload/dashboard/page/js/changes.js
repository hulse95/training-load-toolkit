// ---------------- tl serve (ADR 0028): forms and buttons that change events, thresholds and the plan. Only when the
// page is served by tl serve (window.TL holds its token); the dashboard.html file stays read-only.
const LIVE = !!(window.TL && window.TL.token);
// the athlete's date where they are, as the server works it out (clock.today): a trip's zone on its days, else home's
// (DATA.zone), else this browser's. A browser in Los Angeles on a London plan agrees with tl about which day it is.
const dayIn = (zone) => {
  try { return new Intl.DateTimeFormat('en-CA', { timeZone: zone, year: 'numeric', month: '2-digit', day: '2-digit' }).format(new Date()); }
  catch { return null; }   // a zone this browser doesn't know
};
const todayMs = () => {
  const z = (DATA && DATA.zone) || {}, trip = (z.trips || []).find((tr) => { const d = dayIn(tr.zone); return d && tr.first <= d && d <= tr.last; });
  const day = (trip && dayIn(trip.zone)) || (z.home && dayIn(z.home));
  if (day) return Date.UTC(+day.slice(0, 4), +day.slice(5, 7) - 1, +day.slice(8, 10));
  const d = new Date();
  return Date.UTC(d.getFullYear(), d.getMonth(), d.getDate());
};
const TODAY_MS = todayMs();   // when the page was drawn
const isoDay = (ms) => new Date(ms).toISOString().slice(0, 10);
const EV_TYPES = ['race', 'test', 'travel', 'holiday', 'camp', 'block', 'illness', 'injury', 'medical', 'other'];
async function tlCall(op, body) {
  try {
    const r = await fetch('/api/' + op, { method: 'POST', headers: { 'Content-Type': 'application/json', 'X-TL-Token': window.TL.token }, body: JSON.stringify(body) });
    return await r.json();
  } catch (e) { return { ok: false, error: 'tl serve is not answering: is it still running? If you were applying a change, tl changes shows whether it was saved.' }; }
}
// The page again with the new numbers, where you were: the same page, scroll, calendar day and groups shown whole.
function keepPlace() {
  try {
    sessionStorage.setItem('training-dashboard-place', JSON.stringify({ at: Date.now(), tab: curTab, y: Math.round(scrollY), cal: calAnchor === AS_OF ? null : calAnchor, all: [...shownAll] }));
    history.scrollRestoration = 'manual';   // the browser's own guess would come before the page is drawn
  } catch { /* a private window without storage: it opens at the top */ }
}
function reloadHere() { keepPlace(); location.reload(); }
// The change being written, second by second: its answer comes only once the new analysis is done.
async function tlApply(op, body, status) {
  let done = false;
  status.textContent = 'Applying…';
  const answer = tlCall(op, body).finally(() => { done = true; });
  (async () => {
    for (;;) {
      await new Promise((f) => setTimeout(f, 1000));
      if (done) return;
      const res = await tlCall('progress', {}), p = res.ok ? res.result : null;
      if (done) return;
      if (p && p.running) status.textContent = `${p.step || 'Applying'}… ${p.seconds} s`;
    }
  })();
  return answer;
}
function tlField(f) {
  if (f.type === 'hidden') return h('input', { type: 'hidden', name: f.name, value: f.value ?? '' });
  if (f.type === 'limits') return limitsField(f);
  if (f.type === 'exercises') return exercisesField(f);
  if (f.type === 'checks') return h('label', { className: 'wide' }, f.label, h('div', { className: 'checks' + (f.stack ? ' stack' : '') }, ...f.options.map(([v, lab]) =>
    h('label', {}, h('input', { type: 'checkbox', name: f.name, value: v, checked: (f.value || []).includes(v) }), ' ' + lab))));
  if (f.type === 'workout') return workoutField(f);
  if (f.type === 'pace') {   // running: U.paceOut and paceIn (tlCollect)
    const i = h('input', { type: 'text', name: f.name, value: U.paceOut(f.value ?? ''), placeholder: U.paceOut(f.placeholder || '') });
    i.dataset.pace = '1';
    return h('label', { className: f.wide ? 'wide' : '' }, `${f.label}, min:sec ${U.runPaceUnit()}`, i, f.hint ? h('span', { className: 'hint', textContent: f.hint }) : '');
  }
  const el = f.type === 'select'
    ? h('select', { name: f.name }, ...f.options.map(([v, lab]) => h('option', { value: v, textContent: lab, selected: String(f.value ?? '') === v })))
    : h('input', { type: f.type || 'text', name: f.name, value: f.value ?? '', placeholder: f.placeholder || '', step: f.step || 'any', min: f.min || '' });
  if (f.required) el.required = true;
  const from = f.list && h('datalist', { id: 'tl-list-' + f.name }, ...f.list.map((v) => h('option', { value: v })));
  if (from) el.setAttribute('list', from.id);
  return h('label', { className: f.wide ? 'wide' : '' }, f.label, el, from || '', f.hint ? h('span', { className: 'hint', textContent: f.hint }) : '');
}
// a workout written as its steps (ADR 0068), with buttons that put in a usual part
const WORKOUT_PARTS = [['Warm-up', '15m z2'], ['Threshold', '4x(8m 95-100% / 4m z1)'], ['Sweet spot', '3x(12m 88-93% / 5m z1)'], ['VO2max', '5x(3m 108-115% / 3m z1)'], ['Sprints', '6x(20s 150% / 3m z1)'], ['Steady', '30m z2'], ['Cool-down', '10m z1']];
function workoutField(f) {
  const box = h('textarea', { name: f.name, rows: 3, spellcheck: false, placeholder: f.placeholder || '15m z2, 4x(8m 95-100% / 4m z1), 10m z1' });
  box.value = f.value || '';
  const put = (text) => {
    const at = box.selectionStart ?? box.value.length, a = box.value.slice(0, at).replace(/[\s,]+$/, ''), b = box.value.slice(at).replace(/^[\s,]+/, '');
    box.value = [a, text, b].filter(Boolean).join(', ');
    const end = (a ? a.length + 2 : 0) + text.length;
    box.focus(); box.setSelectionRange(end, end); box.dispatchEvent(new Event('input', { bubbles: true }));
  };
  return h('div', { className: 'wide tl-workout' }, h('label', {}, f.label, box),
    h('div', { className: 'tl-parts' }, ...WORKOUT_PARTS.map(([name, text]) => h('button', { type: 'button', className: 'btn small', textContent: '+ ' + name, title: text, onclick: () => put(text) }))),
    h('span', { className: 'hint', textContent: 'A time (8m, 90s, 1h30), then how hard: a zone (z4), % of FTP or threshold speed, watts (250W) or a pace (4:10/km). Repeats: 4x(work / rest).' }));
}
function tlCollect(form) {
  const out = {};
  for (const el of form.elements) {
    if (!el.name) continue;
    if (el.type === 'checkbox') { (out[el.name] = out[el.name] || []); if (el.checked) out[el.name].push(el.value); }
    else out[el.name] = el.dataset.pace ? U.paceIn(el.value.trim()) : el.value.trim();
  }
  return out;
}
// Written, but the analysis after it failed: say both, and offer no second Apply.
function tlSaved(r, out, status, dlg) {
  const ok = h('button', { type: 'button', className: 'btn primary', textContent: 'Close' });
  ok.addEventListener('click', reloadHere);
  dlg.oncancel = null; status.textContent = '';
  out.replaceChildren(h('div', { className: 'sum', textContent: U.text(r.summary) }), h('div', { className: 'err', textContent: r.warnings[0] }));
  status.parentElement.replaceChildren(status, ok);
}
function tlResult(r) {
  const box = [h('div', { className: 'sum', textContent: U.text(r.summary) })];
  if (r.warnings.length) box.push(h('ul', {}, ...r.warnings.map((w) => h('li', { className: 'warn', textContent: U.text(w) }))));
  if (r.rescored) {
    const x = r.rescored, day = (d) => fmtD(t(d));
    box.push(h('div', { className: 'rv-effect', textContent: x.sessions ? `${x.sessions} session${x.sessions > 1 ? 's' : ''} scored differently (${x.first === x.last ? day(x.first) : `${day(x.first)} to ${day(x.last)}`}): ${fmtN(x.tss_before)} → ${fmtN(x.tss_after)} TSS.` : 'No session already done is scored differently.' }));
  }
  if (r.effect) box.push(h('div', { className: 'rv-effect', textContent: effectText(r.effect) }));
  if (r.op === 'zones.set' && r.zones) box.push(...zoneChange(r));
  if (r.op === 'activities.rescore') {
    box.push(h('ul', {}, ...r.changes.map((c) => h('li', { textContent: `${c.name}: ${c.before} → ${c.after} TSS` }))));
  } else if (r.op === 'plan.new' && r.weeks) {
    box.push(h('div', { className: 'muted', textContent: 'Phases: ' + r.phases.map((x) => `${x.phase} wk ${x.weeks[0]}–${x.weeks[1]}`).join(', ') }));
    box.push(h('div', { className: 'scroll' }, h('table', {}, h('thead', {}, h('tr', {}, ...['Wk', 'Starts', 'Phase', 'h', 'TSS'].map((c) => h('th', { textContent: c })))),
      h('tbody', {}, ...r.weeks.map((w) => h('tr', {}, ...[w.week, fmtD(t(w.start), { day: 'numeric', month: 'short' }), w.phase + (w.recovery ? ' (recovery)' : ''), fmtN(w.hours, 1), fmtN(w.tss)].map((c) => h('td', { textContent: c }))))))));
  } else if ((r.op === 'plan.settings' || r.op === 'plan.availability' || r.op === 'plan.week' || r.op === 'plan.rebuild' || r.op === 'availability.set' || r.op === 'calendar.choose') && r.weeks) {
    if (r.op === 'calendar.choose') box.push(h('ul', {}, ...r.changes.filter((c) => c.title).map((c) => h('li', { textContent: `${c.title}: ${c.before} → ${c.after}` }))));
    if (r.op === 'availability.set') box.push(h('ul', {}, ...r.changes.map((c) => h('li', { textContent: `${fmtD(t(c.date), { weekday: 'short', day: 'numeric', month: 'short' })}: ${ytWord(c.before)} → ${ytWord(c.after)}${c.after && c.after.notes ? ' (' + c.after.notes + ')' : ''}` }))));
    const f = r.fitness;
    if (f && r.changes.length) box.push(h('div', { className: 'muted', textContent: `Fitness (CTL) on ${fmtD(t(f.day), { day: 'numeric', month: 'short' })} for ${f.goal}: ${fmtN(f.before, 1)} as it is, ${fmtN(f.after, 1)} with this${f.goal_ctl ? ` (goal ${f.goal_ctl})` : ''}; ${fmtN(f.now, 1)} now.` }));
    const ch = r.weeks.filter((w) => w.hours !== w.hours_before || w.tss !== w.tss_before);
    if (ch.length) box.push(h('div', { className: 'scroll' }, h('table', {}, h('thead', {}, h('tr', {}, ...['Wk', 'Starts', 'h before', 'h after', 'TSS before', 'TSS after'].map((c) => h('th', { textContent: c })))),
      h('tbody', {}, ...ch.map((w) => h('tr', {}, ...[w.week, fmtD(t(w.start), { day: 'numeric', month: 'short' }), fmtN(w.hours_before, 1), fmtN(w.hours, 1), fmtN(w.tss_before), fmtN(w.tss)].map((c) => h('td', { textContent: c }))))))));
  } else if (r.op === 'strength.set' && r.changes[0]) {
    box.push(h('ul', {}, ...Object.entries(r.changes[0].after || {}).filter(([k]) => k !== 'from').map(([k, v]) => h('li', { textContent: `${k}: ${v ?? 'removed'}` }))));
  } else if (['plan.end', 'plan.archive', 'plan.restore', 'plan.delete'].includes(r.op)) {
    // the summary says it: the sessions are many, and kept (or, deleted, counted)
  } else if (r.op.startsWith('plan.')) {
    const val = (v) => v == null ? '(none)' : typeof v === 'object' ? JSON.stringify(v) : String(v);
    box.push(h('ul', {}, ...r.changes.map((c) => h('li', { textContent: c.what   // the plan's settings or availability
      ? `${c.what}: ` + Object.keys(c.after).map((k) => `${k} ${val(c.before[k])} → ${val(c.after[k])}`).join(', ') :
      `${fmtD(t(c.before?.date || c.after?.date || c.date), { weekday: 'short', day: 'numeric', month: 'short' })}: ${c.before ? c.before.session : '+ ' + (c.after?.session || '')}`
      + (c.after && c.before && c.after.date !== c.before.date ? ` → ${fmtD(t(c.after.date), { weekday: 'short', day: 'numeric', month: 'short' })}` : c.after && c.before && c.after.session !== c.before.session ? ` → ${c.after.session}` : !c.after ? ' → skipped'
        : c.before && (c.after.hours !== c.before.hours || c.after.planned_tss !== c.before.planned_tss || c.after.sport !== c.before.sport) ? ` → ${c.after.sport}, ${fmtN(c.after.hours, 2)} h, ${fmtN(c.after.planned_tss)} TSS` : '')
      + (c.reason ? `. ${c.reason}` : '') }, c.structure ? stepList(c.structure) : null))));
  } else if (r.op.startsWith('fit.') && r.changes[0]) {   // a FIT file an assistant proposed to change: what it reads, and writes beside it in fit/
    const c = r.changes[0];
    box.push(h('ul', {}, ...(c.edits || []).map((e) => h('li', { textContent: e })),
      h('li', { className: 'muted', textContent: `Reads ${c.read.map((x) => x.file).join(', ')} in the fit folder; writes ${c.wrote} beside it. The original is kept.` })));
  } else if (r.op === 'changes.undo') {
    box.push(h('ul', {}, ...r.changes.map((c) => c.activity ? h('li', { textContent: `${c.activity}: ${c.before} → ${c.after}` }) : h('li', { textContent: c.file + (c.before == null ? ' comes back' : c.after == null ? ' goes away' : '') },
      c.before && c.after ? h('div', { className: 'muted tl-diff' }, ...c.before.map((x) => h('div', { textContent: '− ' + x })), ...c.after.map((x) => h('div', { textContent: '+ ' + x }))) : null))));
  } else if (r.op.startsWith('alcohol.')) {
    box.push(alcChange(r));
  } else if (r.op.startsWith('lab.') && r.changes[0]) {
    box.push(labChange(r.changes[0]));
  } else if (r.op.startsWith('injuries.') && r.changes[0]) {
    const { before: b, after: a } = r.changes[0], say = (k, v) => k === 'sets_off' ? v.split(' ').map((x) => INJ_OFF[x] || x).join(', ') : k === 'status' ? (INJ_STATUS[v] || [0, v])[1] : v;
    const names = { area: 'Where', side: 'Side', what: 'What', when: 'When', status: 'Now', sets_off: 'Remind before', helps: 'Helps', notes: 'Notes' };
    box.push(h('ul', {}, ...Object.entries(names).filter(([k]) => a && b ? a[k] !== b[k] : (a || b)[k]).map(([k, name]) => h('li', { textContent: `${name}: ` + (a && b ? `${b[k] ? say(k, b[k]) : '(blank)'} → ${a[k] ? say(k, a[k]) : '(blank)'}` : say(k, (a || b)[k])) }))));
  } else if (r.op === 'events.activities') {
    box.push(h('ul', {}, ...r.changes.map((c) => h('li', { textContent: `${c.name || c.uid}: ${c.after ? 'linked' : 'no longer linked'}` }))));
  } else if (r.op === 'events.edit' && r.changes[0]) {
    box.push(h('ul', {}, ...Object.entries(r.changes[0].fields).map(([k, v]) => h('li', { textContent: `${k}: ${v.before ?? '(blank)'} → ${v.after ?? '(blank)'}` }))));
  }
  return box;
}
// One dialog for every change: fill in, Preview (nothing written), then Apply (written; the page reloads).
function tlDialog({ title, intro, fields = [], op, extra = {}, auto = false, follow = false, prep = null }) {
  const dlg = $('#tl-dlg'), form = h('form', { className: 'tl-form', method: 'dialog' }, ...fields.map(tlField));
  const out = h('div', { className: 'tl-out' }), status = h('span', { className: 'status' });
  const cancel = h('button', { type: 'button', className: 'btn', textContent: 'Cancel' });
  const preview = h('button', { type: 'button', className: 'btn', textContent: 'Preview' });
  const apply = h('button', { type: 'button', className: 'btn primary', textContent: 'Apply', hidden: true });
  let body = null, expect = null, edits = 0, applying = false;   // expect: the preview shown, the only one Apply writes; edits: a preview asked for before the last edit is out of date
  out.setAttribute('aria-live', 'polite');
  const show = (res) => {
    if (!res.ok) { out.replaceChildren(h('div', { className: 'err', textContent: res.error }), ...(res.details ? [h('ul', {}, ...res.details.map((d) => h('li', { textContent: d })))] : [])); apply.hidden = true; return; }
    out.replaceChildren(...tlResult(res.result));
    const back = res.result.date_back, from = form.elements.from;   // a value after a break could hold from the first day back (ADR 0099)
    if (back && from && !res.result.applied) {
      const n = back.sessions, what = back.sport === 'bike' ? 'ride' : 'run';
      out.append(h('div', { className: 'date-back' }, h('p', { textContent: `${n} ${what}${n > 1 ? 's' : ''} since your break ${n > 1 ? 'are' : 'is'} still scored with the value before it.` }),
        h('button', { type: 'button', className: 'btn small', textContent: `Use it from ${fmtD(t(back.from), { day: 'numeric', month: 'short' })}, your first day back`, onclick: () => { from.value = back.from; edits++; apply.hidden = true; run(); } })));
    }
    if (res.result.note) out.prepend(h('div', { className: 'err', textContent: res.result.note }));
    expect = res.result.preview;
    apply.hidden = !res.result.changes.length || res.result.applied;
  };
  const run = async () => {
    if (preview.disabled || !form.reportValidity()) return;
    const asked = edits;
    body = { ...tlCollect(form), ...extra }; if (prep) body = prep(body); status.textContent = 'Checking…'; preview.disabled = true;
    const res = await tlCall(op, { ...body, apply: false });
    preview.disabled = false;
    if (asked !== edits && follow) { run(); return; }
    if (asked !== edits) { out.replaceChildren(); status.textContent = 'You changed something: preview it again.'; return; }
    show(res); status.textContent = '';
  };
  preview.addEventListener('click', run);
  form.addEventListener('input', () => {   // what was previewed isn't what would be written any more
    edits++; apply.hidden = true; out.replaceChildren(); status.textContent = '';
    if (follow) run();
  });
  form.addEventListener('submit', (ev) => { ev.preventDefault(); run(); });   // Enter previews; it used to close the dialog
  dlg.oncancel = (ev) => { if (applying) ev.preventDefault(); };   // Esc waits for the answer, as Cancel does
  cancel.addEventListener('click', () => dlg.close());
  apply.addEventListener('click', async () => {
    apply.disabled = preview.disabled = cancel.disabled = applying = true;
    const res = await tlApply(op, { ...body, apply: true, expect }, status);
    if (res.ok && res.result.follow_up_error) { tlSaved(res.result, out, status, dlg); return; }
    if (res.ok && res.result.applied) { status.textContent = 'Done. Reloading…'; reloadHere(); return; }
    show(res); status.textContent = ''; apply.disabled = preview.disabled = cancel.disabled = applying = false;
  });
  dlg.replaceChildren(h('h2', { id: 'tl-dlg-title', textContent: title }), intro ? h('p', { className: 'intro', textContent: intro }) : '',
    form, out, h('div', { className: 'tl-acts' }, status, cancel, preview, apply));
  dlg.showModal();
  if (auto) run(); else (form.querySelector('input:not([type=hidden]),select,textarea') || preview).focus();
}
const sportOpts = [['', '–'], ['bike', 'Cycling'], ['run', 'Running'], ['swim', 'Swimming'], ['multi', 'Multisport'], ['low', 'Light activity'], ['other', 'Other']];
function eventFields(e = {}) {
  return [
    { name: 'name', label: 'Name', value: e.name, required: true, wide: true },
    { name: 'type', label: 'Type', type: 'select', value: e.type || 'race', options: EV_TYPES.map((x) => [x, x]) },
    { name: 'priority', label: 'Priority (races)', type: 'select', value: e.priority || '', options: [['', '–'], ['A', 'A: the goal'], ['B', 'B: short taper'], ['C', 'C: train through']] },
    { name: 'start', label: 'Start', type: 'date', value: e.start, required: true },
    { name: 'end', label: 'End (several days)', type: 'date', value: e.end && e.end !== e.start ? e.end : '' },
    { name: 'sport', label: 'Sport', type: 'select', value: e.sport || '', options: sportOpts },
    { name: 'distance_km', label: 'Distance, km', type: 'number', value: e.distance_km ?? '' },
    { name: 'duration_h', label: 'Expected hours (races)', type: 'number', value: e.duration_h ?? '' },
    { name: 'expected_temp_c', label: 'Expected temperature, °C', type: 'number', value: e.expected_temp_c ?? '', hint: 'The air’s, at the warmest part you’ll be out in' },
    { name: 'limits', type: 'limits', value: e.limits || '' },
    { name: 'timezone', label: 'Time zone there', value: e.timezone || '', placeholder: 'e.g. America/New_York', list: zoneNames(), wide: true, hint: 'If it isn’t your usual one: “today” and your activities’ dates follow it on those days' },
    ...raceFields(e),
    { name: 'notes', label: 'Notes', value: e.notes || '', wide: true },
  ];
}
async function openEventForm(shown, preset) {   // preset: a new event's first values
  if (!shown) {
    tlDialog({ title: 'Add an event', intro: 'A race, test, trip, illness or injury. The analysis runs again when you apply.', fields: eventFields(preset), op: 'events.add', prep: awayPrep, extra: preset?.status ? { status: preset.status } : {} });
    return awayOnly($('#tl-dlg form'));
  }
  // the event as events.csv has it now: the page's copy has no limits, time zone or expected hours, and may be older than the file
  const res = await tlCall('info/events', {}), e = res.ok ? res.result.events.find((x) => x.id === shown.id) : null;
  if (!e) return tlDialog({ title: `Edit ${shown.name}`, intro: !res.ok ? res.error : res.result.problems[0] || 'It isn’t in events.csv now. Either it comes from config.json, or the file has changed since this page was made (tl analyse updates it).', op: 'events.edit', extra: { id: shown.id } });
  let was = null;
  const prep = (b) => {   // send only what you changed, so nothing else can be lost. A one-day event's end follows its start
    const out = { id: e.id };
    for (const [k, v] of Object.entries(awayPrep(b))) if (k !== 'id' && v !== was[k]) out[k] = v;
    if ('start' in out && !b.end) out.end = '';
    return out;
  };
  tlDialog({ title: `Edit ${e.name}`, intro: 'Its id stays the same. The analysis runs again when you apply.', op: 'events.edit', extra: { id: e.id }, prep,
    fields: [...eventFields(e), { name: 'target', label: 'Target', value: e.target || '' }, { name: 'result', label: 'Result', value: e.result || '' },
      { name: 'status', label: 'Status', type: 'select', value: e.status || '', options: [['', '–'], ['finished', 'finished'], ['dnf', 'DNF'], ['dns', 'DNS']] }] });
  was = tlCollect($('#tl-dlg form'));
  awayOnly($('#tl-dlg form'));
}
function openThresholds() {
  const th = DATA.thresholds || {};
  tlDialog({ title: 'Record a threshold', intro: 'After a test or a race. Sessions from that date are rescored when you apply.', op: 'thresholds.set', fields: [
    { name: 'from', label: 'From', type: 'date', value: isoDay(TODAY_MS), required: true },
    { name: 'ftp_w', label: 'FTP, W', type: 'number', placeholder: th.ftp_w ? `now ${th.ftp_w}` : '' },
    { name: 'lthr', label: 'Threshold HR (LTHR), bpm', type: 'number', placeholder: th.lthr ? `now ${th.lthr}` : '' },
    { name: 'run_threshold_pace', label: 'Run threshold pace', type: 'pace', placeholder: th.run_threshold_pace ? `now ${mmss(th.run_threshold_pace)}` : '4:20' },
    { name: 'run_ftp_w', label: 'Run FTP, W', type: 'number', placeholder: th.run_ftp_w ? `now ${th.run_ftp_w}` : '' },
    { name: 'resting_hr', label: 'Resting HR, bpm', type: 'number', placeholder: th.resting_hr ? `now ${th.resting_hr}` : '' }] });
}
function openAdapt() {
  tlDialog({ title: 'Adapt the plan to what you did', intro: 'Compares the plan with your activities and today’s readiness. It never adds load; the previous version is kept.', op: 'plan.adapt', auto: true });
}
const STAGES = [['max', 'Heavy (4–6 reps)'], ['adapt', 'Adaptation (10–12 reps)'], ['power', 'Power'], ['maintain', 'Maintenance']];
const KEY_OPTS = [['', 'as it is'], ['true', 'yes'], ['false', 'no']];
function sessionPrep(b) {
  if (b.key === '') delete b.key; else b.key = b.key === 'true';
  if (!b.workout || b.workout === b.workout_was) delete b.workout;
  delete b.workout_was;
  if (!b.exercises) { delete b.exercises; delete b.stage; } else delete b.sport;   // a strength session is sport other
  return b;
}
async function openAddSession(ms) {
  const options = await exerciseOptions();
  tlDialog({ title: 'Add a session', intro: 'Goes after any session the day has. Give a name and hours for an easy session, or write its workout, or for strength pick the exercises.', op: 'plan.add', prep: sessionPrep, fields: [
    { name: 'date', label: 'Day', type: 'date', value: isoDay(ms ?? TODAY_MS), min: isoDay(TODAY_MS), required: true },
    { name: 'sport', label: 'Sport', type: 'select', value: 'run', options: [['bike', 'Cycling'], ['run', 'Running'], ['swim', 'Swimming'], ['other', 'Other']] },
    { name: 'session', label: 'Session', placeholder: 'e.g. Easy run 40 min', wide: true },
    { name: 'hours', label: 'Hours', type: 'number', step: 'any', min: '0', placeholder: '0.75' },
    { name: 'planned_tss', label: 'Planned TSS (optional)', type: 'number' },
    { name: 'workout', label: 'Or write the workout: its time, TSS and name come from it', type: 'workout' },
    { name: 'key', label: 'Key session', type: 'select', value: '', options: [['', 'no (a hard workout: yes)'], ['true', 'yes'], ['false', 'no']] },
    { name: 'exercises', label: 'Or strength: its exercises', type: 'exercises', options },
    { name: 'stage', label: 'Strength stage', type: 'select', value: 'max', options: STAGES },
    { name: 'note', label: 'Why (optional)', wide: true }] });
}
async function openEditSession(s, ms) {
  const [res, options] = await Promise.all([tlCall('info/workouts', {}), exerciseOptions()]);
  const now = (res.ok && res.result.workouts?.[isoDay(ms)]?.[s.slot ?? 1]) || '';
  tlDialog({ title: 'Edit a session', intro: `${fmtD(ms, { weekday: 'long', day: 'numeric', month: 'long' })}: ${s.session}. Change only what you fill in; it stays on its day. A new time changes its TSS with it. A new name or sport, or a new time for intervals, takes out the workout it has.`, op: 'plan.edit', extra: { date: isoDay(ms), slot: s.slot ?? null }, prep: sessionPrep, fields: [
    { name: 'session', label: 'Session', placeholder: s.session, wide: true },
    { name: 'sport', label: 'Sport', type: 'select', value: '', options: [['', 'as it is'], ['bike', 'Cycling'], ['run', 'Running'], ['swim', 'Swimming'], ['other', 'Other']] },
    { name: 'hours', label: 'Hours', type: 'number', step: 'any', min: '0', placeholder: s.hours != null ? `now ${fmtN(s.hours, 2)}` : '' },
    { name: 'planned_tss', label: 'Planned TSS', type: 'number', placeholder: s.planned_tss != null ? `now ${fmtN(s.planned_tss)}` : '' },
    { name: 'workout', label: 'Workout: change its steps, and its time, TSS and name follow', type: 'workout', value: now },
    { name: 'workout_was', type: 'hidden', value: now },
    { name: 'key', label: 'Key session', type: 'select', value: '', options: KEY_OPTS },
    { name: 'exercises', label: 'Or strength: its exercises', type: 'exercises', options },
    { name: 'stage', label: 'Strength stage', type: 'select', value: 'max', options: STAGES },
    { name: 'note', label: 'Why (optional)', wide: true }] });
}
const sportOptions = () => [['', 'as it is'], ...(DATA.sport_names || []).map((x) => [x, x.replace(/_/g, ' ')])];
function loadPrep(b) {   // blank fields are left alone; a TSS or an RPE, not both (the operation says so)
  for (const k of Object.keys(b)) if (b[k] === '') delete b[k];
  return b;
}
function openCorrect(a) {
  const fixedNow = (a.corrected || []).length;
  tlDialog({ title: `Correct ${a.name || a.type.replace(/_/g, ' ')}`, intro: `${fmtD(t(a.start), { weekday: 'long', day: 'numeric', month: 'long' })} ${a.start.slice(11, 16)} · ${a.uid}. Fill in only what the source got wrong; its own data is kept, and the analysis runs again when you apply.`
      + (fixedNow ? ` Already corrected: ${a.corrected.join(', ')}.` : ''), op: 'activities.correct', extra: { activity: a.uid }, prep: (b) => {
      b = loadPrep(b); if (b.race) b.race = b.race === 'yes'; return b; },
    fields: [
      { name: 'sport', label: 'Sport', type: 'select', value: '', options: sportOptions() },
      { name: 'rpe', label: 'How hard, RPE 0–10', type: 'number', min: '0', step: '0.5', placeholder: 'scores it over its time' },
      { name: 'tss', label: 'Or its TSS', type: 'number', min: '0', placeholder: `now ${a.tss} (${a.tss_method})` },
      { name: 'race', label: 'A race', type: 'select', value: '', options: [['', 'as it is'], ['yes', 'yes'], ['no', 'no']] },
      { name: 'name', label: 'Name', placeholder: a.name || '', wide: true },
      { name: 'timezone', label: 'Time zone it was in', placeholder: 'e.g. America/New_York', wide: true },
      { name: 'note', label: 'Why (optional)', wide: true }] });
  $('#tl-dlg .tl-acts').prepend(btn('Leave it out…', () => openLeaveOut(a)));
  if (fixedNow) {
    const undo = h('button', { type: 'button', className: 'btn', textContent: 'Take back the correction' });
    undo.addEventListener('click', () => tlDialog({ title: `Take back the correction to ${a.name || a.uid}`, intro: 'The source’s values stand again. The analysis runs again when you apply.', op: 'activities.uncorrect', extra: { activity: a.uid }, auto: true }));
    $('#tl-dlg .tl-acts').prepend(undo);
  }
}
function openAddDone() {
  tlDialog({ title: 'Add a session you did', intro: 'For a session no device recorded, such as strength without your watch. Its load comes from the RPE (or the TSS) you give; it then counts in the analysis and matches your plan. It can be removed again.', op: 'activities.add', prep: loadPrep, fields: [
    { name: 'date', label: 'Day', type: 'date', value: isoDay(TODAY_MS), required: true },
    { name: 'time', label: 'Started', type: 'time', value: '18:00' },
    { name: 'sport', label: 'Sport', type: 'select', value: 'strength', options: sportOptions().slice(1) },
    { name: 'minutes', label: 'Minutes', type: 'number', min: '1', required: true, placeholder: '45' },
    { name: 'rpe', label: 'How hard, RPE 0–10', type: 'number', min: '0', step: '0.5', placeholder: '7' },
    { name: 'tss', label: 'Or its TSS', type: 'number', min: '0' },
    { name: 'name', label: 'Name (optional)', placeholder: 'e.g. Strength: RDL + split squat', wide: true },
    { name: 'note', label: 'Note (optional)', wide: true }] });
}
function openRemoveEvent(e) {
  tlDialog({ title: `Remove ${e.name}`, intro: 'Deletes the event and its links to activities. Analysis runs already written keep what they said. The analysis runs again when you apply.', op: 'events.remove', extra: { id: e.id }, auto: true });
}
async function openStrength() {
  const res = await tlCall('info/strength', {});
  if (!res.ok) return tlDialog({ title: 'Record strength maxes', intro: res.error, op: 'strength.set' });
  const ex = res.result.exercises;
  tlDialog({ title: 'Record strength maxes', intro: 'Your one-rep max in kg, or a recent set as reps x kg (8x80) to estimate it. Plans show kilograms beside % of max when they are next built. Leave the rest blank.', op: 'strength.set',
    prep: (b) => ({ from: b.from, maxes: Object.fromEntries(ex.filter((x) => b['m_' + x.id]).map((x) => [x.id, /^\d+(\.\d+)?$/.test(b['m_' + x.id]) ? Number(b['m_' + x.id]) : b['m_' + x.id]])) }),
    fields: [{ name: 'from', label: 'From', type: 'date', value: isoDay(TODAY_MS), required: true },
      ...ex.map((x) => ({ name: 'm_' + x.id, label: `${x.name} (${x.equipment})`, placeholder: x.max ? `now ${x.max} kg` : 'kg or 8x80' }))] });
}
async function openSettings() {
  const res = await tlCall('info/plan-settings', {});
  const r = res.ok ? res.result : null;
  if (!r || !r.generated) return tlDialog({ title: 'Plan settings', intro: r && r.folder ? `${r.folder} was written by hand, so it has no settings: edit, add, move or skip its sessions instead.` : (r ? 'No plan in force: make one first.' : res.error), op: 'plan.settings' });
  const st = r.settings, wh = st.weekly_hours || {}, sg = st.strength === false || st.strength == null ? null : st.strength;
  tlDialog({ title: `Plan settings · ${r.folder}`, intro: 'The plan is rebuilt from today with these; what is before today stays as planned. Preview it week by week first.', op: 'plan.settings',
    prep: (b) => {
      const v = {};
      if (+b.hours_max !== wh.max || (b.hours_min ? +b.hours_min : undefined) !== wh.min) v.weekly_hours = { min: b.hours_min ? +b.hours_min : null, max: +b.hours_max };
      for (const k of ['approach', 'long_day']) if (b[k] && b[k] !== (st[k] || (k === 'approach' ? 'balanced' : 'Sat'))) v[k] = b[k];
      if (b.max_key !== '' && +b.max_key !== st.max_key_sessions) v.max_key_sessions = +b.max_key;
      if ((b.run_minimum === 'true') !== (st.run_minimum !== false)) v.run_minimum = b.run_minimum === 'true';
      const sessions = b.strength === 'off' ? null : b.strength === 'auto' ? 'auto' : +b.strength;
      const cur = sg ? `${sg.sessions ?? 'auto'}|${sg.equipment || 'dumbbells'}` : 'off';
      const now = sessions === null ? 'off' : `${sessions}|${b.equipment}`;
      if (now !== cur) v.strength = sessions === null ? false : { sessions, equipment: b.equipment };
      return v;
    },
    fields: [
      { name: 'hours_min', label: 'Hours a week, least', type: 'number', value: wh.min ?? '' },
      { name: 'hours_max', label: 'Hours a week, most', type: 'number', value: wh.max ?? '', required: true },
      { name: 'approach', label: 'How fast load may rise', type: 'select', value: st.approach || 'balanced', options: [['conservative', 'Conservative'], ['moderate', 'Moderate'], ['balanced', 'Balanced'], ['demanding', 'Demanding'], ['aggressive', 'Aggressive']] },
      { name: 'long_day', label: 'Long session on', type: 'select', value: st.long_day || 'Sat', options: ['Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat', 'Sun'].map((d) => [d, d]) },
      { name: 'max_key', label: 'Hard sessions a week, most', type: 'number', min: '0', value: st.max_key_sessions ?? '' },
      { name: 'run_minimum', label: 'Minimum of easy running', type: 'select', value: st.run_minimum === false ? 'false' : 'true', options: [['true', 'yes'], ['false', 'no']] },
      { name: 'strength', label: 'Strength sessions a week', type: 'select', value: sg ? String(sg.sessions ?? 'auto') : 'off', options: [['auto', 'Auto (2, then 1)'], ['1', '1'], ['2', '2'], ['off', 'None']] },
      { name: 'equipment', label: 'Strength equipment', type: 'select', value: (sg && sg.equipment) || 'dumbbells', options: [['bodyweight', 'Bodyweight'], ['dumbbells', 'Dumbbells'], ['gym', 'Gym']] }] });
}
// one week of a generated plan (ADR 0066): its hours and whether it is an easy one, kept by every rebuild
function weekWord(own) {
  if (!own) return '';
  return 'set by you: ' + [own.hours != null ? `${+own.hours.toFixed(2)} h` : null, own.easy === true ? 'easy week' : own.easy === false ? 'not a recovery week' : null].filter(Boolean).join(', ');
}
function openWeek(mon, { own = null, hours = null } = {}) {
  const was = own || {};
  tlDialog({ title: `Week of ${fmtD(mon, { day: 'numeric', month: 'long' })}`, intro: `${hours != null ? `${fmtN(hours, 1)} h planned now. ` : ''}The plan is rebuilt from today with this, and later rebuilds keep it. To put the week back, leave the hours blank and choose “As the plan has it”: sessions you skipped in it come back too.`, op: 'plan.week',
    prep: (b) => {
      const v = { hours: b.hours === '' ? null : +b.hours, easy: b.kind === '' ? null : b.kind === 'easy' };
      return { weeks: { [isoDay(mon)]: v.hours == null && v.easy == null ? null : v } };
    },
    fields: [{ name: 'hours', label: 'Hours that week', type: 'number', min: '0', step: '0.25', value: was.hours ?? '', placeholder: 'as the plan has it' },
      { name: 'kind', label: 'Kind of week', type: 'select', value: was.easy == null ? '' : was.easy ? 'easy' : 'normal', options: [['', 'As the plan has it'], ['easy', 'Easy week'], ['normal', 'Normal week']], hint: 'easy: one hard session at most, less strength' }] });
}
async function openAvailability() {
  const res = await tlCall('info/plan-settings', {});
  const r = res.ok ? res.result : null;
  if (!r || !r.generated) return tlDialog({ title: 'Training availability', intro: r && r.folder ? `${r.folder} was written by hand: availability is for a generated plan.` : (r ? 'No plan in force: make one first.' : res.error), op: 'plan.availability' });
  const days = ['Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat', 'Sun'];
  const cur = Object.fromEntries((r.availability || []).map((a) => [a.day_or_date, a]));
  tlDialog({ title: 'Training availability', intro: 'The most hours you have each day (0 for a day off; blank for no limit). Add one date that differs. The plan is rebuilt from today; what is before today stays.', op: 'plan.availability',
    prep: (b) => {
      const out = {};
      for (const d of days) { const was = cur[d] ? cur[d].max_h : ''; if (b['d_' + d] !== String(was ?? '')) out[d] = b['d_' + d] === '' ? null : { max_h: +b['d_' + d], sport: cur[d]?.sport || '', slots: cur[d]?.slots || '' }; }
      if (b.on_date) out[b.on_date] = b.date_h === '' ? null : { max_h: +b.date_h };
      return { days: out };
    },
    fields: [...days.map((d) => ({ name: 'd_' + d, label: d, type: 'number', min: '0', step: '0.25', value: cur[d] ? cur[d].max_h : '', placeholder: 'no limit' })),
      { name: 'on_date', label: 'A date', type: 'date', min: isoDay(TODAY_MS) }, { name: 'date_h', label: 'Hours that day (blank: as usual)', type: 'number', min: '0', step: '0.25' }] });
}
// Changes proposed elsewhere (an assistant, the terminal) and waiting for a yes: each is applied or dropped here.
async function openPending() {
  const dlg = $('#tl-dlg'), status = h('span', { className: 'status' }), out = h('div', { className: 'tl-out' });
  const close = h('button', { type: 'button', className: 'btn', textContent: 'Close' });
  close.addEventListener('click', () => dlg.close());
  out.setAttribute('aria-live', 'polite');
  const err = (r) => h('div', { className: 'err', textContent: r.error });
  const load = async (note) => {
    const res = await tlCall('pending', {}), list = res.ok ? res.result.pending : [];
    out.replaceChildren(...(note ? [note] : []), ...(!res.ok ? [err(res)] : list.length ? list.map(card) : [h('p', { className: 'muted', textContent: 'Nothing is waiting.' })]));
  };
  const card = (c) => {
    const yes = h('button', { type: 'button', className: 'btn primary', textContent: 'Apply' }), no = h('button', { type: 'button', className: 'btn', textContent: 'Discard' });
    const settle = (what) => async () => {
      out.querySelectorAll('button').forEach((b) => { b.disabled = true; }); close.disabled = true;
      status.textContent = 'Discarding…';
      const res = await (what === 'apply' ? tlApply('pending/apply', { id: c.id }, status) : tlCall('pending/discard', { id: c.id }));
      if (what === 'apply' && res.ok && res.result.follow_up_error) { tlSaved(res.result, out, status, dlg); return; }
      if (what === 'apply' && res.ok && res.result.applied) { status.textContent = 'Done. Reloading…'; reloadHere(); return; }
      status.textContent = ''; close.disabled = false;
      await load(!res.ok ? err(res) : what === 'apply' ? h('div', { className: 'err', textContent: 'Your data changed since this was proposed, so nothing was written. Check the new preview.' }) : null);
    };
    yes.addEventListener('click', settle('apply')); no.addEventListener('click', settle('discard'));
    return h('section', {}, h('div', { className: 'muted', textContent: `Proposed by ${c.via === 'assistant' ? 'an AI assistant' : c.via === 'web' ? 'this dashboard' : 'the terminal'}, ${c.proposed.replace('T', ' ')}` }),
      ...tlResult(c), h('div', { className: 'tl-acts' }, no, yes));
  };
  dlg.replaceChildren(h('h2', { id: 'tl-dlg-title', textContent: 'Waiting for your yes' }), h('p', { className: 'intro', textContent: 'Changes an assistant or the terminal proposed. Nothing is written until you apply it; each lapses after 36 hours.' }),
    out, h('div', { className: 'tl-acts' }, status, close));
  dlg.showModal(); await load();
}
function openUndo() {
  tlDialog({ title: 'Undo the last plan change', intro: 'Puts back the plan as it was before its last change. The current version is kept, so this can be undone too.', op: 'plan.undo', auto: true });
}
// Any change to your own files, not only the plan's (ADR 0071): the last one, or one picked from the list.
async function openUndoChange() {
  const res = await tlCall('info/undo', {}), can = (res.ok ? res.result.changes : []).filter((c) => !c.undone);
  const cut = (s) => (s.length > 90 ? s.slice(0, 89) + '…' : s);
  tlDialog({ title: 'Undo a change', intro: can.length ? 'Puts your files back exactly as they were before it. Undoing is a change too, so it can be undone. An import, a refresh or an extract left out is not in this list.' : 'Nothing to undo yet: changes are kept from this version on.', op: 'changes.undo', auto: can.length > 0, follow: true, fields: can.length ? [
    { name: 'change', label: 'Which', type: 'select', wide: true, value: '', options: [['', 'The last change'], ...can.map((c) => [c.id, `${c.at.slice(0, 16).replace('T', ' ')}  ${c.undo_of ? 'Undo: ' : ''}${cut(c.summary)}`])] }] : [] });
}
function openMove(ms, slot, to) {
  tlDialog({ title: 'Move a session', intro: `From ${fmtD(ms, { weekday: 'long', day: 'numeric', month: 'long' })}.`, op: 'plan.move', extra: { date: isoDay(ms), slot }, auto: to != null, fields: [
    { name: 'to_date', label: 'To', type: 'date', value: to != null ? isoDay(to) : '', min: isoDay(TODAY_MS), required: true },
    { name: 'note', label: 'Why (optional)', placeholder: 'e.g. work trip' }] });
}
function openSkip(ms, slot) {
  tlDialog({ title: 'Skip a session', intro: `${fmtD(ms, { weekday: 'long', day: 'numeric', month: 'long' })}. Missed load isn’t made up, and a rebuild keeps it out.`, op: 'plan.skip', extra: { date: isoDay(ms), slot }, auto: true, fields: [
    { name: 'note', label: 'Why (optional)', placeholder: 'e.g. tired' }] });
}
// A session's actions behind one ⋯ button: a menu in the top layer, so no card or full screen clips it. Arrows, Home
// and End move in it; Esc, Tab, a click elsewhere or a scroll closes it.
let sessMenu = null;
function closeSessMenu(focus) {
  if (!sessMenu) return;
  const { el, btn } = sessMenu; sessMenu = null;
  btn.setAttribute('aria-expanded', 'false'); el.remove();
  if (focus) btn.focus();
}
function openSessMenu(btn, label, items) {
  closeSessMenu();
  const el = h('div', { className: 'sess-menu' }, ...items.map(([text, cls, run]) => {
    const b = h('button', { type: 'button', className: cls, textContent: text, tabIndex: -1 });
    b.setAttribute('role', 'menuitem');
    b.addEventListener('click', (ev) => { ev.stopPropagation(); closeSessMenu(true); run(); });
    return b;
  }));
  el.setAttribute('role', 'menu'); el.setAttribute('aria-label', label); el.setAttribute('popover', 'manual');
  el.addEventListener('keydown', (ev) => {
    const all = [...el.children], at = all.indexOf(document.activeElement), n = all.length;
    const to = { ArrowDown: (at + 1) % n, ArrowUp: (at - 1 + n) % n, Home: 0, End: n - 1 }[ev.key];
    if (to != null) { ev.preventDefault(); all[to].focus(); }
    else if (ev.key === 'Escape') { ev.preventDefault(); ev.stopPropagation(); closeSessMenu(true); }
    else if (ev.key === 'Tab') closeSessMenu(true);
  });
  (btn.closest('.cal-sec') || document.body).append(el);
  if (el.showPopover) el.showPopover();
  const r = btn.getBoundingClientRect(), w = el.offsetWidth, tall = el.offsetHeight;
  el.style.left = `${Math.max(8, Math.min(r.right - w, innerWidth - w - 8))}px`;
  el.style.top = `${r.bottom + 4 + tall > innerHeight - 8 ? Math.max(8, r.top - tall - 4) : r.bottom + 4}px`;
  sessMenu = { el, btn }; btn.setAttribute('aria-expanded', 'true');
  el.firstChild.focus({ preventScroll: true });
}
document.addEventListener('pointerdown', (ev) => { if (sessMenu && !sessMenu.el.contains(ev.target) && !sessMenu.btn.contains(ev.target)) closeSessMenu(); });
addEventListener('scroll', () => closeSessMenu(), true);
addEventListener('resize', () => closeSessMenu());
function sessTools(s, ms) {
  const label = `Actions for ${s.session}`, slot = s.slot ?? null;
  const b = h('button', { type: 'button', className: 'sess-more', textContent: '⋯', title: 'Edit, move or skip' });
  b.setAttribute('aria-label', label); b.setAttribute('aria-haspopup', 'menu'); b.setAttribute('aria-expanded', 'false');
  b.addEventListener('click', (ev) => {
    ev.stopPropagation();
    if (sessMenu && sessMenu.btn === b) { closeSessMenu(true); return; }
    openSessMenu(b, label, [['Edit', '', () => openEditSession(s, ms)], ['Move to another day', '', () => openMove(ms, slot)],
      ['Skip session', 'danger', () => openSkip(ms, slot)]]);
  });
  return b;
}
// Each change sits beside what it changes; the Tools page lists them all. Only under tl serve.
function act(label, title, open) {
  const b = h('button', { type: 'button', className: 'btn sec-btn', textContent: label, title });
  b.dataset.act = label; b.addEventListener('click', () => open());
  return b;
}
async function showPending() {   // a notice when an assistant has proposed something
  const res = await tlCall('pending', {}), n = res.ok ? res.result.pending.length : 0, b = $('#tl-pending');
  b.hidden = !n;
  b.textContent = `${n} change${n === 1 ? '' : 's'} waiting for your yes`;
}
if (LIVE) {
  showRefresh();
  $('#cx-acts').append(act('Import files', 'An export from another platform, or activity files', openImport));
  $('#ev-acts').append(act('+ Add event', 'A race, test, trip or illness', openEventForm));
  $('#act-acts').append(act('+ Add a session you did', 'One no device recorded', openAddDone));
  $('#cal-acts').append(act('+ Add session', 'Put a session into the plan', openAddSession), act('Adapt', 'To what you did and readiness', openAdapt),
    act('Undo', 'The last move, skip, edit or adapt', openUndo));
  $('#tl-pending').addEventListener('click', openPending);
  showPending();
}
