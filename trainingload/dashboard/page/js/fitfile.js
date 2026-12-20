// ---------------- tl serve (ADR 0051): the FIT tools on a file you pick. It goes to tl serve on this computer only,
// which says what it holds and previews a change; Save downloads the new file. Nothing in the data folder changes.
const FIT_PLACE = 'A place: +10m (after the start), -5m (before the end), 12.5km, 3mi, or a time';
const FIT_FIELDS = {
  device: () => [{ name: 'device', label: 'Device', placeholder: 'Edge 830, Wahoo', hint: 'A model name, or the numbers below' },
    { name: 'manufacturer', label: 'Or FIT manufacturer number', type: 'number', step: '1', placeholder: '1 (Garmin)' },
    { name: 'product', label: 'and product number', type: 'number', step: '1' },
    { name: 'serial', label: 'Serial number (blank: keep it)', type: 'number', step: '1' }],
  sport: (c) => [{ name: 'sport', label: 'Sport', type: 'select', options: [['', '–'], ...c.sports.map((s) => [s, s.replace(/_/g, ' ')])] },
    { name: 'sport_numbers', label: 'Or FIT sport,sub-sport numbers', placeholder: '2,58' }],
  shift: () => [{ name: 'by', label: 'Move it by', placeholder: '1h, -30m, 1d2h' },
    { name: 'start', label: 'Or start it at', placeholder: '2026-12-18T07:30+01:00', hint: 'UTC if no offset' },
    { name: 'utc_offset', label: 'The time zone it was in', placeholder: '+01:00', hint: 'Only the time zone: the times stay' }],
  power: () => [{ name: 'scale', label: 'Multiply power by', type: 'number', placeholder: '0.92' },
    { name: 'percent', label: 'Or change it by, %', type: 'number', placeholder: '-8' }],
  spikes: () => [{ name: 'power_max', label: 'Power above, W', type: 'number', step: '1', placeholder: '2000' },
    { name: 'hr_max', label: 'Heart rate above, bpm', type: 'number', step: '1', placeholder: '220' },
    { name: 'cadence_max', label: 'Cadence above, rpm', type: 'number', step: '1', placeholder: '250' }],
  strip: (c) => [{ name: 'what', label: 'Take out', type: 'checks', options: c.strip.map((x) => [x, x.replace(/_/g, ' ')]) }],
  elevation: () => [{ name: 'gain', label: 'Climb to spread over it, m', type: 'number', placeholder: '450' },
    { name: 'height', label: 'Height it starts at, m', type: 'number', placeholder: '0' },
    { name: 'offset', label: 'Or move the elevation up or down, m', type: 'number', placeholder: '25', wide: true }],
  trim: () => [{ name: 'begin', label: 'Keep from', placeholder: '+2m', hint: FIT_PLACE }, { name: 'end', label: 'to', placeholder: '42km' }],
  cut: () => [{ name: 'begin', label: 'Take out from', placeholder: '30km', hint: FIT_PLACE, required: true }, { name: 'end', label: 'to', placeholder: '31.5km', required: true }],
  laps: () => [{ name: 'every', label: 'A lap every', placeholder: '5km, 1mi or 10m' },
    { name: 'at', label: 'Or new laps at', placeholder: '+10m,+25m,40km', hint: 'Places, comma-separated' }],
  merge: (c) => [{ name: 'take', label: 'Take from the second file', type: 'checks', options: c.take.map((x) => [x, x.replace(/_/g, ' ')]) }],
  'fill-gaps': () => [{ name: 'over', label: 'Fill stops longer than, s', type: 'number', step: '1', placeholder: '5' }],
  compare: () => [{ name: 'begin', label: 'Compare from', placeholder: '+10m', hint: 'A time after the start (blank: all they share)' }, { name: 'end', label: 'to', placeholder: '+50m' }],
};
function fitB64(buf) {
  const u = new Uint8Array(buf); let s = '';
  for (let i = 0; i < u.length; i += 0x8000) s += String.fromCharCode.apply(null, u.subarray(i, i + 0x8000));
  return btoa(s);
}
function fitSave(name, b64) {
  const s = atob(b64), u = new Uint8Array(s.length);
  for (let i = 0; i < s.length; i++) u[i] = s.charCodeAt(i);
  const type = /\.(tcx|gpx)$/.test(name) ? 'application/xml' : /\.csv$/.test(name) ? 'text/csv' : 'application/octet-stream';
  const url = URL.createObjectURL(new Blob([u], { type })), a = h('a', { href: url, download: name });
  document.body.append(a); a.click(); a.remove();
  setTimeout(() => URL.revokeObjectURL(url), 60000);
}
const fitTime = (iso) => !iso ? '?' : /T/.test(iso) ? new Date(iso).toLocaleString('en-GB', { weekday: 'short', day: 'numeric', month: 'short', year: 'numeric', hour: '2-digit', minute: '2-digit' }) : String(iso);
const fitHms = (s) => s == null ? '?' : `${Math.floor(s / 3600)}:${String(Math.floor(s / 60) % 60).padStart(2, '0')}:${String(Math.round(s) % 60).padStart(2, '0')}`;
function fitSession(x) {
  return `${(x.sport || '?').replace(/_/g, ' ')}, ${fitTime(x.start)}: ${fitHms(x.total_elapsed_time)}`
    + (x.total_distance != null ? `, ${U.dist(x.total_distance / 1000, 2)} ${U.distUnit()}` : '')
    + (x.avg_power != null ? `, ${fmtN(x.avg_power)} W` : '') + (x.avg_heart_rate != null ? `, ${fmtN(x.avg_heart_rate)} bpm` : '');
}
function fitAbout(r) {
  const rec = r.records, bad = r.findings.filter((x) => x.level !== 'info');
  return [h('div', { className: 'sum', textContent: `${r.name}: ${r.type || 'FIT'} file, ${fmtN(r.bytes / 1024)} KB` }),
    h('ul', {}, ...r.devices.map((d) => h('li', { textContent: `${d.role}: ${d.name || 'unknown device'}${d.software ? ' · software ' + d.software : ''}` })),
      ...r.sessions.map((x) => h('li', { textContent: fitSession(x) })),
      h('li', { textContent: `${r.laps} lap(s), ${rec.count.toLocaleString()} records: ${Object.keys(rec.channels).sort().join(', ').replace(/_/g, ' ') || 'no data channels'}${rec.gps_points ? '; GPS' : '; no GPS'}` }),
      ...r.findings.map((x) => h('li', { className: x.level === 'info' ? 'muted' : 'warn', textContent: x.message }))),
    h('div', { className: bad.length ? 'err' : 'muted', textContent: !r.findings.length ? 'No problems found.' : r.valid ? 'Sound enough to upload.' : 'Garmin Connect or Strava will likely refuse it or read it wrong: try repair.' })];
}
function fitDiff(before, after) {
  const rows = [];
  before.sessions.forEach((b, i) => {
    const a = after.sessions[i] || {};
    for (const k of new Set([...Object.keys(b), ...Object.keys(a)])) if (JSON.stringify(b[k]) !== JSON.stringify(a[k])) rows.push([k.replace(/_/g, ' '), b[k], a[k]]);
  });
  if (before.records !== after.records) rows.push(['records', before.records, after.records]);
  // as a person reads them: times h:mm:ss, distances in the page's units, heights in its elevation unit
  const v = (k, x) => x == null ? '–' : typeof x !== 'number' ? (/T\d/.test(x) ? fitTime(x) : String(x).replace(/_/g, ' '))
    : / time$/.test(k) ? fitHms(x) : / distance$/.test(k) ? `${U.dist(x / 1000, 2)} ${U.distUnit()}`
      : /ascent|descent|altitude/.test(k) ? `${U.elev(x)} ${U.elevUnit()}` : Number.isInteger(x) ? x.toLocaleString() : fmtN(x, 1);
  return rows.length ? h('div', { className: 'scroll' }, h('table', {}, h('thead', {}, h('tr', {}, ...['Session', 'Before', 'After'].map((c) => h('th', { textContent: c })))),
    h('tbody', {}, ...rows.map((r) => h('tr', {}, ...[r[0], v(r[0], r[1]), v(r[0], r[2])].map((c) => h('td', { textContent: c }))))))) : '';
}
function fitResult(r) {
  const box = [];
  if (r.changes) box.push(h('ul', {}, ...r.changes.map((c) => h('li', { textContent: c }))));
  else box.push(h('div', { className: 'sum', textContent: `${r.format.toUpperCase()}: ${r.points.toLocaleString()} point(s)${r.laps ? `, ${r.laps} lap(s)` : ''}${r.columns ? `, ${r.columns} columns` : ''}` }));
  if (r.warnings.length) box.push(h('ul', {}, ...r.warnings.map((w) => h('li', { className: 'warn', textContent: w }))));
  if (r.before) box.push(fitDiff(r.before, r.after));
  box.push(h('div', { className: 'muted', textContent: `Saves as ${r.name} (${fmtN(r.bytes / 1024)} KB), in your Downloads.` }));
  return box;
}
async function openFit(start) {
  const dlg = $('#tl-dlg'), cat = await tlCall('fit/tools', {});
  if (!cat.ok) {
    const ok = h('button', { type: 'button', className: 'btn', textContent: 'Close' }); ok.addEventListener('click', () => dlg.close());
    dlg.replaceChildren(h('h2', { id: 'tl-dlg-title', textContent: 'Work on a FIT file' }), h('div', { className: 'tl-out' }, h('div', { className: 'err', textContent: cat.error })), h('div', { className: 'tl-acts' }, ok));
    return dlg.showModal();
  }
  const C = cat.result, status = h('span', { className: 'status' });
  const pick = h('input', { type: 'file', accept: '.fit,.FIT,.gz' }), more = h('input', { type: 'file', accept: '.fit,.FIT,.gz' });
  const tool = h('select', {}, h('option', { value: '', textContent: 'Choose…' }),
    h('optgroup', { label: 'Look' }, h('option', { value: 'compare', textContent: 'compare: the same ride on 2 to 4 devices, lined up and charted' })),
    h('optgroup', { label: 'Change it' }, ...Object.entries(C.tools).map(([k, d]) => h('option', { value: k, textContent: `${k}: ${d}` }))),
    h('optgroup', { label: 'Another format' }, ...C.formats.map((f) => h('option', { value: 'convert:' + f, textContent: `${f.toUpperCase()}: for a site or app that won’t take FIT` }))));
  const moreLabel = h('label', { className: 'wide', hidden: true }, '', more);
  const form = h('form', { className: 'tl-form', method: 'dialog' }), about = h('div', { className: 'tl-out' }), out = h('div', { className: 'tl-out' });
  const close = h('button', { type: 'button', className: 'btn', textContent: 'Close' });
  const preview = h('button', { type: 'button', className: 'btn', textContent: 'Preview', disabled: true });
  const save = h('button', { type: 'button', className: 'btn primary', textContent: 'Save', hidden: true });
  let file = null, others = [], edits = 0, body = null;
  out.setAttribute('aria-live', 'polite'); about.setAttribute('aria-live', 'polite');
  const changed = () => { edits++; save.hidden = true; preview.disabled = !file || !tool.value; };
  const read = async (f) => {
    if (f.size > C.max_file) throw new Error(`${f.name} is ${fmtN(f.size / 1048576)} MB: the dashboard takes files up to ${fmtN(C.max_file / 1048576)} MB. tl fit in a terminal takes larger ones.`);
    return { name: f.name, data: fitB64(await f.arrayBuffer()) };
  };
  const fail = (box, msg) => box.replaceChildren(h('div', { className: 'err', textContent: msg }));
  pick.addEventListener('change', async () => {
    file = null; out.replaceChildren(); changed();
    if (!pick.files[0]) return about.replaceChildren();
    status.textContent = 'Reading…';
    try { file = await read(pick.files[0]); } catch (e) { status.textContent = ''; return fail(about, e.message); }
    const res = await tlCall('fit/info', { files: [file] }); status.textContent = '';
    if (!res.ok) { file = null; fail(about, res.error); } else about.replaceChildren(...fitAbout(res.result));
    changed();
  });
  more.addEventListener('change', async () => {
    others = []; changed(); moreLabel.dataset.read = '';
    try { for (const f of more.files) others.push(await read(f)); } catch (e) { others = []; fail(out, e.message); }
    moreLabel.dataset.read = String(others.length);   // read: how many (a test waits for it)
  });
  tool.addEventListener('change', () => {
    const k = tool.value, join = k === 'join', cmp = k === 'compare', takes = C.takes_files.includes(k) || cmp;
    form.replaceChildren(...(FIT_FIELDS[k] ? FIT_FIELDS[k](C) : []).map(tlField));
    more.multiple = join || cmp; more.value = ''; others = [];
    dlg.classList.toggle('wide', cmp);
    moreLabel.hidden = !takes; moreLabel.firstChild.textContent = join ? 'The files to join after it (as many as you like, in time order)'
      : cmp ? `The other devices’ files of the same ride (up to ${C.compare_max - 1}); the first file is the reference` : 'The second device’s file, of the same ride';
    out.replaceChildren(k && k !== 'compare' && !k.startsWith('convert:') && !(FIT_FIELDS[k] || takes) ? h('div', { className: 'muted', textContent: C.tools[k] }) : '');
    changed();
  });
  form.addEventListener('input', changed);
  const run = async () => {
    if (preview.disabled || !form.reportValidity()) return;
    const asked = edits, k = tool.value;
    if ((C.takes_files.includes(k) || k === 'compare') && !others.length) return fail(out, k === 'join' ? 'Choose the files to join after it.' : 'Choose the second device’s file.');
    if (k === 'compare') {
      if (others.length > C.compare_max - 1) return fail(out, `Compare takes up to ${C.compare_max} files.`);
      status.textContent = 'Lining them up…'; preview.disabled = true;
      const res = await tlCall('fit/compare', { files: [file, ...others], ...tlCollect(form) });
      preview.disabled = false; status.textContent = '';
      if (asked !== edits) { out.replaceChildren(); status.textContent = 'You changed something: compare again.'; return; }
      return res.ok ? out.replaceChildren(...fcView(res.result)) : fail(out, res.error);
    }
    body = k.startsWith('convert:') ? ['fit/convert', { files: [file], format: k.slice(8) }] : ['fit/edit', { files: [file, ...others], tool: k, options: tlCollect(form) }];
    status.textContent = 'Working…'; preview.disabled = true;
    const res = await tlCall(body[0], { ...body[1], apply: false });
    preview.disabled = false; status.textContent = '';
    if (asked !== edits) { out.replaceChildren(); status.textContent = 'You changed something: preview it again.'; return; }
    if (!res.ok) return fail(out, res.error);
    out.replaceChildren(...fitResult(res.result)); save.hidden = false;
  };
  preview.addEventListener('click', run);
  form.addEventListener('submit', (ev) => { ev.preventDefault(); run(); });
  close.addEventListener('click', () => dlg.close());
  save.addEventListener('click', async () => {
    save.disabled = preview.disabled = true; status.textContent = 'Saving…';
    const res = await tlCall(body[0], { ...body[1], apply: true });
    save.disabled = preview.disabled = false; status.textContent = '';
    if (!res.ok) return fail(out, res.error);
    fitSave(res.result.name, res.result.data);
    status.textContent = `Saved ${res.result.name} to your Downloads.`;
    out.append(h('div', { className: 'muted', textContent: res.result.name.endsWith('.fit')
      ? `To count it here instead of the original: tl ingest ${res.result.name}, then tl data forget the activity it replaces. To upload it, delete the original on Garmin Connect or Strava first: both refuse a second one with the same start.`
      : 'Your original file is unchanged.' }));
  });
  dlg.oncancel = null;
  dlg.replaceChildren(h('h2', { id: 'tl-dlg-title', textContent: 'Work on a FIT file' }),
    h('p', { className: 'intro', textContent: 'Pick a file from your computer: tl serve reads it here, on this computer, and shows what a change would do. Save downloads a new file; the original and your data are left as they are.' }),
    h('div', { className: 'tl-form' }, h('label', { className: 'wide' }, 'The file (.fit or .fit.gz)', pick), h('label', { className: 'wide' }, 'What to do', tool), moreLabel),
    about, form, out, h('div', { className: 'tl-acts' }, status, close, preview, save));
  dlg.showModal(); pick.focus();
  if (start) { tool.value = start; tool.dispatchEvent(new Event('change')); }
}
