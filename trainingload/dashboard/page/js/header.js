// ---------------- header / readiness / tiles (range-independent)
// tl serve analyses a new day when the page is opened (ADR 0106). A page left open overnight, or one that couldn't be
// brought to today, offers it: a button, as a reload by itself could lose what is being typed.
function newDay() {
  if (!LIVE || $('#new-day') || todayMs() <= AS_OF) return;
  $('#sub').after(h('button', { type: 'button', id: 'new-day', className: 'btn', style: 'margin-top:6px', textContent: 'It’s a new day: show today',
    onclick: (e) => { e.target.disabled = true; e.target.textContent = 'Analysing today…'; reloadHere(); } }));
}
document.addEventListener('visibilitychange', () => { if (!document.hidden) newDay(); });
addEventListener('focus', newDay);
function renderStatic() {
  const lastSession = DATA.coverage.activities[1];
  $('#sub').textContent = `As of ${fmtD(AS_OF, { weekday: 'short', day: 'numeric', month: 'short', year: 'numeric' })} · last activity ${fmtD(t(lastSession))} · run “${DATA.run}”`;
  newDay();
  const R = DATA.readiness, [cv, icon] = STATUS[R.level];
  const bar = h('div', { className: 'bar' }); bar.style.background = css(cv);
  const d = h('span', { className: 'dot ' + R.level, textContent: icon }); d.style.background = css(cv); d.style.width = d.style.height = '22px'; d.style.fontSize = '13px';
  const today = pIdx.get(AS_OF), next = plan.find((p) => p.t > AS_OF);
  $('#verdict').replaceChildren(bar, h('div', {},
    h('div', { className: 'k muted', textContent: 'Today’s readiness' }),
    h('div', { className: 'big' }, d, R.verdict),
    h('div', { textContent: R.advice }),
    (DATA.alcohol || {}).note ? h('p', { className: 'inj-note', id: 'alc-note', textContent: DATA.alcohol.note }) : null,
    h('div', { className: 'muted', style: 'margin-top:8px;font-size:12.5px', textContent:
      planAt(TODAY_MS) ? '' : today ? `Planned today: ${today.session}` : next ? `Next planned (${fmtD(next.t, { weekday: 'short', day: 'numeric', month: 'short' })}): ${next.session}` : '' })));
  $('#sigs').replaceChildren(...R.signals.map((s) => h('div', { className: 'sig' },
    h('div', { className: 'k', textContent: s.key }), h('div', { className: 'v', textContent: s.value }),
    statusBadge(s.level, s.label), h('div', { className: 'd', textContent: s.detail }))));

  const T = DATA.tiles, P = DATA.plan_info;
  // change since a week (or 28 days) ago, from the daily series. tone: 1 = up is good, -1 = down is good, 0 = neither
  const at = (ms) => dIdx.get(ms);
  const hoursIn = (a, b) => daily.reduce((s, d) => s + (d.t > a && d.t <= b ? d.hours || 0 : 0), 0);
  const chg = (now, then, { dp = 1, tone = 0, unit = '', since = 'vs 7 days ago' } = {}) => {
    if (now == null || then == null) return null;
    const dv = Math.round((now - then) * 10 ** dp) / 10 ** dp;
    const c = h('span', { className: 'chg' + (dv && tone ? ((dv > 0) === (tone > 0) ? ' good' : ' bad') : ''), title: `${dv > 0 ? '+' : ''}${dv.toFixed(dp)}${unit} ${since}` });
    c.setAttribute('aria-label', c.title);
    if (dv) { const s = el('svg', { viewBox: '0 0 8 8', 'aria-hidden': 'true' }); el('path', { d: dv > 0 ? 'M4 1L7.5 7H.5z' : 'M4 7L.5 1h7z' }, s); c.append(s); }
    c.append(`${dv > 0 ? '+' : ''}${dv.toFixed(dp)}${unit}`); return c;
  };
  const d0 = at(AS_OF), d7 = at(AS_OF - 7 * DAY);
  const tile = (k, v, unit, d, meter, change) => { const c = h('div', { className: 'card tile' }, h('div', { className: 'k' }, h('span', { textContent: k }), change),
      h('div', { className: 'v' }, String(v), unit ? h('small', { textContent: ' ' + unit }) : null));
    if (meter != null) { const m = h('div', { className: 'meter' }); const s = h('span'); s.style.width = Math.min(100, Math.max(0, meter)) + '%'; m.append(s); c.append(m); }
    c.append(h('div', { className: 'd', textContent: d })); return c; };
  $('#tiles').replaceChildren(
    tile('Fitness (CTL)', fmtN(T.ctl), '', `${Math.round(100 * T.ctl / T.goal_ctl)}% of goal ${T.goal_ctl}${P && planGoalHit ? ' · plan hits it ' + fmtD(planGoalHit, { day: 'numeric', month: 'short' }) : ''}`, 100 * T.ctl / T.goal_ctl, chg(d0?.ctl, d7?.ctl, { tone: 1 })),
    tile('Fatigue (ATL)', fmtN(T.atl), '', 'Load over about the last week', null, chg(d0?.atl, d7?.atl)),
    tile('Form (TSB)', (T.tsb > 0 ? '+' : '') + fmtN(T.tsb), '', T.tsb_zone, null, chg(d0?.tsb, d7?.tsb)),
    ...raceTile(),
    ...sportTiles(),
    tile('Last 28 days', fmtN(T.last28.hours, 1), 'h', `${T.last28.sessions} sessions · ${T.last28.tss} TSS${T.baseline.weekly_hours != null ? ' · baseline ' + T.baseline.weekly_hours + ' h/wk' : ''}`, null,
      daily.length && daily[0].t <= AS_OF - 55 * DAY ? chg(hoursIn(AS_OF - 28 * DAY, AS_OF), hoursIn(AS_OF - 56 * DAY, AS_OF - 28 * DAY), { unit: ' h', since: 'vs the 28 days before' }) : null),
    P && P.finished ? tile('Plan', 'Finished', '', `${P.folder} · ended ${fmtD(t(P.end), { day: 'numeric', month: 'short', year: 'numeric' })}`, 100)
      : P ? tile('Plan progress', P.started ? `Wk ${P.current_week}` : 'Starts', P.started ? `/ ${P.weeks}` : fmtD(t(P.start), { day: 'numeric', month: 'short' }),
      `${P.folder} · ends ${fmtD(t(P.end), { day: 'numeric', month: 'short' })}`, P.started ? 100 * (P.current_week - 1) / P.weeks : 0)
      : tile('Plan', '–', '', 'No plan folder found'));
  // a threshold tile for each of your main sports (cycling and running), most-trained first
  function sportTiles() {
    const th = DATA.thresholds, out = [];
    const record = (c) => { if (window.TL && window.TL.token) c.append(act('Record a new one', 'After a test or race', openThresholds)); return c; };
    const bike = () => (T.ftp_working ?? T.ftp_source_w) == null ? tile('LTHR', th.lthr, 'bpm', 'No FTP: rides are scored from heart rate') : tile('FTP', T.ftp_working ?? T.ftp_source_w, 'W', `${T.ftp_working ? 'working estimate · ' : ''}${(T.estimates || {}).ftp_w ? `${T.ftp_working ? T.ftp_source_w + ' W ' : ''}${T.estimates.ftp_w}` : `${T.ftp_source} ${T.ftp_source_w} W`}${T.ftp_goal ? ' · goal ' + T.ftp_goal + ' W' : ''}${T.best20_recent ? ' · best 20 min (28 d) ' + T.best20_recent + ' W' : ''}${perKg(T.ftp_working ?? T.ftp_source_w)}`, T.ftp_goal ? 100 * (T.ftp_working ?? T.ftp_source_w) / T.ftp_goal : null);
    const run = () => {
      const w = (P && P.working) || {};   // the plan's working values, when it sets them, come first
      if (w.run_threshold_pace) return tile('Threshold pace', U.runPaceV(w.run_threshold_pace), U.runPaceUnit(), `working estimate · ${th.run_threshold_pace ? 'source ' + U.runPace(th.run_threshold_pace) : 'no source value'}`);
      if (w.run_ftp_w) return tile('Run FTP', w.run_ftp_w, 'W', `working estimate · ${th.run_ftp_w ? 'source ' + th.run_ftp_w + ' W' : 'no source value'}`);
      const others = [th.run_ftp_w ? `run FTP ${th.run_ftp_w} W` : null, th.run_lthr ? `run LTHR ${th.run_lthr}` : null].filter(Boolean).join(' · ');
      const est = (T.estimates || {}).run_ftp_w;   // a run FTP estimate (used or compared): run FTP leads, as it scores runs with power
      if (est && th.run_ftp_w) return tile('Run FTP', th.run_ftp_w, 'W', [est, th.run_lthr ? `run LTHR ${th.run_lthr}` : null].filter(Boolean).join(' · '));
      if (th.run_threshold_pace) return tile('Threshold pace', U.runPaceV(th.run_threshold_pace), U.runPaceUnit(), others || 'Runs on the flat are scored from pace');
      if (th.run_ftp_w) return tile('Run FTP', th.run_ftp_w, 'W', others + perKg(th.run_ftp_w));
      return tile('Run LTHR', th.run_lthr ?? th.lthr, 'bpm', th.run_lthr ? 'Runs are scored from heart rate' : 'No running threshold: runs use your general LTHR');
    };
    for (const s of (DATA.sports || []).filter((s) => s.share >= 0.1)) {   // sports with at least 10% of your hours
      if (s.group === 'bike') out.push(record(bike())); else if (s.group === 'run') out.push(record(run()));
    }
    return out.length ? out : [record(bike())];
  }
}

