// ---------------- tl serve (ADR 0028): forms and buttons that change events, thresholds and the plan. Only when the
// page is served by tl serve (window.TL holds its token); the dashboard.html file stays read-only.
const LIVE = !!(window.TL && window.TL.token);
const TODAY_MS = (() => { const d = new Date(); return Date.UTC(d.getFullYear(), d.getMonth(), d.getDate()); })();
const isoDay = (ms) => new Date(ms).toISOString().slice(0, 10);
const EV_TYPES = ['race', 'test', 'travel', 'holiday', 'camp', 'block', 'illness', 'injury', 'medical', 'other'];
async function tlCall(op, body) {
  try {
    const r = await fetch('/api/' + op, { method: 'POST', headers: { 'Content-Type': 'application/json', 'X-TL-Token': window.TL.token }, body: JSON.stringify(body) });
    return await r.json();
  } catch (e) { return { ok: false, error: 'tl serve is not answering: is it still running? If you were applying a change, tl changes shows whether it was saved.' }; }
}
function tlField(f) {
  if (f.type === 'hidden') return h('input', { type: 'hidden', name: f.name, value: f.value ?? '' });
  if (f.type === 'checks') return h('label', { className: 'wide' }, f.label, h('div', { className: 'checks' }, ...f.options.map(([v, lab]) =>
    h('label', {}, h('input', { type: 'checkbox', name: f.name, value: v, checked: (f.value || []).includes(v) }), ' ' + lab))));
  const el = f.type === 'select'
    ? h('select', { name: f.name }, ...f.options.map(([v, lab]) => h('option', { value: v, textContent: lab, selected: String(f.value ?? '') === v })))
    : h('input', { type: f.type || 'text', name: f.name, value: f.value ?? '', placeholder: f.placeholder || '', step: f.step || 'any', min: f.min || '' });
  if (f.required) el.required = true;
  return h('label', { className: f.wide ? 'wide' : '' }, f.label, el, f.hint ? h('span', { className: 'hint', textContent: f.hint }) : '');
}
function tlCollect(form) {
  const out = {};
  for (const el of form.elements) {
    if (!el.name) continue;
    if (el.type === 'checkbox') { (out[el.name] = out[el.name] || []); if (el.checked) out[el.name].push(el.value); }
    else out[el.name] = el.value.trim();
  }
  return out;
}
// Written, but the analysis after it failed: say both, and offer no second Apply.
function tlSaved(r, out, status, dlg) {
  const ok = h('button', { type: 'button', className: 'btn primary', textContent: 'Close' });
  ok.addEventListener('click', () => location.reload());
  dlg.oncancel = null; status.textContent = '';
  out.replaceChildren(h('div', { className: 'sum', textContent: r.summary }), h('div', { className: 'err', textContent: r.warnings[0] }));
  status.parentElement.replaceChildren(status, ok);
}
function tlResult(r) {
  const box = [h('div', { className: 'sum', textContent: r.summary })];
  if (r.warnings.length) box.push(h('ul', {}, ...r.warnings.map((w) => h('li', { className: 'warn', textContent: w }))));
  if (r.op === 'plan.new' && r.weeks) {
    box.push(h('div', { className: 'muted', textContent: 'Phases: ' + r.phases.map((x) => `${x.phase} wk ${x.weeks[0]}–${x.weeks[1]}`).join(', ') }));
    box.push(h('div', { className: 'scroll' }, h('table', {}, h('thead', {}, h('tr', {}, ...['Wk', 'Starts', 'Phase', 'h', 'TSS'].map((c) => h('th', { textContent: c })))),
      h('tbody', {}, ...r.weeks.map((w) => h('tr', {}, ...[w.week, fmtD(t(w.start), { day: 'numeric', month: 'short' }), w.phase + (w.recovery ? ' (recovery)' : ''), fmtN(w.hours, 1), fmtN(w.tss)].map((c) => h('td', { textContent: c }))))))));
  } else if ((r.op === 'plan.settings' || r.op === 'plan.availability') && r.weeks) {
    const ch = r.weeks.filter((w) => w.hours !== w.hours_before || w.tss !== w.tss_before);
    if (ch.length) box.push(h('div', { className: 'scroll' }, h('table', {}, h('thead', {}, h('tr', {}, ...['Wk', 'Starts', 'h before', 'h after', 'TSS before', 'TSS after'].map((c) => h('th', { textContent: c })))),
      h('tbody', {}, ...ch.map((w) => h('tr', {}, ...[w.week, fmtD(t(w.start), { day: 'numeric', month: 'short' }), fmtN(w.hours_before, 1), fmtN(w.hours, 1), fmtN(w.tss_before), fmtN(w.tss)].map((c) => h('td', { textContent: c }))))))));
  } else if (r.op === 'strength.set' && r.changes[0]) {
    box.push(h('ul', {}, ...Object.entries(r.changes[0].after || {}).filter(([k]) => k !== 'from').map(([k, v]) => h('li', { textContent: `${k}: ${v ?? 'removed'}` }))));
  } else if (r.op.startsWith('plan.')) {
    const val = (v) => v == null ? '(none)' : typeof v === 'object' ? JSON.stringify(v) : String(v);
    box.push(h('ul', {}, ...r.changes.map((c) => h('li', { textContent: c.what   // the plan's settings or availability
      ? `${c.what}: ` + Object.keys(c.after).map((k) => `${k} ${val(c.before[k])} → ${val(c.after[k])}`).join(', ') :
      `${fmtD(t(c.before?.date || c.after?.date || c.date), { weekday: 'short', day: 'numeric', month: 'short' })}: ${c.before ? c.before.session : '+ ' + (c.after?.session || '')}`
      + (c.after && c.before && c.after.date !== c.before.date ? ` → ${fmtD(t(c.after.date), { weekday: 'short', day: 'numeric', month: 'short' })}` : c.after && c.before && c.after.session !== c.before.session ? ` → ${c.after.session}` : !c.after ? ' → skipped'
        : c.before && (c.after.hours !== c.before.hours || c.after.planned_tss !== c.before.planned_tss || c.after.sport !== c.before.sport) ? ` → ${c.after.sport}, ${fmtN(c.after.hours, 2)} h, ${fmtN(c.after.planned_tss)} TSS` : '')
      + (c.reason ? `. ${c.reason}` : '') }))));
  } else if (r.op.startsWith('fit.') && r.changes[0]) {   // a FIT file an assistant proposed to change: what it reads, and writes beside it in fit/
    const c = r.changes[0];
    box.push(h('ul', {}, ...(c.edits || []).map((e) => h('li', { textContent: e })),
      h('li', { className: 'muted', textContent: `Reads ${c.read.map((x) => x.file).join(', ')} in the fit folder; writes ${c.wrote} beside it. The original is kept.` })));
  } else if (r.op === 'events.edit' && r.changes[0]) {
    box.push(h('ul', {}, ...Object.entries(r.changes[0].fields).map(([k, v]) => h('li', { textContent: `${k}: ${v.before ?? '(blank)'} → ${v.after ?? '(blank)'}` }))));
  }
  return box;
}
// One dialog for every change: fill in, Preview (nothing written), then Apply (written; the page reloads).
function tlDialog({ title, intro, fields = [], op, extra = {}, auto = false, prep = null }) {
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
    if (asked !== edits) { out.replaceChildren(); status.textContent = 'You changed something: preview it again.'; return; }
    show(res); status.textContent = '';
  };
  preview.addEventListener('click', run);
  form.addEventListener('input', () => { edits++; apply.hidden = true; });
  form.addEventListener('submit', (ev) => { ev.preventDefault(); run(); });   // Enter previews; it used to close the dialog
  dlg.oncancel = (ev) => { if (applying) ev.preventDefault(); };   // Esc waits for the answer, as Cancel does
  cancel.addEventListener('click', () => dlg.close());
  apply.addEventListener('click', async () => {
    apply.disabled = preview.disabled = cancel.disabled = applying = true;
    status.textContent = 'Applying… (a new analysis can take a minute)';
    const res = await tlCall(op, { ...body, apply: true, expect });
    if (res.ok && res.result.follow_up_error) { tlSaved(res.result, out, status, dlg); return; }
    if (res.ok && res.result.applied) { status.textContent = 'Done. Reloading…'; location.reload(); return; }
    show(res); status.textContent = ''; apply.disabled = preview.disabled = cancel.disabled = applying = false;
  });
  dlg.replaceChildren(h('h2', { id: 'tl-dlg-title', textContent: title }), intro ? h('p', { className: 'intro', textContent: intro }) : '',
    form, out, h('div', { className: 'tl-acts' }, status, cancel, preview, apply));
  dlg.showModal();
  if (auto) run(); else (form.querySelector('input:not([type=hidden]),select') || preview).focus();
}
const sportOpts = [['', '–'], ['bike', 'Cycling'], ['run', 'Running'], ['swim', 'Swimming'], ['multi', 'Multisport'], ['other', 'Other']];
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
    { name: 'limits', label: 'Limits', value: e.limits || '', hint: 'Trips and illness: only:run, no:bike, cap:z2, max_h:1, cleared:2027-02-01' },
    { name: 'notes', label: 'Notes', value: e.notes || '', wide: true },
  ];
}
async function openEventForm(shown) {
  if (!shown) return tlDialog({ title: 'Add an event', intro: 'A race, test, trip, illness or injury. The analysis runs again when you apply.', fields: eventFields(), op: 'events.add' });
  // the event as events.csv has it now: the page's copy has no limits or expected hours, and may be older than the file
  const res = await tlCall('info/events', {}), e = res.ok ? res.result.events.find((x) => x.id === shown.id) : null;
  if (!e) return tlDialog({ title: `Edit ${shown.name}`, intro: !res.ok ? res.error : res.result.problems[0] || 'It isn’t in events.csv now. Either it comes from config.json, or the file has changed since this page was made (tl analyse updates it).', op: 'events.edit', extra: { id: shown.id } });
  let was = null;
  const prep = (b) => {   // send only what you changed, so nothing else can be lost. A one-day event's end follows its start
    const out = { id: e.id };
    for (const [k, v] of Object.entries(b)) if (k !== 'id' && v !== was[k]) out[k] = v;
    if ('start' in out && !b.end) out.end = '';
    return out;
  };
  tlDialog({ title: `Edit ${e.name}`, intro: 'Its id stays the same. The analysis runs again when you apply.', op: 'events.edit', extra: { id: e.id }, prep,
    fields: [...eventFields(e), { name: 'target', label: 'Target', value: e.target || '' }, { name: 'result', label: 'Result', value: e.result || '' },
      { name: 'status', label: 'Status', type: 'select', value: e.status || '', options: [['', '–'], ['finished', 'finished'], ['dnf', 'DNF'], ['dns', 'DNS']] }] });
  was = tlCollect($('#tl-dlg form'));
}
function openThresholds() {
  const th = DATA.thresholds || {};
  tlDialog({ title: 'Record a threshold', intro: 'After a test or a race. Sessions from that date are rescored when you apply.', op: 'thresholds.set', fields: [
    { name: 'from', label: 'From', type: 'date', value: isoDay(TODAY_MS), required: true },
    { name: 'ftp_w', label: 'FTP, W', type: 'number', placeholder: th.ftp_w ? `now ${th.ftp_w}` : '' },
    { name: 'lthr', label: 'Threshold HR (LTHR), bpm', type: 'number', placeholder: th.lthr ? `now ${th.lthr}` : '' },
    { name: 'run_threshold_pace', label: 'Run threshold pace, min:sec /km', placeholder: th.run_threshold_pace ? `now ${U.runPace(th.run_threshold_pace)}` : '4:20' },
    { name: 'run_ftp_w', label: 'Run FTP, W', type: 'number', placeholder: th.run_ftp_w ? `now ${th.run_ftp_w}` : '' },
    { name: 'resting_hr', label: 'Resting HR, bpm', type: 'number', placeholder: th.resting_hr ? `now ${th.resting_hr}` : '' }] });
}
function openNewPlan() {
  const races = cal.filter((e) => e.type === 'race' && e.t > TODAY_MS && e.status !== 'dns' && !e.legacy).sort((a, b) => (a.priority || 'Z').localeCompare(b.priority || 'Z') || a.t - b.t);
  if (!races.length) return tlDialog({ title: 'Make a plan', intro: 'A plan is built for a race: add it first (type race, priority A).', fields: eventFields({ type: 'race', priority: 'A' }), op: 'events.add' });
  const nextMon = TODAY_MS + ((8 - new Date(TODAY_MS).getUTCDay()) % 7) * DAY;
  tlDialog({ title: 'Make a plan', intro: 'Laid out back from the race: phases, weekly hours, a long session and time in each zone, then the sessions. Preview it before it is written.', op: 'plan.new', fields: [
    { name: 'event_id', label: 'For', type: 'select', wide: true, value: races[0].id, options: races.map((e) => [e.id, `${e.name} · ${fmtD(e.t, { day: 'numeric', month: 'short', year: 'numeric' })}${e.priority ? ' · ' + e.priority : ''}`]) },
    { name: 'hours_min', label: 'Hours a week, least', type: 'number', value: 6 },
    { name: 'hours_max', label: 'Hours a week, most', type: 'number', value: 10, required: true },
    { name: 'approach', label: 'How fast load may rise', type: 'select', value: 'balanced', options: [['conservative', 'Conservative'], ['moderate', 'Moderate'], ['balanced', 'Balanced'], ['demanding', 'Demanding'], ['aggressive', 'Aggressive']] },
    { name: 'long_day', label: 'Long session on', type: 'select', value: 'Sat', options: ['Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat', 'Sun'].map((d) => [d, d]) },
    { name: 'start', label: 'Starts (a Monday)', type: 'date', value: isoDay(nextMon) },
    { name: 'sports', label: 'Sports', type: 'checks', value: [], options: [['bike', 'Cycling'], ['run', 'Running'], ['swim', 'Swimming']] }] });
}
function openAdapt() {
  tlDialog({ title: 'Adapt the plan to what you did', intro: 'Compares the plan with your activities and today’s readiness. It never adds load; the previous version is kept.', op: 'plan.adapt', auto: true });
}
const STAGES = [['max', 'Heavy (4–6 reps)'], ['adapt', 'Adaptation (10–12 reps)'], ['power', 'Power'], ['maintain', 'Maintenance']];
const KEY_OPTS = [['', 'as it is'], ['true', 'yes'], ['false', 'no']];
function sessionPrep(b) {
  if (b.key === '') delete b.key; else b.key = b.key === 'true';
  if (!b.exercises) { delete b.exercises; delete b.stage; } else delete b.sport;   // a strength session is sport other
  return b;
}
function openAddSession(ms) {
  tlDialog({ title: 'Add a session', intro: 'Goes after any session the day has. Without a planned TSS it gets an easy session’s load. For a strength session give exercise ids instead (e.g. single_leg_rdl, bulgarian_split_squat).', op: 'plan.add', prep: sessionPrep, fields: [
    { name: 'date', label: 'Day', type: 'date', value: isoDay(ms ?? TODAY_MS), min: isoDay(TODAY_MS), required: true },
    { name: 'sport', label: 'Sport', type: 'select', value: 'run', options: [['bike', 'Cycling'], ['run', 'Running'], ['swim', 'Swimming'], ['other', 'Other']] },
    { name: 'session', label: 'Session', placeholder: 'e.g. Easy run 40 min', wide: true },
    { name: 'hours', label: 'Hours', type: 'number', step: '0.05', placeholder: '0.75' },
    { name: 'planned_tss', label: 'Planned TSS (optional)', type: 'number' },
    { name: 'key', label: 'Key session', type: 'select', value: '', options: [['', 'no'], ['true', 'yes']] },
    { name: 'exercises', label: 'Or strength: exercise ids', placeholder: 'single_leg_rdl, bulgarian_split_squat', wide: true },
    { name: 'stage', label: 'Strength stage', type: 'select', value: 'max', options: STAGES },
    { name: 'note', label: 'Why (optional)', wide: true }] });
}
function openEditSession(s, ms) {
  tlDialog({ title: 'Edit a session', intro: `${fmtD(ms, { weekday: 'long', day: 'numeric', month: 'long' })}: ${s.session}. Change only what you fill in; it stays on its day. A new name, sport or time takes out its written workout.`, op: 'plan.edit', extra: { date: isoDay(ms), slot: s.slot ?? null }, prep: sessionPrep, fields: [
    { name: 'session', label: 'Session', placeholder: s.session, wide: true },
    { name: 'sport', label: 'Sport', type: 'select', value: '', options: [['', 'as it is'], ['bike', 'Cycling'], ['run', 'Running'], ['swim', 'Swimming'], ['other', 'Other']] },
    { name: 'hours', label: 'Hours', type: 'number', step: '0.05', placeholder: s.hours != null ? `now ${fmtN(s.hours, 2)}` : '' },
    { name: 'planned_tss', label: 'Planned TSS', type: 'number', placeholder: s.planned_tss != null ? `now ${fmtN(s.planned_tss)}` : '' },
    { name: 'key', label: 'Key session', type: 'select', value: '', options: KEY_OPTS },
    { name: 'exercises', label: 'Or strength: exercise ids', placeholder: 'single_leg_rdl, bulgarian_split_squat', wide: true },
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
      { name: 'note', label: 'Why (optional)', wide: true }] });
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
      status.textContent = what === 'apply' ? 'Applying… (a new analysis can take a minute)' : 'Discarding…';
      const res = await tlCall('pending/' + what, { id: c.id });
      if (what === 'apply' && res.ok && res.result.follow_up_error) { tlSaved(res.result, out, status, dlg); return; }
      if (what === 'apply' && res.ok && res.result.applied) { status.textContent = 'Done. Reloading…'; location.reload(); return; }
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
function openMove(ms, slot, to) {
  tlDialog({ title: 'Move a session', intro: `From ${fmtD(ms, { weekday: 'long', day: 'numeric', month: 'long' })}.`, op: 'plan.move', extra: { date: isoDay(ms), slot }, auto: to != null, fields: [
    { name: 'to_date', label: 'To', type: 'date', value: to != null ? isoDay(to) : '', min: isoDay(TODAY_MS), required: true },
    { name: 'note', label: 'Why (optional)', placeholder: 'e.g. work trip' }] });
}
function openSkip(ms, slot) {
  tlDialog({ title: 'Skip a session', intro: `${fmtD(ms, { weekday: 'long', day: 'numeric', month: 'long' })}. Missed load isn’t made up.`, op: 'plan.skip', extra: { date: isoDay(ms), slot }, auto: true, fields: [
    { name: 'note', label: 'Why (optional)', placeholder: 'e.g. tired' }] });
}
function sessTools(s, ms) {
  const mv = h('button', { type: 'button', textContent: 'Move', title: 'Move this session to another day' });
  const sk = h('button', { type: 'button', textContent: 'Skip', title: 'Take this session out of the plan' });
  mv.addEventListener('click', (ev) => { ev.stopPropagation(); openMove(ms, s.slot ?? null); });
  const ed = h('button', { type: 'button', textContent: 'Edit', title: 'Change what this session is' });
  sk.addEventListener('click', (ev) => { ev.stopPropagation(); openSkip(ms, s.slot ?? null); });
  ed.addEventListener('click', (ev) => { ev.stopPropagation(); openEditSession(s, ms); });
  return h('div', { className: 'tl-tools' }, ed, mv, sk);
}
if (LIVE) {
  $('#tl-edit-wrap').hidden = false;
  const btn = $('#tl-edit'), menu = $('#tl-menu');
  const items = [['Waiting for your yes', 'changes an assistant proposed', openPending], ['Add an event', 'race, test, trip, illness', () => openEventForm()], ['Record a threshold', 'after a test or race', openThresholds],
    ['Record strength maxes', 'kg, or a set to estimate them', openStrength], ['Add a session', 'to the plan', () => openAddSession()],
    ['Add a session you did', 'that no device recorded', openAddDone],
    ['Adapt the plan', 'to what you did and readiness', openAdapt], ['Undo a plan change', 'the last move, skip, edit or adapt', openUndo],
    ['Plan settings', 'hours, long day, strength', openSettings], ['Training availability', 'hours you have each day', openAvailability],
    ['Make a new plan', 'for a race', openNewPlan], ['Work on a FIT file', 'fix, trim, add laps, convert', openFit]];
  menu.replaceChildren(...items.map(([lab, sub, fn]) => { const b = h('button', { type: 'button', role: 'menuitem' }, lab, h('small', { textContent: sub }));
    b.addEventListener('click', () => { close(); fn(); }); return b; }));
  const close = () => { menu.hidden = true; btn.setAttribute('aria-expanded', 'false'); };
  btn.addEventListener('click', () => { menu.classList.toggle('left', btn.getBoundingClientRect().left < innerWidth / 2); menu.hidden = !menu.hidden; btn.setAttribute('aria-expanded', String(!menu.hidden)); if (!menu.hidden) menu.querySelector('button').focus(); });
  document.addEventListener('click', (e) => { if (!e.target.closest('#tl-edit-wrap')) close(); });
  menu.addEventListener('keydown', (e) => { if (e.key === 'Escape') { close(); btn.focus(); } });
}
