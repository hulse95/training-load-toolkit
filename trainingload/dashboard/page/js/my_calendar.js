// ---------------- My calendar (ADR 0076), under tl serve only: the events of the athlete's own calendar, to choose which
// matter for training. The list is asked for from tl serve and is never in dashboard.html; only chosen events are.
// Choices wait until previewed and applied (calendar.choose).
const MC_KINDS = [['off', "Can't train"], ['limit', 'Limited'], ['trip', 'Trip'], ['show', 'Just show it'], ['ignore', 'Ignore']];
const MC_LIMITS = [['', 'as usual'], ['only:run', 'running only'], ['only:run equipment:bodyweight', 'running only, no gym'], ['no:bike', 'no cycling'], ['no:bike no:run no:swim no:strength', 'no training']];
const MC_DETAILS = ['off', 'limit', 'trip'];   // the choices with something to fill in
const MC_PENDING = new Map();   // key -> what calendar.choose is asked
const MC_FIRST = 25;            // of the ones to choose from, how many before "Show all"
const MC_OPEN = new Set();   // repeating events whose dates are open
let MC = null, MC_ERR = '', MC_ASKED = false, MC_ALL = false, MC_IGNORED = false;
const mcDay = (d, y) => fmtD(t(d.slice(0, 10)), { weekday: 'short', day: 'numeric', month: 'short', ...(y ? { year: 'numeric' } : {}) });
function mcWhen(x, o) {
  if (x.all_day) return o.first === o.last ? mcDay(o.start) : `${mcDay(o.start)} – ${mcDay(o.end)}`;
  const over = o.start.slice(0, 10) !== o.end.slice(0, 10);
  return `${mcDay(o.start)}, ${o.start.slice(11)}–${over ? mcDay(o.end) + ' ' : ''}${o.end.slice(11)}`;
}
if (LIVE) $('#sec-mycal').hidden = false;   // the file has no list: its section stays hidden, and out of the menu
function mcMore(x, q, redraw) {   // what a choice needs to say, under its row
  const box = h('div', { className: 'mc-more' }), o = x.dates[0];
  const field = (label, el, k, val = () => el.value) => { el.addEventListener('change', () => { if (val() === 'same') delete q[k]; else q[k] = val(); redraw(); }); return h('label', {}, label, el); };
  const pick = (opts, v) => h('select', {}, ...opts.map(([val, l]) => h('option', { value: val, textContent: l, selected: val === String(v ?? 'same') })));
  if (q.choice === 'limit') {
    box.append(field('Hours at most', h('input', { type: 'number', min: '0.25', max: '16', step: '0.25', value: q.max_h }), 'max_h'),
      field('Sport', pick([['any', 'any sport'], ['bike', 'cycling only'], ['run', 'running only'], ['swim', 'swimming only'], ['low', 'low intensity only']], q.sport), 'sport'));
    const one = h('input', { type: 'checkbox', checked: q.slots === 1 }); one.addEventListener('change', () => { q.slots = one.checked ? 1 : 2; redraw(); });
    box.append(h('label', { className: 'mc-one' }, one, ' one session'));
  }
  if (q.choice === 'trip') {   // one already in your events keeps what isn't changed here
    const same = x.chosen && x.chosen.choice === 'trip' ? [['same', 'as it is']] : [];
    box.append(field('Kind', pick([...same, ...['travel', 'holiday', 'camp', 'other'].map((k) => [k, k])], q.type), 'type'), field('Training there', pick([...same, ...MC_LIMITS], q.limits), 'limits'));
  }
  if (!x.series && ['off', 'limit', 'trip'].includes(q.choice)) {
    box.append(field('First day', h('input', { type: 'date', value: q.first || o.first }), 'first'), field('Last day', h('input', { type: 'date', value: q.last || o.last }), 'last'));
  }
  return box.childElementCount ? box : null;
}
function mcAgain(x, days) {   // the choice it has, asked for again: on other days, or to change
  const c = x.chosen;
  return { choice: c.choice, ...(c.choice === 'limit' ? { max_h: +c.max_h, sport: c.sport, slots: +c.slots } : {}), ...(days && c.choice !== 'show' ? { first: days[0], last: days[1] } : {}) };
}
function mcPick(x, redraw, one) {   // the choice for an event, or for one date of a repeating one
  const key = one ? one.key : x.key, now = !one && x.chosen ? x.chosen.choice : !one && x.state === 'ignored' ? 'ignore' : '', q = MC_PENDING.get(key);
  const opts = [['', now ? MC_KINDS.find(([k]) => k === now)[1] : one ? 'With the rest' : 'Choose…'], ...MC_KINDS.filter(([k]) => (k !== now || MC_DETAILS.includes(k)) && !(k === 'trip' && x.series && !one)).map(([k, l]) => [k, k === now ? l + ': change it' : l]), ...(now ? [['clear', 'Not chosen']] : [])];
  if (q && !opts.some(([k]) => k === q.choice)) opts.push([q.choice, q.choice === 'keep' ? 'Leave as it is' : MC_KINDS.find(([k]) => k === q.choice)[1] + ' (new)']);
  const el = h('select', { className: 'mc-pick' }, ...opts.map(([v, l]) => h('option', { value: v, textContent: l, selected: v === (q ? q.choice : '') })));
  el.setAttribute('aria-label', `What ${x.title} means for training`);
  el.addEventListener('change', () => {
    if (!el.value) MC_PENDING.delete(key);
    else if (el.value === now) MC_PENDING.set(key, mcAgain(x, !x.series && x.chosen.dates[0]));
    else MC_PENDING.set(key, { choice: el.value, ...(el.value === 'limit' ? { max_h: 1, sport: 'any', slots: 2 } : el.value === 'trip' ? { type: 'travel', limits: '' } : {}) });
    redraw();
  });
  return el;
}
function mcRow(x, redraw) {
  const q = MC_PENDING.get(x.key), btn = (label, f) => h('button', { type: 'button', className: 'btn small', textContent: label, onclick: () => { f(); redraw(); } });
  const notes = [x.series ? `repeats, ${x.dates.length} date${x.dates.length === 1 ? '' : 's'}` : '', x.part_of ? 'one date of a repeating event' : '', x.calendars.filter(Boolean).join(', '), x.free ? 'marked free' : '', x.during ? `during ${x.during}` : ''].filter(Boolean).join(' · ');
  const main = h('div', { className: 'mc-main' }, h('b', { textContent: x.title }), h('span', { className: 'muted', textContent: notes }));
  if (x.words) main.append(h('span', { className: 'mc-words', textContent: 'Chosen: ' + x.words }));
  if (x.state === 'changed') main.append(h('span', { className: 'mc-moved', textContent: x.was ? `It was ${mcWhen(x, x.was.start === x.was.end ? { ...x.was, first: x.was.start, last: x.was.end } : { ...x.was, first: x.was.start.slice(0, 10), last: x.was.end.slice(0, 10) })} when you chose it.` : 'Its dates have changed, or new ones are close.' }));
  if (x.state === 'gone') main.append(h('span', { className: 'mc-moved', textContent: 'It isn’t in your calendar any more.' }));
  const acts = h('div', { className: 'mc-acts' });
  if (x.state === 'gone' && !q) acts.append(btn('Take it out', () => MC_PENDING.set(x.key, { choice: 'clear' })), btn('Leave as it is', () => MC_PENDING.set(x.key, { choice: 'keep' })));
  else if (x.state === 'gone') acts.append(h('span', { className: 'muted', textContent: q.choice === 'clear' ? 'will be taken out' : 'will be left as it is' }), btn('Undo', () => MC_PENDING.delete(x.key)));
  else {
    if (x.state === 'changed' && !q) acts.append(btn(x.series ? 'Use its dates now' : 'Move with it', () => MC_PENDING.set(x.key, mcAgain(x, x.moved))), btn('Leave as it is', () => MC_PENDING.set(x.key, { choice: 'keep' })));
    acts.append(mcPick(x, redraw));
  }
  const row = h('div', { className: 'mc-row' + (q ? ' pending' : '') }, h('div', { className: 'mc-when', textContent: mcWhen(x, x.dates[0]) }), main, acts);
  const more = q && x.state !== 'gone' ? mcMore(x, q, redraw) : null;
  if (more) row.append(more);
  if (x.series && x.dates.length > 1) {
    const open = x.dates.some((o) => MC_PENDING.has(o.key)) || MC_OPEN.has(x.key);
    const det = h('details', { className: 'mc-dates', open }, h('summary', { textContent: 'Choose one of its dates' }), ...x.dates.map((o) => {
      const oq = MC_PENDING.get(o.key), extra = oq ? mcMore({ ...x, series: false, dates: [o] }, oq, redraw) : null;
      return h('div', { className: 'mc-date' }, h('span', { textContent: mcWhen(x, o) }), mcPick(x, redraw, o), ...(extra ? [extra] : []));
    }));
    det.addEventListener('toggle', () => { if (det.open) MC_OPEN.add(x.key); else MC_OPEN.delete(x.key); });
    row.append(det);
  }
  return row;
}
function renderMyCalendar() {
  if (!LIVE) return;
  const box = $('#mc-list');
  if (!MC && !MC_ASKED) {
    MC_ASKED = true;
    tlCall('info/calendar', {}).then((r) => { if (r.ok) MC = r.result; else MC_ERR = r.error; renderMyCalendar(); });
  }
  if (!MC) { box.replaceChildren(h('p', { className: 'muted', textContent: MC_ERR || 'Reading your calendar…' })); return; }
  if (!MC.fetched) {
    box.replaceChildren(h('p', { className: 'muted' }, 'No calendar is connected. In your own terminal, once: ', h('code', { textContent: 'tl connect google-calendar' }), ', then ', h('code', { textContent: 'tl pull google-calendar' }), '. It only reads; nothing affects training until you choose it here.'));
    return;
  }
  const of = (s) => MC.items.filter((x) => x.state === s), redraw = renderMyCalendar, fresh = of('new').sort((a, b) => a.rank - b.rank);
  const part = (head, rows) => rows.length ? [h('h3', { textContent: head }), ...rows.map((x) => mcRow(x, redraw))] : [];
  const link = (label, f) => h('button', { type: 'button', className: 'btn small', textContent: label, onclick: () => { f(); redraw(); } });
  const some = MC_ALL ? fresh : fresh.filter((x, i) => i < MC_FIRST || MC_PENDING.has(x.key)), ignored = of('ignored');
  const rest = fresh.filter((x) => !MC_PENDING.has(x.key) && !x.dates.some((o) => MC_PENDING.has(o.key)));
  const send = (ignore) => tlDialog({ title: 'From your calendar', intro: 'Saves what you chose. Days you can’t train or have less time for are marked in Your time, and the plans that hold them rebuilt from today.',
    op: 'calendar.choose', extra: { events: Object.fromEntries(MC_PENDING), ignore }, auto: true });
  const bar = h('div', { className: 'yt-bar', hidden: !MC_PENDING.size && !rest.length }, h('span', { textContent: MC_PENDING.size ? `${MC_PENDING.size} chosen, not saved yet` : `${fresh.length} to choose from` }),
    ...(MC_PENDING.size ? [h('button', { type: 'button', className: 'btn', textContent: 'Discard', onclick: () => { MC_PENDING.clear(); redraw(); } })] : []),
    ...(rest.length ? [h('button', { type: 'button', className: 'btn', textContent: MC_PENDING.size ? `Save, and ignore the other ${rest.length}` : 'Ignore them all', onclick: () => send(rest.map((x) => x.key)) })] : []),
    ...(MC_PENDING.size ? [h('button', { type: 'button', className: 'btn primary', textContent: 'Preview and apply', onclick: () => send([]) })] : []));
  box.replaceChildren(...part('Changed since you chose them', [...of('changed'), ...of('gone')]), ...part('To choose from', some),
    ...(fresh.length > some.length ? [link(`Show all ${fresh.length}`, () => { MC_ALL = true; })] : []), ...part('Chosen', of('set')),
    ...(ignored.length ? [link(MC_IGNORED ? 'Hide the ignored' : `Show the ${ignored.length} ignored`, () => { MC_IGNORED = !MC_IGNORED; })] : []), ...(MC_IGNORED ? part('Ignored', ignored) : []),
    ...(MC.items.length ? [] : [h('p', { className: 'muted', textContent: 'No events ahead.' })]), bar,
    h('p', { className: 'muted mc-foot', textContent: `${MC.calendars.filter((c) => c.used).map((c) => c.name).join(', ')}, to ${mcDay(MC.until, true)}. Read ${MC.fetched.slice(0, 16).replace('T', ' ')}; each refresh reads it again.` }));
}
