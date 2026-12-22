// ---------------- Your time (ADR 0064): the days you can't train or have less time for, on a month calendar, with the
// events that limit days (travel, holidays, camps, illness) over it. Under tl serve, drag across days (or shift-click)
// to mark them; the marks wait until you preview and apply them (availability.set), which rebuilds the plans holding
// those days. The plan builder's Key dates step uses the same calendar.
const YT = DATA.your_time || {};
const YT_DAYS = ['Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat', 'Sun'];
const YT_LIMITING = ['travel', 'holiday', 'camp', 'block', 'illness', 'injury', 'medical', 'other', 'race', 'test'];
const YT_PENDING = new Map();   // date -> a mark, or null for as usual: what Preview sends
let YT_DROP = null, YT_CANCEL = null;   // the calendar being dragged across: one listener each for every calendar drawn
addEventListener('pointerup', () => { const f = YT_DROP; YT_DROP = YT_CANCEL = null; if (f) f(); });
addEventListener('pointercancel', () => { const f = YT_CANCEL; YT_DROP = YT_CANCEL = null; if (f) f(); });   // a system gesture: no panel
const ytH = (x) => String(+(+x).toFixed(2));
const ytDow = (ms) => YT_DAYS[(new Date(ms).getUTCDay() + 6) % 7];
const ytWord = (v) => !v ? 'as usual' : (v.max_h ? `up to ${ytH(v.max_h)} h` : "can't train")
  + (v.sport && v.sport !== 'any' ? ` · ${v.sport} only` : '') + (+v.slots === 1 && v.max_h ? ' · one session' : '');
const ytSame = (a, b) => !!a && !!b && +a.max_h === +b.max_h && (a.sport || 'any') === (b.sport || 'any') && +(a.slots || 2) === +(b.slots || 2) && (a.notes || '') === (b.notes || '');
function ytUsual(ms) {   // the usual hours that day: the weekly pattern of the generated plan holding it
  const q = planAt(ms), p = q && PLANS.find((x) => x.folder === q.folder);
  return p && p.week ? p.week[ytDow(ms)] ?? null : null;
}
function ytClash(v, ms) {   // a planned session a saved mark rules out (a generated plan is rebuilt around it; a hand-written one isn't)
  const q = planAt(ms), list = (q && q.sessions && q.sessions[isoDay(ms)]) || [];
  const hrs = list.reduce((a, s) => a + (s.hours || 0), 0);
  if (!v || !hrs) return '';
  if (!v.max_h) return `${ytH(hrs)} h planned`;
  if (hrs > v.max_h + 1e-9) return `${ytH(hrs)} h planned`;
  const other = v.sport && v.sport !== 'any' && list.find((s) => s.hours && s.sport && s.sport !== v.sport);
  return other ? `${other.sport} planned` : '';
}
// box-less: returns {el, redraw}. opts: live (marking allowed), pending (a Map, changed in place), onChange, first (ms:
// the month to open on), usual (ms -> hours or null; default the plan's), clashes (flag planned sessions a mark rules out)
function timeCalendar({ live, pending, onChange, first, usual = ytUsual, clashes = true }) {
  const month = (ms) => { const d = new Date(ms); return Date.UTC(d.getUTCFullYear(), d.getUTCMonth(), 1); };
  let anchor = month(Math.max(TODAY_MS, first || 0)), sel = null, drag = false, lastPick = null;
  const title = h('b', { className: 'yt-month' }), grid = h('div', { className: 'yt-grid' + (live ? ' live' : '') }), panel = h('div', { className: 'yt-panel', hidden: true });
  const go = (n) => { const d = new Date(anchor); anchor = Date.UTC(d.getUTCFullYear(), d.getUTCMonth() + n, 1); draw(); };
  const head = h('div', { className: 'yt-head' }, h('button', { type: 'button', className: 'btn', textContent: '‹', title: 'Previous month', onclick: () => go(-1) }), title,
    h('button', { type: 'button', className: 'btn', textContent: '›', title: 'Next month', onclick: () => go(1) }),
    h('button', { type: 'button', className: 'btn', textContent: 'This month', onclick: () => { anchor = month(TODAY_MS); draw(); } }));
  const markOf = (d) => pending.has(d) ? pending.get(d) : (YT[d] || null);
  const inSel = (ms) => sel && ms >= Math.min(sel.a, sel.b) && ms <= Math.max(sel.a, sel.b);
  function draw() {
    title.textContent = fmtD(anchor, { month: 'long', year: 'numeric' });
    const mon = anchor - ((new Date(anchor).getUTCDay() + 6) % 7) * DAY, m = new Date(anchor).getUTCMonth();
    const cells = YT_DAYS.map((d) => h('div', { className: 'yt-dow', textContent: d }));
    for (let i = 0; i < 42; i++) {
      const ms = mon + i * DAY, d = isoDay(ms), inMonth = new Date(ms).getUTCMonth() === m;
      if (i % 7 === 0 && i >= 28 && !inMonth) break;
      const v = markOf(d), past = ms < TODAY_MS, waiting = pending.has(d), u = usual(ms);
      const clash = clashes && !waiting ? ytClash(v, ms) : '';
      const evs = cal.filter((e) => YT_LIMITING.includes(e.type) && e.t <= ms && ms <= e.t1);
      const kids = [h('span', { className: 'n', textContent: String(new Date(ms).getUTCDate()) }),
        ...evs.slice(0, 2).map((e) => h('span', { className: 'yt-ev ev-' + e.type, title: `${e.name} (${e.type}${e.limits ? ', ' + e.limits : ''})`, textContent: e.t === ms || i % 7 === 0 ? e.name : '\u00a0' }))];
      if (v || waiting) kids.push(h('span', { className: 'yt-mark', textContent: ytWord(v) }));
      else if (u != null) kids.push(h('span', { className: 'yt-usual', textContent: u ? `usual ${ytH(u)} h` : 'rest day' }));
      if (v && v.notes) kids.push(h('span', { className: 'yt-note', textContent: v.notes }));
      if (clash) kids.push(h('span', { className: 'yt-clash', textContent: '⚠ ' + clash, title: 'A session is planned that this rules out: the plan is rebuilt around it when it is a generated one; move or skip it otherwise.' }));
      const cls = 'yt-day' + (inMonth ? '' : ' out') + (past ? ' past' : '') + (ms === TODAY_MS ? ' today' : '') + (v ? (v.max_h ? ' lim' : ' off') : '')
        + (waiting ? ' pending' : '') + (inSel(ms) ? ' sel' : '') + (clash ? ' clash' : '');
      const cell = live && !past ? h('button', { type: 'button', className: cls }, ...kids) : h('div', { className: cls }, ...kids);
      cell.setAttribute('aria-label', `${fmtD(ms, { weekday: 'long', day: 'numeric', month: 'long' })}: ${ytWord(v)}${evs.length ? ', ' + evs.map((e) => e.name).join(', ') : ''}${waiting ? ' (not saved yet)' : ''}`);
      if (live && !past) cell.dataset.day = d;
      cells.push(cell);
    }
    grid.replaceChildren(...cells);
  }
  function openPanel() {
    const a = Math.min(sel.a, sel.b), b = Math.max(sel.a, sel.b), cur = markOf(isoDay(a)) || {};
    const st = { kind: !markOf(isoDay(a)) ? 'off' : cur.max_h ? 'lim' : 'off', h: cur.max_h || 1, sport: cur.sport || 'any', one: +cur.slots === 1, note: cur.notes || '' };
    const from = h('input', { type: 'date', value: isoDay(a), min: isoDay(TODAY_MS) }), to = h('input', { type: 'date', value: isoDay(b), min: isoDay(TODAY_MS) });
    const hours = h('input', { type: 'number', min: '0.25', max: '16', step: '0.25', value: st.h });
    const sport = h('select', {}, ...[['any', 'any sport'], ['bike', 'cycling only'], ['run', 'running only'], ['swim', 'swimming only'], ['low', 'low intensity only'], ['other', 'other only']].map(([v, l]) => h('option', { value: v, textContent: l, selected: v === st.sport })));
    const one = h('input', { type: 'checkbox', checked: st.one }), note = h('input', { type: 'text', value: st.note, placeholder: 'e.g. work dinner', maxLength: 80 });
    const kinds = [['off', "Can't train"], ['lim', 'Limited'], ['usual', 'As usual']].map(([v, l]) => {
      const r = h('input', { type: 'radio', name: 'yt-kind', value: v, checked: v === st.kind });
      r.addEventListener('change', () => { st.kind = v; sync(); });
      return h('label', { className: 'yt-kind' }, r, ' ' + l);
    });
    const sync = () => { hours.disabled = st.kind !== 'lim'; sport.disabled = one.disabled = st.kind !== 'lim'; note.disabled = st.kind === 'usual'; };
    const save = h('button', { type: 'button', className: 'btn primary', textContent: 'Mark' }), cancel = h('button', { type: 'button', className: 'btn', textContent: 'Cancel' });
    save.addEventListener('click', () => {
      const f = t(from.value), l = t(to.value || from.value);
      if (!(f >= TODAY_MS) || !(l >= f) || (l - f) / DAY > 366) { from.setCustomValidity('From today, and no more than a year'); from.reportValidity(); return; }
      if (st.kind === 'lim' && !(+hours.value > 0 && +hours.value <= 16)) { hours.setCustomValidity('Hours, 0.25 to 16'); hours.reportValidity(); return; }
      for (let ms = f; ms <= l; ms += DAY) {
        const d = isoDay(ms);
        const v = st.kind === 'usual' ? null : { max_h: st.kind === 'off' ? 0 : +hours.value, sport: st.kind === 'lim' ? sport.value : 'any', slots: st.kind === 'lim' && one.checked ? 1 : 2, notes: note.value.trim() };
        if (v === null ? !YT[d] : ytSame(v, YT[d])) pending.delete(d); else pending.set(d, v);
      }
      sel = null; panel.hidden = true; draw(); if (onChange) onChange();
    });
    cancel.addEventListener('click', () => { sel = null; panel.hidden = true; draw(); });
    panel.replaceChildren(h('div', { className: 'yt-kinds' }, ...kinds),
      h('div', { className: 'tl-form' }, h('label', {}, 'From', from), h('label', {}, 'To', to), h('label', {}, 'Hours at most', hours),
        h('label', {}, 'Sport', sport), h('label', { className: 'yt-one' }, one, ' one session'), h('label', { className: 'wide' }, 'Note (optional)', note)),
      h('div', { className: 'tl-acts' }, cancel, save));
    sync(); panel.hidden = false; (panel.querySelector('input:checked') || save).focus();
  }
  if (live) {
    grid.addEventListener('pointerdown', (ev) => {
      const c = ev.target.closest('[data-day]'); if (!c || ev.button) return;
      ev.preventDefault(); const ms = t(c.dataset.day);
      if (c.hasPointerCapture && c.hasPointerCapture(ev.pointerId)) c.releasePointerCapture(ev.pointerId);   // touch: let the finger reach other days
      sel = ev.shiftKey && lastPick != null ? { a: lastPick, b: ms } : { a: ms, b: ms }; drag = true; draw();
      YT_DROP = () => { drag = false; lastPick = sel.a; openPanel(); };
      YT_CANCEL = () => { drag = false; sel = null; draw(); };
    });
    grid.addEventListener('pointerover', (ev) => {
      if (!drag) return; const c = ev.target.closest('[data-day]'); if (!c) return;
      const ms = t(c.dataset.day); if (ms !== sel.b) { sel.b = ms; draw(); }
    });
    grid.addEventListener('click', (ev) => {   // the keyboard: Enter or Space on a day
      const c = ev.target.closest('[data-day]'); if (!c || ev.detail !== 0) return;
      const ms = t(c.dataset.day); sel = { a: ms, b: ms }; lastPick = ms; draw(); openPanel();
    });
  }
  draw();
  return { el: h('div', { className: 'yt' }, head, grid, panel), redraw: draw };
}
function renderYourTime() {
  $('#yt-desc').textContent = LIVE
    ? "Mark the days you can't train or have less time for: drag across days (or shift-click), then choose. Travel, holidays and camps from your events are shown. Nothing is saved until you preview it: the plans that hold those days are then rebuilt from today."
    : "The days you can't train or have less time for, with travel, holidays and camps from your events. Under tl serve you can mark days here; or tl availability set 2027-01-14=off.";
  const bar = h('div', { className: 'yt-bar', hidden: true });
  const drawBar = () => {
    bar.hidden = !YT_PENDING.size;
    bar.replaceChildren(h('span', { textContent: `${YT_PENDING.size} day${YT_PENDING.size === 1 ? '' : 's'} changed, not saved yet` }),
      h('button', { type: 'button', className: 'btn', textContent: 'Discard', onclick: () => { YT_PENDING.clear(); c.redraw(); drawBar(); } }),
      h('button', { type: 'button', className: 'btn primary', textContent: 'Preview and apply', onclick: () => tlDialog({ title: 'Your time',
        intro: 'Saves the days you marked. The plans that hold them are rebuilt from today; undoing that plan change puts the days back too.',
        op: 'availability.set', extra: { days: Object.fromEntries(YT_PENDING) }, auto: true }) }));
  };
  const c = timeCalendar({ live: LIVE, pending: YT_PENDING, onChange: drawBar });
  const ahead = Object.entries(YT).filter(([d]) => t(d) >= TODAY_MS).sort();
  const list = ahead.length ? h('p', { className: 'yt-list muted' }, 'Marked: ' + ahead.slice(0, 12).map(([d, v]) => `${fmtD(t(d), { weekday: 'short', day: 'numeric', month: 'short' })} ${ytWord(v)}${v.notes ? ' (' + v.notes + ')' : ''}`).join(' · ') + (ahead.length > 12 ? ` · and ${ahead.length - 12} more` : '')) : null;
  $('#yt-cal').replaceChildren(...[c.el, bar, list].filter(Boolean));
  drawBar();
}
