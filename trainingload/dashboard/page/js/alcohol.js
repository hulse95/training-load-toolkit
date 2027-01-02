// ---------------- the alcohol log (ADR 0116): what was logged, a day at a time; it never changes the verdict
const ALC = [...((DATA.alcohol || {}).list || [])].reverse(), ALC_SHOWN = 14;   // newest first
const alcDay = (d) => fmtD(t(d), { weekday: 'short', day: 'numeric', month: 'short', year: 'numeric' });
const alcWord = (e) => !e ? 'not logged' : e.alcohol === 'no' ? 'no alcohol' : e.drinks ? `${e.drinks} drink${e.drinks === '1' ? '' : 's'}` : 'alcohol';
function alcDialog(e) {
  const v = e || {}, last = new Date(todayMs()).toISOString().slice(0, 10);
  tlDialog({ title: e ? `Edit ${alcDay(e.date)}` : 'Log alcohol', op: 'alcohol.set', extra: e ? { date: e.date } : {},
    intro: 'For your own reference: it never changes your readiness or your plan. Use the day of the drinking, not the morning after.', fields: [
      ...(e ? [] : [{ name: 'date', label: 'Day', type: 'date', value: last, required: true }, { name: 'end', label: 'Last day', type: 'date', hint: 'Only for several days alike.' }]),
      { name: 'alcohol', label: 'Alcohol', type: 'select', value: v.alcohol || 'yes', options: [['yes', 'Yes'], ['no', 'None']] },
      { name: 'drinks', label: 'Drinks', type: 'number', value: v.drinks, hint: 'Leave it blank if you don’t want to count.' }] });
}
const alcChange = (r) => h('ul', {}, ...r.changes.map((c) => h('li', { textContent: `${alcDay(c.date)}: ${alcWord(c.before)} → ${alcWord(c.after)}` })));
function renderAlcohol(all = false) {
  if ($('#sec-alcohol').hidden) return;
  const btn = (text, label, go) => h('button', { type: 'button', className: 'btn small', textContent: text, ariaLabel: label, onclick: go }), bad = (DATA.alcohol || {}).problems || 0;
  $('#alc-acts').replaceChildren(...(LIVE && !bad ? [h('button', { type: 'button', className: 'btn', textContent: '+ Log a day', onclick: () => alcDialog() })] : []));
  const rows = ALC.slice(0, all ? ALC.length : ALC_SHOWN).map((e) => h('div', { className: 'act' }, h('strong', { textContent: alcDay(e.date) }), h('div', { textContent: alcWord(e) }),
    LIVE && !bad ? h('div', { className: 'inj-row' }, btn('Edit', `Edit ${alcDay(e.date)}`, () => alcDialog(e)),
      btn('Remove', `Remove ${alcDay(e.date)}`, () => tlDialog({ title: `Remove ${alcDay(e.date)}`, intro: 'The day is then not logged. Undo can bring it back.', op: 'alcohol.remove', extra: { date: e.date }, auto: true }))) : null));
  $('#alc-list').replaceChildren(...(bad ? [h('p', { className: 'muted', textContent: 'Some of alcohol.csv can’t be read: tl alcohol says which lines.' })] : []),
    ...(rows.length ? rows : bad ? [] : [h('p', { className: 'muted', textContent: 'Nothing logged.' })]));
  $('#alc-more').replaceChildren(...(ALC.length > rows.length ? [h('button', { type: 'button', className: 'btn small', textContent: `Show all ${ALC.length} days`, onclick: () => renderAlcohol(true) })] : []));
}
