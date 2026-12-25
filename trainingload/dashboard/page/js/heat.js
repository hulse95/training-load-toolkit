// ---------------- time in the heat, and how adapted that leaves most people (ADR 0090): a guide, not a measurement
const heatDays = new Map((DATA.heat || []).map((r) => [t(r[0]), { hours: r[1], adapted: r[2] }])), HEAT_READY = 14;
const heatWord = (a) => (a >= 2 / 3 ? 'mostly adapted' : a >= 1 / 3 ? 'partly adapted' : a >= 0.1 ? 'a little adapted' : 'not adapted');
function heatTrend(now) {
  const d = now.adapted - now.adapted_week_ago;
  return now.adapted < 0.1 && now.adapted_week_ago < 0.1 ? '' : d > 0.05 ? ', building' : d < -0.05 ? ', fading' : ', holding';
}
// an event's expected temperature, in what it costs and what to do about it; '' without one
function heatForEvent(e) {
  const c = e.expected_temp_c;
  if (c == null || e.t1 < AS_OF) return '';
  const heat = heatOf(e.sport || 'bike'), far = Math.round((e.t - AS_OF) / DAY), out = [`${fmtN(c)} °C expected`];
  if (heat && c > heat.from_c) out.push(`about ${fmtN(heatCost(heat, c))}% less ${e.sport === 'run' ? 'speed' : 'power'} for the same heart rate, so start easier`);
  if (c >= ((DATA.heat_now || {}).warm_c || 25)) out.push(far > HEAT_READY ? `to adapt, train in the heat most days from ${fmtD(e.t - HEAT_READY * DAY, { day: 'numeric', month: 'short' })}` : `you are ${heatWord((DATA.heat_now || {}).adapted || 0)} now, going by your training`);
  return out.join(' · ');
}
function renderHeat() {
  if ($('#sec-heat').hidden) return;
  const now = DATA.heat_now, first = Math.min(...heatDays.keys()), x0 = Math.max(lo(), first), x1 = AS_OF, H = css('--s2'), A = css('--s1');
  $('#heat-desc').textContent = `Outdoor rides and runs that averaged ${now.warm_c} °C or more on your device. An hour makes a heat day. `
    + (now.days_14 ? `Last 14 days: ${now.days_14} heat day${now.days_14 === 1 ? '' : 's'}, ${fmtN(now.hours_14, 1)} h. ` : `None in the last 14 days; the last was ${fmtD(t(now.last), { day: 'numeric', month: 'short', year: 'numeric' })}. `)
    + `That would leave most people ${heatWord(now.adapted)}${heatTrend(now)}.`
    + (now.unknown_14 ? ` ${now.unknown_14} outdoor session${now.unknown_14 === 1 ? '' : 's'} in those days ha${now.unknown_14 === 1 ? 's' : 've'} no temperature, so there may have been more.` : '');
  $('#heat-note').textContent = 'The line is a guide from published averages, not a measurement of you: about ten heat days adapt most people nearly fully, and each day without heat loses about 2.5% of it. Your own rides can’t show how fast you adapt. Heat indoors, saunas and hot baths aren’t counted.';
  legend($('#heat-legend'), [['Hours in the heat', H, 'box'], ['Adaptation, a guide', A, '']]);
  const days = []; for (let ms = x0; ms <= x1; ms += DAY) days.push([ms, heatDays.get(ms) || { hours: 0, adapted: 0 }]);
  timeChart($('#heat'), { x0, x1, panels: [
    { height: 90, y: [0, Math.max(2, Math.ceil(Math.max(...days.map(([, d]) => d.hours))))], label: 'h/day', layers: [{ type: 'bars', values: days.map(([ms, d]) => [ms, d.hours]), color: H }] },
    { height: 90, y: [0, 1], ticks: [0, 0.5, 1], fmt: (v) => (v === 0 ? 'none' : v === 1 ? 'full' : 'half'), layers: [{ type: 'line', values: days.map(([ms, d]) => [ms, d.adapted]), color: A }] }],
  tooltip: (ms) => {
    const d = heatDays.get(ms) || { hours: 0, adapted: 0 };
    return { title: longDate(ms), rows: [{ value: `${fmtN(d.hours, 1)} h`, label: 'in the heat', color: H }, { value: heatWord(d.adapted), label: 'most people, after days like yours', color: A }] };
  } });
}
