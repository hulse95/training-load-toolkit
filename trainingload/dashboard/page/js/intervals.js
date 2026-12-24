// ---------------- each interval of a planned session, as it was done (ADR 0078): in the session's pop-up, under tl serve,
// which reads the second-by-second recording when the pop-up opens
const IV = { on: ['✓', 'on target'], over: ['↑', 'harder'], under: ['↓', 'easier'], short: ['↓', 'stopped early or broken up'], missed: ['✗', 'not done'] };
const IV_SEEN = new Map();   // what the server said, for a pop-up opened again
const ivMin = (s) => (s < 100 ? `${s} s` : `${fmtN(s / 60, s % 60 ? 1 : 0)} min`);
const ivValue = (v, by) => (by === 'power' ? `${fmtN(v)} W` : by === 'hr' ? `${fmtN(v)} bpm` : U.runPace(1000 / v));
const ivTarget = (e, by) => (e.hi ? `${ivValue(e.lo, by).replace(/[ /].*/, '')}–${ivValue(e.hi, by)}` : `${ivValue(e.lo, by)} or harder`);
function intervalTable(m) {
  const E = m.efforts, one = new Set(E.map((e) => ivTarget(e, m.basis))).size === 1, hr = m.basis !== 'hr' && E.some((e) => e.hr);
  const count = Object.keys(IV).map((k) => [E.filter((e) => e.result === k).length, IV[k][1]]).filter(([n]) => n).map(([n, word]) => `${n} ${word}`).join(', ');
  const head = ['', 'Planned', ...(one ? [] : ['Target']), { power: 'Power', speed: 'Pace', hr: 'Heart rate' }[m.basis], ...(hr ? ['HR'] : []), 'At target', ''];
  const row = (e, i) => h('tr', { className: 'iv-' + e.result }, h('th', { textContent: i + 1 }), ...[ivMin(e.seconds), ...(one ? [] : [ivTarget(e, m.basis)]), e.avg == null ? '–' : ivValue(e.avg, m.basis),
    ...(hr ? [e.hr ?? '–'] : []), e.avg == null ? '–' : ivMin(e.in_s)].map((x) => h('td', { textContent: x })), h('td', { className: 'st ' + e.result, textContent: IV[e.result][0], title: IV[e.result][1] }));
  return [h('div', { className: 'did-r' }, h('b', { textContent: 'Intervals' }), `: ${count}${m.extra ? `; ${m.extra} more than planned` : ''}`), one ? h('div', { className: 'muted', textContent: `Target ${ivTarget(E[0], m.basis)}` }) : '',
    h('div', { className: 'iv-scroll' }, h('table', {}, h('thead', {}, h('tr', {}, ...head.map((x) => h('th', { textContent: x })))), h('tbody', {}, ...E.map(row)))),
    m.clear ? '' : h('div', { className: 'muted', textContent: 'No clear intervals in the recording: these are the closest matches.' }),
    m.basis === 'hr' ? h('div', { className: 'muted', textContent: 'By heart rate, which lags: a short interval looks easier than it was.' }) : ''];
}
// into `box`, for the session `s` on day `ms` that activity `uid` was; `after` once its size has changed
async function showIntervals(box, s, ms, uid, after) {
  const day = new Date(ms).toISOString().slice(0, 10), key = [uid, day, s.slot ?? 1].join(' ');
  if (!IV_SEEN.has(key)) {
    box.append(h('div', { className: 'muted', textContent: 'Reading the intervals…' }));
    const res = await tlCall('info/intervals', { activity: uid, date: day, slot: s.slot ?? 1 });
    if (!res.ok) { box.replaceChildren(h('div', { className: 'muted', textContent: res.error || 'The intervals could not be read.' })); after(); return; }
    IV_SEEN.set(key, res.result);
  }
  const { intervals, why } = IV_SEEN.get(key);
  box.replaceChildren(...(intervals ? intervalTable(intervals) : [h('div', { className: 'muted', textContent: why })]));
  after();
}
