// ---------------- the canvas (ADR 0085): each tile (.mod) has a page, a place in its order and a width in twelfths. The
// markup is the default. What the athlete changed is in their data folder (dashboard_layout.json), written by tl serve; the
// dashboard.html file shows it as it was when the file was made.
const LAY_SAVED = LIVE && 'layout' in window.TL ? window.TL.layout : DATA && DATA.layout;
const MODS = [...document.querySelectorAll('#canvas > .mod')], modOf = new Map(MODS.map((m) => [m.id, m]));
const HOME = MODS.map((m) => ({ id: m.id, tab: m.dataset.tab, cols: Number(m.dataset.cols), widths: m.dataset.widths.split(' ').map(Number) }));
const homeOf = new Map(HOME.map((o) => [o.id, o])), LAY_TABS = [...new Set(HOME.map((o) => o.tab))];
// pages to work on, not to arrange: their tiles stay as they are, and no other can be put there
const layFixed = (k) => k === 'log' || k === 'data', layOwn = (id) => homeOf.has(id) && !layFixed(homeOf.get(id).tab);
const WIDTH_NAMES = { 4: ['⅓', 'A third'], 6: ['½', 'Half'], 8: ['⅔', 'Two thirds'], 12: ['Full', 'Full width'] };
const WIDE = matchMedia('(min-width: 1001px)');   // below it every tile is full width (styles.css)
let layEditing = false, layUndo = [], layDirty = false;

// what was saved, with anything this version doesn't know left out: {tabs: {page: [ids in order]} or null, w: {id: columns}}
let lay = (() => {
  const got = LAY_SAVED, out = { tabs: null, w: {} }, seen = new Set();
  if (!got || typeof got !== 'object') return out;
  if (got.tabs && typeof got.tabs === 'object') {
    out.tabs = {};
    for (const k of LAY_TABS) out.tabs[k] = (Array.isArray(got.tabs[k]) && !layFixed(k) ? got.tabs[k] : []).filter((id) => layOwn(id) && !seen.has(id) && seen.add(id));
  }
  for (const [id, w] of Object.entries(got.w || {})) if (layOwn(id) && homeOf.get(id).widths.includes(w)) out.w[id] = w;
  return out;
})();
// every tile's id by page, in order. One the saved order lacks (a new version's) comes after its neighbour on its own page
function layOrder(from = lay.tabs) {
  const out = Object.fromEntries(LAY_TABS.map((k) => [k, [...((from || {})[k] || [])]])), have = new Set(Object.values(out).flat());
  HOME.forEach((o, i) => {
    if (have.has(o.id)) return;
    const before = HOME.slice(0, i).reverse().find((p) => p.tab === o.tab && out[o.tab].includes(p.id));
    out[o.tab].splice(before ? out[o.tab].indexOf(before.id) + 1 : 0, 0, o.id); have.add(o.id);
  });
  return out;
}
// The tiles into that order. The document's own order changes, not just what is seen: Tab and a screen reader follow it.
function layPlace() {
  const order = layOrder(), canvas = $('#canvas');
  let at = canvas.firstElementChild;
  for (const k of LAY_TABS) for (const id of order[k]) {
    const m = modOf.get(id);
    m.dataset.tab = k;
    if (m === at) at = at.nextElementSibling; else canvas.insertBefore(m, at);
  }
}
const layCols = (id) => lay.w[id] || homeOf.get(id).cols;
// The rows of the page shown: a row with room left is filled by its last tile without a width of the athlete's own.
function layRows() {
  const rows = [];
  let row = null;
  for (const m of sections) {
    const w = layCols(m.id);
    if (!row || row.sum + w > 12) rows.push(row = { sum: 0, mods: [] });
    row.sum += w; row.mods.push(m);
  }
  return rows;
}
function layFill() {
  for (const row of layRows()) {
    const grows = row.mods.filter((m) => !lay.w[m.id]).at(-1);
    for (const m of row.mods) m.style.setProperty('--w', layCols(m.id) + (m === grows ? 12 - row.sum : 0));
  }
  if (layEditing) sections.forEach(paintBar);
}

// ---- changes
const laySay = (text) => { $('#lay-say').textContent = text; };
const pageName = (k) => TABS.find(([x]) => x === k)[1];
const modName = (id) => modOf.get(id).dataset.nav;
function layPlain() {   // an order that is the default's isn't kept: a later version's default then applies
  const plain = JSON.stringify(layOrder()) === JSON.stringify(layOrder(null));
  if (plain) lay.tabs = null;
}
function laySave() {
  layDirty = true;
  laySend(false);
}
// One save at a time, the newest layout next: an older one can't arrive last. done: the dashboard.html file is drawn again
let laySending = false, layNext = null;
async function laySend(done) {
  layNext = { layout: lay.tabs || Object.keys(lay.w).length ? JSON.parse(JSON.stringify({ v: 1, ...lay })) : null, done: done || !!(layNext && layNext.done) };
  if (laySending) return;
  laySending = true;
  while (layNext) {
    const body = layNext;
    layNext = null;
    const r = await tlCall('layout', body);
    layHelp(r.ok ? LAY_HELP : `Not saved: ${r.error}`, !r.ok);
    if (!r.ok) { laySay(`Not saved: ${r.error}`); $('#lay-bar').hidden = false; }
  }
  laySending = false;
}
const LAY_HELP = $('#lay-help').textContent;
function layHelp(text, bad) { $('#lay-help').textContent = text; $('#lay-bar').classList.toggle('told', !!bad); }
// change(lay) changes the layout; the page follows, and Undo takes it back
function layChange(change, said, focus) {
  const was = JSON.stringify(lay);
  change();
  layPlain();
  if (JSON.stringify(lay) === was) return;
  laySave();
  layUndo.push(was);
  layShow(said, focus);
}
function layShow(said, focus) {
  layPlace(); syncTab(curTab);
  $('#lay-undo').disabled = !layUndo.length;
  if (focus && focus.isConnected && focus.offsetParent) focus.focus({ preventScroll: true });   // moving an element drops its focus
  laySay(said);
}
// a tile next to another (ref) on a page, or at the page's end without one
function layMove(id, tab, ref, after, widths, focus) {
  layChange(() => {
    const order = layOrder();
    for (const k of LAY_TABS) order[k] = order[k].filter((x) => x !== id);
    order[tab].splice(ref ? order[tab].indexOf(ref) + (after ? 1 : 0) : order[tab].length, 0, id);
    lay.tabs = order; Object.assign(lay.w, widths || {});
  }, '', focus);
  const m = modOf.get(id), here = onTab(tab);
  laySay(`${modName(id)}: ${tab === curTab ? '' : 'moved to '}${pageName(tab)}, ${here.indexOf(m) + 1} of ${here.length}`);
  m.classList.add('moved'); setTimeout(() => m.classList.remove('moved'), 900);
}
function layStep(id, by, focus) {   // one place earlier or later among the tiles shown
  const to = sections[sections.indexOf(modOf.get(id)) + by];
  if (!to) return;
  layMove(id, curTab, to.id, by > 0, null, focus);
  modOf.get(id).scrollIntoView({ block: 'nearest' });
}
const layWidth = (id, w, focus) => layChange(() => { lay.w[id] = w; }, `${modName(id)}: ${WIDTH_NAMES[w][1].toLowerCase()}`, focus);

// ---- each tile's bar while editing. Everything a drag does has a button too (WCAG 2.2, 2.5.7)
function modBar(m) {
  const o = homeOf.get(m.id), name = m.dataset.nav, bar = h('div', { className: 'mod-bar' });
  const dots = el('svg', { viewBox: '0 0 10 16', 'aria-hidden': 'true' });
  for (const y of [3, 8, 13]) for (const x of [3, 7]) el('circle', { cx: x, cy: y, r: 1.3 }, dots);
  const grip = h('button', { type: 'button', className: 'mod-grip', title: 'Drag to move, or use the arrow keys' }, dots, h('span', { textContent: name }));
  grip.setAttribute('aria-label', `Move ${name}: arrow keys`);
  grip.addEventListener('keydown', (ev) => {
    const by = { ArrowUp: -1, ArrowLeft: -1, ArrowDown: 1, ArrowRight: 1 }[ev.key];
    if (by) { ev.preventDefault(); layStep(m.id, by, grip); }
  });
  const step = (text, label, by) => {
    const b = h('button', { type: 'button', textContent: text, title: label }); b.dataset.step = by; b.setAttribute('aria-label', `${label}: ${name}`);
    b.addEventListener('click', () => layStep(m.id, by, b)); return b;
  };
  bar.append(grip, step('↑', 'Move earlier', -1), step('↓', 'Move later', 1));
  if (o.widths.length > 1) {
    const seg = h('span', { className: 'mod-widths' }); seg.setAttribute('role', 'group'); seg.setAttribute('aria-label', `Width of ${name}`);
    for (const w of o.widths) {
      const b = h('button', { type: 'button', textContent: WIDTH_NAMES[w][0], title: WIDTH_NAMES[w][1] }); b.dataset.w = w; b.setAttribute('aria-label', WIDTH_NAMES[w][1]);
      b.addEventListener('click', () => layWidth(m.id, w, b)); seg.append(b);
    }
    bar.append(seg);
  }
  const pick = h('select', {}, ...LAY_TABS.filter((k) => !layFixed(k)).map((k) => h('option', { value: k, textContent: pageName(k) })));
  pick.addEventListener('change', () => {   // the tile leaves this page: go on from the one that takes its place
    const i = sections.indexOf(m);
    layMove(m.id, pick.value, null, false);
    const next = sections[Math.min(i, sections.length - 1)];
    (next ? next.querySelector('.mod-grip') : $('#lay-done')).focus({ preventScroll: true });
  });
  bar.append(h('label', {}, 'Page', pick));
  return bar;
}
function paintBar(m) {
  const bar = m.querySelector(':scope > .mod-bar'), i = sections.indexOf(m);
  if (!bar) return;
  bar.querySelector('[data-step="-1"]').disabled = i === 0; bar.querySelector('[data-step="1"]').disabled = i === sections.length - 1;
  bar.querySelectorAll('[data-w]').forEach((b) => b.setAttribute('aria-pressed', String(Number(b.dataset.w) === Number(m.style.getPropertyValue('--w')))));
  bar.querySelector('select').value = m.dataset.tab;
}
function layEdit(on) {
  if (!LIVE) {   // a file can't write to the data folder
    layHelp('Your layout is kept with your data, and this file can only show it. Run tl serve and choose Edit layout there.', true);
    $('#lay-bar').classList.add('closed'); $('#lay-bar').hidden = !on; $('#lay-btn').setAttribute('aria-expanded', String(on));
    if (on) laySay($('#lay-help').textContent);
    return;
  }
  if (on === layEditing) { if (!on) $('#lay-bar').hidden = true; return; }
  layEditing = on;
  if (on) layUndo = [];
  $('#canvas').classList.toggle('editing', on); $('#lay-bar').hidden = !on;
  $('#lay-btn').setAttribute('aria-pressed', String(on)); $('#lay-undo').disabled = true;
  for (const m of MODS.filter((x) => layOwn(x.id))) {
    m.querySelectorAll(':scope > .mod-bar, :scope > .mod-size').forEach((x) => x.remove());
    for (const c of m.children) c.inert = on;   // nothing inside a tile answers while it is being placed
    if (!on) continue;
    m.prepend(modBar(m));
    if (homeOf.get(m.id).widths.length > 1) m.append(h('div', { className: 'mod-size', title: 'Drag to resize' }));
  }
  laySay(on ? 'Editing layout. Each tile has buttons to move it, set its width and choose its page.' : 'Layout closed.');
  if (!on && layDirty) { layDirty = false; laySend(true); }
  if (on) syncTab(curTab); else showTab(curTab, false);   // the charts are drawn again at their new widths
  scrollTo(0, 0);
}
$('#lay-btn').addEventListener('click', () => layEdit(LIVE ? !layEditing : $('#lay-bar').hidden));
$('#lay-done').addEventListener('click', () => { layEdit(false); ($('#lay-btn').offsetParent ? $('#lay-btn') : $('#disp-btn')).focus({ preventScroll: true }); });
$('#lay-undo').addEventListener('click', () => { if (layUndo.length) { lay = JSON.parse(layUndo.pop()); laySave(); layShow('Undone'); } });
$('#lay-reset').addEventListener('click', () => layChange(() => {   // this page's own tiles come home; others' go back to theirs
  const order = layOrder(), back = new Set([...order[curTab], ...HOME.filter((o) => o.tab === curTab).map((o) => o.id)]);
  for (const k of LAY_TABS) order[k] = order[k].filter((id) => !back.has(id));
  lay.tabs = layOrder(order); back.forEach((id) => { delete lay.w[id]; });
}, `${pageName(curTab)} is as it was made`));
$('#lay-reset-all').addEventListener('click', () => layChange(() => { lay = { tabs: null, w: {} }; }, 'Every page is as it was made'));

// ---- dragging: the tile stays where it is, faded, and a line shows where it would go; it moves once, when let go
let drag = null;
const layLine = h('div', { className: 'lay-line', hidden: true }), layGhost = h('div', { className: 'lay-ghost', hidden: true });
$('#canvas').append(layLine); document.body.append(layGhost);
// Where a tile let go at x, y would go: {ref, after, side, widths}. Beside a tile that has a row to itself, they share the row
function layTarget(id, x, y) {
  const near = sections.filter((m) => m.id !== id).map((m) => { const r = m.getBoundingClientRect(); return { m, r, d: Math.hypot(Math.max(r.left - x, 0, x - r.right), Math.max(r.top - y, 0, y - r.bottom)) }; })
    .sort((a, b) => a.d - b.d)[0];
  if (!near) return {};
  const { m, r } = near, row = layRows().find((o) => o.mods.includes(m)), alone = row.mods.filter((o) => o.id !== id).length === 1, fx = (x - r.left) / r.width;
  if (WIDE.matches && !alone) return { ref: m, after: fx > 0.5, side: true };
  if (WIDE.matches && (fx < 0.25 || fx > 0.75)) {
    const mine = homeOf.get(id).widths, its = homeOf.get(m.id).widths, w = [[6, 6], [4, 8], [8, 4]].find(([a, b]) => mine.includes(a) && its.includes(b));
    if (w) return { ref: m, after: fx > 0.5, side: true, widths: { [id]: w[0], [m.id]: w[1] } };
  }
  return { ref: m, after: y > r.top + r.height / 2, side: false };
}
function layMark(to) {
  layLine.hidden = !to || !to.ref;
  if (layLine.hidden) return;
  const c = $('#canvas').getBoundingClientRect(), r = to.ref.getBoundingClientRect(), s = layLine.style;
  const x = r.left - c.left, y = r.top - c.top;
  if (to.side) { s.left = (to.after ? x + r.width + 5 : x - 9) + 'px'; s.top = y + 'px'; s.width = '4px'; s.height = r.height + 'px'; }
  else { s.left = x + 'px'; s.top = (to.after ? y + r.height + 5 : y - 9) + 'px'; s.width = r.width + 'px'; s.height = '4px'; }
}
const layPageAt = (x, y) => { const e = document.elementFromPoint(x, y), b = e && e.closest('#tabs button, #phone-bar button'); return b || null; };
function layDragTo(x, y) {
  layGhost.style.left = Math.min(x + 14, innerWidth - layGhost.offsetWidth - 6) + 'px'; layGhost.style.top = y + 14 + 'px';
  const page = layPageAt(x, y);
  if (page !== drag.page) {
    document.querySelectorAll('.lay-over').forEach((b) => b.classList.remove('lay-over'));
    clearTimeout(drag.dwell); drag.page = page;
    if (page && !layFixed(page.dataset.tab || page.dataset.page)) {   // held on a page's name, that page opens, to choose the place on it
      page.classList.add('lay-over');
      drag.dwell = setTimeout(() => { syncTab(page.dataset.tab || page.dataset.page); scrollTo(0, 0); drag.page = null; page.classList.remove('lay-over'); }, 700);
    }
  }
  drag.to = page ? null : layTarget(drag.id, x, y);
  layMark(drag.to);
}
function layScroll() {   // near the window's top or bottom, the page moves
  if (!drag || !drag.on) return;
  const top = $('#top').getBoundingClientRect().bottom, bottom = innerHeight - 90, y = drag.y;
  const by = drag.page ? 0 : y > top && y < top + 40 ? -10 : y > bottom ? 10 : 0;
  if (by) { scrollBy(0, by); layDragTo(drag.x, drag.y); }
  requestAnimationFrame(layScroll);
}
function layDragEnd(drop) {
  const d = drag;
  if (!d) return;
  drag = null; clearTimeout(d.dwell);
  document.body.classList.remove('lay-dragging'); layLine.hidden = layGhost.hidden = true;
  document.querySelectorAll('.lay-over').forEach((b) => b.classList.remove('lay-over'));
  modOf.get(d.id).classList.remove('lifted');
  if (!d.on) return;
  if (!drop || (d.page && layFixed(d.page.dataset.tab || d.page.dataset.page))) { syncTab(d.from); laySay('Not moved'); return; }
  if (d.page) layMove(d.id, d.page.dataset.tab || d.page.dataset.page, null, false);
  else layMove(d.id, curTab, d.to && d.to.ref && d.to.ref.id, d.to && d.to.after, d.to && d.to.widths);
}
$('#canvas').addEventListener('pointerdown', (ev) => {
  const m = layEditing && ev.button === 0 && ev.target.closest('.mod');
  if (!m) return;
  const grip = ev.target.closest('.mod-grip');
  if (ev.target.closest('.mod-size')) { layResize(m, ev); return; }
  if (!grip && (ev.pointerType === 'touch' || ev.target.closest('button, select, label'))) return;   // a finger elsewhere on a tile scrolls
  drag = { id: m.id, from: curTab, x: ev.clientX, y: ev.clientY, x0: ev.clientX, y0: ev.clientY, on: false, pointer: ev.pointerId };
});
addEventListener('pointermove', (ev) => {
  if (!drag || ev.pointerId !== drag.pointer) return;
  drag.x = ev.clientX; drag.y = ev.clientY;
  if (!drag.on) {
    if (Math.hypot(drag.x - drag.x0, drag.y - drag.y0) < 5) return;
    drag.on = true;
    try { $('#canvas').setPointerCapture(drag.pointer); } catch (e) {}   // the tile itself is hidden when another page opens
    modOf.get(drag.id).classList.add('lifted'); document.body.classList.add('lay-dragging');
    layGhost.textContent = modName(drag.id); layGhost.hidden = false;
    requestAnimationFrame(layScroll);
  }
  layDragTo(drag.x, drag.y);
});
addEventListener('pointerup', (ev) => { if (drag && ev.pointerId === drag.pointer) layDragEnd(true); });
addEventListener('pointercancel', (ev) => { if (drag && ev.pointerId === drag.pointer) layDragEnd(false); });
addEventListener('keydown', (ev) => {
  if (ev.key !== 'Escape' || !layEditing) return;
  if (drag) layDragEnd(false); else if (!ev.target.closest('select, dialog')) $('#lay-done').click();
});
// a tile's right edge, dragged: the width snaps to the nearest the tile can have
function layResize(m, ev) {
  ev.preventDefault();
  const edge = ev.target, widths = homeOf.get(m.id).widths, left = m.getBoundingClientRect().left, one = ($('#canvas').clientWidth + 14) / 12;
  let w = null;
  edge.classList.add('on'); edge.setPointerCapture(ev.pointerId);
  const move = (e) => {
    const want = (e.clientX - left + 14) / one;
    w = widths.reduce((a, b) => (Math.abs(b - want) < Math.abs(a - want) ? b : a)); m.style.setProperty('--w', w);
  };
  const end = (e) => {
    edge.removeEventListener('pointermove', move); edge.removeEventListener('pointerup', end); edge.removeEventListener('pointercancel', end); edge.classList.remove('on');
    if (w && e.type === 'pointerup') layWidth(m.id, w);
    layFill();
  };
  edge.addEventListener('pointermove', move); edge.addEventListener('pointerup', end); edge.addEventListener('pointercancel', end);
}
