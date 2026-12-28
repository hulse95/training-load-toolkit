// form going into an event: the data for past ones, the plan's projection for future ones it covers
function formIn(e) {
  if (e.t <= AS_OF) return e.ctl_before != null ? { ctl: e.ctl_before, tsb: e.tsb_before, plan: false } : null;
  const d = dIdx.get(AS_OF);   // tomorrow's event: today's actual numbers (the plan's row for today is as written)
  if (e.t === AS_OF + DAY && d) return { ctl: d.ctl, tsb: d.ctl - d.atl, plan: false };
  const b = pIdx.get(e.t - DAY), o = pIdx.get(e.t);
  return b ? { ctl: b.projected_ctl, tsb: o ? o.projected_tsb : null, plan: true } : null;
}
const hmm = (hrs) => { if (hrs == null) return '–'; const m = Math.round(hrs * 60); return `${Math.floor(m / 60)}:${String(m % 60).padStart(2, '0')}`; };
function whenText(e) {
  const dd = Math.round((e.t - AS_OF) / DAY);
  if (dd > 0) return `in ${dd} d`;
  if (AS_OF <= e.t1) return 'now';
  const ago = Math.round((AS_OF - e.t1) / DAY);
  return ago < 60 ? `${ago} d ago` : ago < 730 ? `${Math.round(ago / 30.4)} mo ago` : `${Math.round(ago / 365.25)} y ago`;
}
let evAll = false;   // every past event, not only the last few
const EV_PAST = 5;
const evMore = new Set();   // ids of races whose details are shown
const evOpen = new Set();   // ids of events whose sessions are shown
const MATCHED = { linked: 'linked by you', race_tag: 'tagged as a race', longest: 'longest session', part: 'split part', multi: 'multisport leg', hardest: 'hardest session that day' };
const srcLinks = (links) => {
  const span = h('span', { className: 'src-links' });
  links.forEach((l, i) => { if (i) span.append(' + '); span.append(h('a', { href: l.url, textContent: sourceName(l.source), target: '_blank', rel: 'noopener noreferrer', title: `Open this activity in ${sourceName(l.source)}` })); });
  return span;
};
// an event's time: one session with a web page links straight to it; several open a list of them under the row
function sessCell(e) {
  const ss = e.sessions || [], txt = e.act_hours ? hmm(e.act_hours) : '–';
  if (!ss.length) return txt;
  if (ss.length === 1 && (ss[0].links || []).length) {
    const l = ss[0].links[0];
    return h('a', { className: 'ev-sess', href: l.url, target: '_blank', rel: 'noopener noreferrer', textContent: txt, title: `Open the activity in ${sourceName(l.source)}` });
  }
  const b = h('button', { type: 'button', className: 'ev-sess', textContent: `${txt} ${evOpen.has(e.id) ? '▴' : '▾'}`, title: `${ss.length} sessions: show them` });
  b.setAttribute('aria-expanded', String(evOpen.has(e.id)));
  b.addEventListener('click', () => { evOpen.has(e.id) ? evOpen.delete(e.id) : evOpen.add(e.id); renderEvents(); });
  return b;
}
function sessRows(e, span) {
  const ss = e.sessions || [];
  const body = ss.map((s) => h('tr', {},
    h('td', { textContent: s.start ? fmtD(t(s.start.slice(0, 10)), { day: 'numeric', month: 'short' }) + ' ' + s.start.slice(11, 16) : '' }),
    h('td', { textContent: s.name || s.uid }),
    h('td', { className: 'n', textContent: s.hours != null ? hmm(s.hours) : '' }),
    h('td', { className: 'n', textContent: s.km ? `${U.dist(s.km, s.km >= 100 ? 0 : 1)} ${U.distUnit()}` : '' }),
    h('td', { className: 'n', textContent: s.tss != null ? `${fmtN(s.tss)} TSS` : '' }),
    h('td', { className: 'how', textContent: MATCHED[s.matched_by] || '' }),
    h('td', {}, (s.links || []).length ? srcLinks(s.links) : s.uid)));
  return h('tr', { className: 'ev-detail' }, h('td', { colSpan: span }, h('table', {}, h('tbody', {}, ...body))));
}
const EV_PLURAL = { race: 'Races', test: 'Tests' };
const evFilter = filterBar($('#ev-bar'), 'ev', {
  search: 'Search events',
  lists: [{ key: 'type', label: 'Type', options: [['', 'All events'], ...counted(cal, (e) => e.type).map(([k, n]) => [k, `${EV_PLURAL[k] || k.charAt(0).toUpperCase() + k.slice(1)} (${n})`])] },
    { key: 'sport', label: 'Sport', options: [['', 'All sports'], ...counted(cal, (e) => e.sport).map(([g]) => [g, g === 'multi' ? 'Multisport' : sportName(g)])] }],
  days: cal.length ? [Math.min(...cal.map((e) => e.t)), Math.max(...cal.map((e) => e.t1))] : [AS_OF, AS_OF],
  changed: () => renderEvents() });
function renderEvents() {
  const on = evFilter.on, all = evAll || evFilter.is();   // filtered: every match, not only the last few
  const list = cal.filter((e) => (!on.type || e.type === on.type) && (!on.sport || e.sport === on.sport) && evFilter.dates(e.t, e.t1) && evFilter.match(e.name, e.type, e.notes || ''));
  $('#ev-bar').hidden = !cal.length;
  if (!cal.length) {
    $('#events').replaceChildren(h('p', { className: 'muted', textContent: 'No events yet. List your races (and camps, illness, injury, tests) in events.csv in the project folder: one row each with name, start and type. See README → Races and events.' }));
  } else if (!list.length) {
    $('#events').replaceChildren(h('p', { className: 'muted', textContent: evFilter.empty('events') }));
  } else {
    const up = list.filter((e) => e.t > AS_OF).sort((a, b) => a.t - b.t), past = list.filter((e) => e.t <= AS_OF).sort((a, b) => b.t - a.t);
    const few = past.filter((e, i) => i < EV_PAST || e.t1 >= AS_OF);   // one still going on always shows
    const cols = ['Date', 'When', 'Event', 'Type', 'Priority', 'Sport', U.distUnit(), `Climb ${U.elevUnit()}`, 'Target', 'Result', 'Time', 'TSS', 'CTL / TSB in'];
    const num = [6, 7, 10, 11, 12];
    const row = (e, cls) => {
      const f = formIn(e), dist = e.distance_km ?? e.act_km, elev = e.elevation_m ?? e.act_elev_m;
      const date = fmtD(e.t, { day: 'numeric', month: 'short', year: 'numeric' }) + (e.t1 > e.t ? ' – ' + fmtD(e.t1, { day: 'numeric', month: 'short' }) : '');
      const name = h('span', { textContent: e.name }); if (e.notes) name.title = e.notes;
      const warm = heatForEvent(e); if (warm) name.append(h('span', { className: 'ev-heat', textContent: warm }));
      if (hasDetails(e) || (LIVE && !e.legacy && e.type === 'race')) {
        const d = h('button', { type: 'button', className: 'tl-ed', textContent: evMore.has(e.id) ? 'Details ▴' : 'Details ▾', title: `Details of ${e.name}` });
        d.setAttribute('aria-expanded', String(evMore.has(e.id)));
        d.addEventListener('click', () => { evMore.has(e.id) ? evMore.delete(e.id) : evMore.add(e.id); renderEvents(); });
        name.append(' ', d);
      }
      if (LIVE && !e.legacy) {
        const b = h('button', { type: 'button', className: 'tl-ed', textContent: 'Edit', title: `Edit ${e.name}` }); b.addEventListener('click', () => openEventForm(e));
        const x = h('button', { type: 'button', className: 'tl-ed', textContent: 'Remove', title: `Remove ${e.name}` }); x.addEventListener('click', () => openRemoveEvent(e));
        name.append(' ', b, ' ', x);
        if (e.t <= AS_OF && (['race', 'test'].includes(e.type) || (e.sessions || []).length)) {
          const l = h('button', { type: 'button', className: 'tl-ed', textContent: 'Activities', title: `Which activities ${e.name} was` }); l.addEventListener('click', () => openEventActivities(e));
          name.append(' ', l);
        }
      }
      const result = e.result || (e.status === 'dnf' ? 'DNF' : e.status === 'dns' ? 'DNS' : e.status === 'finished' ? 'finished' : '');
      const cells = [date, whenText(e), name, e.type, e.type === 'race' ? priBadge(e.priority) : '', e.sport ? (e.sport === 'multi' ? 'multisport' : sportName(e.sport)) : '',
        dist ? U.dist(dist, dist >= 100 ? 0 : 1) : '–', elev ? U.elev(elev) : '–', U.text(e.target), result || (e.t <= AS_OF && (e.type === 'race' || e.type === 'test') && !e.act_n ? 'no session found' : ''),
        sessCell(e), e.act_tss != null ? fmtN(e.act_tss) : '–',
        f ? `${fmtN(f.ctl)} / ${f.tsb != null ? (f.tsb > 0 ? '+' : '') + fmtN(f.tsb) : '–'}${f.plan ? ' (plan)' : ''}` : '–'];
      return h('tr', { className: cls }, ...cells.map((c, i) => c instanceof Node ? h('td', { className: num.includes(i) ? 'n' : i === 1 ? 'when' : '' }, c)
        : h('td', { className: num.includes(i) ? 'n' : i === 1 ? 'when' : '', textContent: c })));
    };
    const divider = (txt) => h('tr', { className: 'div' }, h('td', { colSpan: cols.length, textContent: txt }));
    const rows = (es, cls) => es.flatMap((e) => [row(e, cls), ...(evMore.has(e.id) ? [detailRow(e, cols.length)] : []),
      ...(evOpen.has(e.id) && (e.sessions || []).length > 1 ? [sessRows(e, cols.length)] : [])]);
    const body = h('tbody', {}, ...(up.length ? [divider('Upcoming'), ...rows(up, '')] : []),
      divider(`Today · ${fmtD(AS_OF)}`), ...rows(all ? past : few, 'past'));
    if (!past.length && !evFilter.is()) body.append(h('tr', {}, h('td', { colSpan: cols.length, className: 'muted', textContent: 'Nothing in the past yet.' })));
    $('#events').replaceChildren(h('div', { className: 'scroll' }, h('table', {}, h('thead', {}, h('tr', {}, ...cols.map((c, i) => h('th', { textContent: c, className: num.includes(i) ? 'n' : '' })))), body)));
    if (few.length < past.length && !evFilter.is()) {
      const more = h('button', { type: 'button', className: 'btn', textContent: evAll ? 'Show fewer' : `Show all ${list.length}` });
      more.setAttribute('aria-expanded', String(evAll));
      more.addEventListener('click', () => { evAll = !evAll; renderEvents(); $('#events .ev-more .btn').focus(); });
      $('#events').append(h('div', { className: 'ev-more' }, more));
    }
  }
  const sg = DATA.race_suggestions || [];
  $('#ev-sugg').replaceChildren(...(sg.length ? [
    h('div', { textContent: `${sg.length} session${sg.length > 1 ? 's are' : ' is'} tagged as a race at the source but not in events.csv. ${LIVE ? 'Add those that were' : 'Add a row for each race'} to see it here:` }),
    h('ul', {}, ...sg.slice(-8).reverse().map((x) => h('li', { textContent: `${fmtD(t(x.date))} · ${x.name || sportName(x.sport)} · ${sportName(x.sport).toLowerCase()}, ${hmm(x.hours)}, ${U.dist(x.km)} ${U.distUnit()}, ${x.tss} TSS` }, ...(LIVE ? suggestedRace(x) : []))))] : []));
}
// benchmarks: test events measured alike (metrics.json -> benchmarks), newest first
function renderBench() {
  const bs = DATA.benchmarks || [];
  $('#bench').hidden = !bs.length;
  if (!bs.length) return;
  const mmss = (hrs) => { const s = Math.round(hrs * 3600); return s >= 3600 ? hmm(hrs) : `${Math.floor(s / 60)}:${String(s % 60).padStart(2, '0')}`; };
  const pct = (v) => v == null ? '–' : `${v > 0 ? '+' : ''}${fmtN(100 * v, 1)}%`;
  const cols = ['Date', 'Test', 'Sport', 'Time', U.distUnit(), 'Pace', 'Power avg / NP', 'Implied FTP', 'FTP in force', 'Change', 'HR avg / closing', 'LTHR in force', 'CTL / TSB in'];
  const num = [3, 4, 5, 6, 7, 8, 9, 10, 11, 12];
  const row = (b) => {
    const sport = (g) => !g ? '' : g === 'multi' ? 'multisport' : sportName(g);
    const cells = !b.found ? [fmtD(t(b.date), { day: 'numeric', month: 'short', year: 'numeric' }), b.name, sport(b.sport), 'no session found on its date', '', '', '', '', '', '', '', '', '']
      : [fmtD(t(b.date), { day: 'numeric', month: 'short', year: 'numeric' }), b.name, sport(b.sport), mmss(b.hours), b.km ? U.dist(b.km, 2) : '–',
        b.pace_s_per_km ? U.runPace(b.pace_s_per_km) : '–', b.avg_power_w ? `${fmtN(b.avg_power_w)} / ${fmtN(b.np_w)} W` : '–',
        b.implied_ftp_w ? `${b.implied_ftp_w} W${b.w_per_kg ? ` · ${fmtN(b.w_per_kg, 2)} W/kg` : ''}` : '–', b.ftp_in_force_w ? `${fmtN(b.ftp_in_force_w)} W (${pct(b.vs_in_force)})` : '–', pct(b.change),
        b.avg_hr ? `${fmtN(b.avg_hr)} / ${b.hr_close_10min ? fmtN(b.hr_close_10min) : '–'}` : '–', b.lthr_in_force ? fmtN(b.lthr_in_force) : '–',
        b.ctl_before != null ? `${fmtN(b.ctl_before)} / ${b.tsb_before != null ? (b.tsb_before > 0 ? '+' : '') + fmtN(b.tsb_before) : '–'}` : '–'];
    return h('tr', {}, ...cells.map((c, i) => h('td', { className: num.includes(i) ? 'n' : '', textContent: c })));
  };
  $('#bench-table').replaceChildren(h('table', {}, h('thead', {}, h('tr', {}, ...cols.map((c, i) => h('th', { textContent: c, className: num.includes(i) ? 'n' : '' })))),
    h('tbody', {}, ...bs.slice().reverse().map(row))));
}
// the next A race, else the next race: days to go, and fitness now against the plan's projection for race day
function raceTile() {
  const up = races.filter((e) => e.t > AS_OF && e.status !== 'dns').sort((a, b) => a.t - b.t);
  const e = up.find((r) => r.priority === 'A') || up[0];
  if (!e) return [];
  const f = formIn(e), days = Math.round((e.t - AS_OF) / DAY);
  const c = h('div', { className: 'card tile' }, h('div', { className: 'k' }, h('span', { textContent: e.priority === 'A' ? 'Next A race' : 'Next race' }), e.priority ? priBadge(e.priority) : null),
    h('div', { className: 'v' }, String(days), h('small', { textContent: days === 1 ? ' day' : ' days' })),
    h('div', { className: 'd', textContent: `${e.name} · ${fmtD(e.t, { day: 'numeric', month: 'short' })}` + (f ? (f.plan ? ` · plan CTL ${fmtN(f.ctl)} on the day` : ` · CTL ${fmtN(f.ctl)} going in`) : '') }));
  return [c];
}
const isRace = (a) => (a.source_ids || '').split(' ').some((u) => raceUids.has(u));
const isTest = (a) => (a.source_ids || '').split(' ').some((u) => testUids.has(u));
