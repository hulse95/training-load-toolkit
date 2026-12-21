function renderPlan() {
  const P = DATA.plan_info;
  if (!P) { $('#plan-title').textContent = 'Plan'; $('#plan-desc').textContent = 'No plan folder found.'; return; }
  const wk = P.current_week, rows = planNow.filter((p) => p.week === wk);
  $('#plan-title').textContent = P.finished ? `Plan · finished; its last week, ${wk} of ${P.weeks}` : `Plan · week ${wk} of ${P.weeks}: ${rows[0]?.phase ?? ''}`;
  const tests = P.tests.map((x) => fmtD(t(x.date), { day: 'numeric', month: 'short' })).join(', ');
  $('#plan-desc').textContent = `${P.folder} · ${fmtD(t(P.start), { day: 'numeric', month: 'short' })} – ${fmtD(t(P.end), { day: 'numeric', month: 'short', year: 'numeric' })} ${tests ? ' · tests ' + tests : ''}${workingText(P.working || (P.working_ftp ? { ftp_w: P.working_ftp } : {}))}`;
  $('#plan-meter').style.width = (100 * Math.min(1, Math.max(0, (AS_OF - t(P.start)) / (t(P.end) - t(P.start) + DAY)))) + '%';
  const tot = rows.reduce((s, r) => [s[0] + r.hours, s[1] + r.planned_tss], [0, 0]);
  // a multisport plan names each session's sport
  const multi = new Set(planNow.map((r) => r.sport).filter(Boolean)).size > 1;
  table($('#plan-week'), ['Day', 'Session', 'h', 'TSS'],
    rows.map((r) => ({ cls: r.t === AS_OF ? 'today' : '', cells: [fmtD(r.t, { weekday: 'short', day: 'numeric' }), multi && r.sport ? `${sportName(r.sport)}: ${r.session}` : r.session, r.hours ? fmtN(r.hours, 2).replace(/\.?0+$/, '') : '–', r.planned_tss ? fmtN(r.planned_tss) : '–'] }))
      .concat([{ cells: ['Week', '', fmtN(tot[0], 1), fmtN(tot[1])] }]), [2, 3]);
}
