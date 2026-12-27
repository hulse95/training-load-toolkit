// ---------------- Data & tools: what looks wrong (tl check, ADR 0044), your corrections, and how to change
// the data underneath. Under tl serve each finding has its buttons; otherwise the command that does it.
// Findings are grouped by type, those that change your numbers most first (ADR 0077).
const CHECKS = {   // order on the page: name, and what it means
  source_ftp: ['Scored on a wrong FTP', 'The source had your FTP wrong for a while, so the load it gave these rides is wrong too. Scoring them on your own FTP uses their power and the FTP you had on the day.'],
  clock: ['Wrong clock', 'Its times can’t be right, so it is left out of your numbers. Correct its times, or leave it out for good.'],
  overlap: ['Counted twice?', 'Two sessions at the same time that both count. If they are one session, leave one out.'],
  intensity: ['Load that doesn’t fit', 'More than anyone can hold for that long: usually an FTP set too low, or a power meter reading high.'],
  fit: ['Load that doesn’t fit', 'Heart rate and the load disagree.'],
  speed: ['Impossible speed', 'Often a wrong distance or time, or a sport recorded as another.'],
  guess: ['Scored by a guess', 'No usable heart rate or power, so the load is a flat rate per hour. Fine for most treks and trips; correct one you remember as harder or easier.'],
};
const ROWS_SHOWN = 5, shownAll = new Set(PLACE.all || []);   // the groups shown whole: kept when a change reloads the page
const live = () => typeof LIVE !== 'undefined' && LIVE;
const cmd = (text) => h('code', { textContent: text });
const btn = (label, go, primary) => { const b = h('button', { type: 'button', className: 'btn' + (primary ? ' primary' : ''), textContent: label }); b.addEventListener('click', go); return b; };
function reviewActivity(uid) { return LOG.find((a) => a.uid === uid); }
function ftpOn(day) {   // the FTP in force on a day, or null before the first
  let v = null;
  for (const [from, value] of DATA.thresholds?.history?.ftp_w || []) if (String(from) <= day) v = value;
  return v;
}
const effectText = (e) => `Fitness (CTL) on ${fmtD(t(e.day))}: ${fmtN(e.before)} → ${fmtN(e.after)}. Today: ${fmtN(e.now_before, 1)} → ${fmtN(e.now_after, 1)}.`;
// The sessions of a finding beside the nearest ones like them: what was recorded, and what each score rests on.
function lookCloser(f) {
  const own = f.uids.map(reviewActivity).filter(Boolean);
  if (!own.length) return h('p', { className: 'muted', textContent: 'Not in this page’s activities.' });
  const mine = new Set(own.map((a) => a.uid)), days = own.map((a) => t(a.start)), lo = Math.min(...days), hi = Math.max(...days);
  const bike = own.every((a) => a.group === 'bike' && a.np), like = LOG.filter((a) => !mine.has(a.uid) && a.group === own[0].group && (bike ? a.np && a.if : a.type === own[0].type));
  const gap = (a) => { const d = t(a.start); return d < lo ? lo - d : d > hi ? d - hi : 0; };
  const near = like.sort((a, b) => gap(a) - gap(b) || b.start.localeCompare(a.start)).slice(0, 4);
  const num = (v, d = 0, unit = '') => v === '' || v == null || !Number.isFinite(Number(v)) ? '–' : fmtN(Number(v), d) + unit;
  const cols = [['Session', (a) => `${fmtD(t(a.start))} ${clip(a.name || a.type.replace(/_/g, ' '), 40)}`], ['Time', (a) => durH(a.hours)],
    ...(bike ? [['Power (NP)', (a) => num(a.np, 0, ' W')]] : [['Distance', (a) => Number(a.km) ? `${num(a.km, 1)} km` : '–']]),
    ['Heart rate', (a) => num(a.avg_hr, 0, ' bpm')],
    ...(bike ? [['Scored on FTP', (a) => Number(a.if) ? num(a.np / a.if, 0, ' W') : '–'], ['Your FTP then', (a) => num(ftpOn(a.start.slice(0, 10)), 0, ' W')]] : []),
    ['Source’s TSS', (a) => num(a.vendor_tss)], ['Counts as', (a) => `${num(a.tss)} TSS`],
    ...(bike ? [['On your FTP', (a) => { const w = ftpOn(a.start.slice(0, 10)); return w ? `${num((a.moving_hours || a.hours) * (a.np / w) ** 2 * 100)} TSS` : '–'; }]] : [['Per hour', (a) => Number(a.hours) ? `${num(a.tss / a.hours)} TSS` : '–']])];
  const row = (a) => h('tr', { className: mine.has(a.uid) ? 'rv-own' : 'rv-near' }, ...cols.map(([, get]) => h('td', { textContent: get(a) })));
  const head = (text) => h('tr', { className: 'rv-sub div' }, h('td', { colSpan: cols.length, textContent: text }));
  const table = h('table', {}, h('thead', {}, h('tr', {}, ...cols.map(([name]) => h('th', { textContent: name })))),
    h('tbody', {}, ...own.sort((a, b) => a.start.localeCompare(b.start)).map(row), ...(near.length ? [head('Nearest sessions like it, to compare'), ...near.map(row)] : [])));
  return h('div', { className: 'scroll' }, table);
}
function findingCard(f, isNew) {
  const acts = f.uids.map((u, i) => [u, reviewActivity(u), (f.names || [])[i] || u]), several = acts.length > 1;
  const buttons = [];
  if (live()) {
    if (f.check === 'source_ftp') buttons.push(btn(several ? `Score all ${acts.length} on my FTP` : 'Score it on my FTP', () => tlDialog({ title: 'Score on your own FTP', op: 'activities.rescore', extra: { activities: f.uids }, auto: true,
      intro: 'The load then comes from each ride’s power and your FTP that day. The source’s data is kept, and Your corrections takes it back.' }), true));
    else if (f.check === 'clock') buttons.push(btn('Leave it out for good', () => openLeaveOut({ uid: f.uids[0], name: 'this recording' })));
    else for (const [, a, name] of acts) if (a) buttons.push(btn(several ? `Correct ${name}` : 'Correct', () => openCorrect(a)), btn(several ? `Leave out ${name}` : 'Leave it out', () => openLeaveOut(a)));
    buttons.push(btn('It’s fine', () => openFine([f])));
  } else buttons.push(h('span', { className: 'muted' }, 'If it’s fine: ', cmd(`tl check ok ${f.id} --note "why" --apply`)),
    f.check === 'source_ftp' ? h('span', { className: 'muted' }, 'If not: ', cmd(`tl activities rescore ${f.uids.join(' ')}`)) : null);
  const more = h('details', {}, h('summary', { textContent: 'Compare with nearby sessions' }));
  more.addEventListener('toggle', () => { if (more.open && more.children.length === 1) more.append(lookCloser(f)); });
  return h('div', { className: 'act rv-find' }, h('div', {}, isNew ? h('span', { className: 'pill', textContent: 'new' }) : null, isNew ? ' ' : null, f.message),
    f.effect ? h('div', { className: 'rv-effect', textContent: `On your FTP: ${effectText(f.effect)}` }) : null, h('div', { className: 'review-acts' }, ...buttons.filter(Boolean)), more);
}
function openFine(list) {
  const n = list.length;
  tlDialog({ title: n === 1 ? 'Mark it as fine' : `Mark all ${n} as fine`, op: 'checks.review', extra: { ids: list.map((f) => f.id) },
    intro: `${n === 1 ? list[0].message + '. ' : ''}Nothing about your numbers changes; ${n === 1 ? 'it isn’t' : 'they aren’t'} raised again. You can take it back under Marked as fine.`,
    fields: [{ name: 'note', label: 'Why (optional)', wide: true, placeholder: 'e.g. a trek without a heart rate strap' }] });
}
function openLeaveOut(a) {
  tlDialog({ title: `Leave out ${a.name || a.type.replace(/_/g, ' ')}`, op: 'activities.leave_out', extra: { activity: a.uid }, auto: true,
    intro: 'It then counts nowhere: not in fitness, volume, records or the plan. The import is kept, and Data & tools brings it back.', fields: [{ name: 'note', label: 'Why (optional)', wide: true }] });
}
// Findings of one type together; guesses by sport as well, so that all the treks are one group.
function findingGroups(F, old) {
  const groups = new Map(), fresh = new Set(F.map((f) => f.id));
  for (const f of [...F, ...old]) {
    const a = f.check === 'guess' ? reviewActivity(f.uids[0]) : null, sport = a ? a.type.replace(/_/g, ' ') : '';
    const key = f.check + ':' + sport;
    if (!groups.has(key)) groups.set(key, { check: f.check, sport, list: [], impact: 0, fresh });
    const g = groups.get(key); g.list.push(f); g.impact += f.impact || 0;
  }
  const order = Object.keys(CHECKS), at = (g) => (order.indexOf(g.check) + 99) % 99;   // one this page doesn't know: last
  return [...groups.values()].sort((a, b) => at(a) - at(b) || b.impact - a.impact);
}
function groupCard(g, again) {   // again: the group before was of the same type, and said what it means
  const [name, why] = CHECKS[g.check] || [g.check, ''], n = g.list.length;
  const cards = g.list.map((f) => findingCard(f, g.fresh.has(f.id))), key = g.check + ':' + g.sport, rest = shownAll.has(key) ? [] : cards.slice(ROWS_SHOWN);
  for (const c of rest) c.hidden = true;
  const all = rest.length ? btn(`Show all ${n}`, () => { shownAll.add(key); for (const c of rest) c.hidden = false; all.remove(); }) : null;
  return h('div', { className: 'rv-group' }, h('div', { className: 'act-head' }, statusBadge('warning', name + (g.sport ? `: ${g.sport}` : '')), h('span', { className: 'muted', textContent: `${n} to look at` }),
    live() && n > 1 ? btn(`All ${n} are fine`, () => openFine(g.list)) : null), again ? null : h('p', { className: 'muted', textContent: why }), ...cards, all);
}
async function showLeftOut(box) {   // what was left out, and the way back (read from the data folder: only under tl serve)
  const res = await tlCall('info/left-out', {}), list = res.ok ? res.result.left_out || [] : [];
  if (!list.length) return;
  box.append(h('details', {}, h('summary', { textContent: `Left out of the analysis (${list.length})` }), h('ul', { className: 'rv-list' }, ...list.map((x) => h('li', {}, `${x.reason || x.uids.join(', ')} `,
    btn('Bring it back', () => tlDialog({ title: 'Bring it back', intro: 'It counts again; the analysis runs again when you apply.', op: 'activities.bring_back', extra: { activities: x.uids }, auto: true })))))));
}
function renderReview() {
  const R = DATA.review || { findings: [], corrections: [], manual: [], problems: [] };
  const F = R.findings || [], groups = findingGroups(F, R.old || []);
  const box = [];
  if (!F.length) box.push(h('p', { className: 'ok', textContent: `Nothing in the last 90 days looks wrong.${groups.length ? ' From before that:' : ''}` }));
  const notes = [];
  if (R.more) notes.push(`${R.more} more, which count for less: tl check --all lists them.`);
  notes.push('A change to past numbers since the last analysis is listed by tl check and tl status.');
  const fine = R.fine || [];
  $('#review-findings').replaceChildren(h('div', { className: 'rv-groups' }, ...box, ...groups.map((g, i) => groupCard(g, i && groups[i - 1].check === g.check))), h('p', { className: 'muted', textContent: notes.join(' ') }),
    fine.length ? h('details', {}, h('summary', { textContent: `Marked as fine (${fine.length})` }), h('ul', { className: 'rv-list' }, ...fine.map((f) => h('li', {}, f.message + (f.note ? ` (${f.note})` : '') + ' ',
      live() ? btn('Look again', () => tlDialog({ title: 'Raise it again', intro: f.message, op: 'checks.reopen', extra: { ids: [f.id] }, auto: true })) : null)))) : '');

  const C = R.corrections || [], M = R.manual || [];
  const what = (c) => [c.sport ? `sport ${c.sport.replace(/_/g, ' ')}` : null, c.tss ? (c.tss === 'ftp' ? 'scored on your FTP' : `TSS ${c.tss}`) : null, c.race != null && c.race !== '' ? `race ${c.race}` : null,
    c.fields.includes('name') ? 'name' : null].filter(Boolean).join(', ');
  const undo = (uid, label, op) => {
    if (!live()) return cmd(op === 'activities.uncorrect' ? `tl activities uncorrect ${uid} --apply` : `tl activities remove ${uid} --apply`);
    const b = h('button', { type: 'button', className: 'btn', textContent: label });
    b.addEventListener('click', () => tlDialog({ title: label, intro: op === 'activities.uncorrect' ? 'The source’s values stand again; the analysis runs again when you apply.' : 'The session you added is taken out; the analysis runs again when you apply.', op, extra: { activity: uid }, auto: true }));
    return b;
  };
  const rows = [...C.map((c) => h('tr', {}, h('td', { textContent: c.name }), h('td', { textContent: what(c) }), h('td', { textContent: c.note || '' }), h('td', { textContent: (c.at || '').slice(0, 10) }), h('td', {}, undo(c.uid, 'Take it back', 'activities.uncorrect')))),
    ...M.map((m) => h('tr', {}, h('td', { textContent: m.name }), h('td', { textContent: 'added by hand' }), h('td', {}), h('td', {}), h('td', {}, undo(m.uid, 'Remove it', 'activities.remove'))))];
  $('#review-corrections').replaceChildren(...(R.problems || []).map((p) => h('p', { className: 'err', textContent: p })),
    rows.length ? h('div', { className: 'scroll' }, h('table', {}, h('thead', {}, h('tr', {}, ...['Activity', 'What you changed', 'Why', 'When', ''].map((x) => h('th', { textContent: x })))), h('tbody', {}, ...rows)))
      : h('p', { className: 'muted', textContent: 'No corrections and no sessions added by hand.' }),
    h('p', { className: 'muted' }, live() ? 'To correct another, use Correct in the activity log.' : 'To correct one: ', live() ? '' : cmd('tl activities correct <uid> --sport strength --rpe 7 --apply')));
  if (live()) showLeftOut($('#review-corrections'));
  renderGuide();
}
const GUIDE = [
  ['An activity counts wrong: sport, load (TSS or RPE), race, name', 'activity_corrections.csv', 'tl activities correct <uid> --sport … --tss … (or Correct in the activity log under tl serve); tl activities uncorrect <uid> takes it back'],
  ['Rides scored on an FTP the source had wrong', 'activity_corrections.csv (tss: ftp)', 'Score on my FTP, beside the finding above (tl serve); or tl activities rescore <uid> …'],
  ['A session no device recorded', 'a manual extract in raw/extracts', 'tl activities add <day> --sport strength --minutes 45 --rpe 7 (or Change → Add a session you did); tl activities remove manual:<id>'],
  ['An activity that shouldn’t count at all: a test ride, a duplicate the toolkit missed', 'hidden from the analysis; the import is kept', 'Leave it out, beside a finding above or under Correct in the activity log (tl serve); or tl data forget <uid>, and tl data unforget <uid> to bring it back'],
  ['Something you fixed in Garmin Connect: a time, a sport, a deleted activity', 'the next pull from Garmin', 'tl refresh picks up the last 14 days; tl pull garmin --full older ones'],
  ['A file that is broken, cut short or on the wrong date', 'your FIT file', 'tl fit repair|shift|trim … <file> writes a fixed copy (Tools → Work on a FIT file); tl ingest <copy>, then tl data forget the original'],
  ['A race, trip, illness or test', 'events.csv', 'tl events add|edit|remove (or + Add event under Races and events); Activities beside a past race, or tl events link <id> <uid>, for the right ones'],
  ['FTP, LTHR, threshold pace from a date', 'config.json → thresholds.history', 'tl thresholds set --from <day> --ftp-w … (or Change → Record a threshold)'],
  ['Two power meters that disagree', 'config.json → power_preference, power_calibration', 'tl power; tl power calibrate <device> --against <device>'],
  ['Which source wins when two recorded the same thing', 'config.json → source_priority, fallback_sources', 'edit config.json, then tl analyse'],
  ['A finding above that is fine', 'data_reviews.csv', 'It’s fine, beside it (tl serve); or tl check ok <id> --note "why"'],
  ['The imports themselves', 'raw/extracts (never edited) and raw/master (worked out from them)', 'not by hand: tl data rebuild makes the master again; tl data trim / retire for old exports'],
  ['What changed, when and by whom', 'change_log.jsonl', 'tl changes (cli, the dashboard, an assistant)'],
];
function renderGuide() {
  $('#review-guide').replaceChildren(h('div', { className: 'scroll' }, h('table', { className: 'guide' },
    h('thead', {}, h('tr', {}, ...['To change', 'It lives in', 'How'].map((x) => h('th', { textContent: x })))),
    h('tbody', {}, ...GUIDE.map(([a, b, c]) => h('tr', {}, h('td', { textContent: a }), h('td', {}, cmd(b)), h('td', { textContent: c })))))),
  h('p', { className: 'muted', textContent: 'Every change previews first and asks before it writes. In a terminal, add --json for one result an assistant can read. All of it is in your data folder; nothing leaves this computer.' }));
}
