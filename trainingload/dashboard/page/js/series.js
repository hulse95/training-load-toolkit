// ---------------- races and events (events.csv): cal = every event, races = the races; raceUids marks their sessions
const cal = (DATA.calendar || []).map((e) => ({ ...e, t: t(e.start), t1: t(e.end || e.start) }));
const races = cal.filter((e) => e.type === 'race');
const raceUids = new Set(races.flatMap((e) => (e.sessions || []).flatMap((s) => s.ids || [s.uid])));
const tests = cal.filter((e) => e.type === 'test');   // key tests (benchmarks): signposted like races
const testUids = new Set(tests.flatMap((e) => (e.sessions || []).flatMap((s) => s.ids || [s.uid])));
const racesOn = (ms) => races.filter((e) => ms >= e.t && ms <= e.t1);
const PRI_TEXT = { A: 'A race', B: 'B race', C: 'C race' };
const EV_FILL = { block: '--ev-block', medical: '--ev-medical', race: '--ev-race' };   // shaded spans by kind
const priBadge = (p) => p ? h('span', { className: 'pri ' + p, textContent: p, title: PRI_TEXT[p] }) : '–';
const rhr = DATA.rhr.map((r) => [t(r[0]), r[1]]);
const rhr7 = rhr.map((r, i) => { const w = rhr.filter((q) => q[0] > r[0] - 7 * DAY && q[0] <= r[0]); return [r[0], w.reduce((s, q) => s + q[1], 0) / w.length]; });
const rIdx = new Map(rhr.map((r, i) => [r[0], [r[1], rhr7[i][1]]]));
// weigh-ins (ADR 0037): sparse, so the trend is the average of the weigh-ins in the 28 days up to each one
const wt = (DATA.weight || []).map((r) => [t(r[0]), r[1]]);
const wt28 = wt.map((r) => { const w = wt.filter((q) => q[0] > r[0] - 28 * DAY && q[0] <= r[0]); return [r[0], w.reduce((s, q) => s + q[1], 0) / w.length, w.length]; });
const wIdx = new Map(wt.map((r, i) => [r[0], [r[1], wt28[i][1], wt28[i][2]]]));
const hrv = DATA.hrv.map((r) => [t(r[0]), r[1], r[2], r[3], r[4]]);
const hIdx = new Map(hrv.map((r) => [r[0], r]));
const ef = DATA.ef.map((r) => [t(r[0]), r[1], r[2] || 'bike', r[3] || '', r[4] ?? null, r[5] ?? r[1]]);   // r[3]: outdoor or indoor (rides, ADR 0039); r[4]: its temperature; r[5]: as it would be in the cool (ADR 0089)
const weekly = DATA.weekly.map((w) => ({ t: t(w[0]), hours: w[1], tss: w[3], n: w[5],
  by: w[6] || { bike: [w[2], w[4]], other: [Math.max(0, w[1] - w[2]), null] } }));
// sport groups (trainingload/domain/schema.GROUPS): display name and colour, in reporting order
const SPORTS = { bike: ['Cycling', '--s1'], run: ['Running', '--s2'], swim: ['Swimming', '--s3'], low: ['Light activity', '--neutral'], other: ['Other', '--s1-light'] };
const sportName = (g) => (SPORTS[g] || [g])[0], sportColor = (g) => css((SPORTS[g] || [0, '--ink2'])[1]);
const MAIN = (DATA.sports || [])[0]?.group || 'bike';   // the sport with most hours in the last 90 days
const hasSport = (g) => (DATA.sports || []).some((s) => s.group === g);
const EF_TEXT = {   // per sport group: description, points label, tooltip detail
  bike: ['EF = normalised power ÷ average HR on steady rides ≥ 75 min. Rising means more watts per heartbeat. Only comparable when the same HR strap is used.', 'Steady ride', (a) => `${a.np} W / ${a.avg_hr} bpm`],
  run: ['EF = speed (metres per minute) ÷ average HR on steady, flat road or track runs ≥ 30 min. Rising means more speed per heartbeat. Not comparable with cycling EF.', 'Steady run', (a) => `${U.dist(a.km)} ${U.distUnit()} at ${a.km > 0 ? U.runPace(Number(a.moving_hours || a.hours) * 3600 / a.km) : '–'} / ${a.avg_hr} bpm`] };
// a sport switch above a card's chart ('all': every sport together); remembers the choice for the session. It starts on
// `start`, or on the main sport
const sportPick = {};
function sportSwitch(host, key, sports, onPick, start = MAIN) {
  host.replaceChildren();
  if (!sportPick[key] || !sports.includes(sportPick[key])) sportPick[key] = sports.includes(start) ? start : sports[0];
  if (sports.length < 2) return sportPick[key];
  const seg = h('div', { className: 'seg' }); seg.setAttribute('role', 'group'); seg.setAttribute('aria-label', 'Sport');
  for (const g of sports) {
    const b = h('button', { type: 'button', textContent: g === 'all' ? 'All activities' : sportName(g) });
    b.setAttribute('aria-pressed', String(g === sportPick[key]));
    b.addEventListener('click', () => { sportPick[key] = g; onPick(); });
    seg.append(b);
  }
  host.append(seg);
  return sportPick[key];
}
const planWeeks = []; for (const p of plan) { const wk = p.t - ((new Date(p.t).getUTCDay() + 6) % 7) * DAY; let o = planWeeks.find((q) => q.t === wk); if (!o) { o = { t: wk, hours: 0, tss: 0, week: p.week, phase: p.phase }; planWeeks.push(o); } o.hours += p.hours; o.tss += p.planned_tss; }

