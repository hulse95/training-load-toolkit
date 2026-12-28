// ---------------- fields of the change forms that write a code for you: an event's limits, and a strength session's exercises
const AWAY_TYPES = ['travel', 'holiday', 'camp', 'block', 'illness', 'injury', 'medical'];   // events.csv: LIMIT_TYPES
const ZONE_TYPES = ['race', ...AWAY_TYPES];   // events.csv: ZONE_TYPES
const LIMIT_SPORTS = [['bike', 'Cycling'], ['run', 'Running'], ['swim', 'Swimming']];
// 'only:run max_h:1' as the parts of the form; a token the form has no control for is kept in rest, as it is written
function readLimits(text) {
  const out = { only: [], no: [], cap: '', max_h: '', strength: '', equipment: '', cleared: '', rest: [] };
  for (const tok of String(text || '').toLowerCase().split(/[;\s]+/).filter(Boolean)) {
    const [k, v = ''] = tok.split(':');
    if (tok === 'no:strength' || tok === 'strength:none') out.strength = 'none';
    else if (tok === 'strength:bodyweight') out.strength = out.strength || 'bodyweight';
    else if ((k === 'only' || k === 'no') && LIMIT_SPORTS.some(([s]) => s === v)) out[k].push(v);
    else if (['cap', 'max_h', 'equipment', 'cleared'].includes(k)) out[k] = v;
    else out.rest.push(tok);
  }
  return out;
}
const writeLimits = (x) => [...x.only.map((s) => 'only:' + s), ...x.no.map((s) => 'no:' + s), x.cap && 'cap:' + x.cap, x.max_h && 'max_h:' + x.max_h,
  x.strength === 'none' ? 'no:strength' : x.strength && 'strength:' + x.strength, x.equipment && 'equipment:' + x.equipment, x.cleared && 'cleared:' + x.cleared, ...x.rest].filter(Boolean).join(' ');
// The controls have no names, so only the hidden field is sent. It is written again once one of them is used: until then it is the text as it was.
function limitsField(f) {
  const was = readLimits(f.value), out = h('input', { type: 'hidden', name: f.name, value: f.value || '' });
  const ticks = (k) => LIMIT_SPORTS.map(([v, lab]) => { const i = h('input', { type: 'checkbox', value: v, checked: was[k].includes(v) }); i.dataset.limit = k; return h('label', {}, i, ' ' + lab); });
  const group = (k, label, hint) => h('div', { className: 'wide', role: 'group', ariaLabel: label }, h('span', { textContent: label }), h('div', { className: 'checks' }, ...ticks(k)), h('span', { className: 'hint', textContent: hint }));
  const mark = (k, node) => { node.dataset.limit = k; return node; };
  const pick = (k, label, options) => h('label', {}, label, mark(k, h('select', {}, ...options.map(([v, lab]) => h('option', { value: v, textContent: lab, selected: v === was[k] })))));
  const box = h('fieldset', { className: 'wide tl-limits' }, h('legend', { textContent: 'What you can do on those days' }),
    group('only', 'Only', 'The plan’s other rides, runs and swims become shorter sessions of what you tick'), group('no', 'Not possible', 'The plan’s sessions of these are left out'),
    h('label', {}, 'Most hours a day', mark('max_h', h('input', { type: 'number', step: 'any', min: '0', value: was.max_h, placeholder: 'no limit' }))),
    pick('cap', 'Hardest zone', [['', 'any'], ...[1, 2, 3, 4, 5, 6].map((n) => ['z' + n, 'Zone ' + n])]),
    pick('strength', 'Strength', [['', 'as planned'], ['bodyweight', 'bodyweight only'], ['none', 'none']]),
    pick('equipment', 'Strength equipment there', [['', 'as usual'], ['bodyweight', 'none'], ['dumbbells', 'dumbbells'], ['gym', 'a gym']]),
    h('label', { className: 'wide' }, 'Cleared from (illness and injury)', mark('cleared', h('input', { type: 'date', value: was.cleared })), h('span', { className: 'hint', textContent: 'The limits hold until this day, also after the event ends' })), out);
  box.addEventListener('input', () => {
    const x = { ...was, only: [], no: [] };
    for (const i of box.querySelectorAll('[data-limit]')) { if (i.type !== 'checkbox') x[i.dataset.limit] = i.value.trim(); else if (i.checked) x[i.dataset.limit].push(i.value); }
    out.value = writeLimits(x);
  });
  return box;
}
// the time zones this browser knows, to pick from as you type
const zoneNames = () => { try { return Intl.supportedValuesOf('timeZone'); } catch { return []; } };
// Limits belong to a trip, illness or injury, and a time zone to those or a race: shown, and sent, for those types only.
function awayOnly(form) {
  const show = () => { for (const [n, types] of [['limits', AWAY_TYPES], ['timezone', ZONE_TYPES]]) form.elements[n].closest('.wide').hidden = !types.includes(form.elements.type.value);
    for (const n of RACE_FIELDS) form.elements[n].closest('label').hidden = form.elements.type.value !== 'race'; };
  form.elements.type.addEventListener('input', show);
  show();
}
const awayPrep = (b) => ({ ...Object.fromEntries(Object.entries(b).filter(([k]) => b.type === 'race' || !RACE_FIELDS.includes(k))), ...(AWAY_TYPES.includes(b.type) ? {} : { limits: '' }), ...(ZONE_TYPES.includes(b.type) ? {} : { timezone: '' }) });
// Exercises by name, in the order you pick them: the first two are the main lifts (plan/strength.custom). options: [{id, name, equipment}]
function exercisesField(f) {
  if (!f.options.length) return h('label', { className: 'wide' }, f.label, h('input', { type: 'text', name: f.name, placeholder: 'exercise ids: single_leg_rdl, bulgarian_split_squat' }));
  const ids = [], out = h('input', { type: 'hidden', name: f.name, value: '' }), list = h('ol', { className: 'tl-exercises' });
  const add = h('select', {}, h('option', { value: '', textContent: 'Add an exercise…' }), ...f.options.map((x) => h('option', { value: x.id, textContent: `${x.name} (${x.equipment})` })));
  const draw = () => {
    out.value = ids.join(',');
    for (const o of add.options) o.disabled = ids.includes(o.value);
    list.replaceChildren(...ids.map((id) => {
      const name = f.options.find((x) => x.id === id).name;
      return h('li', {}, name + ' ', h('button', { type: 'button', className: 'tl-ed', textContent: 'Remove', ariaLabel: `Remove ${name}`, onclick: () => {
        ids.splice(ids.indexOf(id), 1); draw(); add.focus(); list.dispatchEvent(new Event('input', { bubbles: true })); } }));
    }));
  };
  add.addEventListener('input', () => { if (add.value) ids.push(add.value); add.value = ''; draw(); });
  return h('div', { className: 'wide tl-pick' }, h('label', {}, f.label, add), list, h('span', { className: 'hint', textContent: 'In order: the first two are the main lifts. Sets and reps follow the stage.' }), out);
}
async function exerciseOptions() {
  const res = await tlCall('info/exercises', {});
  return (res.ok && res.result.exercises) || [];
}
// Which activities a race or test was (event_activities.csv, ADR 0014): those of its days and one either side, its own ticked
function openEventActivities(e) {
  const own = new Set((e.sessions || []).map((s) => s.uid)), ids = (a) => (a.source_ids || a.uid || '').split(' ');
  const near = LOG.filter((a) => t(a.start) >= e.t - DAY && t(a.start) <= e.t1 + DAY).sort((a, b) => a.start.localeCompare(b.start));
  const shown = near.map((a) => [ids(a).find((u) => own.has(u)) || ids(a)[0], `${fmtD(t(a.start), { weekday: 'short', day: 'numeric', month: 'short' })} ${a.start.slice(11, 16)} · ${a.name || sportName(a.group)} · ${durH(a.hours)}, ${fmtN(Number(a.tss) || 0)} TSS`]);
  for (const s of e.sessions || []) if (!shown.some(([u]) => u === s.uid)) shown.push([s.uid, s.name || s.uid]);   // one linked from another day
  tlDialog({ title: `Activities of ${e.name}`, op: 'events.activities', extra: { id: e.id }, prep: (b) => ({ ...b, uids: b.uids || [] }),
    intro: shown.length ? 'Tick what it was: its time, distance and TSS come from these. With none ticked, the analysis picks them itself.' : 'No activity on its dates, or the day before or after. Fetch new data first, or check its dates.',
    fields: shown.length ? [{ name: 'uids', label: 'Activities', type: 'checks', stack: true, value: [...own], options: shown }] : [] });
}
// a session its source tags as a race that no event covers: an event from it, or not a race after all
function suggestedRace(x) {
  const add = h('button', { type: 'button', className: 'tl-ed', textContent: 'Add as a race', title: `Add ${x.name || x.date} as a race` });
  add.addEventListener('click', () => openEventForm(null, { name: x.name, start: x.date, type: 'race', sport: x.sport, status: 'finished', distance_km: x.km || null }));
  const no = h('button', { type: 'button', className: 'tl-ed', textContent: 'Not a race', title: `${x.name || x.date} was not a race` });
  no.addEventListener('click', () => tlDialog({ title: `${x.name || x.date} was not a race`, intro: 'Corrects its race tag here; the source keeps its own. The analysis runs again when you apply.', op: 'activities.correct', extra: { activity: x.uid, race: false }, auto: true }));
  return [' ', add, ' ', no];
}
