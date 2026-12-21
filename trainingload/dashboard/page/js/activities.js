// ---------------- the activity log: its filters, sort and page
let actSort = { col: 'date', dir: -1 }, actPage = 0;
const ACT_ROWS = 25;   // sessions a page
const actFilter = filterBar($('#act-bar'), 'act', {
  search: 'Search activities',
  lists: [{ key: 'sport', label: 'Sport', options: [['', 'All sports'], ...counted(LOG, (a) => a.group).map(([g]) => {
    const types = counted(LOG.filter((a) => a.group === g), (a) => a.type);
    return [sportName(g), [[g, `All ${sportName(g).toLowerCase()}`], ...(types.length > 1 ? types.map(([k]) => [`type:${k}`, k.replace(/_/g, ' ')]) : [])]];
  })] }, { key: 'kind', label: 'Races and tests', options: [['', 'All sessions'], ['race', 'Races'], ['test', 'Tests']] }],
  days: [LOG.length ? t(LOG[LOG.length - 1].start) : AS_OF, AS_OF],
  changed: () => { actPage = 0; renderRecent(); } });
function actIn(a) {
  const { sport, kind } = actFilter.on, d = t(a.start);
  return actFilter.dates(d) && (!sport || a.group === sport || `type:${a.type}` === sport) && (!kind || (kind === 'race' ? isRace(a) : isTest(a)))
    && actFilter.match(a.name, a.type.replace(/_/g, ' '), a.device, a.power_meter);
}
function renderRecent() {
  // the columns chosen (activity_columns.js), as [id, header, cell, sort value, numeric, what it is]
  const all = activityColumns();
  const cols = all.filter((c) => colOn(c) && hasData(c)).map((c) => [c.id, c.label, c.cell, c.sort, !!c.num, c.desc]);
  if (LIVE) cols.push(['fix', '', (a) => { if (!a.uid) return ''; const b = h('button', { type: 'button', className: 'tl-ed', textContent: 'Correct', title: 'Correct its sport, load, race or name' }); b.addEventListener('click', () => openCorrect(a)); return b; }, () => null, false]);
  const host = $('#recent');
  $('#act-bar').hidden = !LOG.length;
  if (!LOG.length) { host.textContent = 'No activities yet.'; return; }
  const [, , , key] = cols.find((c) => c[0] === actSort.col) || cols[0];
  const list = LOG.filter(actIn)
    .map((a, i) => [a, key(a), i])
    .sort((p, q) => {   // empty values last whichever way; ties keep newest first
      if (p[1] == null || q[1] == null) return (p[1] == null) - (q[1] == null) || p[2] - q[2];
      return (p[1] < q[1] ? -1 : p[1] > q[1] ? 1 : 0) * actSort.dir || p[2] - q[2];
    }).map((p) => p[0]);
  const pages = Math.max(1, Math.ceil(list.length / ACT_ROWS));
  actPage = Math.min(actPage, pages - 1);
  const first = actPage * ACT_ROWS, shown = list.slice(first, first + ACT_ROWS);
  const count = (n) => `${fmtN(n)} ${n === 1 ? 'activity' : 'activities'}`;
  const bar = h('div', { className: 'act-bar' }, h('span', { textContent: pages > 1 ? `${fmtN(first + 1)}–${fmtN(first + shown.length)} of ${count(list.length)}` : count(list.length) }));
  const pick = h('button', { type: 'button', className: 'btn col-btn', textContent: 'Columns', title: 'Choose what the table shows' });
  pick.setAttribute('aria-expanded', String(colsOpen)); pick.setAttribute('aria-controls', 'col-pick');
  pick.addEventListener('click', () => { colsOpen = !colsOpen; renderRecent(); $('#recent .col-btn').focus(); });
  bar.append(pick);
  // sortable header: click to sort, click again to reverse. Numbers start largest first, text A to Z.
  const head = h('tr', {}, ...cols.map(([id, label, , , numeric, desc]) => {
    const th = h('th', { className: numeric ? 'n' : '' });
    const on = actSort.col === id;
    if (on) th.setAttribute('aria-sort', actSort.dir > 0 ? 'ascending' : 'descending');
    const b = h('button', { type: 'button', className: 'sort', title: `Sort by ${label}${desc ? ': ' + desc : ''}` }, label, h('i', { textContent: on ? (actSort.dir > 0 ? '▲' : '▼') : '' }));
    b.addEventListener('click', () => { actSort = on ? { col: id, dir: -actSort.dir } : { col: id, dir: numeric || id === 'date' ? -1 : 1 }; actPage = 0; renderRecent(); });
    th.append(b); return th;
  }));
  const body = h('tbody', {}, ...shown.map((a) => h('tr', {}, ...cols.map(([, , cell, , numeric]) => {
    const v = cell(a); return v instanceof Node ? h('td', { className: numeric ? 'n' : '' }, v) : h('td', { className: numeric ? 'n' : '', textContent: v ?? '' }); }))));
  const tb = h('table', {}, h('thead', {}, head), body);
  const scroll = host.querySelector('.scroll')?.scrollLeft || 0;
  host.replaceChildren(bar, ...(colsOpen ? [columnPicker(all)] : []), h('div', { className: 'scroll' }, tb), ...(pages > 1 ? [actPager(pages)] : []));
  host.querySelector('.scroll').scrollLeft = scroll;
  if (!list.length) body.append(h('tr', {}, h('td', { colSpan: cols.length, className: 'muted', textContent: actFilter.empty('activities') })));
}
// under the table: a page back or on, returning to the top of the table
function actPager(pages) {
  const go = (label, step) => {
    const b = h('button', { type: 'button', className: 'btn', textContent: label, disabled: actPage + step < 0 || actPage + step >= pages });
    b.addEventListener('click', () => {
      actPage += step; renderRecent();
      const all = [...document.querySelectorAll('#recent .act-pager button')], same = all[step < 0 ? 0 : 1];
      (same.disabled ? all.find((x) => !x.disabled) : same)?.focus({ preventScroll: true });
      $('#sec-activities').scrollIntoView();
    });
    return b;
  };
  const nav = h('div', { className: 'act-bar act-pager' }, go('Previous', -1), `Page ${fmtN(actPage + 1)} of ${fmtN(pages)}`, go('Next', 1));
  nav.setAttribute('role', 'navigation'); nav.setAttribute('aria-label', 'Pages of activities');
  return nav;
}
