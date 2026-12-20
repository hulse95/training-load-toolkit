// ---------------- two power meters on one ride (ADR 0054): do the trainer and the bike computer agree?
const METER_LEVEL = { ok: ['good', 'Agree'], info: ['neutral', 'Differ a little'], warn: ['warning', 'Differ'] };
function renderMeters() {
  const M = DATA.power_meters;
  if (!M || !((M.sessions || []).length || M.calibrated)) return;
  const sums = (M.summary || []).map((x) => {
    const [lv, word] = x.compared ? METER_LEVEL[x.level] || METER_LEVEL.info : ['neutral', 'Not compared yet'];
    return h('div', { className: 'act' }, h('div', { className: 'act-head' }, statusBadge(lv, word), h('strong', { textContent: x.devices.join(' and ') }),
      x.calibrated ? h('span', { className: 'pill', textContent: `${x.calibrated.device} × ${x.calibrated.scale}` }) : null),
      h('div', { textContent: x.text }),
      !x.calibrated && ['info', 'warn'].includes(x.level) ? h('div', { className: 'muted' }, 'To count one on the other’s scale: ', h('code', { textContent: `tl power calibrate "${x.devices[1]}" --against "${x.devices[0]}"` })) : null);
  });
  const pct = (v) => v == null ? '–' : (v > 0 ? '+' : '') + v.toFixed(1) + '%';
  const rows = M.sessions.slice().reverse().map((p) => h('tr', {},
    h('td', { textContent: fmtD(t(p.date)) }), h('td', { textContent: p.devices.join(' / ') }),
    h('td', { className: 'num', textContent: p.avg_w.join(' / ') }), h('td', { className: 'num', textContent: p.np_w.map((v) => v ?? '–').join(' / ') }),
    h('td', { className: 'num', textContent: pct(p.diff_pct) + (p.comparable ? '' : ' *') }),
    h('td', { textContent: p.devices[p.uids.indexOf(p.counted)] || '–' })));
  const table = h('table', {}, h('thead', {}, h('tr', {}, ...['Date', 'Devices', 'Avg W', 'NP', 'Second vs first', 'Counted'].map((c) => h('th', { textContent: c })))), h('tbody', {}, ...rows));
  $('#meters').replaceChildren(h('div', { className: 'acts' }, ...sums),
    h('details', {}, h('summary', { textContent: 'Sessions' }), h('div', { className: 'scroll' }, table),
      M.sessions.some((p) => !p.comparable) ? h('p', { className: 'muted', textContent: '* The two recordings differ too much in length to compare; not in the median.' }) : null));
}
