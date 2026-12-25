// ---------------- past and recurring injuries (ADR 0087): a list, and a reminder beside a planned session that can set one off
const INJ = (DATA.injuries || {}).list || [], INJ_DAYS = 14;
const INJ_STATUS = { resolved: ['good', 'Resolved'], recurring: ['warning', 'Comes back at times'], managing: ['serious', 'Managing it'] };
const INJ_OFF = { run: 'any run', long_run: 'long runs (75 min or more)', hard_run: 'hard runs', long_ride: 'long rides (3 h or more)', hard_ride: 'hard rides', strength: 'strength sessions', swim: 'swims' };
const injName = (e) => { const s = `${e.side === 'both' ? 'both sides, ' : e.side ? e.side + ' ' : ''}${e.area}`; return s[0].toUpperCase() + s.slice(1); };
function injKinds(s) {   // what a planned session is, in the list's words
  const h0 = Number(s.hours) || 0, strength = s.sport === 'strength' || /^strength\b/i.test(s.session || ''), hard = !!(s.work || s.key);
  if (strength) return ['strength'];
  if (s.sport === 'run') return ['run', ...(h0 >= 1.25 ? ['long_run'] : []), ...(hard ? ['hard_run'] : [])];
  if (s.sport === 'bike') return [...(h0 >= 3 ? ['long_ride'] : []), ...(hard ? ['hard_ride'] : [])];
  return s.sport === 'swim' ? ['swim'] : [];
}
const injFor = (s) => { const kinds = injKinds(s); return INJ.filter((e) => e.sets_off.split(' ').some((k) => kinds.includes(k))); };
const injLine = (e) => `${injName(e)}${e.helps ? `: ${e.helps} helps` : ''}`;
function injToday(ms) {   // one line for the day's card, or none
  const on = [...new Set(plannedOn(ms).flatMap(injFor))];
  return on.length ? [h('p', { className: 'inj-note', textContent: `Keep in mind · ${on.map(injLine).join(' · ')}` })] : [];
}
function injDialog(e) {
  const v = e || {};
  tlDialog({ title: e ? `Edit ${injName(e)}` : 'Add an injury', intro: 'For your own reference: it never changes your plan. If something limits you now, add it as an event with limits instead.', op: e ? 'injuries.edit' : 'injuries.add', extra: e ? { id: e.id } : {}, fields: [
    { name: 'area', label: 'Where', value: v.area, required: true, placeholder: 'ankle' },
    { name: 'side', label: 'Side', type: 'select', value: v.side || '', options: [['', '–'], ['left', 'Left'], ['right', 'Right'], ['both', 'Both']] },
    { name: 'what', label: 'What it was', value: v.what, placeholder: 'sprain' }, { name: 'when', label: 'Roughly when', value: v.when, placeholder: '2019' },
    { name: 'status', label: 'Now', type: 'select', value: v.status || 'resolved', options: Object.entries(INJ_STATUS).map(([k, [, text]]) => [k, text]) },
    { name: 'helps', label: 'What helps', value: v.helps, placeholder: 'calf raises' },
    { name: 'sets_off', label: 'Remind me before', type: 'checks', value: (v.sets_off || '').split(' '), options: Object.entries(INJ_OFF) },
    { name: 'notes', label: 'Notes', value: v.notes, wide: true, hint: 'Anything a plan can’t show, such as steep descents.' }] });
}
function renderInjuries() {
  if ($('#sec-injuries').hidden) return;
  const btn = (text, go) => h('button', { type: 'button', className: 'btn small', textContent: text, onclick: go }), bad = (DATA.injuries || {}).problems || 0;
  $('#inj-acts').replaceChildren(...(LIVE && !bad ? [h('button', { type: 'button', className: 'btn', textContent: '+ Add injury', onclick: () => injDialog() })] : []));
  const rows = INJ.map((e) => h('div', { className: 'act' }, h('div', { className: 'act-head' }, statusBadge(...INJ_STATUS[e.status]), h('strong', { textContent: injName(e) })),
    h('div', { textContent: [e.what, e.when].filter(Boolean).join(' · ') }),
    e.sets_off ? h('div', { className: 'muted', textContent: `Remind before: ${e.sets_off.split(' ').map((k) => INJ_OFF[k]).join(', ')}` }) : null,
    e.helps ? h('div', { className: 'muted', textContent: `Helps: ${e.helps}` }) : null, e.notes ? h('div', { className: 'muted', textContent: e.notes }) : null,
    LIVE && !bad ? h('div', { className: 'inj-row' }, btn('Edit', () => injDialog(e)), btn('Remove', () => tlDialog({ title: `Remove ${injName(e)}`, intro: 'Takes it off the list. Undo can bring it back.', op: 'injuries.remove', extra: { id: e.id }, auto: true }))) : null));
  $('#inj-list').replaceChildren(...(bad ? [h('p', { className: 'muted', textContent: 'Some of injuries.csv can’t be read: tl injuries says which lines.' })] : []),
    ...(rows.length ? rows : bad ? [] : [h('p', { className: 'muted', textContent: 'Nothing listed.' })]));
  const soon = [...Array(INJ_DAYS)].flatMap((_, i) => plannedOn(TODAY_MS + i * DAY).map((s) => [TODAY_MS + i * DAY, s, injFor(s)])).filter(([, , on]) => on.length);
  $('#inj-soon').replaceChildren(...(soon.length ? [h('h3', { textContent: `Keep in mind, next ${INJ_DAYS} days` }), h('ul', {}, ...soon.map(([ms, s, on]) =>
    h('li', { textContent: `${fmtD(ms, { weekday: 'short', day: 'numeric', month: 'short' })}, ${s.session}: ${on.map(injLine).join('; ')}` })))] : []));
}
