// ---------------- a list's own filters: search, choices, and dates (ADR 0060). The bar is made once and kept outside what
// is redrawn, so typing in it isn't cut short. `lists`: [{ key, label, options: [[value, text]] or [group, [[value, text]]] }];
// `days`: the first and last day it can hold. changed() runs on each change. Returns { on, is, clear, set, dates }.
function filterBar(host, id, { search, lists, days, changed }) {
  const none = () => ({ q: '', from: null, to: null, ...Object.fromEntries(lists.map((l) => [l.key, ''])) });
  const day = (ms) => (ms == null ? '' : new Date(ms).toISOString().slice(0, 10));
  const year = (ms) => new Date(ms).getUTCFullYear();
  const F = { on: none() };
  const opt = ([value, text]) => (Array.isArray(text) ? h('optgroup', { label: value }, ...text.map(opt)) : h('option', { value, textContent: text }));
  const pick = (key, label, options) => { const s = h('select', { id: `${id}-${key}` }, ...options.map(opt)); s.setAttribute('aria-label', label); return s; };
  const spans = { 30: [AS_OF - 29 * DAY, null], 90: [AS_OF - 89 * DAY, null] };
  for (let y = year(days[1]); y >= year(days[0]); y--) spans[y] = [Date.UTC(y, 0, 1), Date.UTC(y, 11, 31)];
  const years = Object.keys(spans).filter((k) => k > 1000).reverse();
  const q = h('input', { type: 'search', id: `${id}-q`, placeholder: search });
  q.setAttribute('aria-label', search);
  const selects = lists.map((l) => pick(l.key, l.label, l.options));
  const when = pick('when', 'Dates', [['', 'Any dates'], ['30', 'Last 30 days'], ['90', 'Last 90 days'], ...years.map((y) => [y, y]), ['own', 'Chosen dates']]);
  const from = h('input', { type: 'date', id: `${id}-from` }), to = h('input', { type: 'date', id: `${id}-to` });
  const clear = h('button', { type: 'button', className: 'btn', id: `${id}-clear`, textContent: 'Clear filters' });
  const show = () => {   // the controls as F.on has it, but not the one being typed in
    const put = (e, v) => { if (e !== document.activeElement) e.value = v; };
    put(q, F.on.q); put(from, day(F.on.from)); put(to, day(F.on.to));
    lists.forEach((l, i) => { selects[i].value = F.on[l.key]; });
    const same = Object.keys(spans).find((k) => spans[k][0] === F.on.from && spans[k][1] === F.on.to);
    when.value = F.on.from == null && F.on.to == null ? '' : same || 'own';
    when.lastChild.hidden = when.value !== 'own';
    clear.hidden = !F.is();
  };
  const change = (v) => { Object.assign(F.on, v); show(); changed(); };
  F.is = () => Object.values(F.on).some((v) => v !== '' && v != null);
  F.set = (v) => change({ ...none(), ...v });   // these filters and no others
  F.dates = (a, b = a) => (F.on.from == null || b >= F.on.from) && (F.on.to == null || a <= F.on.to);   // a day or span within them
  F.match = (...texts) => { const s = texts.join(' ').toLowerCase(); return F.on.q.toLowerCase().split(/\s+/).every((w) => s.includes(w)); };
  F.empty = (what) => (F.on.from != null && F.on.to != null && F.on.from > F.on.to ? 'The first date is after the last.' : `No ${what} match these filters.`);
  q.addEventListener('input', () => change({ q: q.value.trim() }));
  lists.forEach((l, i) => selects[i].addEventListener('change', () => change({ [l.key]: selects[i].value })));
  when.addEventListener('change', () => { const [a, b] = spans[when.value] || [null, null]; change({ from: a, to: b }); });
  for (const [e, key] of [[from, 'from'], [to, 'to']]) e.addEventListener('change', () => {
    if (e.value && e.value < '1900') return;   // a year half typed: 0002, 0020
    change({ [key]: e.value ? t(e.value) : null });
  });
  clear.addEventListener('click', () => { q.focus(); q.value = ''; F.set({}); });
  host.replaceChildren(q, ...selects, when, h('label', {}, 'From ', from), h('label', {}, 'to ', to), clear);
  show();
  return F;
}
const counted = (list, key) => { const n = new Map(); for (const x of list) { const k = key(x); if (k) n.set(k, (n.get(k) || 0) + 1); } return [...n].sort((a, b) => b[1] - a[1]); };
