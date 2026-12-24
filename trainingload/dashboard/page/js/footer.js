function renderFoot() {
  const c = DATA.coverage, tc = DATA.tss_counts;
  const li = (txt) => h('li', { textContent: txt });
  $('#foot-body').replaceChildren(
    h('h3', { textContent: 'Data coverage' }),
    h('ul', {}, li(`Activities: ${fmtD(t(c.activities[0]))} – ${fmtD(t(c.activities[1]))}. TSS from the source ${tc.power}, from NP and FTP ${tc.np ?? 0}${tc.pace ? `, from pace ${tc.pace}` : ''}, from HR ${tc.hr}, flat-rate estimate ${tc.est}${tc.manual || tc.rpe ? `, your own (a TSS or an RPE you gave) ${(tc.manual || 0) + (tc.rpe || 0)}` : ''}.`),
      li(`Sources: ${Object.entries(CAPS.activity_sources).map(([k, v]) => `${k} ${v} activities`).join(', ') || 'none'}`
        + (CAPS.merged ? `. ${CAPS.merged} session${CAPS.merged > 1 ? 's' : ''} recorded by more than one source ${CAPS.merged > 1 ? 'were' : 'was'} counted once (config.json → source_priority).` : '.')),
      li(c.hrv ? `Overnight HRV (${CAPS.hrv_source}) and baseline band (${CAPS.hrv_band ? CAPS.hrv_band_source : 'none yet'}): ${fmtD(t(c.hrv[0]))} – ${fmtD(t(c.hrv[1]))}.` : 'Overnight HRV: no source provides it, so the card is hidden.'),
      ...(c.weight ? [li(`Weigh-ins (${CAPS.weight_source}): ${fmtD(t(c.weight[0]))} – ${fmtD(t(c.weight[1]))}.`)] : []),
      li(c.rhr ? `Daily resting HR (${CAPS.rhr_source}): ${fmtD(t(c.rhr[0]))} – ${fmtD(t(c.rhr[1]))}.` : 'Daily resting HR: no source provides it, so the card is hidden.'),
      li(c.sleep ? `Nightly sleep (${CAPS.sleep_sources || CAPS.sleep_source}, summary per night): ${fmtD(t(c.sleep[0]))} – ${fmtD(t(c.sleep[1]))}. Nights before config.json → dashboard_sleep_start are kept in the data but not shown.` : 'Nightly sleep: no source provides it, so the section is hidden.'),
      ...(CAPS.garmin ? [li('Not pulled from Garmin: minute-by-minute sleep stages, all-day Body Battery, stress, SpO2, Training Readiness/Status, second-by-second activity files. See docs/RUNBOOK.md → Foreword.')] : []),
      li('Other sources and formats: see docs/SCHEMA.md and docs/RUNBOOK.md → Other sources.')),
    h('h3', { textContent: 'Provenance' }),
    h('ul', {}, li(`Run “${DATA.run}”, analysis v${DATA.analysis_version}, dashboard v${DATA.dashboard_version}, generated ${DATA.generated.replace('T', ' ')}.`),
      li(`Extracts in master: ${DATA.extracts.join(', ')} · master sha256 ${DATA.master_sha}… · code sha256 ${DATA.code_sha ?? DATA.script_sha}…`),
      li(`Thresholds: ${DATA.thresholds.ftp_w ? `FTP ${DATA.thresholds.ftp_w} W, ` : ''}${sportThresholds(DATA.thresholds)}LTHR ${DATA.thresholds.lthr}, resting HR for zones ${DATA.thresholds.resting_hr} (from ${Object.entries(DATA.thresholds.sources || {}).map(([k, v]) => `${k.replace('_w', '').replace('_', ' ')}: ${v || '–'}`).join(', ') || 'extract ' + DATA.thresholds.source_extract}).`),
      scoredWith(DATA.thresholds.scored_with),
      li('CTL/ATL are 42/7-day exponentially weighted TSS; TSB is yesterday’s CTL − ATL. Form zones: >+25 transition, +5 to +25 fresh, −10 to +5 neutral, −30 to −10 productive, < −30 overreaching risk.')),
    h('div', { className: 'muted', textContent: 'Training information, not medical advice. If you are returning from illness, injury or surgery, your clinician’s guidance takes priority.' }));
}

