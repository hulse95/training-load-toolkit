// ---------------- Refresh (ADR 0078): fetch new data and analyse it, from the header. It runs in tl serve, so closing the
// dialog, or this page, doesn't stop it. Only under tl serve.
let refreshBox = null, refreshState = null;   // the dialog's content while it is open, and what the server last said
const refreshButton = () => $('#tl-refresh');
function showRefresh() {
  const b = refreshButton(), s = refreshState;
  b.hidden = false;
  const label = s && s.running ? (s.kind === 'import' ? 'Importing…' : 'Refreshing…') : s && !s.seen ? 'Done: see what came in' : 'Refresh';
  b.replaceChildren('↻', h('span', { className: label === 'Refresh' ? 'rf-label' : '', textContent: ' ' + label }));
  b.ariaLabel = label;
  b.onclick = openRefresh;
}
const cameIn = (r) => r.sources.flatMap((x) => x.came).length;
function refreshResult(s) {
  if (s.error) return [h('div', { className: 'err', textContent: s.error.error }), ...(s.error.details || []).map((d) => h('div', { className: 'muted', textContent: d }))];
  const r = s.result, line = (x) => !x.ok ? h('li', { className: 'warn', textContent: `${x.name}: failed. ${x.error || ''}` })
    : h('li', { className: x.skipped ? 'muted' : '' }, x.skipped ? `${x.name}: skipped. ${x.skipped}` : `${x.name}: ${x.came.join('; ') || 'nothing new'}`,
      ...x.notes.map((n) => h('div', { className: 'warn', textContent: n })));
  return [h('div', { className: 'sum', textContent: cameIn(r) ? 'New data came in.' : r.analysed ? 'Nothing new, but today is now analysed.' : r.sources.some((x) => x.skipped) ? 'Nothing new from what could be fetched.' : 'Nothing new.' }), h('ul', {}, ...r.sources.map(line)),
    h('div', { textContent: `Readiness: ${r.readiness}. ${r.advice}` }), h('div', { className: 'muted', textContent: `Fitness ${fmtN(r.ctl, 1)} · form ${r.tsb > 0 ? '+' : ''}${fmtN(r.tsb, 1)}` }),
    r.findings ? h('div', { className: 'warn', textContent: `${r.findings} to look at on Data & tools.` }) : ''];
}
function drawRefresh() {
  const s = refreshState, shown = refreshBox && refreshBox.isConnected && $('#tl-dlg').open;
  if (shown && !s.running) s.seen = true;   // the next click starts another
  showRefresh();
  if (!shown) return;
  const close = h('button', { type: 'button', className: 'btn', textContent: s.running ? 'Hide' : 'Close' });
  close.addEventListener('click', () => $('#tl-dlg').close());
  const acts = [h('span', { className: 'status', textContent: s.running ? `Working… ${s.seconds} s` : '' }), close];
  if (s.result && s.result.analysed) {
    const go = h('button', { type: 'button', className: 'btn primary', textContent: 'Show the new numbers' });
    go.addEventListener('click', reloadHere); acts.push(go);
  }
  refreshBox.replaceChildren(h('div', { className: 'tl-out', role: 'status' }, ...(s.running ? [h('ul', { className: 'rf-lines' }, ...s.lines.slice(-6).map((x) => h('li', { textContent: x })))] : refreshResult(s))),
    h('div', { className: 'tl-acts' }, ...acts));
}
async function followRefresh() {
  while (refreshState && refreshState.running) {
    await new Promise((f) => setTimeout(f, 1000));
    const res = await tlCall('refresh/state', {});
    refreshState = res.ok ? res.result : { running: false, error: res };
    drawRefresh();
  }
}
function openRefresh() { return openJob('Refresh your data', 'Fetches what is new from your connected sources, then analyses it. You can hide this and carry on; changes wait until it has finished.', () => tlCall('refresh', {})); }
async function openJob(title, intro, begin) {   // a refresh or an import: both run in the background, one at a time
  const dlg = $('#tl-dlg');
  refreshBox = h('div', {}, h('div', { className: 'status', textContent: 'Starting…' }));
  dlg.oncancel = null;
  dlg.replaceChildren(h('h2', { id: 'tl-dlg-title', textContent: refreshState && !refreshState.seen && refreshState.kind === 'import' ? 'Import files' : title }),
    h('p', { className: 'intro', textContent: intro }), refreshBox);
  dlg.showModal();
  if (refreshState && !refreshState.seen) { drawRefresh(); return; }   // running, or finished while hidden
  const res = await begin();
  refreshState = res.ok ? res.result : { running: false, error: res };
  drawRefresh();
  followRefresh();
}
