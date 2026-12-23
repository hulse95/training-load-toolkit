// ---------------- on a phone (ADR 0075): a bar of pages at the bottom, a chip for each section, today's card, the
// calendar a day at a time, tables as cards. The width is that of phone.css; above it nothing here shows or runs.
const PHONE = matchMedia('screen and (max-width: 700px)');
const PHONE_PAGES = [['training', 'Today', 'sec-readiness'], ['plan', 'Plan', 'sec-cal'], ['health', 'Health', 'sec-recovery'], ['activities', 'Log', 'sec-activities']];
const pageIcon = (path) => { const svg = el('svg', { viewBox: '0 0 24 24', 'aria-hidden': 'true' }); el('path', { d: path }, svg); return svg; };

// the bottom bar. pages: the tabs this page has; open: how many findings Data review has to look at
function buildPhoneBar(pages, icons, open, go) {
  const button = (key, label, path) => { const b = h('button', { type: 'button' }, pageIcon(path), h('span', { textContent: label })); b.dataset.page = key; return b; };
  const more = button('more', 'More', 'M5 12h.01M12 12h.01M19 12h.01');
  if (open) more.append(h('i', { className: 'count', textContent: open, title: `${open} to look at` }));
  more.setAttribute('aria-haspopup', 'menu'); more.setAttribute('aria-expanded', 'false');
  const rest = pages.filter(([k]) => !PHONE_PAGES.some(([p]) => p === k));
  more.addEventListener('click', () => (sessMenu && sessMenu.btn === more ? closeSessMenu(true)
    : openSessMenu(more, 'More pages', rest.map(([k, label]) => [label + (k === 'review' && open ? ` (${open} to look at)` : ''), '', () => go(k)]))));
  $('#phone-bar').replaceChildren(...PHONE_PAGES.filter(([k]) => pages.some(([p]) => p === k)).map(([k, label, icon]) => {
    const b = button(k, label, icons[icon]); b.addEventListener('click', () => go(k)); return b; }), more);
}
function syncPhone(name, label, sections) {   // the page shown has changed
  const own = PHONE_PAGES.find(([k]) => k === name);
  $('#page-name').textContent = own ? own[1] : label;
  document.querySelectorAll('#phone-bar button').forEach((b) => { if (b.dataset.page === (own ? name : 'more')) b.setAttribute('aria-current', 'page'); else b.removeAttribute('aria-current'); });
  document.body.classList.toggle('one-section', sections < 2);
  setDisplay(false);
}
function showChip() {   // keep the current section's chip in sight; the page itself doesn't move
  const a = PHONE.matches && $('#nav-list a[aria-current="true"]'), ul = $('#nav-list');
  if (a) ul.scrollLeft = a.offsetLeft - (ul.clientWidth - a.offsetWidth) / 2;
}
// the date range and theme, behind one button in the header
function setDisplay(open) {
  document.body.classList.toggle('disp-open', open);
  const b = $('#disp-btn'), on = !$('#range').hidden && $('#range [aria-pressed="true"]');
  b.setAttribute('aria-expanded', String(open)); b.textContent = `${on ? on.textContent : 'Theme'} ▾`;
  b.setAttribute('aria-label', on ? `Dates shown: ${on.textContent}. Change them or the theme` : 'Change the theme');
}
$('#disp-btn').addEventListener('click', () => setDisplay(!document.body.classList.contains('disp-open')));
$('#disp').addEventListener('click', (ev) => { if (ev.target.closest('button')) setTimeout(() => setDisplay(false)); });
document.addEventListener('pointerdown', (ev) => { if (document.body.classList.contains('disp-open') && !ev.target.closest('#disp, #disp-btn')) setDisplay(false); });
addEventListener('keydown', (ev) => { if (ev.key === 'Escape' && document.body.classList.contains('disp-open')) { setDisplay(false); $('#disp-btn').focus(); } });

// today's sessions, under the readiness verdict
function renderToday() {
  const host = $('#today'), ms = TODAY_MS, P = planAt(ms);
  host.hidden = !PHONE.matches || !P;
  if (host.hidden) { host.replaceChildren(); return; }
  const ds = dayStatus(ms), items = [...ds.items.map((o) => calItem(o, true, ms)), ...[...ds.elsewhere, ...ds.extras].map((a) => calAct(a, true))];
  const next = plannedOn(ms + DAY).map((s) => [s.session, s.hours ? durH(s.hours) : ''].filter(Boolean).join(' · '));
  const open = h('a', { className: 'pt-open', href: '#sec-cal', textContent: 'Plan →' });
  open.addEventListener('click', (ev) => { ev.preventDefault(); calView = 'week'; calAnchor = ms; goSection('sec-cal'); });
  host.replaceChildren(h('div', { className: 'sec-head' }, h('h2', { textContent: fmtD(ms, { weekday: 'long', day: 'numeric', month: 'long' }) }), open),
    ...(items.length ? items : [h('p', { className: 'muted', textContent: 'Nothing planned: a rest day.' })]),
    h('p', { className: 'today-next' }, h('b', { textContent: 'Tomorrow ' }), next.join('; ') || 'rest'),
    ...(ms > AS_OF ? [h('p', { className: 'muted', textContent: `Your data is from ${fmtD(AS_OF, { weekday: 'short', day: 'numeric', month: 'short' })}.` })] : []));
}

// the calendar's week as seven buttons, each day's marks under its date; the day picked is shown below them
function weekStrip(mon, picked) {
  return h('div', { className: 'ws' }, ...[...Array(7)].map((_, i) => {
    const ms = mon + i * DAY, ds = dayStatus(ms), on = cal.filter((e) => ms >= e.t && ms <= e.t1);
    const marks = ds.items.map((o) => { const m = h('i', { className: o.st ? 'st ' + o.st : 'sp', textContent: o.st ? ST[o.st][0] : '' }); if (!o.st) m.style.background = sportColor(groupOf(o.s.sport)); return m; });
    for (const a of ds.extras) { const m = h('i', { className: 'sp' }); m.style.background = sportColor(a.group || 'other'); marks.push(m); }
    const b = h('button', { type: 'button', className: ms === AS_OF ? 'today' : '' }, h('small', { textContent: DOW[i] }), h('b', { textContent: new Date(ms).getUTCDate() }), h('span', {}, ...marks));
    if (on.length) b.classList.add('ev');
    b.setAttribute('aria-pressed', String(ms === picked));
    b.setAttribute('aria-label', [fmtD(ms, { weekday: 'long', day: 'numeric', month: 'long' }), ...ds.items.map((o) => o.s.session + (o.st ? `, ${ST[o.st][1]}` : '')), ...ds.extras.map((a) => a.name), ...on.map((e) => e.name)].join('; '));
    b.addEventListener('click', () => { calAnchor = ms; renderCal(); $('#cal .ws [aria-pressed="true"]').focus({ preventScroll: true }); });
    return b;
  }));
}
{   // a swipe on the calendar: a day on or back, or a month. Not from the screen's edge, where it means back
  let from = null;
  $('#cal').addEventListener('touchstart', (ev) => { const p = ev.touches[0]; from = PHONE.matches && ev.touches.length === 1 && p.clientX > 24 && p.clientX < innerWidth - 24 ? [p.clientX, p.clientY] : null; }, { passive: true });
  $('#cal').addEventListener('touchend', (ev) => {
    if (!from) return;
    const p = ev.changedTouches[0], dx = p.clientX - from[0], dy = p.clientY - from[1]; from = null;
    if (Math.abs(dx) < 60 || Math.abs(dy) > Math.abs(dx) / 2) return;
    if (calView === 'month') $(dx < 0 ? '#cal-next' : '#cal-prev').click(); else { calAnchor += dx < 0 ? DAY : -DAY; renderCal(); }
  }, { passive: true });
}

// a table marked as-cards shows each row as a card: every cell then carries its column's name (phone.css shows it)
function labelCells(host) {
  const heads = [...host.querySelectorAll(':scope thead th')].map((th) => th.textContent.replace(/[▲▼]/g, '').trim()), at = Math.max(0, heads.indexOf(host.dataset.title));
  for (const tr of host.querySelectorAll(':scope tbody > tr')) {
    if (tr.closest('tr.ev-detail') || tr.children.length !== heads.length) continue;
    [...tr.children].forEach((td, i) => {
      td.dataset.label = heads[i]; td.classList.toggle('ttl', i === at);
      td.classList.toggle('none', !td.querySelector('button, a') && ['', '–'].includes(td.textContent.trim()));
    });
  }
}
document.querySelectorAll('.as-cards').forEach((host) => new MutationObserver(() => labelCells(host)).observe(host, { childList: true, subtree: true }));
// a card's description is cut to two lines; a tap shows the rest
document.addEventListener('click', (ev) => { const p = PHONE.matches && !ev.target.closest('a, button') && ev.target.closest('.card .desc'); if (p) p.classList.toggle('open'); });
