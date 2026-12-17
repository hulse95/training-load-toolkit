function renderRecent() {
  // Source: each source that recorded the session, linked to its activity page where there is one (Garmin, Strava)
  const multi = CAPS.multi_source || DATA.recent.some((a) => (a.links || []).length);
  const sourceCell = (a) => {
    const links = a.links || [];
    if (!links.length) return (a.source || '').replace(/\+/g, ' + ');
    const span = h('span', { className: 'src-links' });
    links.forEach((l, i) => { if (i) span.append(' + '); span.append(h('a', { href: l.url, textContent: l.source, target: '_blank', rel: 'noopener noreferrer', title: `Open this activity in ${l.source}` })); });
    return span;
  };
  // pace for runs and swims, speed for rides, from time in motion where the source gives it (Analysis 3.9+)
  const paceCell = (a) => {
    const km = Number(a.km), secs = Number(a.moving_hours || a.hours) * 3600;
    if (!(km > 0 && secs > 0)) return '–';
    if (a.group === 'run') return U.runPace(secs / km);
    if (a.group === 'swim') return U.swimPace(secs / (km * 10));
    if (a.group === 'bike') return U.speed(km / (secs / 3600));
    return '–';
  };
  const num = (v) => { const n = Number(v); return v === '' || v == null || Number.isNaN(n) ? null : n; };
  const speed = (a) => { const km = Number(a.km), hrs = Number(a.moving_hours || a.hours); return km > 0 && hrs > 0 ? km / hrs : null; };   // faster sorts first
  const REC = { hr: 'HR', temp: 'temp.' };   // the data types its samples hold (Analysis 3.29+)
  const recordedCell = (a) => a.recorded ? a.recorded.split(' ').map((k) => REC[k] || k).join(', ') : '–';
  // [id, header, cell, sort value, numeric]
  const cols = [
    ['date', 'Date', (a) => fmtD(t(a.start), { weekday: 'short', day: 'numeric', month: 'short' }) + ' ' + a.start.slice(11, 16), (a) => a.start, false],
    ['name', 'Activity', (a) => {
      const tags = [];
      if (isRace(a) || isTest(a)) tags.push(h('span', { className: 'race-tag' + (isRace(a) ? '' : ' test-tag'), textContent: isRace(a) ? 'RACE' : 'TEST' }));
      if ((a.corrected || []).length) tags.push(h('span', { className: 'race-tag fix-tag', textContent: 'CORRECTED', title: `You corrected its ${a.corrected.join(' and ').replace('tss', 'load')} (activity_corrections.csv); the source's data is kept as it was` }));
      return tags.length ? h('span', {}, a.name || sportName(a.group), ...tags) : a.name;
    }, (a) => a.name.toLowerCase(), false],
    ['type', 'Type', (a) => a.type.replace(/_/g, ' '), (a) => a.type, false],
    ['time', 'Time', (a) => hmm(Number(a.hours)), (a) => num(a.hours), true],
    ['km', U.distUnit(), (a) => Number(a.km) ? U.dist(a.km) : '–', (a) => num(a.km) || null, true],
    ['pace', 'Pace / speed', paceCell, speed, true],
    ['elev', `Elev ${U.elevUnit()}`, (a) => Number(a.elev_m) ? U.elev(a.elev_m) : '–', (a) => num(a.elev_m) || null, true],
    ['tss', 'TSS', (a) => a.tss, (a) => num(a.tss), true],
    ['method', 'Method', (a) => a.tss_method, (a) => a.tss_method, false],
    ['np', 'NP', (a) => a.np || '–', (a) => num(a.np) || null, true],
    ['hr', 'Avg HR', (a) => a.avg_hr || '–', (a) => num(a.avg_hr) || null, true],
    ['if', 'IF', (a) => a.if || '–', (a) => num(a.if) || null, true],
    ...(DATA.recent.some((a) => a.recorded) ? [['rec', 'Recorded', recordedCell, (a) => (a.recorded ? a.recorded.split(' ').length : null), false]] : []),
    ...(DATA.recent.some((a) => a.device) ? [['dev', 'Device', (a) => a.device || '–', (a) => a.device || null, false]] : []),
    ...(multi ? [['src', 'Source', sourceCell, (a) => a.source || '', false]] : []),
    ...(LIVE ? [['fix', '', (a) => { if (!a.uid) return ''; const b = h('button', { type: 'button', className: 'tl-ed', textContent: 'Correct', title: 'Correct its sport, load, race or name' }); b.addEventListener('click', () => openCorrect(a)); return b; }, () => null, false]] : [])];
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
  // sortable header: click to sort, click again to reverse. Numbers start largest first, text A to Z.
  const head = h('tr', {}, ...cols.map(([id, label, , , numeric], i) => {
    const th = h('th', { className: numeric ? 'n' : '' });
    const on = actSort.col === id;
    if (on) th.setAttribute('aria-sort', actSort.dir > 0 ? 'ascending' : 'descending');
    const b = h('button', { type: 'button', className: 'sort', title: `Sort by ${label}` }, label, h('i', { textContent: on ? (actSort.dir > 0 ? '▲' : '▼') : '' }));
    b.addEventListener('click', () => { actSort = on ? { col: id, dir: -actSort.dir } : { col: id, dir: numeric || id === 'date' ? -1 : 1 }; renderRecent(); });
    th.append(b); return th;
  }));
  const body = h('tbody', {}, ...shown.map((a) => h('tr', {}, ...cols.map(([, , cell, , numeric]) => {
    const v = cell(a); return v instanceof Node ? h('td', { className: numeric ? 'n' : '' }, v) : h('td', { className: numeric ? 'n' : '', textContent: v ?? '' }); }))));
  const tb = h('table', {}, h('thead', {}, head), body);
  host.replaceChildren(bar, h('div', { className: 'scroll' }, tb));
  if (!list.length) body.append(h('tr', {}, h('td', { colSpan: cols.length, className: 'muted', textContent: 'No activities that week in the table (it holds the last 90 days).' })));
}
