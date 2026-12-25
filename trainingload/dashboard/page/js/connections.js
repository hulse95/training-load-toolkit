// ---------------- Connections (ADR 0094): the services your data comes from. Under tl serve a key is typed here, sent only to
// tl serve on this computer, and kept in the keychain: it isn't stored in the page or shown again.
const CX_SAVED = [['Garmin Connect', 'tl connect garmin'], ['Strava', 'tl connect strava'], ['Google Calendar', 'tl connect google-calendar']];
const cxErr = (res) => h('div', { className: 'err', textContent: [res.error, ...(res.details || [])].join(' ') });
const cxLink = (href, text) => h('a', { href, target: '_blank', rel: 'noopener noreferrer', textContent: text });
const cxSecret = (name, label, type = 'password') => h('label', { className: 'wide' }, label, h('input', { type, name, required: true, autocomplete: 'off', spellcheck: false }));
let cxOpen = 0;   // the dialog open now: an answer for an earlier one is dropped
function cxDialog(title, intro, form, acts) {
  const dlg = $('#tl-dlg'), me = ++cxOpen, out = h('div', { className: 'tl-out', role: 'status' }), status = h('span', { className: 'status' });
  const close = h('button', { type: 'button', className: 'btn', textContent: 'Cancel', onclick: () => dlg.close() }), bar = h('div', { className: 'tl-acts' }, status, close, ...acts);
  dlg.oncancel = null;
  dlg.replaceChildren(h('h2', { id: 'tl-dlg-title', textContent: title }), h('p', { className: 'intro', textContent: intro }), form, out, bar);
  dlg.addEventListener('close', () => { form.querySelectorAll('input[type=password]').forEach((x) => { x.value = ''; }); }, { once: true });
  if (!dlg.open) dlg.showModal();
  return { dlg, out, status, bar, close, live: () => me === cxOpen && dlg.open && form.isConnected };
}
function cxDone(d, form, text, more = []) {
  const go = h('button', { type: 'button', className: 'btn primary', textContent: 'Fetch my data now', onclick: () => { d.dlg.close(); openRefresh(); } });
  form.remove(); d.status.textContent = ''; d.close.textContent = 'Close';
  d.out.replaceChildren(h('div', { className: 'sum', textContent: text }), ...more);
  d.bar.replaceChildren(d.status, d.close, go);
  renderConnections();
}
function cxKey(s) {
  const go = h('button', { type: 'submit', className: 'btn primary', textContent: 'Connect' });
  const form = h('form', { className: 'tl-form', id: 'cx-form' }, h('p', { className: 'wide' }, '1. ', cxLink(s.page, `Open ${s.name}’s API key page`), ', choose Create Key, accept the terms and pick an expiry. The key is shown once: copy it.'),
    cxSecret('key', '2. Paste the key'), h('label', { className: 'wide' }, '3. The expiry you chose', h('select', { name: 'days' }, h('option', { value: '', textContent: 'Not sure' }), ...s.days.map((n) => h('option', { value: n, textContent: `${n} days` })))));
  go.setAttribute('form', 'cx-form');
  const d = cxDialog(`Connect ${s.name}`, cxKept(), form, [go]);
  form.addEventListener('submit', async (ev) => {
    ev.preventDefault();
    if (go.disabled) return;
    const body = { service: s.key, key: form.elements.key.value.trim(), days: Number(form.elements.days.value) || null };
    form.elements.key.value = ''; go.disabled = true; d.out.replaceChildren(); d.status.textContent = `Checking it with ${s.name}…`;
    const res = await tlCall('connections/key', body);
    if (!d.live()) { renderConnections(); return; }
    go.disabled = false; d.status.textContent = '';
    if (res.ok) cxDone(d, form, `${s.name} is connected.`); else d.out.replaceChildren(cxErr(res));
  });
}
function cxApp(s) {
  const go = h('button', { type: 'submit', className: 'btn primary', textContent: 'Continue' });
  const form = h('form', { className: 'tl-form', id: 'cx-form' }, h('p', { className: 'wide' }, '1. ', cxLink(s.page, `Open ${s.name}’s app page`), `. ${s.steps}`),
    ...[s.note, s.terms].filter(Boolean).map((x) => h('p', { className: 'wide muted', textContent: x })), cxSecret('client_id', '2. Client ID', 'text'), cxSecret('client_secret', '3. Client secret'));
  go.setAttribute('form', 'cx-form');
  const d = cxDialog(`Connect ${s.name}`, cxKept(), form, [go]);
  form.addEventListener('submit', async (ev) => {
    ev.preventDefault();
    if (go.disabled) return;
    const body = { service: s.key, client_id: form.elements.client_id.value.trim(), client_secret: form.elements.client_secret.value.trim() };
    form.elements.client_secret.value = ''; go.disabled = true; d.out.replaceChildren(); d.status.textContent = 'Checking…';
    const res = await tlCall('connections/app', body);
    if (!d.live()) { if (res.ok) tlCall('connections/stop', {}); return; }
    go.disabled = false; d.status.textContent = '';
    if (!res.ok) { d.out.replaceChildren(cxErr(res)); return; }
    form.hidden = true; go.hidden = true; d.status.textContent = 'Waiting for your approval…';
    d.out.replaceChildren(h('p', {}, h('strong', {}, cxLink(res.result.url, `4. Approve access at ${s.name}`))), h('p', { className: 'muted', textContent: s.approve }));
    d.dlg.addEventListener('close', () => tlCall('connections/stop', {}), { once: true });
    let now = res;
    while (d.live() && now.ok && ['waiting', 'finishing'].includes(now.result.stage)) { await new Promise((f) => setTimeout(f, 1000)); now = await tlCall('connections/state', {}); }
    if (!d.live()) { renderConnections(); return; }
    if (now.ok && now.result.stage === 'done') { cxDone(d, form, `${s.name} is connected.`, cxCalendars(now.result.calendars)); return; }
    form.hidden = false; go.hidden = false; d.status.textContent = ''; d.out.replaceChildren(cxErr(now.ok ? { error: now.result.error || 'It was stopped; nothing saved.' } : now));
  });
}
function cxCalendars(list) {   // which of the account's calendars to read
  if (!list || list.length < 2) return [];
  const said = h('span', { className: 'status' }), box = h('div', { className: 'checks' }, ...list.map((c, i) => h('label', {}, h('input', { type: 'checkbox', value: c.id, checked: !i }), ' ' + c.name)));
  return [h('p', { textContent: 'Which calendars should it read?' }), box, h('div', { className: 'inj-row' }, h('button', { type: 'button', className: 'btn small', textContent: 'Read these', onclick: async () => {
    const res = await tlCall('connections/calendars', { ids: [...box.querySelectorAll('input')].filter((x) => x.checked).map((x) => x.value) });
    said.textContent = res.ok ? `Reads ${res.result.reads.join(', ')}.` : res.error;
  } }), said)];
}
function cxDisconnect(s) {
  const go = h('button', { type: 'button', className: 'btn primary', textContent: 'Disconnect' }), form = h('div');
  const d = cxDialog(`Disconnect ${s.name}?`, 'Removes its key or access from the keychain. The data you already have stays; new data stops coming in until you connect it again.', form, [go]);
  go.addEventListener('click', async () => {
    go.disabled = true;
    const res = await tlCall('connections/disconnect', { service: s.key });
    if (!d.live()) { renderConnections(); return; }
    if (!res.ok) { go.disabled = false; d.out.replaceChildren(cxErr(res)); return; }
    go.remove(); d.close.textContent = 'Close'; renderConnections();
    d.out.replaceChildren(h('div', { className: 'sum', textContent: `${s.name} is disconnected.` }), s.asks === 'key' ? h('p', {}, 'The key itself still exists until you delete it at ', cxLink(s.page, s.name), '.') : '');
  });
}
let cxKeeps = null;
const cxKept = () => `What you enter goes to tl serve on this computer and into ${cxKeeps === 'macOS keychain' ? 'your Mac’s keychain' : 'this computer’s keychain'}. It is never written to a file or shown again.`;
function cxCard(s) {
  const btn = (text, go) => h('button', { type: 'button', className: 'btn small', textContent: text, ariaLabel: `${text} ${s.name}`, onclick: go }), said = h('span', { className: 'status', role: 'status' });
  const connect = () => (s.asks === 'key' ? cxKey(s) : cxApp(s)), day = (d) => fmtD(t(d));
  const test = async () => { said.textContent = 'Signing in…'; const res = await tlCall('connections/test', { service: s.key }); said.textContent = res.ok ? 'It works.' : res.error; };
  const facts = [s.last ? `last data ${day(s.last)}` : '', s.expires ? `key expires ${day(s.expires)}` : ''].filter(Boolean).join(' · ');
  return h('div', { className: 'act' }, h('div', { className: 'act-head' }, statusBadge(...(s.attention ? ['warning', 'Needs a new key'] : s.connected ? ['good', 'Connected'] : ['neutral', 'Not connected'])), h('strong', { textContent: s.name })),
    facts ? h('div', { className: 'muted', textContent: facts }) : null, s.attention ? h('div', { className: 'warn', textContent: s.attention }) : null, s.connected && s.unused ? h('div', { className: 'warn', textContent: s.unused }) : null,
    h('div', { className: 'inj-row' }, ...(!cxKeeps ? [] : s.connected ? [btn('Test', test), btn(s.asks === 'key' ? 'Replace key' : 'Connect again', connect), btn('Disconnect', () => cxDisconnect(s))] : [btn('Connect', connect)]), said));
}
async function renderConnections() {
  const box = $('#cx-list'), desc = $('#cx-desc');
  if (!LIVE) {
    desc.textContent = 'Where your data comes from. This page is a saved copy: run tl serve to connect a service here, or use its command in a terminal.';
    box.replaceChildren(...CX_SAVED.map(([name, c]) => h('div', { className: 'act' }, h('strong', { textContent: name }), cmd(c))));
    return;
  }
  if (!cxShown()) return;   // asked when its page is opened, not at every load: each answer reads the keychain
  desc.textContent = 'Where your data comes from. Keys are kept in this computer’s keychain, never in a file.';
  const res = await tlCall('connections/list', {});
  if (!res.ok) { box.replaceChildren(cxErr(res)); return; }
  cxKeeps = res.result.keeps;
  box.replaceChildren(...(cxKeeps ? [] : [h('div', { className: 'warn', textContent: 'This computer has no keychain tl can use, so nothing can be connected here. On Linux or Windows, install the keyring package.' })]), ...(res.result.services || []).map(cxCard));
}
const cxShown = () => $('#sec-connections').dataset.tab === curTab;
// back from the terminal or the service's page: what is connected may have changed
addEventListener('focus', () => { if (LIVE && !$('#tl-dlg').open) renderConnections(); });
