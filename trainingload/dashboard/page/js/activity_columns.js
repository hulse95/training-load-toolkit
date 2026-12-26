// The activity log's columns. Everything about a session is already in LOG (data.js), so showing a column is a choice made
// in the browser (ADR 0057). To add one: a line in activityColumns(). A stored field without a line there still gets a
// column by itself, off until ticked, from the data dictionary (DATA.activity_fields: field -> [type, unit, what it is]).
const COLS_KEY = 'training-dashboard-activity-columns';
const COL_GROUPS = ['Session', 'Load', 'Heart rate', 'Power', 'Time in zones', 'Recording', 'More'];
let colPick = { on: [], off: [] }, colsOpen = false;   // what differs from the defaults, so a new default column still appears
try {
  const saved = JSON.parse(localStorage.getItem(COLS_KEY) || '{}');
  for (const k in colPick) if (Array.isArray(saved?.[k])) colPick[k] = saved[k].filter((x) => typeof x === 'string');
} catch (e) {}
const saveCols = () => { try { localStorage.setItem(COLS_KEY, JSON.stringify(colPick)); } catch (e) {} };
const colOn = (c) => c.lock || (c.on ? !colPick.off.includes(c.id) : colPick.on.includes(c.id));
function setCol(c, on) {
  for (const k in colPick) colPick[k] = colPick[k].filter((id) => id !== c.id);
  if (on !== !!c.on) colPick[on ? 'on' : 'off'].push(c.id);
  saveCols();
}

const FIELD_LABELS = { max_hr: ['Max HR', 'Heart rate'], hr_close_10min: ['Closing HR', 'Heart rate'], vendor_tss: ['Source TSS', 'Load'],
  rpe: ['RPE', 'Load'], rated_source: ['Rated in', 'Load'], manual_tss: ['Your TSS', 'Load'], elapsed_s: ['Elapsed', 'Session'], calories: ['Calories', 'Session'],
  power_meter_id: ['Meter ID', 'Power'], avg_temp_c: ['Avg temp °C', 'Session'], max_temp_c: ['Max temp °C', 'Session'],
  sport_raw: ['Source type', 'Recording'], best_5s_w: ['Best 5 s', 'Power'], best_60s_w: ['Best 1 min', 'Power'],
  best_300s_w: ['Best 5 min', 'Power'], best_1200s_w: ['Best 20 min', 'Power'] };
const FEEL = ['Very weak', 'Weak', 'Normal', 'Strong', 'Very strong'];   // rated_feel 1-5 (ADR 0092)
const feelWord = (a) => FEEL[cellNum(a.rated_feel) - 1] || null;
// a source's name as its maker writes it (domain/platforms.py), else its key in words
const sourceName = (s) => (s ? (DATA.source_names || {})[s] || s.replace(/_/g, ' ').replace(/\b./g, (c) => c.toUpperCase()) : '');
const ratedIn = (a) => (a.rated_source === 'file' ? 'the file' : sourceName(a.rated_source));
// 'Effort 4 out of 10 · felt strong', of what was rated; '' without a rating
const ratingText = (a) => [cellNum(a.rated_effort) ? `Effort ${fmtN(cellNum(a.rated_effort), cellNum(a.rated_effort) % 1 ? 1 : 0)} out of 10` : '', feelWord(a) ? `felt ${feelWord(a).toLowerCase()}` : ''].filter(Boolean).join(' · ');
const cellNum = (v) => { const n = Number(v); return v === '' || v == null || Number.isNaN(n) ? null : n; };

// A column for a stored field from its dictionary entry alone
function fieldColumn(id, [type, unit, desc]) {
  const [label, group] = FIELD_LABELS[id] || [(id.charAt(0).toUpperCase() + id.slice(1)).replace(/_(s|m|w)$/, '').replace(/_/g, ' '), 'More'];
  if (id === 'rated_source') return { id, label, group, desc, cell: (a) => ratedIn(a) || '–', sort: (a) => a[id] || null };
  if (type !== 'number') return { id, label, group, desc, cell: (a) => a[id] || '–', sort: (a) => a[id] || null };
  const show = unit === 's' ? (v) => hmm(v / 3600) : unit === 'm' ? (v) => U.elev(v) : (v) => String(Math.round(v * 10) / 10);
  return { id, label, group, desc: desc + (unit && unit !== 's' && unit !== 'm' ? ` (${unit})` : ''), num: true, sort: (a) => cellNum(a[id]),
    cell: (a) => (cellNum(a[id]) == null ? '–' : show(cellNum(a[id]))) };
}

// Every column, in the order shown: { id, label, group, cell, sort, num: right-aligned, on: shown by default, lock: always
// shown, desc }. sort gives null where there is no value; a column with none at all is left out of the table.
function activityColumns() {
  // Source: each source that recorded the session, linked to its activity page where there is one (Garmin, Strava)
  const sourceCell = (a) => {
    const links = a.links || [];
    if (!links.length) return (a.source || '').split('+').map(sourceName).join(' + ');
    const span = h('span', { className: 'src-links' });
    links.forEach((l, i) => { if (i) span.append(' + '); span.append(h('a', { href: l.url, textContent: sourceName(l.source), target: '_blank', rel: 'noopener noreferrer', title: `Open this activity in ${sourceName(l.source)}` })); });
    return span;
  };
  // pace for runs and swims, speed for rides, from time in motion where the source gives it (Analysis 3.9+)
  const paceCell = (a) => {
    const km = Number(a.km), secs = Number(a.moving_hours || a.hours) * 3600;
    if (!(km > 0 && secs > 0)) return '–';
    if (a.group === 'run') return U.runPace(secs / km);
    if (a.group === 'swim') return U.swimPace(secs / (km * 10));
    if (a.group === 'bike') return U.speed(km / (secs / 3600));
    return '–';
  };
  const speed = (a) => { const km = Number(a.km), hrs = Number(a.moving_hours || a.hours); return km > 0 && hrs > 0 ? km / hrs : null; };   // faster sorts first
  const nameCell = (a) => {
    const tags = [];
    if (isRace(a) || isTest(a)) tags.push(h('span', { className: 'race-tag' + (isRace(a) ? '' : ' test-tag'), textContent: isRace(a) ? 'RACE' : 'TEST' }));
    if ((a.corrected || []).length) tags.push(h('span', { className: 'race-tag fix-tag', textContent: 'CORRECTED', title: `You corrected its ${a.corrected.join(' and ').replace('tss', 'load')} (activity_corrections.csv); the source's data is kept as it was` }));
    return tags.length ? h('span', {}, a.name || sportName(a.group), ...tags) : a.name;
  };
  const REC = { hr: 'HR', temp: 'temp.' };   // the data types its samples hold (Analysis 3.29+)
  // where its power came from: the meter the file names (Analysis 3.39+), else the device that recorded it
  const powerFrom = (a) => (Number(a.np) || Number(a.avg_power)) ? a.power_meter || a.device || null : null;
  const powerCell = (a) => {
    const p = powerFrom(a);
    return p && !a.power_meter ? h('span', { textContent: p, title: `Recorded by ${p}; the file doesn’t name the power meter or trainer` }) : p || '–';
  };
  const ratio = (x, y) => (Number(x) > 0 && Number(y) > 0 ? Number(x) / Number(y) : null);
  const text = (id, label, group, field, more) => ({ id, label, group, cell: (a) => a[field] || '–', sort: (a) => a[field] || null, ...more });
  const number = (id, label, group, value, show, more) => ({ id, label, group, num: true, sort: value, cell: (a) => (value(a) == null ? '–' : show(value(a), a)), ...more });
  const plain = (field) => (a) => cellNum(a[field]) || null;
  const cols = [
    { id: 'date', label: 'Date', group: 'Session', lock: true, cell: (a) => fmtD(t(a.start), { weekday: 'short', day: 'numeric', month: 'short', ...(a.start.slice(0, 4) === DATA.as_of.slice(0, 4) ? {} : { year: 'numeric' }) }).replace(',', '') + (a.start.length > 10 ? ' ' + a.start.slice(11, 16) : ''), sort: (a) => a.start },
    { id: 'name', label: 'Activity', group: 'Session', lock: true, cell: nameCell, sort: (a) => (a.name || '').toLowerCase() },
    { id: 'type', label: 'Type', group: 'Session', on: true, cell: (a) => a.type.replace(/_/g, ' '), sort: (a) => a.type },
    number('time', 'Time', 'Session', (a) => cellNum(a.hours), (v) => hmm(v), { on: true }),
    number('moving', 'Moving time', 'Session', plain('moving_hours'), (v) => hmm(v), { desc: 'Time in motion' }),
    number('km', U.distUnit(), 'Session', plain('km'), (v) => U.dist(v), { on: true, desc: 'Distance' }),
    { id: 'pace', label: 'Pace / speed', group: 'Session', on: true, num: true, cell: paceCell, sort: speed },
    number('elev', `Elev ${U.elevUnit()}`, 'Session', plain('elev_m'), (v) => U.elev(v), { on: true, desc: 'Climbing' }),
    number('tss', 'TSS', 'Load', (a) => cellNum(a.tss), (v) => fmtN(v), { on: true, desc: 'Training load' }),
    text('method', 'Method', 'Load', 'tss_method', { on: true, cell: (a) => (a.tss_method || '–') + (inDoubt(a) ? ' · ' + inDoubt(a) : ''), desc: 'How the TSS was worked out' }),
    number('rated_effort', 'Effort', 'Load', plain('rated_effort'), (v) => `${fmtN(v, v % 1 ? 1 : 0)}/10`, { on: true, desc: 'How hard you rated it, where you recorded it (Rated in). It doesn’t change the TSS' }),
    { id: 'rated_feel', label: 'Feel', group: 'Load', on: true, cell: (a) => feelWord(a) || '–', sort: plain('rated_feel'), desc: 'How you felt, as you rated it (Rated in)' },
    number('np', 'NP', 'Power', plain('np'), (v) => v, { on: true, desc: 'Normalised power (W)' }),
    number('avgp', 'Avg power', 'Power', plain('avg_power'), (v) => v, { desc: 'Average power (W)' }),
    number('vi', 'VI', 'Power', (a) => ratio(a.np, a.avg_power), (v) => v.toFixed(2), { desc: 'Variability index: NP against average power' }),
    number('hr', 'Avg HR', 'Heart rate', plain('avg_hr'), (v) => v, { on: true, desc: 'Average heart rate (bpm)' }),
    number('nphr', 'NP / HR', 'Heart rate', (a) => ratio(a.np, a.avg_hr), (v) => v.toFixed(2), { desc: 'Normalised power per heartbeat a minute, over the whole session' }),
    number('if', 'IF', 'Load', plain('if'), (v) => v.toFixed(2), { on: true, desc: 'Intensity factor' }),
    ...ZKEYS.map((k, i) => number('in_' + k, k.toUpperCase(), 'Time in zones', (a) => (zoneRow(a) ? zoneRow(a)[i + 1] : null), (v) => hmm(v / 60), { desc: `Time in ${zoneName(k)}` })),
    number('hard', 'Z4 or harder', 'Time in zones', (a) => (zoneRow(a) ? minsFrom(zoneRow(a), 'z4') : null), (v) => hmm(v / 60), { desc: 'Time at threshold or harder' }),
    { id: 'zby', label: 'Zones by', group: 'Time in zones', cell: (a) => ZONE_BASIS[(zoneRow(a) || [])[0]] || '–', sort: (a) => (zoneRow(a) || [])[0] || null, desc: 'What its zones were judged by. Heart rate lags, so it shows less of short efforts' },
    { id: 'pm', label: 'Power source', group: 'Power', on: true, cell: powerCell, sort: powerFrom, desc: 'The power meter the file names, else the device that recorded it' },
    text('dev', 'Device', 'Recording', 'device', { on: true, desc: 'What recorded it' }),
    { id: 'rec', label: 'Recorded', group: 'Recording', cell: (a) => (a.recorded ? a.recorded.split(' ').map((k) => REC[k] || k).join(', ') : '–'), sort: (a) => (a.recorded ? a.recorded.split(' ').length : null), desc: 'The data its samples hold' },
    { id: 'src', label: 'Source', group: 'Recording', on: true, cell: sourceCell, sort: (a) => a.source || null, desc: 'Where it came from, with links' }];
  const last = cols.length - 3;   // the fields with no line of their own: before Device, Recorded and Source
  cols.splice(last, 0, ...Object.entries(DATA.activity_fields || {}).filter(([id]) => !cols.some((c) => c.id === id)).map(([id, f]) => fieldColumn(id, f)));
  return cols;
}
const hasData = (c) => c.lock || LOG.some((a) => c.sort(a) != null);

// The picker: a tick per column, by group. A tick redraws the table and is remembered in this browser.
function columnPicker(cols) {
  const box = h('div', { className: 'col-pick', id: 'col-pick' });
  box.setAttribute('role', 'group'); box.setAttribute('aria-label', 'Columns to show');
  for (const g of COL_GROUPS) {
    const mine = cols.filter((c) => c.group === g && !c.lock);
    if (!mine.length) continue;
    box.append(h('fieldset', {}, h('legend', { textContent: g }), ...mine.map((c) => {
      const some = hasData(c), tick = h('input', { type: 'checkbox', checked: colOn(c), disabled: !some });
      tick.dataset.col = c.id;
      tick.addEventListener('change', () => { setCol(c, tick.checked); renderRecent(); $(`#col-pick [data-col="${c.id}"]`)?.focus(); });
      return h('label', { className: some ? '' : 'none', title: (c.desc || c.label) + (some ? '' : ': none recorded') }, tick, c.label);
    })));
  }
  const reset = h('button', { type: 'button', className: 'btn', textContent: 'Back to the default columns', disabled: !colPick.on.length && !colPick.off.length });
  reset.addEventListener('click', () => { colPick = { on: [], off: [] }; saveCols(); renderRecent(); });
  box.append(reset);
  return box;
}
