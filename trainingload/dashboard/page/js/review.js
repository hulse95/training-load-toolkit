// ---------------- the Data review page: what looks wrong (tl check, ADR 0044), your corrections, and how to change
// the data underneath. Under tl serve each finding has its buttons; otherwise the command that does it.
const CHECK_NAMES = { speed: 'Impossible speed', intensity: 'Load that doesn’t fit', fit: 'Load that doesn’t fit', overlap: 'Counted twice?', guess: 'Scored by a guess', history: 'Past numbers changed' };
const live = () => typeof LIVE !== 'undefined' && LIVE;
const cmd = (text) => h('code', { textContent: text });
function reviewActivity(uid) { return (DATA.recent || []).find((a) => a.uid === uid); }
function renderReview() {
  const R = DATA.review || { findings: [], corrections: [], manual: [], problems: [] };
  const F = R.findings || [];
  const box = [];
  if (!F.length) box.push(h('p', { className: 'ok', textContent: 'Nothing in the last 90 days looks wrong.' }));
  for (const f of F) {
    const acts = (f.uids || []).map((u, i) => {
      const a = reviewActivity(u), name = (f.names || [])[i] || u;
      if (live() && a) { const b = h('button', { type: 'button', className: 'btn', textContent: `Correct ${name}` }); b.addEventListener('click', () => openCorrect(a)); return b; }
      return h('span', { className: 'muted', textContent: name });
    });
    const fine = live()
      ? (() => { const b = h('button', { type: 'button', className: 'btn', textContent: 'It’s fine' });
        b.addEventListener('click', () => tlDialog({ title: 'Mark it as fine', intro: `${f.message} Marked as fine, it isn’t raised again (data_reviews.csv).`, op: 'checks.review', extra: { ids: [f.id] },
          fields: [{ name: 'note', label: 'Why it’s fine (optional)', wide: true, placeholder: 'e.g. a ferry crossing' }] })); return b; })()
      : h('span', { className: 'muted' }, 'If it’s fine: ', cmd(`tl check ok ${f.id} --note "why" --apply`));
    box.push(h('div', { className: 'act' },
      h('div', { className: 'act-head' }, statusBadge('warning', CHECK_NAMES[f.check] || f.check), h('strong', { textContent: fmtD(t(f.date)) })),
      h('div', { textContent: f.message }), h('div', { className: 'review-acts' }, ...acts, fine)));
  }
  const notes = [];
  if (R.more) notes.push(`${R.more} more: tl check lists them all.`);
  if (R.older) notes.push(`${R.older} older than 90 days: tl check --all.`);
  if (R.reviewed) notes.push(`${R.reviewed} marked as fine before.`);
  notes.push('A change to past numbers since the last analysis is listed by tl check and tl status.');
  $('#review-findings').replaceChildren(h('div', { className: 'acts' }, ...box), h('p', { className: 'muted', textContent: notes.join(' ') }));

  const C = R.corrections || [], M = R.manual || [];
  const what = (c) => [c.sport ? `sport ${c.sport.replace(/_/g, ' ')}` : null, c.tss ? `TSS ${c.tss}` : null, c.race != null && c.race !== '' ? `race ${c.race}` : null,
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
  renderGuide();
}
const GUIDE = [
  ['An activity counts wrong: sport, load (TSS or RPE), race, name', 'activity_corrections.csv', 'tl activities correct <uid> --sport … --tss … (or Correct in the activity log under tl serve); tl activities uncorrect <uid> takes it back'],
  ['A session no device recorded', 'a manual extract in raw/extracts', 'tl activities add <day> --sport strength --minutes 45 --rpe 7 (or Change → Add a session you did); tl activities remove manual:<id>'],
  ['An activity that shouldn’t count at all: a test ride, a duplicate the toolkit missed', 'hidden from the analysis; the import is kept', 'tl data forget <uid> (tl data deleted lists them, and brings one back)'],
  ['Something you fixed in Garmin Connect: a time, a sport, a deleted activity', 'the next pull from Garmin', 'tl refresh picks up the last 14 days; tl pull garmin --full older ones'],
  ['A file that is broken, cut short or on the wrong date', 'your FIT file', 'tl fit repair|shift|trim … <file> writes a fixed copy (Tools → Work on a FIT file); tl ingest <copy>, then tl data forget the original'],
  ['A race, trip, illness or test', 'events.csv', 'tl events add|edit|remove (or Change → Add an event); tl events link <id> <uid> for the right activity'],
  ['FTP, LTHR, threshold pace from a date', 'config.json → thresholds.history', 'tl thresholds set --from <day> --ftp-w … (or Change → Record a threshold)'],
  ['Two power meters that disagree', 'config.json → power_preference, power_calibration', 'tl power; tl power calibrate <device> --against <device>'],
  ['Which source wins when two recorded the same thing', 'config.json → source_priority, fallback_sources', 'edit config.json, then tl analyse'],
  ['A finding above that is fine', 'data_reviews.csv', 'tl check ok <id> --note "why"'],
  ['The imports themselves', 'raw/extracts (never edited) and raw/master (worked out from them)', 'not by hand: tl data rebuild makes the master again; tl data trim / retire for old exports'],
  ['What changed, when and by whom', 'change_log.jsonl', 'tl changes (cli, the dashboard, an assistant)'],
];
function renderGuide() {
  $('#review-guide').replaceChildren(h('div', { className: 'scroll' }, h('table', { className: 'guide' },
    h('thead', {}, h('tr', {}, ...['To change', 'It lives in', 'How'].map((x) => h('th', { textContent: x })))),
    h('tbody', {}, ...GUIDE.map(([a, b, c]) => h('tr', {}, h('td', { textContent: a }), h('td', {}, cmd(b)), h('td', { textContent: c })))))),
  h('p', { className: 'muted', textContent: 'Every change previews first and asks before it writes. In a terminal, add --json for one result an assistant can read. All of it is in your data folder; nothing leaves this computer.' }));
}
