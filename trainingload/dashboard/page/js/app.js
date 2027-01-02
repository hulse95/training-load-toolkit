function renderAll() { buildWhatIfInputs(); renderStatic(); renderActions(); renderPlanPage(); renderToday(); renderInjuries(); renderAlcohol(); renderLab(); renderConnections(); renderCal(); renderYourTime(); renderMyCalendar(); renderCharts(); renderMeters(); renderEvents(); renderBench(); renderRecent(); renderReview(); renderTools(); renderFoot(); renderUnits(); }
const THEME_KEY = 'training-dashboard-theme';   // read in <head>, before first paint
const THEMES = [['light', 'Light', 'M12 8a4 4 0 1 0 0 8a4 4 0 0 0 0-8zM12 2v2M12 20v2M2 12h2M20 12h2M5 5l1.4 1.4M17.6 17.6L19 19M5 19l1.4-1.4M17.6 6.4L19 5'],
  ['dark', 'Dark', 'M20 14.5A8 8 0 1 1 9.5 4a6.5 6.5 0 0 0 10.5 10.5z'], ['system', 'Same as the system', 'M3 5h18v11H3zM8 20h8M12 16v4']];
let theme = document.documentElement.getAttribute('data-theme') || 'system';   // no attribute: the page follows the system
function setTheme(name) {
  theme = name;
  if (name === 'system') document.documentElement.removeAttribute('data-theme'); else document.documentElement.setAttribute('data-theme', name);
  try { localStorage.setItem(THEME_KEY, name); } catch (e) {}
  paintTheme(); renderAll();
}
const paintTheme = () => $('#theme').querySelectorAll('button').forEach((b) => b.setAttribute('aria-pressed', String(b.dataset.theme === theme)));
$('#theme').replaceChildren(...THEMES.map(([name, label, path]) => {
  const svg = el('svg', { viewBox: '0 0 24 24', 'aria-hidden': 'true' }); el('path', { d: path }, svg);
  const b = h('button', { type: 'button', title: label }, svg); b.dataset.theme = name; b.setAttribute('aria-label', label);
  b.addEventListener('click', () => setTheme(name)); return b;
}));
paintTheme();
matchMedia('(prefers-color-scheme: dark)').addEventListener('change', renderAll);
// charts follow the main column's width (window resize and nav collapse/expand)
let rt, lastW = 0;
new ResizeObserver(([e]) => { const w = Math.round(e.contentRect.width); if (w === lastW) return; lastW = w; clearTimeout(rt); rt = setTimeout(renderCharts, 140); }).observe($('.wrap'));

// ---------------- navigation
const ICONS = {
  'sec-readiness': 'M12 21s-7-4.5-7-10a4 4 0 0 1 7-2.6A4 4 0 0 1 19 11c0 5.5-7 10-7 10z',
  'sec-actions': 'M9 11l3 3 8-8M20 12v7a2 2 0 0 1-2 2H6a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2h9',
  'sec-today': 'M4 6h16v14H4zM4 10h16M8 3v4M16 3v4M9 15l2 2 4-4',
  'sec-signals': 'M4 18a8 8 0 1 1 16 0M12 18l4-6',
  'sec-numbers': 'M4 4h7v7H4zM13 4h7v7h-7zM4 13h7v7H4zM13 13h7v7h-7z',
  'sec-plan': 'M9 4L3 6.5v14L9 18l6 2.5 6-2.5V4l-6 2.5zM9 4v14M15 6.5v14',
  'sec-cal': 'M4 6h16v14H4zM4 10h16M8 3v4M16 3v4',
  'sec-time': 'M12 3a9 9 0 1 0 0 18a9 9 0 0 0 0-18zM12 7v5l3.5 2',
  'sec-mycal': 'M4 6h16v14H4zM4 10h16M8 3v4M16 3v4M9 15l2 2 4-4',
  'sec-plans': 'M12 3l9 5-9 5-9-5zM3 12.5l9 5 9-5M3 17l9 5 9-5',
  'sec-lab': 'M9 3h6M10 3v6l-5 9a2 2 0 0 0 2 3h10a2 2 0 0 0 2-3l-5-9V3M7.5 15h9',
  'sec-injuries': 'M8.5 4.5l11 11a3.5 3.5 0 0 1-5 5l-11-11a3.5 3.5 0 0 1 5-5zM9 14l5-5',
  'sec-alcohol': 'M6 3h12l-1 7a5 5 0 0 1-10 0zM12 15v6M8 21h8',
  'sec-weight': 'M4 5h16v15H4zM8 9a5.5 5.5 0 0 1 8 0l-2 2.5h-4z',
  'sec-pmc': 'M3 17l5-6 4 3 8-9M15 5h5v5',
  'sec-volume': 'M5 20V10M10 20V4M15 20v-7M20 20v-11',
  'sec-zones': 'M4 20h16M6 20v-5h3v5M10.5 20V9h3v11M15 20V4h3v16',
  'sec-whatif': 'M5 3h14v18H5zM8 7h8M8 11h2M12 11h2M16 11h0M8 15h2M12 15h2M8 18h2M12 18h2M16 15v3',
  'sec-hrv': 'M3 12h4l2-5 4 10 2-5h6',
  'sec-rhr': 'M12 20s-7-4.4-7-10a4 4 0 0 1 7-2.6A4 4 0 0 1 19 10c0 5.6-7 10-7 10zM8 12h2l1.5-2.5L13 14l1-2h2',
  'sec-sleepscore': 'M12 4l2.4 5 5.6.7-4.1 3.8 1.1 5.5-5-2.8-5 2.8 1.1-5.5L4 9.7l5.6-.7z',
  'sec-heat': 'M12 4v9M10 13.5V5a2 2 0 0 1 4 0v8.5a4 4 0 1 1-4 0z',
  'sec-blocks': 'M4 20V10h4v10M10 20V5h4v15M16 20v-7h4v7',
  'sec-durability': 'M4 5v15h16M7 8l5 2 3 4 5 3',
  'sec-drift': 'M4 18l6-2 5-5 5-7M4 20h16M8 6h.01M12 4h.01',
  'sec-ef': 'M4 20V4M4 20h16M7 16l4-5 3 2 5-7',
  'sec-sleep': 'M20 14.5A8 8 0 1 1 9.5 4a6.5 6.5 0 0 0 10.5 10.5z',
  'sec-power': 'M13 2L4 14h7l-1 8 9-12h-7z',
  'sec-activities': 'M4 6h16M4 12h16M4 18h10',
  'sec-events': 'M5 21V4M5 4h12l-2.5 4L17 12H5',
  'sec-units': 'M3 8h18v8H3zM7 8v3M11 8v4M15 8v3M19 8v4',
  'foot': 'M12 8h.01M11 12h1v5h1M12 3a9 9 0 1 0 0 18a9 9 0 0 0 0-18z',
  'sec-review': 'M12 9v4M12 17h.01M10.3 3.9L2 18a2 2 0 0 0 1.7 3h16.6a2 2 0 0 0 1.7-3L13.7 3.9a2 2 0 0 0-3.4 0z',
  'sec-corrections': 'M4 20h4L19 9l-4-4L4 16zM14 6l4 4',
  'sec-meters': 'M13 2L4 14h7l-1 8 9-12h-7z',
  'sec-guide': 'M4 5h7a3 3 0 0 1 3 3v12a2 2 0 0 0-2-2H4zM20 5h-4a3 3 0 0 0-2 1',
  'sec-connections': 'M9 3v5m6-5v5M6 8h12v3a6 6 0 0 1-12 0zM12 17v4',
  'sec-tools': 'M14.7 6.3a4 4 0 0 0-5.4 5.4L3 18l3 3 6.3-6.3a4 4 0 0 0 5.4-5.4l-2.6 2.6-2.4-.6-.6-2.4z',
};
// ---------------- tabs: six pages of one dashboard, a question each (ADR 0079): what to do now, what is ahead, is it working,
// how is the body coping, what was done, is the data right. The side menu lists the sections of the page shown
const TABS = [['today', 'Today'], ['plan', 'Plan'], ['progress', 'Progress'], ['health', 'Health'], ['log', 'Activity log'], ['data', 'Data & tools']];
// links to pages and sections as they were before Dashboard 1.67
const MOVED = { training: 'today', activities: 'log', tools: 'sec-tools', review: 'sec-review', 'sec-plan-top': 'sec-plan', 'sec-plan-week': 'sec-cal', 'sec-recovery': 'sec-hrv', tiles: 'sec-numbers' };
let curTab = 'today';
function goSection(id) {   // a link to a section on any page: open its page, then scroll to it
  const sec = document.getElementById(id);
  if (!sec) return;
  if (sec.dataset.tab && sec.dataset.tab !== curTab) showTab(sec.dataset.tab, false);
  sec.scrollIntoView({ behavior: matchMedia('(prefers-reduced-motion: reduce)').matches ? 'auto' : 'smooth', block: 'start' });
  history.replaceState(null, '', '#' + id);
}
// ---------------- capabilities: hide the tiles no source provides data for
function applyCaps() {
  const show = (id, on) => { $(id).hidden = !on; };
  show('#sec-zones', LOG.some(zoneRow));   // before the menu is made
  show('#sec-today', !!planAt(TODAY_MS));
  show('#sec-hrv', CAPS.hrv); show('#sec-rhr', CAPS.rhr); show('#sec-weight', !!CAPS.weight);
  show('#sec-sleep', CAPS.sleep); show('#sec-sleepscore', CAPS.sleep && CAPS.sleep_score);
  show('#sec-power', CAPS.power); show('#sec-ef', CAPS.ef); show('#sec-meters', !!(((DATA.power_meters || {}).sessions || []).length || (DATA.power_meters || {}).calibrated));
  show('#sec-durability', durRides.some((r) => r.tired[300])); show('#sec-drift', durRides.some((r) => r.drift != null));
  show('#sec-heat', !!DATA.heat_now && heatDays.size > 0);
  show('#sec-blocks', blocksOf(blkWeeks, blkOut).filter((b) => b.before || b.after).length > 1);
  show('#sec-lab', LIVE || !!LAB.length || !!(DATA.lab_tests || {}).problems || !!Object.keys(VO2).length);
  show('#sec-injuries', LIVE || !!INJ.length || !!(DATA.injuries || {}).problems);
  show('#sec-alcohol', LIVE || !!ALC.length || !!(DATA.alcohol || {}).problems);
  show('#sec-cal', !!(DATA.plan_info || (DATA.plan_next || []).length));
  show('#sec-actions', !!(DATA.actions || []).length);   // before the menu is built from the sections shown
  if (CAPS.hrv) $('#hrv-desc').textContent = 'Nightly HRV and its 7-day average' + (CAPS.hrv_band
    ? `, with your personal baseline band (${CAPS.hrv_band_source === 'computed' ? 'computed: mean ± 1 SD of the previous 60 days' : 'from ' + CAPS.hrv_band_source}).` : '.')
    + ' Higher is better recovered.'
    + ((CAPS.hrv_source || '').includes(',') ? ` Recorded by different devices over time (${CAPS.hrv_source}), which measure HRV differently: compare values within one device’s period.` : '');
  if (CAPS.sleep_source) $('#ss-desc').textContent = $('#ss-desc').textContent.replace('The nightly sleep score', `${CAPS.sleep_source}'s nightly sleep score`);
  if (!CAPS.sleep_stages) $('#card-sl-stages h2').textContent = 'Sleep duration';
}
applyCaps();
layPlace();   // the tiles where this browser has them (layout.js)
let sections = [];
const onTab = (name) => MODS.filter((s) => !s.hidden && s.dataset.tab === name).sort((a, b) => (a.compareDocumentPosition(b) & 4 ? -1 : 1));
const tabButtons = TABS.map(([k, label]) => {
  const open = k === 'data' ? (DATA.review || {}).findings?.length || 0 : 0;
  const b = h('button', { type: 'button', role: 'tab', id: 'tab-' + k, textContent: label }, open ? h('span', { className: 'count', textContent: open, title: `${open} to look at` }) : null);
  b.dataset.tab = k;
  b.addEventListener('click', () => showTab(k));
  b.addEventListener('keydown', (e) => {
    const shown = tabButtons.filter((x) => !x.hidden), i = shown.indexOf(b), n = shown.length, to = e.key === 'ArrowRight' ? (i + 1) % n : e.key === 'ArrowLeft' ? (i + n - 1) % n : null;
    if (to != null) { e.preventDefault(); shown[to].focus(); showTab(shown[to].dataset.tab); }
  });
  return b;
});
$('#tabs').replaceChildren(...tabButtons);
buildPhoneBar(TABS, ICONS, (DATA.review || {}).findings?.length || 0, (k) => showTab(k));
PHONE.addEventListener('change', () => showTab(curTab, false));   // a window made narrower or wider, a phone turned
function showTab(name, top = true) {
  if (layEditing && layFixed(name)) layEdit(false);
  syncTab(name);
  if (top) { history.replaceState(null, '', '#' + curTab); scrollTo(0, 0); }
  renderAll();   // a chart on a page that was hidden had no width to draw at
  onScroll();
}
// the page's tiles, tabs and menu, without drawing anything again. A page left without tiles is hidden, but not while editing
function syncTab(name) {
  const pageShown = (k) => layEditing || onTab(k).length > 0;
  if (!TABS.some(([k]) => k === name) || !pageShown(name)) name = TABS.find(([k]) => pageShown(k))[0];
  curTab = name;
  for (const b of [...tabButtons, ...document.querySelectorAll('#phone-bar button')]) b.hidden = !pageShown(b.dataset.tab || b.dataset.page);
  for (const s of MODS) s.classList.toggle('off-tab', s.dataset.tab !== name);
  for (const b of tabButtons) { const on = b.dataset.tab === name; b.setAttribute('aria-selected', String(on)); b.tabIndex = on ? 0 : -1; }
  sections = onTab(name);
  $('#canvas-empty').hidden = !layEditing || sections.length > 0;
  layFill();
  $('#lay-btn').hidden = layFixed(name);
  if (layFixed(name) && !layEditing) $('#lay-bar').hidden = true;   // a saved copy's note about it
  $('#range').hidden = !sections.some((s) => 'range' in s.dataset);   // the charts' date range: only for tiles that follow it
  $('#nav-list').replaceChildren(...sections.map((sec) => {
    const a = h('a', { href: '#' + sec.id, title: sec.dataset.nav });
    const svg = el('svg', { viewBox: '0 0 24 24', 'aria-hidden': 'true' }); el('path', { d: ICONS[sec.id] || 'M4 12h16' }, svg);
    a.append(svg, h('span', { className: 'label', textContent: sec.dataset.nav }));
    a.addEventListener('click', (ev) => { ev.preventDefault(); goSection(sec.id); document.body.classList.remove('nav-open'); });
    return h('li', {}, a);
  }));
  syncPhone(name, TABS.find(([k]) => k === name)[1], sections.length);
}
$('#nav-note').textContent = `As of ${fmtD(AS_OF)}`;
const setActive = (id) => {
  const was = $('#nav-list a[aria-current="true"]');
  document.querySelectorAll('#nav-list a').forEach((a) => a.setAttribute('aria-current', String(a.getAttribute('href') === '#' + id)));
  if (was !== $('#nav-list a[aria-current="true"]')) showChip();
};
// active section = last one whose top has passed just below the sticky header
const onScroll = () => {
  $('#top').classList.toggle('scrolled', scrollY > 4);
  const line = $('#top').offsetHeight + innerHeight * 0.3;   // a section is 'current' once it reaches the upper third
  if (!sections.length) return;
  let cur = sections[0].id;
  for (const s of sections) if (s.getBoundingClientRect().top <= line) cur = s.id;
  if (innerHeight + scrollY >= document.documentElement.scrollHeight - 4) cur = sections[sections.length - 1].id;
  setActive(cur);
};
addEventListener('scroll', onScroll, { passive: true });
// collapse state persists between visits
const KEY = 'training-dashboard-nav-collapsed';
const applyCollapsed = (c) => {
  document.body.classList.toggle('nav-collapsed', c);
  $('#nav-toggle').setAttribute('aria-expanded', String(!c));
  $('#nav-toggle').setAttribute('aria-label', c ? 'Expand navigation' : 'Collapse navigation');
};
try { applyCollapsed(localStorage.getItem(KEY) === '1'); } catch (e) { applyCollapsed(false); }
$('#nav-toggle').addEventListener('click', () => {
  if (matchMedia('(max-width: 800px)').matches) { document.body.classList.remove('nav-open'); return; }
  const c = !document.body.classList.contains('nav-collapsed'); applyCollapsed(c);
  try { localStorage.setItem(KEY, c ? '1' : '0'); } catch (e) {}
});
$('#menu-mobile').addEventListener('click', () => document.body.classList.add('nav-open'));
$('#nav-scrim').addEventListener('click', () => document.body.classList.remove('nav-open'));
addEventListener('keydown', (e) => { if (e.key === 'Escape') document.body.classList.remove('nav-open'); });

// printing: light theme (charts bake their colours in when drawn) and every data table open; restored afterwards
let beforePrint = null;
addEventListener('beforeprint', () => {
  layEdit(false);
  const root = document.documentElement, closed = [...document.querySelectorAll('details:not([open])')];
  beforePrint = { theme: root.getAttribute('data-theme'), closed };
  MODS.forEach((s) => s.classList.remove('off-tab'));   // a printout has every page
  closed.forEach((d) => { d.open = true; });
  root.setAttribute('data-theme', 'light'); renderAll();
});
addEventListener('afterprint', () => {
  if (!beforePrint) return;
  const root = document.documentElement;
  if (beforePrint.theme) root.setAttribute('data-theme', beforePrint.theme); else root.removeAttribute('data-theme');
  beforePrint.closed.forEach((d) => { d.open = false; }); beforePrint = null; showTab(curTab, false);
});

renderRange();
{   // the page to open: the link's (#health, or a section's #sec-sleep; a reload keeps it), else Today
  const asked = PLACE.tab || location.hash.slice(1), hash = MOVED[asked] || asked, named = TABS.some(([k]) => k === hash), sec = !named && hash && document.getElementById(hash);
  showTab(named ? hash : sec && sec.dataset.tab ? sec.dataset.tab : 'today', named);
  if (PLACE.y) { scrollTo(0, PLACE.y); setTimeout(() => scrollTo(0, PLACE.y), 50); } else if (sec) setTimeout(() => sec.scrollIntoView(), 50);
}
