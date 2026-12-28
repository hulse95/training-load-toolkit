// What a race needs you to know (ADR 0113): the facts in its own columns of events.csv, and its routes with their profiles
const RACE_FIELDS = ['website', 'start_time', 'place'];
const raceFields = (e) => [
  { name: 'website', label: 'Website', value: e.website || '', placeholder: 'https://…', wide: true },
  { name: 'start_time', label: 'Start time', type: 'time', value: e.start_time || '' },
  { name: 'place', label: 'Start place', value: e.place || '' },
];
const hasDetails = (e) => RACE_FIELDS.some((k) => e[k] != null && e[k] !== '') || (e.routes || []).length > 0;
function profileChart(r) {
  const W = 640, H = 120, L = 44, B = 18, pts = r.profile, x1 = pts[pts.length - 1][0] || 1, lo = Math.min(...pts.map((p) => p[1])), hi = Math.max(...pts.map((p) => p[1]), lo + 50);
  const X = (km) => L + (W - L - 6) * km / x1, Y = (m) => 6 + (H - B - 6) * (1 - (m - lo) / (hi - lo));
  const svg = el('svg', { viewBox: `0 0 ${W} ${H}`, class: 'race-profile', role: 'img', 'aria-label': `Profile of ${r.name}: from ${U.elev(lo)} to ${U.elev(hi)} ${U.elevUnit()}` });
  const line = pts.map((p) => `${X(p[0]).toFixed(1)},${Y(p[1]).toFixed(1)}`).join(' L');
  el('path', { d: `M${X(0)},${H - B} L${line} L${X(x1)},${H - B} Z`, class: 'area' }, svg);
  el('path', { d: `M${line}`, class: 'line' }, svg);
  const text = (x, y, anchor, s) => { el('text', { x, y, 'text-anchor': anchor }, svg).textContent = s; };
  text(L - 6, 14, 'end', U.elev(hi)); text(L - 6, H - B, 'end', U.elev(lo));
  for (const f of [0, 0.25, 0.5, 0.75, 1]) text(X(x1 * f), H - 4, f === 0 ? 'start' : f === 1 ? 'end' : 'middle', U.dist(x1 * f, x1 * 1 >= 100 ? 0 : 1) + (f === 1 ? ' ' + U.distUnit() : ''));
  return svg;
}
function routeCard(e, r) {
  const facts = [`${U.dist(r.km, r.km >= 100 ? 0 : 1)} ${U.distUnit()}`, r.up_m != null && `${U.elev(r.up_m)} ${U.elevUnit()} up`, r.down_m != null && `${U.elev(r.down_m)} ${U.elevUnit()} down`,
    r.highest_m != null && `highest ${U.elev(r.highest_m)} ${U.elevUnit()}`].filter(Boolean).join(' · ');
  const head = h('div', {}, h('b', { textContent: r.name }), ` ${facts}`);
  if (LIVE) head.append(' ', h('button', { type: 'button', className: 'tl-ed', textContent: 'Remove', title: `Remove the route ${r.name}`,
    onclick: () => tlDialog({ title: `Remove the route ${r.name}`, op: 'events.route_remove', extra: { id: e.id, name: r.name }, auto: true }) }));
  return h('div', { className: 'race-route' }, head, (r.profile || []).length > 1 ? profileChart(r) : null);
}
function addRoute(e) {
  const pick = h('input', { type: 'file', accept: '.gpx' });
  pick.addEventListener('change', async () => {
    const f = pick.files[0];
    if (f) tlDialog({ title: `Add a route to ${e.name}`, intro: `${f.name}. It stays on this computer.`, op: 'events.route_add', extra: { id: e.id, name: f.name, data: fitB64(await f.arrayBuffer()) }, auto: true });
  });
  pick.click();
}
function detailRow(e, span) {
  const facts = h('dl', { className: 'race-facts' }), add = (k, v) => v && facts.append(h('dt', { textContent: k }), h('dd', {}, v));
  if (/^https?:\/\//i.test(e.website || '')) add('Website', h('a', { href: e.website, textContent: e.website.replace(/^https?:\/\/(www\.)?|\/$/gi, ''), target: '_blank', rel: 'noopener noreferrer' }));
  add('Start', [e.start_time, e.place].filter(Boolean).join(', '));
  add('Notes', e.notes);
  const box = h('div', { className: 'race-box' }, facts, ...(e.routes || []).map((r) => routeCard(e, r)));
  if (LIVE && !e.legacy) box.append(h('button', { type: 'button', className: 'btn small', textContent: 'Add a route (GPX)', onclick: () => addRoute(e) }));
  return h('tr', { className: 'ev-detail' }, h('td', { colSpan: span }, box));
}
