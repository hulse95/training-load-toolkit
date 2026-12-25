// ---------------- controls
function renderRange() {
  $('#range').replaceChildren(...RANGES.map(([lab, days]) => {
    const b = h('button', { type: 'button', textContent: lab }); b.setAttribute('aria-pressed', String(days === rangeDays));
    b.addEventListener('click', () => { rangeDays = days; pmcView = null; renderRange(); renderCharts(); }); return b; }));
}
function renderCharts() {
  renderPMC(); renderWhatIf(); renderWeekly(); renderZones();
  if (CAPS.hrv) renderHRV();
  if (CAPS.rhr) renderRHR();
  if (CAPS.weight) renderWeight();
  if (CAPS.sleep) renderSleep();
  if (CAPS.ef) renderEF();
  if (CAPS.power) renderPC();
  renderDurability(); renderDrift(); renderBlocks(); renderHeat();
}
function renderUnits() {
  const setUnits = (u) => { units = { ...u }; try { localStorage.setItem(UNITS_KEY, JSON.stringify(units)); } catch (e) {} renderAll(); };
  const groups = Object.entries(UNIT_CHOICES).map(([key, [label, opts]]) => {
    const seg = h('div', { className: 'seg' }); seg.setAttribute('role', 'group'); seg.setAttribute('aria-label', label);
    for (const [v, text] of opts) {
      const b = h('button', { type: 'button', textContent: text }); b.setAttribute('aria-pressed', String(units[key] === v));
      b.addEventListener('click', () => setUnits({ ...units, [key]: v })); seg.append(b);
    }
    return h('label', {}, label, seg);
  });
  const preset = (text, u) => { const b = h('button', { className: 'btn', type: 'button', textContent: text }); b.addEventListener('click', () => setUnits(u)); return b; };
  $('#units').replaceChildren(...groups, h('div', { className: 'presets' }, preset('All metric', METRIC), preset('All imperial', IMPERIAL)));
}
