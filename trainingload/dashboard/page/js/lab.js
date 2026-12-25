// ---------------- lab tests (ADR 0096): what a laboratory measured, put to use as thresholds and zones only when the athlete says so
const LAB = (DATA.lab_tests || {}).list || [], VO2 = DATA.vo2max || {};
const LAB_SPORT = { bike: 'Cycling', run: 'Running' }, LAB_BY = { bike: 'power', run: 'pace' };
const labSecs = (v) => { const [m, s] = v.split(':'); return +m * 60 + +s; };
const labAt = (e, v) => e.sport === 'run' ? U.runPace(labSecs(v)) : `${v} W`;   // watts, or a pace in the unit chosen
const labName = (e) => `${LAB_SPORT[e.sport]} test, ${fmtD(t(e.date))}`;
const LAB_FIELDS = [['vo2max', 'VO2max', (e, v) => `${v} ml/kg/min`], ['threshold', 'Threshold the lab gave', labAt],
  ['lt2', 'Second threshold (LT2, anaerobic)', labAt], ['lt2_hr', 'Heart rate at LT2', (e, v) => `${v} bpm`], ['lt1', 'First threshold (LT1, aerobic)', labAt], ['lt1_hr', 'Heart rate at LT1', (e, v) => `${v} bpm`],
  ['max_hr', 'Maximum heart rate', (e, v) => `${v} bpm`], ['weight_kg', 'Weight', (e, v) => `${v} kg`],
  ['zones', 'Its zones end at', (e, v) => v.split(' ').map((x) => labAt(e, x)).join(', ')], ['zones_hr', 'Its heart rate zones end at', (e, v) => v.split(' ').join(', ') + ' bpm']];
function labChange(c) {   // a preview's list: every result, or what differs
  const b = c.before, a = c.after, one = (e, k, say) => e[k] ? say(e, e[k]) : '(blank)', plain = (e, v) => v;
  const all = [['date', 'Date', (e, v) => fmtD(t(v))], ['sport', 'Sport', (e, v) => LAB_SPORT[v]], ['lab', 'Lab', plain], ...LAB_FIELDS, ['notes', 'Notes', plain]];
  return h('ul', {}, ...all.filter(([k]) => a && b ? a[k] !== b[k] : (a || b)[k]).map(([k, name, say]) =>
    h('li', { textContent: `${name}: ` + (a && b ? `${one(b, k, say)} → ${one(a, k, say)}` : one(a || b, k, say)) })));
}
function labDialog(e, sport, found) {   // found: what a report said, to check
  const v = e || (found || {}).values || {}, from = (k, hint) => found && found.lines[k] ? `Read from: “${found.lines[k]}”` : hint, run = sport === 'run', num = (name, label) => ({ name, label, type: 'number', value: v[name], hint: from(name) });
  const by = (name, label, hint) => ({ name, label: label + (run ? '' : ', W'), type: run ? 'pace' : 'number', value: v[name], hint: from(name, hint) });
  tlDialog({ title: e ? `Edit ${labName(e)}` : `Add a ${LAB_SPORT[sport].toLowerCase()} lab test`, op: e ? 'lab.edit' : 'lab.add', extra: { sport, ...(e ? { id: e.id } : {}) },
    intro: found ? 'Check each value against your report, and fill in what is missing. Only what you save here is kept, not the report.' : 'Fill in what your report has and leave the rest blank. It changes nothing else until you use it.', fields: [
      { name: 'date', label: 'Date', type: 'date', value: v.date, required: true, hint: from('date') }, { name: 'lab', label: 'Lab', value: v.lab },
      num('vo2max', 'VO2max, ml/kg/min'), num('max_hr', 'Maximum heart rate, bpm'),
      by('lt1', 'First threshold', 'LT1 or VT1, aerobic'), num('lt1_hr', 'Heart rate there, bpm'),
      by('lt2', 'Second threshold', 'LT2 or VT2, anaerobic'), num('lt2_hr', 'Heart rate there, bpm'),
      by('threshold', run ? 'Threshold pace' : 'FTP', 'Only if the lab gave one'), num('weight_kg', 'Weight, kg'),
      { name: 'zones', label: 'Its zones end at' + (run ? '' : ', W'), type: run ? 'pace' : 'text', value: v.zones, wide: true, placeholder: run ? '5:50 5:10 4:45 4:25' : '150 200 235 270', hint: from('zones', 'The top of zones 1 to 4, or 1 to 5 if it has six') },
      { name: 'zones_hr', label: 'Its heart rate zones end at, bpm', value: v.zones_hr, wide: true, placeholder: '130 148 160 172', hint: from('zones_hr') },
      { name: 'notes', label: 'Notes', value: v.notes, wide: true }] });
  if (found && found.notes.length) $('#tl-dlg .intro').after(h('ul', { className: 'tl-out lab-notes' }, ...found.notes.map((n) => h('li', { className: 'warn', textContent: n }))));
}
function labUpload() {   // a report, read on this computer (ADR 0097): what it says fills in the form
  const dlg = $('#tl-dlg'), out = h('div', { className: 'tl-out' }), close = h('button', { type: 'button', className: 'btn', textContent: 'Cancel', onclick: () => dlg.close() });
  const pick = h('input', { type: 'file', accept: '.pdf,image/*', multiple: true }), say = (...x) => out.replaceChildren(...x);
  let asked = 0;
  out.setAttribute('aria-live', 'polite');
  pick.addEventListener('change', async () => {
    const n = ++asked, files = [];
    if (!pick.files.length) return say();
    say(h('div', { className: 'muted', textContent: 'Reading… up to half a minute for a long report.' }));
    for (const f of pick.files) files.push({ name: f.name, data: fitB64(await f.arrayBuffer()) });
    const res = await tlCall('lab/read', { files });
    if (n !== asked || !dlg.open) return;   // another was chosen, or the dialog closed, meanwhile
    if (!res.ok) return say(h('div', { className: 'err', textContent: res.error }));
    const r = res.result, go = (s) => labDialog(null, s, r[s]);
    if (!Object.keys(r.bike.values).length && !Object.keys(r.run.values).length) return say(h('div', { className: 'err', textContent: 'No results were recognised in it. You can fill them in by hand: close this, then + Cycling test or + Running test.' }));
    if (r.sport) return go(r.sport);
    say(h('p', { textContent: 'Which test is it? (For a report with both, do this once for each.)' }), h('div', { className: 'inj-row' }, ...['bike', 'run'].map((s) =>
      h('button', { type: 'button', className: 'btn', textContent: LAB_SPORT[s], onclick: () => go(s) }))));
  });
  dlg.oncancel = null;
  dlg.replaceChildren(h('h2', { id: 'tl-dlg-title', textContent: 'Add a test from its report' }),
    h('p', { className: 'intro', textContent: 'A PDF, or photos of its pages. It is read on this computer and sent nowhere; you check what was found, and only the results you save are kept.' }),
    h('div', { className: 'tl-form' }, h('label', { className: 'wide' }, 'The report', pick)), out, h('div', { className: 'tl-acts' }, close));
  dlg.showModal(); pick.focus();
}
function labThresholds(e) {
  const run = e.sport === 'run';
  tlDialog({ title: 'Use as my thresholds', op: 'thresholds.set', intro: `From your ${LAB_SPORT[e.sport].toLowerCase()} test${e.threshold ? '' : ', with the second threshold as your ' + (run ? 'threshold pace' : 'FTP')}. Change anything before you preview it.`, fields: [
    { name: 'from', label: 'From', type: 'date', value: e.date, required: true },
    run ? { name: 'run_threshold_pace', label: 'Run threshold pace', type: 'pace', value: e.threshold || e.lt2 } : { name: 'ftp_w', label: 'FTP, W', type: 'number', value: e.threshold || e.lt2 },
    { name: run ? 'run_lthr' : 'lthr', label: 'Threshold heart rate, bpm', type: 'number', value: e.lt2_hr }] });
}
function labZones(e, field) {
  const by = field === 'zones' ? LAB_BY[e.sport] : 'hr';
  tlDialog({ title: `Use its zones by ${by === 'hr' ? 'heart rate' : by}`, op: 'zones.set', auto: true, extra: { sport: e.sport, by, method: 'own', tops: e[field].split(' ') },
    intro: 'Kept as shares of the threshold you have now. If you want this test’s thresholds too, use those first.' });
}
function renderLab() {
  if ($('#sec-lab').hidden) return;
  const btn = (text, go) => h('button', { type: 'button', className: 'btn small', textContent: text, onclick: go }), bad = (DATA.lab_tests || {}).problems || 0;
  $('#lab-acts').replaceChildren(...(LIVE && !bad ? [h('button', { type: 'button', className: 'btn', textContent: '+ From a report', onclick: labUpload }),
    ...['bike', 'run'].map((s) => h('button', { type: 'button', className: 'btn', textContent: `+ ${LAB_SPORT[s]} test`, onclick: () => labDialog(null, s) }))] : []));
  $('#lab-list').replaceChildren(...(bad ? [h('p', { className: 'muted', textContent: 'Some of lab_tests.csv can’t be read: tl lab says which lines.' })] : []),
    ...LAB.map((e) => h('div', { className: 'act' }, h('div', { className: 'act-head' }, h('strong', { textContent: labName(e) })), e.lab ? h('div', { className: 'muted', textContent: e.lab }) : null,
      ...LAB_FIELDS.filter(([k]) => e[k]).map(([k, name, say]) => h('div', {}, h('span', { className: 'muted', textContent: name + ': ' }), say(e, e[k]))),
      e.notes ? h('div', { className: 'muted', textContent: e.notes }) : null,
      LIVE && !bad ? h('div', { className: 'inj-row' }, e.threshold || e.lt2 || e.lt2_hr ? btn('Use as thresholds', () => labThresholds(e)) : null,
        e.zones ? btn(`Use its ${LAB_BY[e.sport]} zones`, () => labZones(e, 'zones')) : null, e.zones_hr ? btn('Use its heart rate zones', () => labZones(e, 'zones_hr')) : null,
        btn('Edit', () => labDialog(e, e.sport)), btn('Remove', () => tlDialog({ title: `Remove ${labName(e)}`, intro: 'Undo can bring it back. Thresholds and zones you set from it stay.', op: 'lab.remove', extra: { id: e.id }, auto: true }))) : null)),
    ...(LAB.length || bad ? [] : [h('p', { className: 'muted', textContent: 'No lab tests yet.' })]));
  const sets = ['bike', 'run'].flatMap((s) => [[s, 'lab', LAB.filter((e) => e.sport === s && e.vo2max).map((e) => [t(e.date), +e.vo2max]).reverse()], [s, 'watch', (VO2[s] || []).map(([d, v]) => [t(d), v])]]).filter(([, , v]) => v.length);
  const days = [...new Set(sets.flatMap(([, , v]) => v.map((x) => x[0])))].sort((a, b) => a - b), color = { bike: css('--s1'), run: css('--s2') };
  const name = (s, from) => `${LAB_SPORT[s]}, ${from === 'lab' ? 'lab' : 'your watch’s estimate'}`;
  $('#lab-vo2').hidden = !days.length;
  if (days.length < 2) { $('#lab-chart').textContent = days.length ? sets.map(([s, from, v]) => `${name(s, from)}: ${v[0][1]} on ${fmtD(v[0][0])}`).join(' · ') : ''; legend($('#lab-legend'), []); return; }
  const ys = sets.flatMap(([, , v]) => v.map((x) => x[1])), end = Math.max(AS_OF, days[days.length - 1]);
  legend($('#lab-legend'), sets.map(([s, from]) => [name(s, from), color[s], from === 'lab' ? 'dotk' : undefined]));
  // the estimate holds until the source gives another
  timeChart($('#lab-chart'), { x0: days[0] - 7 * DAY, x1: end + 7 * DAY, panels: [{ height: 170, y: [Math.floor(Math.min(...ys)) - 2, Math.ceil(Math.max(...ys)) + 2], fmt: (x) => x, layers: sets.map(([s, from, v]) =>
    from === 'lab' ? { type: 'dots', values: v, color: color[s], r: 5 } : { type: 'line', values: [...v.flatMap((x, i) => i ? [[x[0], v[i - 1][1]], x] : [x]), [end, v[v.length - 1][1]]], color: color[s], width: 1.8 }) }],
    tooltip: (ms) => { const day = days.reduce((a, b) => Math.abs(b - ms) < Math.abs(a - ms) ? b : a);
      return { x: day, title: fmtD(day), rows: sets.flatMap(([s, from, v]) => { const x = v.find((q) => q[0] === day); return x ? [{ value: fmtN(x[1], 1), label: name(s, from), color: color[s] }] : []; }) }; } });
}
