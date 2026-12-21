function renderRecent() {
  // the columns chosen (activity_columns.js), as [id, header, cell, sort value, numeric, what it is]
  const all = activityColumns();
  const cols = all.filter((c) => colOn(c) && hasData(c)).map((c) => [c.id, c.label, c.cell, c.sort, !!c.num, c.desc]);
  if (LIVE) cols.push(['fix', '', (a) => { if (!a.uid) return ''; const b = h('button', { type: 'button', className: 'tl-ed', textContent: 'Correct', title: 'Correct its sport, load, race or name' }); b.addEventListener('click', () => openCorrect(a)); return b; }, () => null, false]);
  const host = $('#recent');
  if (!DATA.recent.length) { host.textContent = 'No activities in the last 90 days.'; return; }
  const [, , , key] = cols.find((c) => c[0] === actSort.col) || cols[0];
  const list = DATA.recent.filter((a) => actWeek == null || weekOf(t(a.start)) === actWeek)
    .map((a, i) => [a, key(a), i])
    .sort((p, q) => {   // empty values last whichever way; ties keep newest first
      if (p[1] == null || q[1] == null) return (p[1] == null) - (q[1] == null) || p[2] - q[2];
      return (p[1] < q[1] ? -1 : p[1] > q[1] ? 1 : 0) * actSort.dir || p[2] - q[2];
    }).map((p) => p[0]);
  const shown = actAll || actWeek != null ? list : list.slice(0, ACT_ROWS);
  // filter / count bar
  const bar = h('div', { className: 'act-bar' });
  if (actWeek != null) {
    const chip = h('button', { type: 'button', className: 'chip', title: 'Show all weeks' }, `Week of ${fmtD(actWeek)}`, h('span', { textContent: '✕' }));
    chip.setAttribute('aria-label', `Week of ${fmtD(actWeek)}: clear the filter`);
    chip.addEventListener('click', () => setActWeek(null));
    bar.append(chip, `${list.length} ${list.length === 1 ? 'activity' : 'activities'}`);
  } else {
    bar.append(`${shown.length < list.length ? `Newest ${shown.length} of ${list.length}` : `${list.length}`} activities · pick a week in Weekly volume to filter`);
    if (list.length > ACT_ROWS) {
      const more = h('button', { type: 'button', className: 'btn', textContent: actAll ? 'Show fewer' : `Show all ${list.length}` });
      more.addEventListener('click', () => { actAll = !actAll; renderRecent(); });
      bar.append(more);
    }
  }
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
    b.addEventListener('click', () => { actSort = on ? { col: id, dir: -actSort.dir } : { col: id, dir: numeric || id === 'date' ? -1 : 1 }; renderRecent(); });
    th.append(b); return th;
  }));
  const body = h('tbody', {}, ...shown.map((a) => h('tr', {}, ...cols.map(([, , cell, , numeric]) => {
    const v = cell(a); return v instanceof Node ? h('td', { className: numeric ? 'n' : '' }, v) : h('td', { className: numeric ? 'n' : '', textContent: v ?? '' }); }))));
  const tb = h('table', {}, h('thead', {}, head), body);
  const scroll = host.querySelector('.scroll')?.scrollLeft || 0;
  host.replaceChildren(bar, ...(colsOpen ? [columnPicker(all)] : []), h('div', { className: 'scroll' }, tb));
  host.querySelector('.scroll').scrollLeft = scroll;
  if (!list.length) body.append(h('tr', {}, h('td', { colSpan: cols.length, className: 'muted', textContent: 'No activities that week in the table (it holds the last 90 days).' })));
}
