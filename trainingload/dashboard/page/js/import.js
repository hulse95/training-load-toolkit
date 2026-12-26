// ---------------- Import (ADR 0105): exports and activity files you pick, sent to tl serve on this computer one at a time as they are
// (an export can be gigabytes), then read and analysed in the background as a refresh is. Only under tl serve.
async function imSend(file) {
  try {
    const r = await fetch('/api/import/file', { method: 'POST', body: file, headers: { 'Content-Type': 'application/octet-stream', 'X-TL-Token': window.TL.token,
      'X-TL-File': encodeURIComponent(file.name), 'X-TL-Modified': String(file.lastModified || 0) } });
    return await r.json();
  } catch (e) { return { ok: false, error: `${file.name} could not be sent: is tl serve still running?` }; }
}
function openImport() {
  if (refreshState && !refreshState.seen) { openRefresh(); return; }   // one is running, or finished while hidden
  const pick = h('input', { type: 'file', multiple: true, accept: '.zip,.csv,.fit,.tcx,.gpx,.gz,.json' }), how = h('div', { className: 'im-how' });
  const go = h('button', { type: 'submit', className: 'btn primary', textContent: 'Import', disabled: true });
  const form = h('form', { className: 'tl-form', id: 'im-form' }, h('label', { className: 'wide' }, 'Files, as you downloaded them', pick), how);
  go.setAttribute('form', 'im-form');
  const d = cxDialog('Import files', 'Your history from another platform, or activity files. They are read on this computer and go nowhere else. A session you already have is counted once.', form, [go]);
  pick.addEventListener('change', () => { go.disabled = !pick.files.length; d.out.replaceChildren(); });
  form.addEventListener('submit', async (ev) => {
    ev.preventDefault();
    if (go.disabled) return;
    const files = [...pick.files], ids = [];
    go.disabled = true; pick.disabled = true; d.out.replaceChildren();
    for (const [i, file] of files.entries()) {
      d.status.textContent = files.length > 1 ? `Copying file ${i + 1} of ${files.length}…` : 'Copying…';
      const res = await imSend(file);
      if (!d.live()) return;
      if (!res.ok) { d.status.textContent = ''; go.disabled = false; pick.disabled = false; d.out.replaceChildren(cxErr(res)); return; }
      ids.push(res.result.id);
    }
    openJob('Import files', 'Reads the files, then analyses what is new. You can hide this and carry on; changes wait until it has finished.', () => tlCall('import', { files: ids }));
  });
  tlCall('info/exports', {}).then((res) => {
    if (!d.live() || !res.ok) return;
    how.replaceChildren(h('p', { textContent: 'How to get your history from:' }), ...res.result.platforms.map((x) => h('details', {}, h('summary', { textContent: x.name }), h('p', { textContent: x.steps }), h('p', { className: 'muted', textContent: x.gives }))),
      h('p', { className: 'muted', textContent: res.result.files }));
  });
}
