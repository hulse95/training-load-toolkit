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
function renderActions() {
  const A = DATA.actions || [];
  if (!A.length) return;
  const rows = A.map((a) => {
    const [lv, word] = ACT_LEVEL[a.status] || ACT_LEVEL.ok;
    const more = h('details', {}, h('summary', { textContent: 'How' }), h('p', { textContent: a.how }),
      a.record ? h('p', { className: 'muted' }, 'Record it: ', h('code', { textContent: a.record })) : null);
    return h('div', { className: 'act ' + a.status },
      h('div', { className: 'act-head' }, statusBadge(lv, word), h('strong', { textContent: a.label }), a.goal ? h('span', { className: 'pill', textContent: 'goal' }) : null),
      h('div', { textContent: actWhen(a) }), testClash(a), h('div', { className: 'muted', textContent: a.why }),
      a.status === 'ok' ? null : more);
  });
  const todo = A.some((a) => a.kind === 'test' && ['overdue', 'due', 'soon', 'ok'].includes(a.status));
  const btn = typeof LIVE !== 'undefined' && LIVE && todo && DATA.plan_info
    ? h('button', { className: 'btn', type: 'button', textContent: 'Put the tests in my plan', onclick: () => tlDialog({ title: 'Put the tests in your plan', intro: 'Turns an easy session on each test day into the test (in the protocol you use), and an extra test too close to another into threshold work. The previous version is kept.', op: 'plan.tests', auto: true }) })
    : null;
  $('#acts').replaceChildren(...rows);
  $('#acts-tools').replaceChildren(...(btn ? [btn] : todo && DATA.plan_info ? [h('span', { className: 'muted', textContent: 'tl plan tests puts the tests into your plan.' })] : []));
}
