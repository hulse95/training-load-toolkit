// ---------------- actions: threshold tests and weigh-ins due for the goal and the plan (ADR 0053)
const ACT_LEVEL = { overdue: ['serious', 'Overdue'], due: ['warning', 'Due'], soon: ['neutral', 'Soon'], planned: ['good', 'Planned'], ok: ['good', 'Up to date'] };
const actDay = (s) => fmtD(t(s), { weekday: 'short', day: 'numeric', month: 'short' });
function actWhen(a) {
  if (a.status === 'planned') return `Planned for ${actDay(a.day)}${a.planned && a.planned !== a.label ? ': ' + a.planned : ''}`;
  const word = { overdue: 'Overdue since', due: 'Due', soon: 'Due', ok: 'Next due' }[a.status];
  return `${word} ${actDay(a.due)}${a.day && a.day !== a.due ? ` · best on ${actDay(a.day)}` : ''}`;
}
function testClash(a) {   // a test planned for today on a day that isn't green
  const s = a.status === 'planned' && t(a.day) === TODAY_MS && TODAY_MS === AS_OF && plannedOn(TODAY_MS).find((x) => x.clash && x.clash.about === 'test');
  return s ? h('div', { className: 'clash', textContent: '! ' + s.clash.text }) : null;
}
// "not confirmed" for a session scored with a threshold a break has put in doubt (ADR 0099), else ''
function inDoubt(a) {
  const x = ((DATA.thresholds || {}).in_doubt || []).find((d) => d.sport === a.group && a.start.slice(0, 10) >= d.since && d.dates.includes(a.start.slice(0, 10)));
  return x ? `${x.sport === 'bike' ? 'FTP' : 'threshold pace'} not confirmed` : '';
}
function hintButtons(a) {   // a threshold a hard session suggests (ADR 0098): look at it, or turn it down
  if (typeof LIVE === 'undefined' || !LIVE) return null;
  const F = { ftp_w: ['FTP, W', 'number'], lthr: ['Threshold heart rate, bpm', 'number'], run_threshold_pace: ['Run threshold pace', 'pace'], run_lthr: ['Run threshold heart rate, bpm', 'number'] };
  return h('div', { className: 'inj-row' },
    a.kind === 'in_doubt' ? '' : h('button', { type: 'button', className: 'btn small', textContent: 'Preview the change', onclick: () => tlDialog({ title: a.temporary ? 'Use a temporary threshold' : 'Record the new threshold', op: 'thresholds.set', auto: true, extra: a.temporary ? { temporary: true } : {},
      intro: U.text(a.why) + ' Change or clear anything before you apply it.',
      fields: [{ name: 'from', label: 'From', type: 'date', value: a.due, required: true }, ...Object.entries(a.values).map(([k, v]) => ({ name: k, label: F[k][0], type: F[k][1], value: v }))] }) }),
    h('button', { type: 'button', className: 'btn small', textContent: 'Not now', onclick: () => tlDialog({ title: 'Leave the threshold as it is', op: 'checks.review', auto: true, extra: { ids: [a.id] },
      intro: a.kind === 'in_doubt' ? 'This note won’t come back until the threshold is measured again or you have another break. A temporary value may still be suggested, if your next sessions point to one.' : 'This suggestion won’t come back. A later session can still give a new one.' }) }));
}
function renderActions() {
  const A = DATA.actions || [];
  if (!A.length) return;
  const rows = A.map((a) => {
    const hint = a.kind === 'threshold', doubt = a.kind === 'in_doubt', [lv, word] = hint ? ['neutral', 'Suggested'] : doubt ? ['neutral', 'Unconfirmed'] : ACT_LEVEL[a.status] || ACT_LEVEL.ok;
    const more = h('details', {}, h('summary', { textContent: 'How' }), h('p', { textContent: a.how }),
      a.record ? h('p', { className: 'muted' }, 'Record it: ', h('code', { textContent: a.record }), units.run_pace === 'mi' && a.record.includes('run-threshold-pace') ? ' (this command takes min:sec per km)' : '') : null);
    return h('div', { className: 'act ' + a.status },
      h('div', { className: 'act-head' }, statusBadge(lv, word), h('strong', { textContent: U.text(a.label) }), a.goal ? h('span', { className: 'pill', textContent: 'goal' }) : null),
      h('div', { textContent: doubt || a.temporary ? `Since ${actDay(a.due)}` : hint ? `From your ${a.sport === 'run' ? 'run' : 'ride'} on ${actDay(a.due)}${a.name ? ': ' + a.name : ''}` : actWhen(a) }), testClash(a), h('div', { className: 'muted', textContent: U.text(a.why) }),
      a.status === 'ok' ? null : more, hint || doubt ? hintButtons(a) : null);
  });
  const todo = A.some((a) => a.kind === 'test' && ['overdue', 'due', 'soon', 'ok'].includes(a.status));
  const btn = typeof LIVE !== 'undefined' && LIVE && todo && DATA.plan_info
    ? h('button', { className: 'btn', type: 'button', textContent: 'Put the tests in my plan', onclick: () => tlDialog({ title: 'Put the tests in your plan', intro: 'Turns an easy session on each test day into the test (in the protocol you use), and an extra test too close to another into threshold work. The previous version is kept.', op: 'plan.tests', auto: true }) })
    : null;
  $('#acts').replaceChildren(...rows);
  $('#acts-tools').replaceChildren(...(btn ? [btn] : todo && DATA.plan_info ? [h('span', { className: 'muted', textContent: 'tl plan tests puts the tests into your plan.' })] : []));
}
