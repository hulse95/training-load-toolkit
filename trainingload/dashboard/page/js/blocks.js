// ---------------- training blocks (ADR 0088): the riding in each block of weeks beside the power or efficiency before and after it
const BLK_AROUND = 6 * 7, BLK_LEAST = 3;        // days either side a result is read over, and the rides it needs there
const BLK_MANY = 10, BLK_CLEAR = 0.4;           // a pattern needs this many blocks, and this strong a link however the weeks are cut
const BLK_LIKE = 0.15;                          // a past block is like the planned one if its hours are within this share
const BLK_OUT = { 1200: ['best 20 min', 'W'], 300: ['best 5 min', 'W'], ef: ['efficiency', 'W/bpm'] };
const BLK_HAD = [['hours', 'riding hours'], ['hard', 'hard minutes'], ['long', 'long rides']];
const WEEK = 7 * DAY, HARD_FROM = 3;            // the place of z4 among a session's zones
const blkRides = LOG.filter((a) => a.group === 'bike').map((a) => ({ t: t(a.start.slice(0, 10)), hours: Number(a.hours) || 0, 300: Number(a.best_300s_w) || null, 1200: Number(a.best_1200s_w) || null, zones: ZONES_BY[a.uid] ? ZONES_BY[a.uid].slice(1) : null }));
const blkEf = ef.filter((r) => r[2] === 'bike').map((r) => ({ t: r[0], ef: r[5] }));   // with heat’s cost taken out: blocks fall in different seasons
const blkFirst = Math.min(...blkRides.filter((r) => r[300]).map((r) => r.t), ...blkEf.map((r) => r.t));   // Infinity: nothing to compare
// the result over some days: the best effort, or the middle efficiency; null where too few rides say
function blkResult(k, from, to) {
  const v = (k === 'ef' ? blkEf : blkRides).filter((r) => r.t >= from && r.t < to && r[k]).map((r) => r[k]);
  return v.length < BLK_LEAST ? null : k === 'ef' ? middle(v) : Math.max(...v);
}
// the blocks of W weeks, oldest first. They start on fixed Mondays, so a block keeps its weeks as time passes; shift: weeks later
function blocksOf(W, k, shift = 0) {
  const len = W * WEEK, zero = 4 * DAY + shift * WEEK, out = [];
  if (!Number.isFinite(blkFirst)) return out;
  for (let a = zero + Math.floor((blkFirst - zero) / len) * len; a <= AS_OF; a += len) {
    const b = a + len, weeks = Math.min(W, (AS_OF + DAY - a) / WEEK), mine = blkRides.filter((r) => r.t >= a && r.t < b);
    const zoned = mine.filter((r) => r.zones), sum = (rows, f) => rows.reduce((s, r) => s + f(r), 0), hours = sum(mine, (r) => r.hours);
    const seen = sum(zoned, (r) => r.hours), done = AS_OF >= b + BLK_AROUND * DAY - DAY;
    const before = blkResult(k, a - BLK_AROUND * DAY, a), after = done ? blkResult(k, b, b + BLK_AROUND * DAY) : null;
    out.push({ a, b, going: b > AS_OF, done, hours: hours / weeks, long: mine.filter((r) => r.hours >= 3).length / weeks,
      hard: hours && seen >= 0.7 * hours ? sum(zoned, (r) => sum(r.zones.slice(HARD_FROM), Number)) / weeks : null,   // too few recordings to say
      ctl: [(dIdx.get(a - DAY) || {}).ctl, (dIdx.get(Math.min(b - DAY, AS_OF)) || {}).ctl], before, after, change: before && after ? 100 * (after / before - 1) : null });
  }
  return out;
}
const ranks = (v) => v.map((x) => v.reduce((s, y) => s + (y < x ? 1 : y === x ? 0.5 : 0), 0));
function correlation(x, y) {
  const n = x.length, mx = x.reduce((a, b) => a + b, 0) / n, my = y.reduce((a, b) => a + b, 0) / n;
  let xy = 0, xx = 0, yy = 0;
  x.forEach((v, i) => { xy += (v - mx) * (y[i] - my); xx += (v - mx) ** 2; yy += (y[i] - my) ** 2; });
  return xx && yy ? xy / Math.sqrt(xx * yy) : 0;
}
// how blocks with more of something changed against the others, by rank, with where they started allowed for: a low start (after a
// break) rises whatever the training was
function blkLink(rows, key) {
  const x = ranks(rows.map((r) => r[key])), y = ranks(rows.map((r) => r.change)), z = ranks(rows.map((r) => r.before));
  const a = correlation(x, y), b = correlation(x, z), c = correlation(y, z), d = Math.sqrt((1 - b * b) * (1 - c * c));
  return d > 1e-6 ? (a - b * c) / d : 0;
}
// {key: 1 more went with better, -1 with worse, 0 no clear link}, or null with too few blocks. Clear: the same way for every start week
function blkPatterns(W, k) {
  const cuts = [...Array(W)].map((_, i) => blocksOf(W, k, i).filter((b) => b.change != null)), out = {};
  for (const [key] of BLK_HAD) {
    const links = cuts.map((rows) => rows.filter((b) => b[key] != null)).map((rows) => (rows.length < BLK_MANY ? null : blkLink(rows, key)));
    if (links.includes(null)) { out[key] = null; continue; }
    out[key] = Math.abs(middle(links)) >= BLK_CLEAR && links.every((v) => v * links[0] > 0) ? Math.sign(links[0]) : 0;
  }
  return Object.values(out).every((v) => v == null) ? null : out;
}
const andList = (v) => (v.length < 2 ? v.join('') : `${v.slice(0, -1).join(', ')} or ${v.at(-1)}`);
function blkSays(W, k) {
  const p = blkPatterns(W, k), name = BLK_OUT[k][0], of = (s) => BLK_HAD.filter(([key]) => p[key] === s).map(([, text]) => text);
  if (!p) return `Too few blocks with a result on both sides to look for a pattern in your ${name}: it takes ${BLK_MANY}.`;
  const up = of(1), down = of(-1), none = of(0);
  return [...(up.length ? [`Blocks with more ${andList(up)} were followed by a better ${name}.`] : []), ...(down.length ? [`Blocks with more ${andList(down)} were followed by a lower ${name}.`] : []),
    ...(none.length ? [`No clear link between ${andList(none)} and your ${name} afterwards.`] : [])].join(' ') + ' Where you started is allowed for, and a link only counts if it holds whichever week the blocks start in. Even then it shows what went together, not what caused it. Hard: threshold or above. Long: 3 hours or more.';
}
// the first W weeks of the plan that start with a week of riding, beside the past blocks with about the same hours
function blkPlanned(W, rows, k) {
  const mon = AS_OF - ((((AS_OF - 4 * DAY) % WEEK) + WEEK) % WEEK) + WEEK, ride = (ms) => plannedOn(ms).filter((s) => s.sport === 'bike').reduce((s, x) => s + (Number(x.hours) || 0), 0);
  const week = (i) => [...Array(7)].reduce((s, _, d) => s + ride(mon + i * WEEK + d * DAY), 0), h0 = [...Array(W + 6)].map((_, i) => week(i)), at = h0.findIndex((x) => x > 0);
  const mine = at < 0 ? [] : h0.slice(at, at + W);
  if (mine.length < W || mine.filter((x) => x > 0).length < W - 1) return '';   // the plan ends before then
  const hours = mine.reduce((a, b) => a + b, 0) / W, like = rows.filter((b) => b.change != null && Math.abs(b.hours / hours - 1) <= BLK_LIKE), up = like.filter((b) => b.change > 0).length;
  return `Your plan has ${fmtN(hours, 1)} h of riding a week for the ${W} weeks from ${fmtD(mon + at * WEEK, { day: 'numeric', month: 'short' })}. `
    + (like.length ? `${like.length} past ${like.length === 1 ? 'block was' : 'blocks were'} about that size: your ${BLK_OUT[k][0]} was higher after ${up} of them.` : 'No past block with a result was about that size.');
}
let blkWeeks = 8, blkOut = '1200';
const blkButtons = document.querySelectorAll('#blk-by button, #blk-len button');
blkButtons.forEach((b) => b.addEventListener('click', () => { if (b.dataset.w) blkWeeks = Number(b.dataset.w); else blkOut = b.dataset.k; renderBlocks(); }));
const blkDates = (b) => `${fmtD(b.a, { day: 'numeric', month: 'short', year: 'numeric' })} – ${fmtD(b.b - DAY, { day: 'numeric', month: 'short', year: 'numeric' })}`;
function renderBlocks() {
  if ($('#sec-blocks').hidden) return;
  const W = blkWeeks, k = blkOut, [name, unit] = BLK_OUT[k], rows = blocksOf(W, k), val = (x) => (x == null ? '–' : k === 'ef' ? fmtN(x, 2) : `${Math.round(x)} W`);
  const pct = (x) => `${x > 0 ? '+' : ''}${fmtN(x, 1)}%`, UP = css('--good'), DOWN = css('--serious'), B = css('--s1');
  const moved = (b) => (b.change != null ? pct(b.change) : b.going ? 'under way' : !b.done ? 'too soon' : 'too few rides');
  blkButtons.forEach((b) => b.setAttribute('aria-pressed', String(b.dataset.w ? Number(b.dataset.w) === W : b.dataset.k === k)));
  $('#blk-desc').textContent = `Your riding in blocks of ${W} weeks, and your ${name} in the ${BLK_AROUND / 7} weeks after each against the ${BLK_AROUND / 7} weeks before. `
    + (k === 'ef' ? `Efficiency is the middle ride’s power per heartbeat${heatOf('bike') ? ', with what heat costs you taken out' : '; heat lowers it'}. Tiredness lowers it too.` : 'It only knows the efforts you made: without an all-out one afterwards, a block looks worse than it was.');
  $('#blk-says').textContent = blkSays(W, k);
  const planned = blkPlanned(W, rows, k); $('#blk-plan').textContent = planned; $('#blk-plan').hidden = !planned;
  legend($('#blk-legend'), [['Riding hours a week', B, 'box'], ['Higher after', UP, 'box'], ['Lower after', DOWN, 'box']]);
  const what = (b) => cal.filter((e) => e.t < b.b && e.t1 >= b.a && (e.priority === 'A' || e.kind === 'medical' || ['illness', 'injury', 'camp', 'travel'].includes(e.type))).map((e) => e.name);
  const line = (b) => [blkDates(b), fmtN(b.hours, 1), fmtN(b.long * Math.min(W, (AS_OF + DAY - b.a) / WEEK)), b.hard == null ? '–' : `${Math.round(b.hard)} min`,
    b.ctl.every((x) => x != null) ? `${fmtN(b.ctl[0])} → ${fmtN(b.ctl[1])}` : '–', `${val(b.before)} → ${val(b.after)}`, moved(b), clip(what(b).join(', '), 60) || '–'];
  const head = ['Block', 'Riding h/week', 'Rides of 3 h+', 'Hard, a week', 'Fitness (CTL)', `${name[0].toUpperCase() + name.slice(1)}${k === 'ef' ? `, ${unit}` : ''}`, 'Change', 'During it'];
  table($('#blk-table'), head, rows.slice().reverse().map(line), [1, 2, 3, 4, 5, 6]);
  const ch = rows.filter((b) => b.change != null).map((b) => b.change), top = Math.max(10, Math.ceil(Math.max(0, ...ch.map(Math.abs)) / 10) * 10), wide = { type: 'bars', widthDays: W * 7, gap: 3, rx: 2, trim: true };
  timeChart($('#blk'), { x0: rows[0].a, x1: AS_OF, panels: [
    { height: 120, y: [0, Math.ceil(Math.max(5, ...rows.map((b) => b.hours)) / 5) * 5], label: 'h/week', layers: [{ ...wide, values: rows.map((b) => [b.a, b.hours]), color: B }] },
    { height: 120, y: [-top, top], ticks: [-top, 0, top], fmt: (v) => `${v > 0 ? '+' : ''}${v}%`, label: 'change after', layers: [
      { ...wide, values: rows.filter((b) => b.change > 0).map((b) => [b.a, b.change]), color: UP }, { ...wide, values: rows.filter((b) => b.change < 0).map((b) => [b.a, b.change]), color: DOWN }, { type: 'hline', y: 0, color: css('--ink2') }] }],
  tooltip: (ms) => {
    const b = rows.find((r) => ms >= r.a && ms < r.b);
    if (!b) return null;
    const v = line(b);
    return { x: Math.min((b.a + b.b) / 2, AS_OF), title: v[0], rows: [{ value: `${v[1]} h`, label: 'riding a week', color: B }, { value: v[3], label: 'at threshold or harder, a week' }, { value: v[2], label: 'rides of 3 h or more' },
      { value: v[5], label: `${name}, before → after` }, { value: v[6], label: 'change' }, ...(v[7] === '–' ? [] : [{ value: '', label: v[7] }])] };
  } });
}
