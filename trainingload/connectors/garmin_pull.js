// Garmin Connect pull -> one bundle file in ~/Downloads (garmin_bundle_<timestamp>.json).
// Run in a logged-in https://connect.garmin.com tab (Claude in Chrome javascript tool, or DevTools console).
// `tl pull garmin` fills in the dates and copies this to the clipboard; `tl pull garmin --print-script` prints it.
// Left unfilled (still the SINCE placeholder), it pulls full history.
// Uses only the page's own session; no credentials are read or stored.
// Runs in the background and returns at once; poll `window.__garminPull` for {status, step, result|error}.
// (Long backfills take minutes; browser automation tools time out on long synchronous evaluations.)
{
const SINCE = '__SINCE__';          // 'YYYY-MM-DD' or null
const HRV_SINCE = '__HRV_SINCE__';  // 'YYYY-MM-DD'
const RHR_SINCE = '__RHR_SINCE__';  // 'YYYY-MM-DD' (daily resting HR, pulled in 1-year windows)
const SLEEP_SINCE = '__SLEEP_SINCE__';  // 'YYYY-MM-DD' (nightly sleep, pulled in 28-day windows)
const WEIGHT_SINCE = '__WEIGHT_SINCE__';  // 'YYYY-MM-DD' (weigh-ins, pulled in 1-year windows)
const NOTES = '';

window.__garminPull = { status: 'running', step: 'starting', started: new Date().toISOString() };
const __prog = (step) => { window.__garminPull.step = step; };
(async () => {
  const csrfNow = () => document.querySelector('meta[name="csrf-token"]')?.content;
  if (!csrfNow()) throw new Error('Not signed in to Garmin Connect (no csrf token on page)');
  const H = () => ({ headers: { 'connect-csrf-token': csrfNow(), Accept: 'application/json' }, credentials: 'include' });
  const sleep_ = ms => new Promise(s => setTimeout(s, ms));
  const failed = [];   // windows that still failed after retries: recorded in the bundle, not fatal
  // Pace every call; retry 400/429/5xx with backoff (Garmin throttles bursts, sometimes with a plain 400);
  // retry 401 too: the web app rotates its session token, so headers are rebuilt on every attempt
  // gap: {dataset, since} of a daily window, recorded if it fails so that the next pull asks for it again
  const get = async (p, { optional = false, gap = {} } = {}) => {
    let last;
    for (let attempt = 1; attempt <= 4; attempt++) {
      await sleep_(250);
      const r = await fetch('/gc-api' + p, H());
      if (r.ok) return r.json();
      last = `${r.status} ${(await r.text()).slice(0, 120)}`;
      if ([400, 401, 429].includes(r.status) || r.status >= 500) { await sleep_(1500 * attempt); continue; }
      break;
    }
    if (optional) { failed.push({ path: p, error: last, ...gap }); return null; }
    throw new Error(`${last} on ${p}`);
  };
  // dates are handled as UTC midnights; today is the date here, not UTC's (in Sydney's morning that is still yesterday)
  const iso = (d) => d.toISOString().slice(0, 10);
  const now = new Date();
  const end = new Date(Date.UTC(now.getFullYear(), now.getMonth(), now.getDate()));
  const today = iso(end);
  const since = (SINCE && !SINCE.startsWith('__')) ? SINCE : null;
  // collected data lives on window so nothing is lost if a later step fails; a partial bundle is still saved
  const acts = [], hrv = [], rhr = [], sleep = [], weight = [], meta = {};
  let profile = null;
  const save = (partialError) => {
    const bundle = { schema: 1,
      meta: { source: 'Garmin Connect web API via logged-in browser session', pulled_at: new Date().toISOString(),
              mode: since ? 'incremental' : 'full', since, ...meta, n_activities: acts.length, failed_windows: failed,
              partial: !!partialError, error: partialError || null, notes: NOTES },
      activities: acts, hrv, rhr, sleep, weight, profile };
    const a = document.createElement('a');
    a.href = URL.createObjectURL(new Blob([JSON.stringify(bundle)], { type: 'application/json' }));
    a.download = `garmin_bundle_${new Date().toISOString().replace(/[:.]/g, '-').slice(0, 19)}${partialError ? '_PARTIAL' : ''}.json`;
    document.body.appendChild(a); a.click(); a.remove();
    return { file: a.download, mode: bundle.meta.mode, since, activities: acts.length, hrv_days: hrv.length,
             rhr_days: rhr.length, rhr_first: rhr[0]?.date, sleep_days: sleep.length, sleep_first: sleep[0]?.date, weight_days: weight.length, failed_windows: failed.length, ftp: profile?.ftp_w, partial: !!partialError };
  };
  window.__garminPull.save = save;
  try {

  const drop = ['ownerDisplayName','ownerFullName','ownerProfileImageUrlSmall','ownerProfileImageUrlMedium',
                'ownerProfileImageUrlLarge','userRoles','ownerId'];
  // and where: start/end coordinates, place names and map tracks (a run from home is a home address)
  const where = (k) => /latitude|longitude|polyline|^locationname$/i.test(k);
  // activities: newest-first pages of 100, bounded by startDate when incremental
  meta.activities_partial = true;   // until the last page is in: else the next pull asks for this whole window again
  for (let start = 0; ; start += 100) {
    const q = `limit=100&start=${start}` + (since ? `&startDate=${since}&endDate=${today}` : '');
    const page = await get(`/activitylist-service/activities/search/activities?${q}`);
    if (!page.length) break;
    // who and where go before a page is kept, so a partial bundle holds neither
    page.forEach(a => { drop.forEach(k => delete a[k]); Object.keys(a).filter(where).forEach(k => delete a[k]); });
    acts.push(...page);
    __prog(`activities ${acts.length}`);
    if (start > 50000) throw new Error('runaway paging');
  }
  meta.activities_partial = false;

  // HRV in <=89-day windows
  const hs = new Date((HRV_SINCE && !HRV_SINCE.startsWith('__')) ? HRV_SINCE : today);
  for (let s = hs; s <= end; s = new Date(+s + 89 * 864e5)) {
    const e = new Date(Math.min(+s + 88 * 864e5, +end));
    __prog(`hrv ${iso(s)}`);
    const j = await get(`/hrv-service/hrv/daily/${iso(s)}/${iso(e)}`, { optional: true, gap: { dataset: 'hrv', since: iso(s) } });
    ((j && j.hrvSummaries) || []).forEach(x => hrv.push({ date: x.calendarDate, last_night_avg: x.lastNightAvg ?? '',
      weekly_avg: x.weeklyAvg ?? '', baseline_low: x.baseline?.balancedLow ?? '',
      baseline_high: x.baseline?.balancedUpper ?? '', status: x.status ?? '' }));
  }

  // daily resting HR in 1-year windows. This wellness endpoint takes long ranges; the
  // usersummary heartRate/daily endpoint caps at 28 days and throttles hard on backfills.
  // displayName is used only in the URL; it is not stored in the bundle.
  const dn = (await get('/userprofile-service/socialProfile')).displayName;
  const rs = new Date((RHR_SINCE && !RHR_SINCE.startsWith('__')) ? RHR_SINCE : today);
  for (let s = rs; s <= end; s = new Date(+s + 365 * 864e5)) {
    const e = new Date(Math.min(+s + 364 * 864e5, +end));
    __prog(`rhr ${iso(s)}`);
    const j = await get(`/userstats-service/wellness/daily/${encodeURIComponent(dn)}?fromDate=${iso(s)}&untilDate=${iso(e)}&metricId=60`, { optional: true, gap: { dataset: 'rhr', since: iso(s) } });
    (j?.allMetrics?.metricsMap?.WELLNESS_RESTING_HEART_RATE || []).forEach(x => {
      if (x.value) rhr.push({ date: x.calendarDate, resting_hr: x.value }); });
  }

  // nightly sleep in 28-day windows (the endpoint returns 400 for longer ranges). Summary values only:
  // no per-epoch sleep stages, movement or HR samples. Times are the watch's local clock.
  const ss = new Date((SLEEP_SINCE && !SLEEP_SINCE.startsWith('__')) ? SLEEP_SINCE : today);
  const mins = (v) => v == null ? '' : Math.round(v / 60);
  const hhmm = (ms) => ms ? new Date(ms).toISOString().slice(11, 16) : '';
  for (let s = ss; s <= end; s = new Date(+s + 28 * 864e5)) {
    const e = new Date(Math.min(+s + 27 * 864e5, +end));
    __prog(`sleep ${iso(s)}`);
    await sleep_(400);   // gentler pacing: many small windows
    const j = await get(`/sleep-service/stats/sleep/daily/${iso(s)}/${iso(e)}`, { optional: true, gap: { dataset: 'sleep', since: iso(s) } });
    (j?.individualStats || []).forEach(({ calendarDate: date, values: v = {} }) => {
      if (!v.totalSleepTimeInSeconds) return;
      sleep.push({ date, sleep_score: v.sleepScore ?? '', quality: v.sleepScoreQuality ?? '', total_min: mins(v.totalSleepTimeInSeconds),
        deep_min: mins(v.deepTime), light_min: mins(v.lightTime), rem_min: mins(v.remTime), awake_min: mins(v.awakeTime),
        need_min: v.sleepNeed ?? '', bedtime: hhmm(v.localSleepStartTimeInMillis), wake_time: hhmm(v.localSleepEndTimeInMillis),
        avg_hr: v.avgHeartRate ?? '', respiration: v.respiration ?? '', body_battery_change: v.bodyBatteryChange ?? '' }); });
  }

  // weigh-ins in 1-year windows: the day's latest, lowest and highest. Garmin stores masses in grams
  const kg = (v) => (typeof v === 'number' && v > 0) ? Math.round((v >= 1000 ? v / 1000 : v) * 100) / 100 : '';
  const ws = new Date((WEIGHT_SINCE && !WEIGHT_SINCE.startsWith('__')) ? WEIGHT_SINCE : today);
  let allWeight = true;   // every window answered in the form known here
  for (let s = ws; s <= end; s = new Date(+s + 365 * 864e5)) {
    const e = new Date(Math.min(+s + 364 * 864e5, +end));
    __prog(`weight ${iso(s)}`);
    const j = await get(`/weight-service/weight/range/${iso(s)}/${iso(e)}?includeAll=true`, { optional: true, gap: { dataset: 'weight', since: iso(s) } });
    const known = Array.isArray(j?.dailyWeightSummaries), days = known ? j.dailyWeightSummaries : [], before = weight.length;
    days.forEach(x => {
      const w = x.latestWeight || {}, date = (x.summaryDate || w.calendarDate || '').slice(0, 10);
      if (!date || kg(w.weight) === '') return;
      weight.push({ date, weight_kg: kg(w.weight), min_kg: kg(x.minWeight), max_kg: kg(x.maxWeight),
        entries: x.numOfWeightEntries ?? '', bmi: w.bmi ?? '', body_fat_pct: w.bodyFat ?? '', body_water_pct: w.bodyWater ?? '',
        muscle_mass_kg: kg(w.muscleMass), bone_mass_kg: kg(w.boneMass) }); });
    // a reply in another form says nothing about which weigh-ins exist, so none may be deleted on its word
    const unread = !known || (days.length > 0 && weight.length === before);
    if (unread) allWeight = false;
    if (j && unread)
      failed.push({ path: `/weight-service/weight/range/${iso(s)}/${iso(e)}`, error: 'response not recognised' });
  }
  const newest = weight.reduce((a, r) => (!a || r.date > a.date) ? r : a, null);

  // thresholds snapshot
  const us = (await get('/userprofile-service/userprofile/user-settings', { optional: true }))?.userData || {};
  const ftp = (await get('/biometric-service/biometric/latestFunctionalThresholdPower/CYCLING', { optional: true })) || {};
  const zones = (await get('/biometric-service/heartRateZones', { optional: true })) || [];
  const cyc = zones.find(z => z.sport === 'CYCLING') || zones.find(z => z.sport === 'DEFAULT') || {};
  const runz = zones.find(z => z.sport === 'RUNNING') || {};
  const runFtp = (await get('/biometric-service/biometric/latestFunctionalThresholdPower/RUNNING', { optional: true })) || {};
  profile = { ftp_w: ftp.functionalThresholdPower ?? null, ftp_date: ftp.calendarDate?.slice(0,10) ?? null,
    weight_kg: newest ? newest.weight_kg : (us.weight ? us.weight / 1000 : null), lthr_cycling: cyc.lactateThresholdHeartRateUsed ?? us.lactateThresholdHeartRate ?? null,
    resting_hr: cyc.restingHeartRateUsed ?? null, max_hr: cyc.maxHeartRateUsed ?? null,
    vo2max_cycling: us.vo2MaxCycling ?? null, vo2max_running: us.vo2MaxRunning ?? null,
    hr_zone_floors_cycling: { z1: cyc.zone1Floor, z2: cyc.zone2Floor, z3: cyc.zone3Floor, z4: cyc.zone4Floor, z5: cyc.zone5Floor },
    lthr_running: runz.lactateThresholdHeartRateUsed ?? null,
    run_ftp_w: runFtp.functionalThresholdPower ?? null, run_ftp_date: runFtp.calendarDate?.slice(0,10) ?? null,
    lactate_threshold_speed: us.lactateThresholdSpeed ?? null };

  meta.hrv_since = iso(hs); meta.rhr_since = iso(rs); meta.sleep_since = iso(ss); meta.weight_since = iso(ws);
  // every weigh-in window read: a weigh-in deleted in Garmin Connect is deleted from the master too (ADR 0037)
  meta.complete = allWeight ? ['weight'] : [];
  return save(null);
  } catch (err) {
    meta.hrv_since = meta.hrv_since || HRV_SINCE; meta.rhr_since = meta.rhr_since || RHR_SINCE; meta.sleep_since = meta.sleep_since || SLEEP_SINCE; meta.weight_since = meta.weight_since || WEIGHT_SINCE;
    const r = save(String(err));   // never lose what was collected
    throw new Error(`${err} (partial bundle saved: ${r.file})`);
  }
})().then(r => Object.assign(window.__garminPull, { status: 'done', step: 'downloaded', result: r }))
  .catch(e => Object.assign(window.__garminPull, { status: 'error', error: String(e) }));
'started: poll window.__garminPull';
}
