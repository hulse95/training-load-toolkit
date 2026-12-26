// ---------------- Tools, on the Data & tools page: everything that changes or works on your data, in one place. Under tl serve the
// buttons open the same forms as those beside each section; otherwise each tool's command.
const TOOLS = [
  ['Data', [
    ['Refresh my data', 'fetch what is new, then a new analysis', 'tl refresh', () => openRefresh()],
    ['Import files', 'an export from Garmin, TrainingPeaks, Strava, WHOOP or Apple Health, or activity files', 'tl ingest <file>', () => openImport()]]],
  ['Files', [
    ['Work on a FIT file', 'fix, trim, cut, add laps, join, merge, convert', 'tl fit <tool> <file>', () => openFit()],
    ['Compare devices on one ride', '2 to 4 recordings, lined up and charted', 'tl fit compare <file> --with <file> --report', () => openFit('compare')]]],
  ['Record', [
    ['Record a threshold', 'after a test or race', 'tl thresholds set --ftp-w 260', () => openThresholds()],
    ['Add a lab test', 'VO2max, thresholds, zones', 'tl lab add --date … --sport bike --vo2max …', () => goSection('sec-lab')],
    ['Set my training zones', 'by a method, or your own limits', 'tl zones set run hr --method max_hr --max-hr 190', () => goZones()],
    ['Record strength maxes', 'kg, or a set to estimate them', 'tl strength set back_squat=100', () => openStrength()],
    ['Add an event', 'race, test, trip, illness', 'tl events add --name … --start …', () => openEventForm()],
    ['Add a session you did', 'that no device recorded', 'tl activities add yesterday --sport strength --minutes 45 --rpe 7', () => openAddDone()]]],
  ['Plan', [
    ['Adapt the plan', 'to what you did and readiness', 'tl plan adapt', () => openAdapt()],
    ['Put the tests in my plan', 'the threshold tests due', 'tl plan tests', () => tlDialog({ title: 'Put the tests in your plan', intro: 'Turns an easy session on each test day into the test, and an extra test too close to another into threshold work. The previous version is kept.', op: 'plan.tests', auto: true })],
    ['Add a session', 'to the plan, with its workout written out if you like', 'tl plan add sun --sport run --session "Easy run 40 min"', () => openAddSession()],
    ['Undo a plan change', 'the last move, skip, edit or adapt', 'tl plan undo', () => openUndo()],
    ['Rebuild the plan', 'from your fitness now and the goal', 'tl plan rebuild', () => openRebuild()],
    ['End a plan', 'the day before the next one starts', 'tl plan end', () => openEndPlan()],
    ['Archive a plan', 'put one away, or bring it back: under All plans', 'tl plan archive <plan>', () => goSection('sec-plans')],
    ['Plan settings', 'hours, long day, strength', 'tl plan settings --hours 6-8', () => openSettings()],
    ['Training availability', 'hours you have each day', 'tl plan availability mon=0 sat=4', () => openAvailability()],
    ['Set one week', 'its hours, or an easy week: in the plan calendar’s week', 'tl plan week 2027-01-04=7:easy', () => { calView = 'week'; saveCalView(); renderCal(); goSection('sec-cal'); }],
    ['Make a new plan', 'step by step: goal, dates, schedule, strength', 'tl plan new --goal ftp=320 --end 2027-04-30 --weekday-hours 1.5 --weekend-hours 4', () => openPlanBuilder()]]],
  ['Power meters', [
    ['Calibrate one to the other', 'from rides recorded on both', 'tl power calibrate <device> --against <device>', () => openCalibrate()]]],
  ['Changes', [
    ['Undo a change', 'to events, thresholds, corrections, a plan, or which activities count', 'tl undo', () => openUndoChange()],
    ['Waiting for your yes', 'what an assistant proposed', 'tl changes pending', () => openPending()]]],
];
function openCalibrate() {
  const S = ((DATA.power_meters || {}).summary || []).find((x) => x.median_pct != null);
  const pref = (S && S.devices) || ['', ''];
  tlDialog({ title: 'Calibrate a power meter', intro: 'Puts one meter’s power on the other’s scale from a date, from the rides recorded on both: every ride on it from then is scored again. Your recordings are not changed, and it can be taken out again.', op: 'power.calibrate',
    fields: [{ name: 'device', label: 'The meter to scale', value: pref[1] || '', placeholder: 'Zwift' }, { name: 'against', label: 'The one to trust', value: pref[0] || '', placeholder: 'Edge 840' },
      { name: 'from', label: 'From (blank: the first ride compared)', type: 'date' }] });
}
function renderTools() {
  const L = typeof LIVE !== 'undefined' && LIVE;
  $('#tools-desc').textContent = L ? 'Each opens a form that previews what it would do; nothing is written until you apply it.'
    : 'This page is a saved copy: run tl serve in a terminal to use these from here. Meanwhile, each one’s command:';
  $('#tool-list').replaceChildren(...TOOLS.map(([group, items]) => h('div', { className: 'tool-group' }, h('h3', { textContent: group }),
    ...items.map(([label, sub, command, open]) => {
      if (L) { const b = h('button', { type: 'button', className: 'tool' }, h('strong', { textContent: label }), h('small', { textContent: sub })); b.addEventListener('click', open); return b; }
      return h('div', { className: 'tool' }, h('strong', { textContent: label }), h('small', { textContent: sub }), h('code', { textContent: command }));
    }))));
}
