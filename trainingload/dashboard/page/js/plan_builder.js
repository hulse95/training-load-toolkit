// ---------------- making a plan, step by step (ADR 0061), under tl serve: goal, dates, sports, schedule, strength,
// approach, then a review built by tl plan new. Answers are kept in this browser until the plan is made.
const PB_KEY = 'training-dashboard-plan-builder';
const PB_STEPS = [['goal', 'Goal'], ['dates', 'Dates'], ['sports', 'Sports'], ['schedule', 'Schedule'], ['time', 'Key dates'], ['strength', 'Strength'], ['approach', 'Approach'], ['review', 'Review']];
const PB_DAYS = ['Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat', 'Sun'];
const PB_APPROACH = [
  ['conservative', 'Conservative', 'Fitness (CTL) rises up to about 3 a week, with a recovery week every third. For a return from a break, illness or injury, or a first plan.'],
  ['moderate', 'Moderate', 'Up to about 4 a week, a recovery week every fourth. Steady, with room for life to get in the way.'],
  ['balanced', 'Balanced', 'Up to about 5 a week. The usual choice when you have trained consistently lately.'],
  ['demanding', 'Demanding', 'Up to about 6.5 a week. For experienced athletes who recover well and have the time.'],
  ['aggressive', 'Aggressive', 'Up to about 8 a week. A short runway to an important goal; the most risk of fatigue, illness or injury.']];
const PB_GOALS = [['event', 'A race or test you have', 'one of your events'], ['race', 'A new race', 'add it here: name, date, distance, the time you are after'],
  ['ftp', 'Raise my FTP', 'to a number of watts by a date'], ['pace', 'Faster threshold pace', 'running, by a date'], ['fitness', 'General fitness', 'build steadily to a date, no race']];
const paceText = (s) => s ? `${Math.floor(s / 60)}:${String(Math.round(s % 60)).padStart(2, '0')}` : '';
const pbGoals = () => cal.filter((e) => ['race', 'test'].includes(e.type) && e.t > TODAY_MS && e.status !== 'dns' && !e.legacy)
  .sort((a, b) => (a.priority || 'Z').localeCompare(b.priority || 'Z') || a.t - b.t);
const pbMainSport = () => ((DATA.sports || []).find((s) => ['bike', 'run'].includes(s.group)) || { group: 'bike' }).group;
const pbRecent = () => DATA.tiles && DATA.tiles.last28 ? DATA.tiles.last28.hours / 4 : null;   // hours a week, last 4 weeks
function pbDefaults() {
  const th = DATA.thresholds || {}, goals = pbGoals();
  return { step: 0, seen: 0, goal: goals.length ? 'event' : 'ftp', event_id: goals[0]?.id || '', race: { name: '', start: '', sport: pbMainSport(), distance_km: '', target: '' },
    goal_value: DATA.tiles?.ftp_goal || '', end: '', start: isoDay(TODAY_MS + ((8 - new Date(TODAY_MS).getUTCDay()) % 7) * DAY),
    sports: [pbMainSport()], run_minimum: true, ftp_w: th.ftp_w || '', pace: paceText(th.run_threshold_pace),
    weekday_h: 1, weekend_h: 3, rest: ['Mon'], days: {}, long_day: 'Sat', max_key: 3, strength: 'auto', equipment: 'dumbbells',
    approach: '', hours_min: '', name: '', dates: {}, weeks: {}, keep_mine: true };
}
let pb = null, pbPreview = null;
function pbSave() { try { localStorage.setItem(PB_KEY, JSON.stringify(pb)); } catch (e) {} }
function pbLoad() { try { return JSON.parse(localStorage.getItem(PB_KEY) || 'null'); } catch (e) { return null; } }
const pbDayHours = (d) => pb.days[d] != null && pb.days[d] !== '' ? +pb.days[d] : pb.rest.includes(d) ? 0 : +(PB_DAYS.indexOf(d) >= 5 ? pb.weekend_h : pb.weekday_h) || 0;
const pbTotal = () => PB_DAYS.reduce((s, d) => s + pbDayHours(d), 0);
function pbGoal() {   // {name, date, sport} of the goal as answered so far
  if (pb.goal === 'event') { const e = cal.find((x) => x.id === pb.event_id); return e ? { name: e.name, date: e.start, sport: e.sport } : null; }
  if (pb.goal === 'race') return pb.race.name && pb.race.start ? { name: pb.race.name, date: pb.race.start, sport: pb.race.sport } : null;
  const name = pb.goal === 'ftp' ? `FTP ${pb.goal_value || '?'} W` : pb.goal === 'pace' ? U.text(`threshold pace ${pb.goal_value || '?'}/km`) : 'General fitness';
  return pb.end ? { name, date: pb.end, sport: pb.goal === 'pace' ? 'run' : pb.goal === 'ftp' ? 'bike' : pb.sports[0] } : null;
}
function pbRecommend() {
  const r = pbRecent(), tot = pbTotal();
  if (r == null) return ['balanced', ''];
  if (r < 0.5 * tot) return ['moderate', `Your last 4 weeks averaged ${fmtN(r, 1)} h a week, well under the ${fmtN(tot, 1)} h you have: build up steadily.`];
  if (r < 0.8 * tot) return ['balanced', `Your last 4 weeks averaged ${fmtN(r, 1)} h a week, a little under the ${fmtN(tot, 1)} h you have.`];
  return ['balanced', `Your last 4 weeks averaged ${fmtN(r, 1)} h a week, close to what you have.`];
}
function pbCheck(step) {   // what stops a step, or ''
  const k = PB_STEPS[step][0], g = pbGoal();
  if (k === 'goal') {
    if (pb.goal === 'event' && !pb.event_id) return 'Choose the race or test.';
    if (pb.goal === 'race' && (!pb.race.name || !pb.race.start)) return 'Give the race a name and a date.';
    if (pb.goal === 'race' && t(pb.race.start) <= TODAY_MS) return 'The race is in the past.';
    if (pb.goal === 'ftp' && !(+pb.goal_value >= 50 && +pb.goal_value <= 600)) return 'The FTP to reach, in watts.';
    if (pb.goal === 'pace' && !/^\d{1,2}:[0-5]\d$/.test(String(pb.goal_value).trim())) return `The pace to reach, m:ss per ${units.run_pace} (e.g. ${U.paceOut('4:05')}).`;
  }
  if (k === 'dates') {
    if (!g) return 'When is the goal? Give it a date.';
    if (new Date(t(pb.start)).getUTCDay() !== 1) return 'A plan starts on a Monday.';
    if (t(g.date) <= t(pb.start)) return 'The goal is before the plan would start.';
  }
  if (k === 'sports' && !pb.sports.length) return 'Choose at least one sport.';
  if (k === 'schedule') {
    if (pbTotal() <= 0) return 'Give some hours.';
    if (pbDayHours(pb.long_day) === 0) return `The long session is on ${pb.long_day}, a rest day.`;
  }
  return '';
}
function pbBody() {   // the answers as plan.new takes them
  const b = { goal: pb.goal, start: pb.start, sports: pb.sports, run_minimum: pb.run_minimum, long_day: pb.long_day, max_key: +pb.max_key, replace: true, keep_mine: !!pb.keep_mine, full: true,
    strength: pb.strength, equipment: pb.equipment, approach: pb.approach || pbRecommend()[0], name: pb.name.trim() || null, days: {} };
  for (const d of PB_DAYS) b.days[d] = pbDayHours(d);
  if (pb.dates && Object.keys(pb.dates).length) b.dates = pb.dates;   // days marked in Key dates: your time (ADR 0064)
  if (pb.hours_min !== '') b.hours_min = +pb.hours_min;
  const g = pbGoal(), wk = Object.entries(pb.weeks || {}).filter(([d]) => d >= pb.start && (!g || d <= g.date));   // weeks set in the review; other dates leave some out
  if (wk.length) b.weeks = Object.fromEntries(wk);
  if (pb.goal === 'event') b.event_id = pb.event_id;
  else if (pb.goal === 'race') b.race = { ...pb.race, type: 'race', priority: 'A' };
  else { b.end = pb.end; if (pb.goal !== 'fitness') b.goal_value = String(pb.goal_value).trim(); }
  const th = DATA.thresholds || {}, w = {};
  if (pb.ftp_w !== '' && +pb.ftp_w !== th.ftp_w) w.ftp_w = +pb.ftp_w;
  if (pb.pace && pb.pace !== paceText(th.run_threshold_pace)) w.run_threshold_pace = pb.pace;
  if (Object.keys(w).length) b.working = w;
  return b;
}
// small form pieces, each writing straight into pb
function pbField(label, input, hint) { return h('label', {}, label, input, hint ? h('span', { className: 'hint', textContent: hint }) : null); }
function pbInput(get, set, props = {}) {
  const i = h('input', { value: get() ?? '', ...props });
  i.addEventListener('input', () => { set(props.type === 'number' ? (i.value === '' ? '' : +i.value) : i.value); pbSave(); pbChanged(); });
  return i;
}
function pbSelect(get, set, options) {
  const s = h('select', {}, ...options.map(([v, l]) => h('option', { value: v, textContent: l })));
  s.value = String(get()); s.addEventListener('change', () => { set(s.value); pbSave(); pbChanged(); }); return s;
}
function pbChoice(name, options, get, set) {   // big radio cards: [value, title, text]
  return h('div', { className: 'pb-choices', role: 'radiogroup' }, ...options.map(([v, title, text, extra]) => {
    const r = h('input', { type: 'radio', name, value: v, checked: get() === v });
    r.addEventListener('change', () => { set(v); pbSave(); pbDraw(); });
    return h('label', { className: 'pb-choice' + (get() === v ? ' on' : '') }, r, h('span', {}, h('b', { textContent: title }), extra || null, h('small', { textContent: text })));
  }));
}
let pbChanged = () => {};
function pbStep() {
  const k = PB_STEPS[pb.step][0], th = DATA.thresholds || {};
  if (k === 'goal') {
    const goals = pbGoals(), opts = PB_GOALS.filter(([v]) => v !== 'event' || goals.length);
    const more = pb.goal === 'event' ? [pbField('Which', pbSelect(() => pb.event_id, (v) => { pb.event_id = v; }, goals.map((e) => [e.id, `${e.name} · ${fmtD(e.t, { day: 'numeric', month: 'short', year: 'numeric' })}${e.priority ? ' · ' + e.priority : ''} (${e.type})`])))]
      : pb.goal === 'race' ? [pbField('Name', pbInput(() => pb.race.name, (v) => { pb.race.name = v; }, { placeholder: 'e.g. Dragon Ride' })),
        pbField('Date', pbInput(() => pb.race.start, (v) => { pb.race.start = v; }, { type: 'date', min: isoDay(TODAY_MS + DAY) })),
        pbField('Sport', pbSelect(() => pb.race.sport, (v) => { pb.race.sport = v; }, [['bike', 'Cycling'], ['run', 'Running']])),
        pbField('Distance (km)', pbInput(() => pb.race.distance_km, (v) => { pb.race.distance_km = v; }, { type: 'number', min: 0, step: 'any' })),
        pbField('Time you are after', pbInput(() => pb.race.target, (v) => { pb.race.target = v; }, { placeholder: 'e.g. 5:30:00, or finish' }), 'kept with the race and shown beside its result')]
      : pb.goal === 'ftp' ? [pbField('FTP to reach (W)', pbInput(() => pb.goal_value, (v) => { pb.goal_value = v; }, { type: 'number', min: 50, max: 600 }), th.ftp_w ? `now ${th.ftp_w} W` : '')]
      : pb.goal === 'pace' ? [pbField(`Threshold pace to reach (per ${units.run_pace})`, pbInput(() => U.paceOut(pb.goal_value), (v) => { pb.goal_value = U.paceIn(v); }, { placeholder: 'm:ss' }), th.run_threshold_pace ? `now ${U.runPaceV(th.run_threshold_pace)}` : '')]
      : [h('p', { className: 'hint', textContent: 'The plan builds steady fitness to the date you choose next, with a few hours of steady work as the target.' })];
    return [h('p', { className: 'intro', textContent: 'What is the plan for? A plan counts back from its goal: the taper before it, then the specific work, the build and the base.' }),
      pbChoice('pb-goal', opts, () => pb.goal, (v) => { pb.goal = v; if (v === 'pace' && !/:/.test(pb.goal_value)) pb.goal_value = ''; if (v === 'ftp' && /:/.test(pb.goal_value)) pb.goal_value = ''; }),
      h('div', { className: 'tl-form' }, ...more)];
  }
  if (k === 'dates') {
    const g = pbGoal(), fixed = ['event', 'race'].includes(pb.goal);
    const info = h('div', { className: 'pb-info' }); pbChanged = () => pbDatesInfo(info);
    pbDatesInfo(info);
    return [h('p', { className: 'intro', textContent: 'When it starts and the day it builds to. Starting sooner gives more weeks of base.' }),
      h('div', { className: 'tl-form' },
        pbField('Starts (a Monday)', pbInput(() => pb.start, (v) => { pb.start = v; }, { type: 'date', min: isoDay(TODAY_MS - 6 * DAY) })),
        fixed ? pbField('Goal', h('input', { value: g ? `${g.name} · ${fmtD(t(g.date), { day: 'numeric', month: 'short', year: 'numeric' })}` : '', disabled: true }))
          : pbField('Goal date', pbInput(() => pb.end, (v) => { pb.end = v; }, { type: 'date', min: isoDay(TODAY_MS + 7 * DAY) }), 'a test on that day measures it')),
      info];
  }
  if (k === 'sports') {
    const g = pbGoal(), checks = h('div', { className: 'checks' }, ...[['bike', 'Cycling'], ['run', 'Running'], ['swim', 'Swimming']].map(([v, l]) => {
      const c = h('input', { type: 'checkbox', checked: pb.sports.includes(v) });
      c.addEventListener('change', () => { pb.sports = ['bike', 'run', 'swim'].filter((x) => x === v ? c.checked : pb.sports.includes(x)); pbSave(); pbChanged(); });
      return h('label', {}, c, ' ' + l);
    }));
    const rm = h('input', { type: 'checkbox', checked: pb.run_minimum });
    rm.addEventListener('change', () => { pb.run_minimum = rm.checked; pbSave(); });
    return [h('p', { className: 'intro', textContent: 'The sports to train, and the thresholds the sessions are written for (from your data; change them if you know better).' }),
      h('div', { className: 'tl-form' }, h('label', { className: 'wide' }, 'Sports', checks),
        g && g.sport !== 'run' ? h('label', { className: 'wide' }, h('span', { className: 'checks' }, h('label', {}, rm, ' A little easy running every week, for bone health')), h('span', { className: 'hint', textContent: 'two short runs a week in Base, one later (ADR 0031)' })) : null,
        pbField('FTP (W)', pbInput(() => pb.ftp_w, (v) => { pb.ftp_w = v; }, { type: 'number', min: 50, max: 600 })),
        pbField(`Threshold pace (per ${units.run_pace})`, pbInput(() => U.paceOut(pb.pace), (v) => { pb.pace = U.paceIn(v); }, { placeholder: 'm:ss' })))];
  }
  if (k === 'schedule') {
    const grid = h('div', { className: 'pb-days' }), sum = h('div', { className: 'pb-info' });
    const drawDays = () => {
      grid.replaceChildren(...PB_DAYS.map((d) => {
        const rest = pb.rest.includes(d), c = h('input', { type: 'checkbox', checked: rest, title: 'Rest day' });
        c.addEventListener('change', () => { pb.rest = c.checked ? [...pb.rest, d] : pb.rest.filter((x) => x !== d); delete pb.days[d]; pbSave(); drawDays(); });
        const i = h('input', { type: 'number', min: 0, max: 16, step: 0.25, value: pbDayHours(d), disabled: rest });
        i.addEventListener('input', () => { pb.days[d] = i.value; pbSave(); drawSum(); });
        return h('div', { className: 'pb-day' + (rest ? ' rest' : '') + (d === pb.long_day ? ' long' : '') }, h('b', { textContent: d }), i, h('label', {}, c, ' rest'), d === pb.long_day ? h('small', { textContent: 'long' }) : null);
      }));
      drawSum();
    };
    const drawSum = () => {
      const tot = pbTotal(), r = pbRecent(), rests = PB_DAYS.filter((d) => pbDayHours(d) === 0).length;
      sum.replaceChildren(h('b', { textContent: `${fmtN(tot, 1)} h a week at most` }), ` · ${rests} rest day${rests === 1 ? '' : 's'}`,
        r != null ? ` · your last 4 weeks: ${fmtN(r, 1)} h a week` : '', r != null && tot > 1.6 * r && r > 0
          ? h('div', { className: 'warn', textContent: 'That is a big step up from lately: the plan rises to it gradually, as fast as the approach allows.' }) : '',
        h('div', { className: 'hint', textContent: 'The plan rises to these hours over the weeks; recovery weeks and the taper have less.' }));
    };
    pbChanged = () => { for (const d of PB_DAYS) delete pb.days[d]; pbSave(); drawDays(); };
    drawDays();
    return [h('p', { className: 'intro', textContent: 'The most you can train each day. Weekday and weekend hours fill the week; tick rest days, and change any day below.' }),
      h('div', { className: 'tl-form' },
        pbField('Hours on a weekday', pbInput(() => pb.weekday_h, (v) => { pb.weekday_h = v; }, { type: 'number', min: 0, max: 16, step: 0.25 })),
        pbField('Hours on a weekend day', pbInput(() => pb.weekend_h, (v) => { pb.weekend_h = v; }, { type: 'number', min: 0, max: 16, step: 0.25 })),
        h('div', { className: 'wide' }, grid),
        pbField('Long session on', pbSelect(() => pb.long_day, (v) => { pb.long_day = v; drawDays(); }, PB_DAYS.map((d) => [d, d]))),
        pbField('Hard sessions a week, at most', pbSelect(() => pb.max_key, (v) => { pb.max_key = +v; }, [0, 1, 2, 3, 4].map((n) => [n, String(n)])), 'intervals, threshold, race-pace work; with three, one goes inside the long ride'),
        pbField('Hours a week, at least (optional)', pbInput(() => pb.hours_min, (v) => { pb.hours_min = v; }, { type: 'number', min: 0, step: 0.5 }), 'a floor for the early weeks'),
        h('div', { className: 'wide' }, sum))];
  }
  if (k === 'time') {
    const m = new Map(Object.entries(pb.dates || {}));
    const c = timeCalendar({ live: true, pending: m, first: pb.start ? t(pb.start) : TODAY_MS, clashes: false,
      usual: (ms) => ms >= t(pb.start || isoDay(TODAY_MS)) ? pbDayHours(ytDow(ms)) : null,
      onChange: () => { pb.dates = Object.fromEntries(m); pbSave(); } });
    return [h('p', { className: 'intro', textContent: "Days you can't train or have less time for: a work dinner, a weekend away, an evening you're busy. Drag across them (or shift-click), then choose. Travel, holidays and camps from your events are shown, and planned around already. The days are kept for every plan, this one and later ones." }), c.el];
  }
  if (k === 'strength') {
    return [h('p', { className: 'intro', textContent: 'Strength work supports endurance (and bone health). Sessions are placed away from hard days, and change with the phases: heavier in Base and Build, maintenance later.' }),
      h('h3', { textContent: 'Sessions a week' }),
      pbChoice('pb-st', [['auto', 'Automatic', '2 a week in Base and Build, 1 later, none in race week'], ['off', 'None', 'no strength sessions'], ['1', 'One', 'every week'], ['2', 'Two', 'every week']], () => String(pb.strength), (v) => { pb.strength = v; }),
      h('h3', { textContent: 'What you have' }),
      pbChoice('pb-eq', [['gym', 'A gym', 'barbell lifts: squats, deadlifts'], ['dumbbells', 'Dumbbells', 'at home: split squats, single-leg RDLs'], ['bodyweight', 'Bodyweight only', 'no equipment']], () => pb.equipment, (v) => { pb.equipment = v; })];
  }
  if (k === 'approach') {
    const [rec, why] = pbRecommend(), cur = pb.approach || rec;
    return [h('p', { className: 'intro', textContent: 'How fast load may rise. There is no proven safe limit, so this is your choice; when unsure, take the one suggested.' }),
      why ? h('p', { className: 'pb-info', textContent: `Suggested: ${PB_APPROACH.find((a) => a[0] === rec)[1]}. ${why}` }) : null,
      pbChoice('pb-ap', PB_APPROACH.map(([v, l, d]) => [v, l, d, v === rec ? h('span', { className: 'pill', textContent: 'suggested' }) : null]), () => cur, (v) => { pb.approach = v; })];
  }
  // review
  const out = h('div', { className: 'pb-review' }, h('p', { className: 'muted', textContent: 'Building the plan…' }));
  const name = pbInput(() => pb.name, (v) => { pb.name = v; }, { placeholder: pbGoal() ? `${pbGoal().name} plan` : 'e.g. Spring FTP', maxLength: 60 });
  pbChanged = () => {};
  name.addEventListener('change', () => pbReview(out));
  pbReview(out);
  return [h('div', { className: 'tl-form' }, pbField('Plan name', name, 'its folder is the start date and this name')), out];
}
function pbDatesInfo(box) {
  const g = pbGoal();
  if (!g || !pb.start) { box.replaceChildren(); return; }
  const s = t(pb.start), e = t(g.date), weeks = Math.floor((e - s) / DAY / 7) + 1;
  const during = cal.filter((x) => x.t1 >= s && x.t <= e && !['race', 'test'].includes(x.type) || (x.t > s && x.t < e && ['race', 'test'].includes(x.type) && x.name !== g.name));
  box.replaceChildren(h('b', { textContent: `${weeks} weeks` }), ` · ${fmtD(s, { day: 'numeric', month: 'short' })} to ${fmtD(e, { day: 'numeric', month: 'short', year: 'numeric' })}`,
    weeks < 6 ? h('div', { className: 'warn', textContent: 'Short: mostly the taper. Six weeks or more give room to build.' }) : weeks > 36 ? h('div', { className: 'warn', textContent: 'Long: Base fills the extra weeks. A shorter plan, then another, can adapt better.' }) : '',
    during.length ? h('div', {}, 'Planned around: ', ...during.map((x, i) => [i ? ', ' : '', h('span', { textContent: `${x.name} (${x.type}, ${fmtD(x.t, { day: 'numeric', month: 'short' })}${x.t1 > x.t ? '–' + fmtD(x.t1, { day: 'numeric', month: 'short' }) : ''})` })]).flat()) : '');   // '' and not null: replaceChildren and append write the word null
}
async function pbReview(out) {
  const body = pbBody(), asked = JSON.stringify(body);
  pbPreview = null; pbButtons();
  const res = await tlCall('plan.new', { ...body, apply: false });
  if (asked !== JSON.stringify(pbBody())) return;   // answers changed while it was building
  if (!res.ok) { out.replaceChildren(h('div', { className: 'err', textContent: res.error }), ...(res.details ? [h('ul', {}, ...res.details.map((d) => h('li', { textContent: d })))] : [])); return; }
  const r = res.result; pbPreview = { body, expect: r.preview };
  const ends = r.weeks.length ? isoDay(t(r.weeks.at(-1).start) + 6 * DAY) : r.event.start;
  const maxH = Math.max(1, ...r.weeks.map((w) => w.hours)), b = r.before;
  const warn = [...new Set(r.warnings)].filter((w) => !r.goal_check || w !== r.goal_check.text);
  const day = (d) => fmtD(t(d), { day: 'numeric', month: 'short' });
  const keep = h('input', { type: 'checkbox', checked: !!pb.keep_mine });
  keep.addEventListener('change', () => { pb.keep_mine = keep.checked; pbSave(); pbReview(out); });
  const tot = (k) => r.weeks.reduce((a, w) => a + w[k], 0);
  out.replaceChildren(...[
    h('p', { className: 'sum', textContent: U.text(r.summary) }),
    r.goal_check ? h('div', { className: 'pb-goal ' + r.goal_check.level.replace(' ', '-') }, h('b', { textContent: GOAL_LEVEL[r.goal_check.level] }), h('span', { textContent: U.text(r.goal_check.text) })) : null,
    phaseBar(r.phases, ends, { name: r.event.name, start: r.event.start }),
    h('p', { className: 'hint', textContent: `Peak ${fmtN(maxH, 1)} h. Fitness (CTL) ${fmtN(r.start_ctl)} at the start → ${r.ctl_at_event != null ? fmtN(r.ctl_at_event) : '?'} on the goal day${r.goal_ctl ? ` (your goal CTL is ${r.goal_ctl}${r.goal_ctl_date ? ', reached ' + day(r.goal_ctl_date) : ''})` : ''}.` }),
    b ? h('div', { className: 'pb-cmp' }, h('h3', { textContent: `Against ${b.plans.map((f) => f.replace(/^\d{4}_\d{2}_\d{2} /, '')).join(' and ')}` }),
      (() => { const d = h('div', { className: 'scroll' }); table(d, ['', 'As planned now', 'This plan'], [
        ['Hours from ' + day(r.weeks[0].start), fmtN(b.hours), fmtN(tot('hours'))], ['TSS', fmtN(b.tss), fmtN(tot('tss'))],
        ['Fitness (CTL) on the goal day', b.ctl_at_event != null ? fmtN(b.ctl_at_event) : '–', r.ctl_at_event != null ? fmtN(r.ctl_at_event) : '–']].map((cells) => ({ cells })), [1, 2]); return d; })(),
      r.own.sessions ? h('label', { className: 'pb-keep' }, keep, ` Keep the ${r.own.sessions} session${r.own.sessions === 1 ? '' : 's'} you added, moved or edited there, and the weeks you set`) : null) : null,
    warn.length ? h('div', {}, h('h3', { textContent: 'Worth knowing' }), h('ul', {}, ...warn.map((w) => h('li', { textContent: U.text(w) })))) : null,
    h('h3', { textContent: 'Every week' }), h('p', { className: 'hint', textContent: 'Open a week to see its sessions, or to make it easier or give it other hours.' }),
    h('div', { className: 'pb-wks' }, ...r.weeks.map((w) => pbWeek(w, r, maxH, out)))].filter(Boolean));
  pbButtons();
}
// one week of the review: a line with its hours, opening on its sessions and the two things you can set for it
function pbWeek(w, r, maxH, out) {
  const mon = t(w.start), own = (pb.weeks || {})[w.start] || w.set || null, ss = r.sessions.filter((s) => t(s.date) >= mon && t(s.date) < mon + 7 * DAY);
  const bar = h('i', { className: PHASE_KIND(w.phase) + (w.recovery ? ' recov' : '') }); bar.style.width = Math.max(2, 100 * w.hours / maxH) + '%';
  const d = h('details', { className: 'pb-wkrow', open: pbOpen === w.start }, h('summary', {},
    h('span', { className: 'wk', textContent: `${w.week} · ${fmtD(mon, { day: 'numeric', month: 'short' })}` }), h('span', { className: 'ph', textContent: w.phase + (w.recovery ? ', recovery' : '') + (own ? ' · set by you' : '') }),
    h('span', { className: 'bar' }, bar), h('span', { className: 'n', textContent: `${fmtN(w.hours, 1)} h` }), h('span', { className: 'n', textContent: `${fmtN(w.tss)} TSS` }),
    h('span', { className: 'n was', textContent: w.before ? `was ${fmtN(w.before.hours, 1)} h` : '' }), h('span', { className: 'n', textContent: w.ctl_end != null ? `CTL ${fmtN(w.ctl_end)}` : '' })));
  d.addEventListener('toggle', () => { if (d.open) pbOpen = w.start; else if (pbOpen === w.start) pbOpen = null; });
  const hours = h('input', { type: 'number', min: 0, max: 40, step: 0.25, value: own?.hours ?? '', placeholder: fmtN(w.hours, 1) });
  const kind = h('select', {}, ...[['', 'as the plan has it'], ['easy', 'easy week'], ['normal', 'normal week']].map(([v, l]) => h('option', { value: v, textContent: l })));
  kind.value = own?.easy == null ? '' : own.easy ? 'easy' : 'normal';
  const set = (v) => { pbOpen = w.start; pb.weeks = { ...(pb.weeks || {}), [w.start]: v }; if (!v && !w.set) delete pb.weeks[w.start]; pbSave(); pbReview(out); };
  const go = h('button', { type: 'button', className: 'btn small', textContent: 'Set this week', onclick: () => {
    const v = {}; if (hours.value !== '') v.hours = +hours.value; if (kind.value) v.easy = kind.value === 'easy';
    if (hours.reportValidity()) set(Object.keys(v).length ? v : null); } });
  const list = h('div', { className: 'scroll' });
  table(list, ['Day', 'Session', 'h', 'TSS'], ss.map((s) => ({ cells: [fmtD(t(s.date), { weekday: 'short', day: 'numeric' }),
    h('div', {}, (s.key ? '★ ' : '') + s.session, s.yours ? h('span', { className: 'pill', textContent: 'yours' }) : null, s.structure && s.sport !== 'other' ? h('small', { className: 'pb-str', textContent: U.text(s.structure) }) : null), fmtN(s.hours, 2), fmtN(s.planned_tss)] })), [2, 3]);
  d.append(ss.length ? list : h('p', { className: 'muted', textContent: 'No sessions.' }),
    PHASE_KIND(w.phase) === 'taper' ? '' : h('div', { className: 'pb-set' }, h('label', {}, 'Hours ', hours), h('label', {}, 'Kind of week ', kind), go,
      own ? h('button', { type: 'button', className: 'btn small', textContent: 'As the plan has it', onclick: () => set(null) }) : null));
  return d;
}
let pbOpen = null;   // the week open in the review, kept while it is built again
let pbButtons = () => {};
function pbDraw() {
  const dlg = $('#pb-dlg');
  const steps = h('ol', { className: 'pb-steps' }, ...PB_STEPS.map(([k, label], i) => {
    const b = h('button', { type: 'button', textContent: label + (i < pb.step || (i <= pb.seen && i !== pb.step && !pbCheck(i)) ? ' ✓' : ''), disabled: i > pb.seen });
    if (i === pb.step) b.setAttribute('aria-current', 'step');
    b.addEventListener('click', () => { if (PB_STEPS.slice(0, i).every((_, j) => !pbCheck(j))) { pb.step = i; pbSave(); pbDraw(); } });
    return h('li', {}, b);
  }));
  pbChanged = () => {};
  const body = h('div', { className: 'pb-body' }, ...pbStep().filter(Boolean));
  const status = h('span', { className: 'status', role: 'status' });
  const back = h('button', { type: 'button', className: 'btn', textContent: 'Back', disabled: pb.step === 0 });
  const next = h('button', { type: 'button', className: 'btn primary', textContent: pb.step === PB_STEPS.length - 1 ? 'Create plan' : 'Next' });
  const reset = h('button', { type: 'button', className: 'btn', textContent: 'Start over' });
  const close = h('button', { type: 'button', className: 'pb-x', textContent: '×', 'aria-label': 'Close' });
  close.setAttribute('aria-label', 'Close (your answers are kept)');
  back.addEventListener('click', () => { pb.step--; pbSave(); pbDraw(); });
  reset.addEventListener('click', () => { pb = pbDefaults(); pbSave(); pbDraw(); });
  close.addEventListener('click', () => dlg.close());
  pbButtons = () => { if (pb.step === PB_STEPS.length - 1) next.disabled = !pbPreview; };
  next.addEventListener('click', async () => {
    if (pb.step < PB_STEPS.length - 1) {
      const why = pbCheck(pb.step);
      if (why) { status.textContent = why; return; }
      pb.step++; pb.seen = Math.max(pb.seen, pb.step); pbSave(); pbDraw(); return;
    }
    if (!pbPreview) return;
    next.disabled = back.disabled = true; status.textContent = 'Making the plan…';
    const res = await tlCall('plan.new', { ...pbPreview.body, apply: true, expect: pbPreview.expect });
    if (res.ok && res.result.applied) {
      try { localStorage.removeItem(PB_KEY); } catch (e) {}
      status.textContent = 'Done. Reloading…'; location.hash = 'sec-plan'; location.reload(); return;
    }
    status.textContent = res.ok ? 'The plan changed since the preview: check it again.' : res.error;
    next.disabled = back.disabled = false;
    if (res.ok) pbReview($('.pb-review'));
  });
  pbButtons();
  dlg.replaceChildren(h('div', { className: 'pb-head' }, h('h2', { id: 'pb-title', textContent: 'Plan builder' }), close), steps, body,
    h('div', { className: 'tl-acts' }, status, reset, back, next));
}
function openPlanBuilder() {
  if (!LIVE) return;
  const kept = pbLoad();
  pb = kept && kept.race && Array.isArray(kept.rest) ? { ...pbDefaults(), ...kept } : pbDefaults();
  if (pb.goal === 'event' && !pbGoals().some((e) => e.id === pb.event_id)) pb.event_id = pbGoals()[0]?.id || '';
  pbDraw();
  $('#pb-dlg').showModal();
  $('#pb-dlg .pb-body input:not([type=radio]), #pb-dlg .pb-body select')?.focus();
}
