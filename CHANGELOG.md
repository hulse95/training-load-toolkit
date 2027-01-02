# Changelog

Capabilities added to, and refined in, the fitness analysis toolkit. Newest first.
The rules for keeping this file are in `docs/RUNBOOK.md → Change management`.

**Versioned components** (each version is stamped into its outputs, so any file can be traced back to an entry here):

| Component | Files | Version lives in | Stamped into |
|---|---|---|---|
| **Pipeline** | `trainingload/{ingestion,store,sources,domain,connectors}`, `trainingload/connectors/garmin_pull.js` | `CANONICAL_SCHEMA` / `MASTER_SCHEMA` in `domain/schema.py`, `RAW_SCHEMA` per adapter + entries below | every bundle (`schema`), manifest entry (`adapter`) and `master/master_meta.json` |
| **Analysis** | `trainingload/analysis`, `trainingload/domain` | `ANALYSIS_VERSION` in `analysis/report.py` | `run_meta.json`, `summary.md` |
| **Dashboard** | `trainingload/dashboard` (incl. the page, `page/`) | `DASHBOARD_VERSION` in `dashboard/build.py` | dashboard footer → Provenance |
| **Config** | `config.json` | listed here when keys are added or change meaning | `config_used.json` in each run |
| **Plan builder** | `trainingload/plan` | `PLAN_VERSION` in `plan/build.py` (from 1.2) | `plan_meta.json` (from 1.2) |
| **Assistant tools** | `trainingload/assist` (tool names, descriptions and schemas included) | `VERSION` in `assist/__init__.py` | MCP `serverInfo.version` |

Entry types: **Added** (new capability), **Changed** (existing behaviour refined), **Fixed** (bug), **Removed**. Your own data changes (pulls, backfills) are recorded in `manifest.json`, not here.

---

## [Unreleased]

## 2027-01-02 · v0.23 (pre-release)

> **Upgrading:** run `tl analyse` (Analysis 3.68): the first analysis measures the stored recordings once more, a few minutes with a long history, and past fitness moves where sessions are scored by heart rate. Restart `tl serve` (Dashboard 1.97). Past weeks can show more missed sessions and unplanned activities, as an activity now counts only on its own day. No data-folder format change.

### Dashboard 1.97.0 · an activity belongs to the day it happened (ADR 0117)
- **Changed (plan calendar, `tl plan adapt`):** a planned session is matched only to an activity of its sport on its own day, no longer to one a day either side. What you did on another day is listed there, as unplanned. A `plan_matches.csv` row that names another day's activity counts as missed.
- **Added (dashboard):** when a week has clearly left the plan (sessions missed and unplanned activities of a quarter of its planned TSS), the plan calendar says so, with *Adapt* and *Rebuild* beside it, until the plan is changed.
- **Changed (`tl plan adapt`):** a key session missed on its day isn't moved if the day before or after had as much in its sport, and today's becomes endurance if that was yesterday: the same work isn't planned twice.

### Dashboard 1.96.0 · an alcohol log that explains and never scores (ADR 0116)
- **Added:** *Alcohol log* on *Health*, and `tl alcohol set yesterday --drinks 2` (`--to DAY`, `remove DAY`): the days with alcohol, in `alcohol.csv`, previewed and undone like any change. A day without needs no entry.
- **Added (dashboard):** when HRV, resting HR or sleep is amber or red, *Today* says on how many of the 7 days before alcohol was logged. The verdict, load and plan don't change.
- **Private:** no assistant tool reads it, and `tl export --tables-only` leaves it out. The note in such an export now also says that lab tests are left out, as they were.

### Analysis 3.68 · heart rate scores a session second by second (ADR 0115)
- **Changed (analysis):** a session scored by heart rate counts each second by itself, and the first minute of each stop, not its average over the whole recording. Hard parts and stop-and-go sessions (skiing, hikes, rides without power) score higher, and past fitness (CTL) moves with them. The first analysis measures the stored recordings once more.

### Plan builder 1.31 · Dashboard 1.95.1 · a later plan starts where the one before it leads (ADR 0114)
- **Fixed (plan builder):** a plan starting weeks from now took the days until then as rest, so it began from almost no fitness and came out far too easy. Days another plan holds now count as planned, in fitness, recent hours and longest session; only days without a plan are rest.

## 2026-12-27 · v0.22 (pre-release)

> **Upgrading:** run `pip install -e .` again if you installed it that way (Windows and Linux need new packages), then `tl data rebuild` and `tl analyse` (Analysis 3.67): the first analysis measures the stored recordings once more, a few minutes with a long history. Restart `tl serve` and any connected assistant (Dashboard 1.95, Assistant tools 1.22.0). No data-folder format change.

### Security scans
- **Changed (CI):** CodeQL also scans the dashboard's JavaScript and the CI workflows, not only the Python.

### Dashboard 1.95, assistant tools 1.22.0 · a race's details and routes (ADR 0113)
- **Added:** a race can have a website, start time and start place, as columns of `events.csv`. *Details* beside it on the *Plan* page shows them with its notes.
- **Added:** GPX routes for a race, with length, climbing and profile: *Add a route (GPX)* under `tl serve`, or `tl events route <id> <file.gpx>` and `tl events unroute`. Kept in `routes/` in the data folder, in backups and in what `tl undo` puts back.
- **Added:** `tl events show <id>` prints everything about one event.

### Dashboard 1.94 · a race's time zone
- **Added:** a race can have a `timezone`, as a trip can: "today" and file times follow it on the race's days, also where the race is within a trip to another zone.

### The same on a Mac, Windows and Linux (ADR 0112)
- **Added:** `tl schedule` on Windows (Task Scheduler) and Linux (systemd), with notifications.
- **Added:** reading a lab report with Windows' own text recognition, and a scanned PDF on Linux (`pdftoppm` with `tesseract`).
- **Added:** `tl menu --launcher` makes a file to double-click on Windows and Linux too.
- **Changed:** `pip install` brings `keyring` on Windows and Linux, and `tzdata` and `tzlocal` on Windows. A Mac still needs nothing.
- **Fixed (Windows):** days and file times follow the PC's time zone; `tl data private` and the warning in `tl status` use access lists; files are UTF-8 whatever the system's own encoding.
- **Fixed (Windows):** the threshold-in-doubt note, undoing an interrupted trim, a second `tl serve`, saying who holds the data folder, and several files dragged into `tl setup` at once.
- **Added:** a lab report's zones are read without their names where the ranges leave no doubt (each starts where the last stops).
- **Changed:** stored paths use `/` on every system. Stored extracts are converted again once.
- **Changed (CI):** the suite also runs on Windows and macOS, and each system's scheduler, keychain and text recognition are tried for real.

### A FIT file from a GPX (ADR 0111)
- **Added:** `tl fit from-gpx route.gpx --start … --finish …`: a FIT file to upload for a ride whose recording was lost, from its route.
  Give the start, the finish (or `--moving`) and the stops (`--stop 40km=30m`, or a position); the times between are estimated from the
  hills. No heart rate, power or device is made up.
- **Added:** `tl fit from-gpx ride.gpx` makes a GPX recording a FIT file, with its own times, heart rate, power, cadence and temperature.

### Dashboard 1.93 · Assistant tools 1.21.1 · forms without codes (ADR 0110)
- **Changed (dashboard):** what you can do on a trip or while ill is picked, not typed as `only:run` or `max_h:1`: sports, hours a day, hardest zone, strength and equipment, and the day you're cleared. A limit the form has no control for is kept.
- **Changed (dashboard):** a strength session's exercises are picked by name, in order.
- **Added (dashboard):** *Time zone there* in the event form, for trips, illness and injury. An assistant's `get_events` gives it too.
- **Added (dashboard):** *Activities* beside a past race or test: tick which it was. Before, only `tl events link`.
- **Added (dashboard):** *Add as a race* and *Not a race* beside a session its source tags as a race.

### A refresh every day by itself (ADR 0107)
- **Added:** `tl schedule on` (a Mac): your data is fetched and analysed every day at 08:00, or the time you give with `--at`, or when
  the Mac next wakes. It is off until you turn it on, needs an API key for Garmin or Strava, and never opens anything. It tells you in a
  notification only when something goes wrong or a key is about to expire; `tl status` says so too, and when it has stopped running.
  `tl schedule test` runs it at once through macOS, which may ask whether Python can use the folder. `tl schedule off` turns it off.

### Dashboard 1.92 · opens on today (ADR 0106)
- **Fixed:** opened on a new day, the dashboard (`tl serve`) showed the last day analysed until you pressed *Refresh*. It now analyses
  the new day first, which takes a few seconds once a day. It fetches nothing: *Refresh* still brings in new data. A page left
  open overnight offers *It's a new day: show today*.

### Analysis 3.67 · Dashboard 1.91 · paces read fast to slow
- **Changed:** a range of paces is written with the faster first (4:45-5:10/km) in planned sessions, the calendar, training zones and
  the terminal. Sessions already in a plan read that way too, and still follow a new threshold; nothing in your plan is rewritten.

### Start from any platform (Pipeline, Analysis 3.66, Dashboard 1.90, Export 1.9.0; ADR 0105)
- **Added:** `tl setup`, for someone starting out: it asks where your training data is (Garmin, Strava, TrainingPeaks, WHOOP, Apple
  Health or files), says how to get it from there and brings it in, then suggests a goal, a baseline and thresholds from your own
  sessions and makes the dashboard. Nobody has to edit `config.json` by hand first. `--json` shows the settings, `--apply` writes them.
- **Added:** *Import files* on the *Data & tools* page (`tl serve`): bring in exports and activity files from the page, several at once
  and of any size, with how to get your history out of each platform.
- **Added:** Garmin's account export (`garmin_export`): activity summaries, sleep and resting heart rate. It fills in what a pull from
  Garmin Connect hasn't given and never replaces it. Not yet tried on a real export.
- **Added:** TrainingPeaks' Workout Summary export (`trainingpeaks_export`), as CSV or zip. It has no time of day, so a session is
  matched to the same one from another source by day, sport and length. Not yet tried on a real export.
- **Fixed** (a review of the above): a newer TrainingPeaks export replaces the days it covers, so a deleted workout goes and none takes
  another's numbers; a ride one source has whole and TrainingPeaks in parts, or the reverse, counts once; exports of the same weeks in one
  zip count once; a Garmin export in an unknown layout is refused instead of read as empty, and one odd record costs only itself.
- **Fixed:** `tl setup` keeps a power estimate when there are few days of resting heart rate, ignores a maximum heart rate too low to be
  one, takes the baseline from older training when there is none lately, and asks
  all its questions again when two answers contradict each other. *Import files* says when the disk is full and keeps a long
  file's ending.
- **Added:** `day_only` on an activity (and in `tl export`): its source gives the day and no time, and the dashboard shows none.

### `tl refresh` without a Garmin (ADR 0104)
- **Changed:** `tl refresh` no longer waits for a Garmin download when you have data and none of it is from Garmin. It says so in a line, with how to start. A first refresh in an empty folder, `--source garmin` and a `garmin` entry in `config.json → connectors` work as before.

### Analysis 3.64 · Dashboard 1.89 · a temperature counts once it has settled (ADR 0103)
- **Fixed (pipeline):** a sensor or bike computer brought from indoors no longer skews a session's temperature. Its readings count from when they first come within 1 °C of what they settle at, where the first 10 minutes were left out before, needed or not. At most 30 minutes or half the session is left out, and a session under 20 minutes gets no temperature, where all of it used to count. `tl data rebuild` applies it to past sessions.

### No platform is special (ADR 0102), in the same versions as below
- **Fixed (analysis):** after a change of device, readings from the old one no longer count in what the new one is judged by. A missing HRV average or band, resting HR's weekly and 60-day averages, and sleep-score averages use one device's readings, so a watch that simply reads higher or lower no longer turns the readiness verdict. A baseline window measured by another device is shown with its name and changes nothing.
- **Changed (dashboard):** every source is named the way its maker writes it (WHOOP, COROS), from one list, `domain/platforms.py`. The weigh-in and threshold-test advice, footer and hints no longer assume a Garmin.

### Analysis 3.63 · Dashboard 1.88 · Export 1.8.0 · Assistant tools 1.21.0 · ratings from any platform (ADR 0101)
- **Added (pipeline):** how hard a session was and how you felt are also read from FIT files (Garmin's fields, and Suunto's *feeling*, not yet tried with a real Suunto file) and from *Perceived Exertion* in a Strava export, each converted to the same scale.
- **Added:** `rated_source`, where you rated it: in the calendar's session pop-up, as the column *Rated in*, in `tl activities --json`, the export and the assistant's `get_activities`. A session recorded on two platforms keeps one platform's rating, never a mix.
- **Changed (pipeline):** a bundle with a rating off the scale (effort 0 to 10, feel 1 to 5) is refused. `docs/SCHEMA.md` has the conversions, TrainingPeaks and Intervals.icu included.

### Pipeline · no control characters from outside
- **Fixed (pipeline, FIT tools, calendar):** control characters in an activity's name, a device's, a calendar title or a name you type are taken out, so they can't recolour or rewrite the terminal that prints them. An activity ID with one is refused. A FIT file's own bytes stay as they were. The next refresh or `tl data rebuild` reads the stored extracts once more.
- **Changed (agents):** `CLAUDE.md` holds the rules and an index; the steps for each request are in `docs/AGENT_TASKS.md`, read when needed.

### Dashboard 1.87 · running paces in your unit everywhere
- **Fixed (dashboard):** with min/mi chosen, suggested thresholds, the targets of planned runs, previews and the pace fields of forms still used min/km. They follow the setting now; what is saved stays per km.

### Analysis 3.62 · Assistant tools 1.20.0 · planned targets follow a threshold (ADR 0100), and a review
- **Changed (CLI, dashboard, assistant):** recording a threshold also gives the planned sessions from today their new watts or paces, undone with it. Before, only rebuilding the plan did.
- **Fixed:** if a threshold or the zones can't be saved, the planned targets stay as they were too.
- **Fixed (assistant):** a temporary threshold can be proposed as one; it would have counted as a test.
- **Fixed (lab reports):** one of more than 20 pages is refused, not read in part; the date of a next test isn't taken for the test's.
- **Changed (analysis):** your usual swings (ADR 0099) are those of the last two years, which also keeps a long history fast.

### Analysis 3.61 · Dashboard 1.86 · thresholds after a break (ADR 0099)
- **Added (analysis, dashboard, CLI):** an FTP or threshold pace measured before 14 days off the sport, or a month at half its usual load, is marked as not confirmed, with the sessions scored by it (`metrics.json → thresholds.in_doubt`), until a test, a new value or a hard session near it.
- **Added:** when the first sessions back took a clearly higher heart rate than usual, a temporary value is offered (`tl thresholds set … --temporary`). It leaves the test due.
- **Added:** recording a lower value after a break offers to date it from your first day back, so the sessions between are rescored too.
- **Fixed (tests):** two tests of the suggested thresholds were never run.

### Analysis 3.60 · Dashboard 1.85 · Assistant tools 1.19.1 · a hard session suggests a new threshold (ADR 0098)
- **Added (analysis, dashboard, CLI):** a run or ride whose best 20, 30 or 60 minutes imply another threshold pace, FTP or threshold heart rate is offered among the actions, with what it rests on, a preview and *Not now* (`metrics.json → thresholds.suggested`). Nothing changes until you apply it. A threshold workout never suggests a lower threshold.
- **Changed (analysis):** the first analysis after the update measures the stored recordings once more.

### Analysis 3.59 · Dashboard 1.84 · lab tests (ADR 0096)
- **Added (dashboard, CLI):** *Progress → Lab tests and VO2max* and `tl lab` keep what a laboratory measured, for cycling and running: VO2max, both thresholds, maximum heart rate, weight and its zones (`lab_tests.csv`). A test changes nothing until you use it as your thresholds or zones, through the usual previews. Assistants can't read it.
- **Added (dashboard, CLI):** *+ From a report* and `tl lab read` read a report, a PDF or photos of it, on this computer and fill in the form. You check each value against the line it came from; only what you save is kept (ADR 0097).
- **Added (analysis):** `metrics.json → vo2max`: Garmin's VO2max estimates, a point each time one changed. Shown beside the lab's, never used.

### Analysis 3.58 · Dashboard 1.83 · Plan builder 1.30 · Assistant tools 1.19.0 · choose how your zones are set (ADR 0095)
- **Added (config, CLI, dashboard, assistant):** for each sport, by power, pace or heart rate: a published method (Friel's running heart rate and pace zones, Coggan's by heart rate, % of maximum heart rate, % of heart rate reserve) or your own limits. *Progress → Time in zones → Your zones*, `tl zones` and `tl zones set`; kept in `config.json → zones`. The preview has the zones before and after and the time in each.
- **Changed (analysis, plan builder):** time in zones, past sessions included, planned targets and the interval check use them. No session's TSS changes, and without a choice everything is as before.

### Dashboard 1.82 · the activity log and Data & tools stay as they are
- **Changed (dashboard):** *Edit layout* is for *Today*, *Plan*, *Progress* and *Health*. *Activity log* and *Data & tools* are pages to work on: their tiles can't be moved, and no others can be put there. Anything moved there before goes back to its own page.

### Dashboard 1.81 · connect your services in the app (ADR 0094)
- **Added (dashboard):** *Connections* on *Data & tools*: Garmin, Strava and Google Calendar, whether each is connected and when a key expires. Under `tl serve` you connect, test, replace and disconnect them there. Keys and secrets go only into the keychain: never a file, a log or a reply, and no assistant tool reaches them.

### Dashboard 1.80 · Assistant tools 1.18.2 · what a new threshold changes, before you say yes (ADR 0093)
- **Added (dashboard, CLI, assistant):** the preview of a threshold says how many sessions already done it scores differently, their TSS before and after, and what that does to your fitness. It warns when sessions from before its date would change too, and says what to record first to keep them.
- **Fixed (CLI):** `tl activities rescore` and corrections show their effect on fitness in the terminal too, not only on the page and with `--json`.

### Analysis 3.57 · Dashboard 1.79 · Export 1.7.0 · Assistant tools 1.18.1 · how hard it felt, from Garmin (ADR 0092)
- **Added (Garmin):** with an API key, each pull reads your own rating of the last 7 days' sessions (Self Evaluation on the watch, or added in Garmin Connect): `rated_effort` and `rated_feel`. They don't change the TSS.
- **Added (dashboard):** *Effort* and *Feel* columns in the activity log, and your rating in the plan calendar's session pop-up. `tl activities --json` and the assistant's `get_activities` have them too.

### Analysis 3.56 · runs scored by pace, not a watch's power estimate (ADR 0091)
- **Fixed (analysis):** easy runs could score close to threshold, because a watch's estimated power for the same pace moves by 10% and more between runs. Flat runs with samples now score from normalised, hill-adjusted pace against the threshold pace; runs with a power meter, hilly runs and trail runs keep power. TSS, IF and CTL of past runs change.

### Analysis 3.55 · Dashboard 1.78 · Export 1.6.0 · Assistant tools 1.18.0 · time in the heat (ADR 0090)
- **Added (analysis, dashboard):** *Time in the heat* on *Health*: hours of outdoor riding and running at 25 °C or more, with a guide to how adapted they leave most people. `heat.csv`; `metrics.json → heat`.
- **Added (events):** `expected_temp_c`, in the event form, `tl events add|edit --expected-temp-c` and the assistant's event tools. Races and events says what it costs you at that temperature and when to start adapting. The plan doesn't change.

### Analysis 3.54 · Dashboard 1.77 · Export 1.5.0 · training blocks and heat (ADR 0088, 0089)
- **Added (dashboard):** *Training blocks* on *Progress*: riding hours, long rides and hard minutes in blocks of 6, 8 or 12 weeks beside your power or efficiency before and after. It claims a link only if it holds whichever week the blocks start in, and shows past blocks the size of your plan.
- **Added (analysis, dashboard):** what heat costs your aerobic efficiency, per sport, measured from your own outdoor sessions, and a switch on *Aerobic efficiency* that takes it out. `ef.csv` gains `avg_temp_c` and `ef_cool`; `metrics.json → ef.<sport>.heat`. Goals, baselines, TSS and the plan are unchanged.

### Dashboard 1.76 · injury history (ADR 0087)
- **Added (dashboard):** *Injury history* on *Health*: past and recurring injuries, what helps, and a reminder beside a planned session of a kind you say sets one off. It never changes the plan, readiness or load.
- **Added (CLI, data):** `tl injuries [add | edit | remove]` and `injuries.csv`, in backups and full exports. No assistant tool reads it, the change log and an undo's preview don't say what an entry is, and `tl export --tables-only` leaves it out.

### Analysis 3.53 · Dashboard 1.75 · Export 1.4 · durability and heart-rate drift (ADR 0086)
- **Added (dashboard):** two tiles on *Progress*. *Durability*: the best 5 or 20 minutes after 1,500 kJ of riding beside the best while fresh, over 90 days. *Heart-rate drift*: how much less power each heartbeat gives in the second half of a steady long ride.
- **Added (analysis):** `durability.csv`, a row per ride of 75 minutes or more with power; in an export too. The first analysis measures every stored recording once, so it takes a little longer.

### Dashboard 1.74 · tiles you can move (ADR 0085)
- **Added (dashboard):** *Edit layout*: drag a tile to another place, beside another tile, or onto a page's name to send it there, and set its width (a third, half, two thirds or full) by its buttons or its right edge. Buttons and the arrow keys do all of it without dragging. With *Undo*, *Reset page* and *Reset all*. Changing the layout needs `tl serve`.
- **Added (data):** `dashboard_layout.json` in the data folder keeps the athlete's own layout, in backups and exports too; without it, the default layout applies.
- **Changed (dashboard):** cards that came in pairs (power and efficiency, HRV and resting HR, the two of sleep) are tiles of their own, each in the side menu. On *Today* the day's sessions are beside the verdict, with the signals below. Old links still work.

### Analysis 3.52 · Dashboard 1.73 · time in zones for every sport
- **Changed (dashboard):** the switch on *Time in zones* is *All activities*, *Cycling*, *Running* and *Other*, and starts on *All activities*. *Both* is gone.
- **Added (analysis):** `zones.csv` and `metrics.json → zones` have walks, hikes, swims, strength and other sports too, by heart rate. A session without heart rate has no zones.

### Dashboard 1.72 · intervals beyond the plan
- **Fixed (dashboard):** a session's pop-up lists the intervals you did beyond the planned ones, and says how many. Until now it showed as many as were planned, the ones that fitted best, and left out the rest.

### Analysis 3.51 · Plan builder 1.29 · a faster analysis (ADR 0084)
- **Removed (analysis, plan builder):** the PNG charts in each run and a plan's `projected_ctl.png`, and with them matplotlib. The dashboard draws every chart itself. `chart_start` in `config.json` is no longer needed; one that is there is ignored.
- **Changed (analysis):** `run_meta.json → cross_source_merges` is the number of merges, not a list. `activities.csv → source_ids` names the recordings behind each session.
- **Changed (all):** an analysis, a plan change and `tl status` take much less time. The numbers are the same.

### Dashboard 1.71 · Assistant tools 1.17.2 · undo that covers more, and files that survive a crash (ADR 0083)
- **Added (`tl undo`, *Undo a change*):** leaving an activity out, bringing one back, and adding or removing a session by hand can be undone like any other change, `tl data forget` and `unforget` included. The list holds the last 20 changes in force, however many undos are among them, and picking one previews it.
- **Changed (dashboard):** after a change the page opens where you were: the same page, scroll position, calendar week and list shown whole. While a change is applied it says what it is doing and for how long.
- **Fixed (dashboard):** the plan builder no longer prints "null" on its Dates and Schedule steps. Editing a form clears its old preview. *Refresh* no longer says "Nothing new." when a source was skipped.
- **Fixed (plan):** a plan's files are replaced whole, so a computer that goes off mid-change can't leave half of one, and a half-kept version is never offered. `tl plan undo` works when the plan's own files can't be read. An undo that was cut short can be run again.
- **Added (`tl status`):** a warning when `config.json` or a plan's files can't be read.
- **Fixed (pipeline):** a damaged master file says to run `tl data rebuild`, a damaged cache entry is made again, a CSV in another encoding says how to save it, and a JSON file nested too deeply no longer stops a refresh.

### Analysis 3.50 · Dashboard 1.70 · Plan builder 1.28 · what a plan leaves short (ADR 0082)
- **Added (dashboard, `tl status`):** how likely the goal of the plan in force is, where its fitness peaks if that is under your goal CTL, and stretches of over 14 days without a day off. Until now the goal check showed only while building a plan.
- **Added (plan builder):** warnings for long stretches without a day off, for fitness that falls on the way to the goal, for a slow start when no least hours were given, and when the kind of race was guessed.
- **Fixed (plan builder):** a run race with only a distance is planned for that distance, not as a marathon. No training is planned on the days of an illness, also when its row has no limits.
- **Changed (plan):** *Adapt* leaves strength out on a red day, in place of turning it into a recovery session.
- **Added (analysis):** `tl check` raises a ride whose load stands for only part of its time (`partial`): much of its power is probably missing.
- **Fixed (`tl status`):** an FTP estimate from before a break is no longer mentioned once a test has replaced it.

### Analysis 3.49 · Dashboard 1.69 · Plan builder 1.27 · readiness against your recent weeks (ADR 0081)
- **Changed (analysis):** readiness judges resting HR against the 60 days before this week (`rhr.recent_avg` in `metrics.json`) and HRV by its band, not against your best period. The distance from that period is still shown, without setting the verdict. `hrv_7d_min_ms` sets it only while there is no band; your resting HR and form limits still do.
- **Added (dashboard):** a planned session says when today's readiness, or an event in the next 14 days, calls for changing it, on *Today* and in the plan calendar, with *Adapt* beside it under `tl serve`. `tl status` and an assistant's `today` say it too.
- **Changed (plan):** *Adapt* moves a threshold test on an amber or red day to the next free day, two to eight days on, in place of turning it into another session.
- **Fixed (dashboard, `tl actions`):** a test isn't suggested on a day an event rules its sport out, such as on a trip: a run doesn't keep the events' limits, so they were not seen.

### Analysis 3.48 · Dashboard 1.68 · Plan builder 1.26 · fixes from a review
- **Fixed (analysis):** a file with a wrong clock (starting before 1990, or lasting over 14 days) no longer stands for every session it seems to overlap. It is left out, named when it comes in, and listed by `tl check`. A device left on for over three days no longer replaces the sessions recorded meanwhile (ADR 0080).
- **Fixed (plan builder):** with about an hour on weekdays, the hard sessions of the last weeks were left out, as their intervals had grown too long to fit. They now use shorter intervals.
- **Fixed (plan):** changing only a session's hours changes its planned TSS with them, the time in its name, and a workout of one steady step.
- **Added (plan):** a heads-up when running rises faster than legs get used to it: a run over 110% of the longest of the 30 days before, or a week over 1.5 times the average of the four before (and over 1.5 h). It shows when you add, move or lengthen a run, when *Adapt* adds running, and in `tl status` for the next two weeks. It never blocks a change.
- **Fixed (dashboard):** a session's hours can be any number, such as 0.67.

### Tools · nothing of yours in a commit
- **Added:** `tools/check_private.py` compares what a commit or push would send with your own data folder, on your computer only, and stops it on a match: event dates, activity numbers, start times and power, weigh-ins, calendar titles, your email address. It names the file and line, never the value. Install it once per clone with `python3 tools/check_private.py --install`.
- **Changed (docs, tests):** every example uses made-up values.

### Dashboard 1.67 · six pages, a question each
- **Changed:** the pages are now *Today* (what to do now), *Plan* (what is ahead), *Progress* (is it working), *Health*, *Activity log* and *Data & tools*. Races and events and the what-if are on *Plan*; the charts of *Training* are on *Progress*; *Tools* and *Data review* are one page (ADR 0079). Old links and bookmarks still open the right page.
- **Added:** *Today* shows the day's sessions and tomorrow's at any width, not only on a phone.
- **Changed:** on a phone the bar at the bottom has all six pages; there is no *More*.
- **Removed:** the *This week* table, which the plan calendar's week repeated (the plan's test dates are now in its description), and the copy of *Your plan* outside the *Plan* page.

### Dashboard 1.66 · time in zones for both sports
- **Added:** *Both* on the *Time in zones* card, beside *Cycling* and *Running*: rides and runs together, each zoned by its own sport's thresholds. Pointing at a week shows each sport's hours.

### Dashboard 1.65 · refresh from the page, and each interval of a session
- **Added:** *Refresh* in the dashboard's header (under `tl serve`; also on *Tools*): fetches new data and analyses it, showing what it is doing, what came in, a source that failed, today's readiness and anything to look at (ADR 0078). Garmin needs its API key connected for this; without one it says to run `tl refresh`.
- **Added:** a planned session's pop-up shows each interval as it was done, under `tl serve`: power or pace, heart rate, the time at target, and whether it was on target, easier, harder, stopped early or not done.
- **Fixed:** what an import changed is worded "1 new activity", not "1 new activities".

### Analysis 3.47 · Dashboard 1.64 · old data reviewed on the page
- **Added:** *Data review* shows your whole history, not only the last 90 days: grouped by type (guesses by sport as well), what changes your numbers most first. *All N are fine* marks a group in one go; what you marked can be looked at again there (ADR 0077).
- **Added:** each finding can be compared with the nearest sessions like it: power, heart rate, the FTP it was scored on, your FTP then, the source's TSS and what counts.
- **Added:** a check for rides the source scored on an FTP it had wrong for a while, one finding for each stretch, and *Score on my FTP* (`tl activities rescore <id> ...`, or `tss: ftp` in `activity_corrections.csv`), which takes the load from the ride's power and your FTP that day. No score changes until you apply it.
- **Added:** before a load is corrected, rescored or left out, the preview says what it does to your fitness, on the day it changes most and today.
- **Added:** *Leave it out* (every recording of the session) and *Bring it back*, beside a finding and under *Correct*; before, only `tl data forget`.

### Dashboard 1.63 · your own calendar
- **Not yet tried with a real Google account:** tested against a stand-in for Google only. Without connecting, a refresh skips it and nothing else changes.
- **Added:** `tl connect google-calendar` (once, read only, a Google app of your own; ADR 0076). Each refresh then reads the events of the calendars you pick for the next six months. Titles and times only: never guests, notes or places.
- **Added:** *My calendar* on the Plan page (under `tl serve`) and `tl calendar`: for each event choose *can't train*, *limited*, *trip*, *just show it* or *ignore*, and ignore the rest in one go. Nothing affects training until chosen; choosing previews first and undoes as one.
- **Added:** every event has a key of its own that stays when it is moved or renamed, so one you chose that changes, or goes, is flagged, with its mark to move, take out or leave. A repeating event is one choice, or one of its dates by itself.
- **Added:** `calendar_choices.csv` (yours: in backups, exports and undo) and `calendar_events.json` (the last read: in none of them). Config: `connectors.google-calendar.calendars` and `.days_ahead`.

### Dashboard 1.62 · on a phone
- **Added:** below 700 px wide the dashboard is laid out for a phone (ADR 0075): pages in a bar at the bottom, sections as chips under a one-row header, the date range and theme behind one button, and *Today* opening with readiness and the day's sessions. A wider window looks as it did.
- **Added:** there, the plan calendar's week is a strip of days with one day under it (swipe or tap), its month a bar for each session; the activity log, events, tests and plans are cards instead of wide tables; menus, pop-ups and forms come up from the bottom, with bigger buttons and fields.
- **Added:** on any touchscreen, a tap on a chart shows its values, and they stay until you tap elsewhere or scroll.

### Dashboard 1.61 · time in zones as a share of the week
- **Added:** *Time in zones* shows hours or each zone's share of the week (bars to 100%), with a switch on the card; the browser remembers it.

### Dashboard 1.60 · how closely you kept to each session
- **Changed:** the plan calendar marks a past session ✓ as planned, ↑ over or ↓ under by its TSS (✗ missed), with how closely you kept to it, 0 to 100%: the mean of time, TSS and, where it had them, hard minutes (ADR 0074). Before, any activity long enough got a ✓.
- **Changed:** the activity that was a session is no longer listed under it. Hover over the mark, or click it, for planned against done and the link. One done a day early or late stays on its own day and says which session it was.
- **Changed:** the calendar matches activities to sessions as `tl plan adapt` does, `plan_matches.csv` included: one activity a session. A session recorded in two files is matched to one of them.
- **Fixed:** *Time in zones* ended at today, so early in a week that week's bar ran out of the card. It now ends with the week, as does *Weekly volume*, which did the same without a plan or with one that ends early in a week.

## 2026-12-22 · v0.21 (pre-release)

> **Upgrading:** run `tl data rebuild`, then `tl analyse` (Analysis 3.46): the first one also builds the store of second-by-second samples, a few minutes with a long history. Restart `tl serve` and any connected assistant (dashboard 1.59). `tl undo` covers changes made from this version on. No data-folder format change.

### Analysis 3.46 · Dashboard 1.59 · Plan builder 1.25 · weekly volume in TSS, and fixes from a review
- **Added** (Dashboard 1.59): *Weekly volume* shows hours or TSS by sport, planned weeks too, with a switch on the card; the browser remembers it.
- **Fixed:** `tl activities --json` gives each session's minutes in zones, as it was documented to; only the assistant's tool did.
- **Fixed:** the check for changes to your past no longer reports a session done later on the day of the earlier analysis, nor fitness moved by a session you added or corrected yourself.
- **Fixed:** a planned test or race is matched to the activity that was one, by your events or its name, not to the ride nearest its length; and a test that is done is done, however soon it ended.
- **Fixed** (Plan builder 1.25): a long session you added or edited still counts as the week's long one after a rebuild, so skipping it no longer brings another; a session that only mentions a test ("Z2 45 min after the FTP test") is not taken for one; of a scrap of a ride and a longer one that covers the session, the longer one is matched to it.
- **Fixed:** Ctrl-C while a plan is written puts it back as it was, as an error does.
- **Fixed:** undoing a redo shows the change as undone again, and `tl undo` takes the change made last even if the computer's clock went back in between.
- **Fixed** (Analysis 3.46): time in zones leaves out a long stop with the recording running, going by the session's moving time. The sample store is made again at the next analysis.

### Pipeline · Analysis 3.45 · Dashboard 1.58 · Plan builder 1.24 · assistant tools 1.17.0 · lighter test weeks and smaller fixes
- **Fixed:** the week of a goal has the hours of the days before it. A test on a Friday had those of a week with a race on Sunday, squeezed into four days. That week's sessions are at most 1.5 h, its one hard session is half as long and at least 3 days before the goal, and a goal from Monday to Wednesday starts its taper the week before.
- **Added:** time in each zone, *Z4 or harder* and what the zones were judged by, as columns to choose in the activity log; and the week's hard minutes, planned and done, under the plan calendar.
- **Added:** `tl activities correct --timezone America/New_York` (also in the dashboard's *Correct* and for assistants): an activity recorded with the clock in another zone starts, and counts on the day, by the clocks where it was.
- **Changed:** analysis runs share the tables and charts that are the same in several, so the disk holds them once (ADR 0073).
- **Changed:** a rebuild records which reader an early import needed, where the manifest didn't say.
- **Changed:** what the toolkit needs to know of each daily measure (HRV, resting heart rate, sleep, weight) is in one place, `domain/measures.py`.

### Analysis 3.44 · Dashboard 1.57 · Plan builder 1.23 · assistant tools 1.16.0 · time in zones, and planned work against done (ADR 0072)
- **Added:** *Time in zones* on the Training page: each week's hours in each zone, for cycling and running, by power or pace where they say it and by heart rate otherwise, against your thresholds on the day. In a run: `zones.csv`, `metrics.json → zones` and a line in `summary.md`; in an export: `training/time_in_zones.csv` (export 1.3.0).
- **Added:** a planned session with hard work in it says how much of it was done, in the plan calendar and `tl plan adapt` ("Threshold or harder: 38 of 40 min"; `work` in its JSON). It changes no status and no proposal.
- **Added:** `tl activities --json` and the assistant's `get_activities` give each session's minutes in zones.
- **Added:** a store of second-by-second samples (`raw/master/streams/`), made from the imports by the first analysis (a minute or two, about 40 KB an activity) and kept up to date by each later one. Derived: safe to delete. No positions.

### Pipeline · Dashboard 1.56 · assistant tools 1.15.0 · a manifest that can be put back, and undo for every change (ADR 0070, 0071)
- **Fixed:** with `manifest.json` missing, `tl data rebuild` emptied the master and reported success; damaged, it stopped every command with a Python error. Both are now refused, and a rebuild won't leave out an extract the manifest has lost.
- **Added:** `tl data recover` puts a lost or damaged manifest back together. Each extract keeps its own entry (`extract.json`) the forgotten activities are also in `forgotten.json`, and the manifest before the last change is kept (`manifest.prev.json`).
- **Added:** `tl undo` puts your files back exactly as they were before any change to events, thresholds, strength maxes, corrections, your time or plans: the last one, or one from `tl undo --list`. Also *Tools → Undo a change* and `propose_undo_change`. It refuses when something was written to the same files since. Changes are kept from this version on, in `history/`.

### Plan builder 1.22 · Dashboard 1.55 · assistant tools 1.14.0 · runs on trips, plans archived and replaced, your own workouts, a fuller review (ADR 0067, 0068, 0069)
- **Added:** when a trip allows only running (`only:run`), a cyclist's plan fills it with easy runs in place of the riding, as many and as long as their recent running allows; for a runner on an `only:bike` trip, easy rides. Not for illness or injury.
- **Added:** `tl plan list`, `archive`, `restore` and `delete`, and *Archive*, *Bring back* and *Delete* under *All plans*. Archiving keeps a plan whole in `plans/archive/`; only an archived plan can be deleted.
- **Added:** `tl plan new --replace` archives a plan in the new one's way, which was refused before, and `--keep-mine` builds around the sessions you added, moved or edited, and the weeks you set, in the plan it takes over from.
- **Added:** write a workout as its steps, `15m z2, 4x(8m 95-100% / 4m z1), 10m z1`: `tl plan add|edit --workout`, or the *Workout* field when adding or editing a session. Its time, TSS and name come from the steps.
- **Added:** a new or rebuilt plan for an FTP or threshold pace says whether the goal is likely, ambitious or very ambitious by its day, with the value more likely by then. A rule of thumb: it changes nothing in the plan.
- **Changed:** the plan builder's review shows every week and its sessions, against the plan it replaces, and any week can be made easier or given other hours there before the plan is made.
- **Changed:** a plan that starts after a new one's goal no longer stops the new one.

### Plan builder 1.21 · Dashboard 1.54 · assistant tools 1.13.0 · hard work in the long ride, weeks you set, skips that stay (ADR 0066)
- **Added:** when a week calls for more hard sessions than there are days that keep a day between them, one goes inside the long ride: endurance first, then sweet spot or threshold, in the same length of ride. It counts as one of your hard sessions a week, so a most of 2 keeps the long ride easy.
- **Added:** set one week of a generated plan: its hours, or an easy week. *Set this week* in the plan calendar, `tl plan week 2027-01-04=7:easy`, or `propose_plan_week`. Later rebuilds keep it, and the weeks after aren't sized from it.
- **Fixed:** a rebuild put back sessions you had skipped, and filled the time of ones you had shortened or moved to another week. It now leaves them out, until you undo it, add a session that day or clear the week. Sessions skipped before this version aren't recorded.
- **Fixed:** the builder no longer sets its own benchmark test within 28 days of one you put in.
- **Fixed:** under `tl serve`, the forms opened from any page but *Training* (a session's edit, move and skip, the plan's settings, adding an event) opened out of sight. They show on every page.
- **Changed:** `tl plan settings` lists the weeks you set and what you skipped.

### Dashboard 1.53 · your plan on Training and on its charts, and a theme to choose
- **Added:** the card of your plan (its phases, dates and what is left) is on *Training* too, before *Performance management*.
- **Added:** dotted lines on the fitness chart mark where each training plan starts and where the last one ends, or its goal.
- **Added:** *CTL what-if* draws your training plan's CTL and ATL from today, dotted, beside the what-if's dashed lines.
- **Changed:** the fitness chart no longer has a line at your goal CTL; it is the what-if's target, and on the *Fitness* tile.
- **Changed:** the theme is light, dark or the system's, chosen in the header; dark until you choose. A choice of the system's own theme made before counts as no choice.
- **Changed:** the dashboard opens on *Training*, not the page last shown; a link to a page or section, and a reload, still open that one.
- **Fixed:** the Plan page's sections and *Weight* have icons in the side menu, and the fitness chart's key shows the race flag.

### Dashboard 1.52 · a workout's steps on their own lines
- **Changed:** in the plan calendar and the fitness chart's day panel, a planned session's structure has a line for each step or exercise, its time first, and a repeat's steps are grouped under its count (*5 ×*). A session's time and TSS no longer break in the middle.

## 2026-12-22 · v0.20 (pre-release)

> **Upgrading:** run `tl data rebuild` (Apple Health times and rides dated in two time zones are read again), then `tl analyse` (Analysis 3.43); restart `tl serve` and any connected assistant (dashboard 1.51). `tl events link` and `unlink` now need `--apply`. If you use Strava and copied the example `config.json`, add `"strava"` to `connectors.refresh`. If two plans overlap, `tl plan end` shows how to end one. No data-folder format change.

### Dashboard 1.51 · one menu for a planned session, and shorter cards
- **Changed:** the note on a planned session in the calendar (why it is there, or what was adapted) is one line; click it for the whole note.
- **Changed:** in the plan calendar and the fitness chart's day panel, a session's *Edit*, *Move* and *Skip* buttons are one ⋯ menu in its corner: *Edit*, *Move to another day*, *Skip session*. It works from the keyboard (arrows, Esc) and in full screen, and has a larger target on a touch screen. Dragging a session to another day works as before.

### Analysis 3.43, plan builder 1.20, dashboard 1.49 · a trip's time zone (ADR 0065), and fixes to the review
- **Added:** a travel, holiday, camp or block row in `events.csv` can have a `timezone`: where you are. On its days "today" is that place's date (at 17:00 in Los Angeles `tl plan skip today` is still that day, though it is past midnight at home), files without a zone (GPX, TCX, some FIT files, a Strava export) date their activities where you were, and the dashboard agrees. `tl events add|edit --timezone America/Los_Angeles`.
- **Added:** `tl status` warns when your computer's clock is in another zone than the one `tl` dates days in.
- **Fixed:** an Apple Health export made on a trip dated every night and weigh-in in the trip's zone; they are read in yours now.
- **Fixed:** one ride dated in two zones more than 14 hours apart (an Auckland home, a trip to the US) was counted twice.
- **Fixed:** the dashboard's "today" was the browser's, so on a trip it offered *Move* and *Skip* on a day `tl` had left behind.
- **Fixed (from the review):** *strip GPS* also clears the splits' start and end positions, and *cut* takes the stretch's GPS metadata, splits and climbs with it; *trim* works out a lap's enhanced speeds again. `42,195` in `events.csv` is refused like any comma, not read as 42,195 km. A malformed date in `thresholds.history` is reported, not a crash. A goal event running past Sunday no longer gets strength and runs in its race week; a rebuild carries on the strength stage. `tl plan undo` is no longer stopped by a problem in `availability.csv` when its revisions never touched it, and an older copy of it comes back whole on Windows. A Garmin pull whose list of older activities fails is no longer marked partial, so weigh-ins deleted in Garmin Connect still go.
- **Fixed (config):** the example `config.json` listed only the inbox and Garmin under `connectors.refresh`, so `tl refresh` never fetched Strava after `tl connect strava`. It leaves the list out now. If you copied it, add `"strava"` to yours.
- **Fixed (docs):** README, RUNBOOK, SCHEMA, ARCHITECTURE, SECURITY and CLAUDE.md checked against the code: commands and buttons that had moved, what a pull and a backup hold, Strava's terms, and what to do about a file read in the wrong time zone.

### Analysis 3.42, plan builder 1.19, dashboard 1.48 · a review of the whole toolkit
- **Fixed (storage):** a crash while the master was being saved could leave it half old, half new without a word; it is now marked as being written and refused until `tl data rebuild`. A crash in the middle of `tl data trim` is finished or undone on the next start. An extract is copied in under a temporary name, then put in place. `tl data backup` waits for a change being written. Folders are made private from the start. On a file system without hard links (some network drives) a new file is still written once only, and a lock held on Windows says *busy*.
- **Fixed (sources):** a Garmin pull stopped by its rate limit now keeps the day's sleep, HRV and weigh-ins it had fetched (they are fetched first), and a failed list of older activities is tried again on the next pull, not taken as the end of history; a file refused once (403) is tried again like any other failure. A Strava history that failed no longer stops the samples of the new rides. Strava JSON dropped into the inbox is stored without GPS or the athlete's identity, as a Strava pull is. WHOOP workouts keep their distance and climb. A TCX lap without its own distance no longer takes a track point's.
- **Fixed (analysis):** a calibration of a power meter now applies when its power was lent to a ride recorded on another device; a threshold's day is the athlete's (the configured time zone), not this computer's; a sample stream with a gap in its times is refused, not misread. The report says by how much a source's TSS has to differ before it is not used.
- **Fixed (your files):** `events.csv` refuses a decimal comma (`42,2`) rather than reading 422; `availability.csv` from a spreadsheet (blank rows, capitals, another encoding) reads or says what is wrong, and is written for Excel; correcting an activity keeps the other lines of `activity_corrections.csv` as you wrote them; two thresholds on the same day are a problem to fix.
- **Fixed (FIT tools):** *strip GPS* also clears segments, ClimbPro climbs, MTB jumps, GPS metadata and course points, and says when developer fields are kept; *trim*, *cut* and *join* scale TSS by the time left as well as the intensity, work out average and top speed again, drop splits and climbs outside what is kept and keep one timer start; *repair* puts a clock that jumped back on the real date; *merge* takes the altitude from a watch that writes only the enhanced field, and two records in one second no longer stop it; *compare* holds a range to the time the files share; a chained file whose header is cut short is read as trailing bytes.
- **Fixed (plans):** `tl plan rebuild` lays the plan out from its own start, so recovery weeks, strength stages, the FTP test and key-session levels carry on instead of starting again. A trip over part of a week keeps sessions it rules out off its own days. A long session is held to its share of a week the ramp cap cut; a key session at a high level fits the minutes the week asks for; every day of a goal event that runs past Sunday is planned; openers fit a short day and the FTP and run tests take an hour. Undo to an older version puts back the days marked by every change after it, and reads revisions kept by the first Your time.
- **Fixed (changes):** a change applied after a preview now also has to warn the same and do the same besides (a plan it ends, the plans and sessions your time rebuilds); `tl serve` refuses an apply without the preview's key; `NaN` and `Infinity` are refused as JSON; a rebuild that fails while writing leaves the plan as it was; `true` is not 1 kg, 2.5 hard sessions are not 2, and a date before year 1 is an error, not a crash.
- **Changed:** `tl events link` and `unlink` show the change first and write with `--apply` (or a yes at the terminal), then run the analysis.
- **Fixed (command line):** a usage error under `--json` is one JSON object; `tl tools call --args` must be an object; `tl mcp --print-config` gives the data folder in full; `fittools compare --report` no longer crashes after writing the page; `tl availability set sun..fri` runs to the Friday after; `tl check ok` writes only the findings it asked about; a download renamed while `tl refresh` waits no longer stops it.
- **Fixed (dashboard):** a `plan.json` cut short no longer stops `tl status`, `tl actions` or the dashboard; a touch cancelled while marking days chooses nothing; a month's day opens its week from the keyboard; a device name can't break the compare report's script.

### Plan builder 1.19, dashboard 1.48 · review fixes for plans and your time
- **Fixed:** `tl plan undo` of a change that marked days put back the whole of your time, taking away days marked since and other plans' days; a revision now keeps only the dates its change touched (`your_time.json`).
- **Fixed:** marking days, or changing a plan's settings, started from the latest analysis again once a session had been moved, skipped or edited, so every week could change; `plan_meta.json` now keeps the run the plan was generated from (`built_on`).
- **Fixed:** marking days held by two plans could leave the first rebuilt when the second failed; every plan is previewed first, and those rebuilt are put back on a failure.
- **Fixed:** `tl plan end` (and *End it*) with no plan named could pick two old, past plans that overlapped; it now ends the plan in force or the next, and finds the plan after it by date.
- **Fixed:** `tl availability set` crashed when the days were already marked that way; `tl plan <folder>` crashed on an ended generated plan.
- **Fixed:** one unreadable `plan.json` in any plan folder stopped the dashboard from being built.
- **Fixed:** the plan builder refused to make a plan once a key date it kept had passed; past dates are now left out.
- **Fixed:** *Settings* and *Availability* on a plan made but not started said there was no plan in force.
- **Fixed:** moving, adding or editing a session onto a day marked in your time gave no warning.
- **Fixed:** a hand-written plan's clashes are checked per day (all its hours, and one session when the day allows one); your time takes dates only as YYYY-MM-DD; the calendar offers *low intensity only*, drags with a finger, and no longer adds a page listener each time it is drawn.

### Plan builder 1.18, dashboard 1.47 · your time: the days you can't train, on a calendar (ADR 0064)
- **Added:** *Your time* on the Plan page: a month calendar of the days you can't train or have less time for, with the plan's usual hours each day and your travel, holidays, camps, illness and races over it. Under `tl serve`, drag across days, choose *Can't train*, *Limited* (hours, one sport, one session) or *As usual* with a note, then preview: the plans holding those days are rebuilt from today. A saved mark a planned session breaks is flagged.
- **Added:** `availability.csv` in the data folder holds those days for every generated plan, now and later (over a plan's own availability), and `tl plan adapt` reads it. `tl availability` lists them with the events that limit days; `tl availability set 2027-01-14=off 2027-01-16..2027-01-17=1.5:run --note "away"` marks days (a preview first). `tl plan undo` puts the days back with the plan.
- **Added:** the plan builder's *Key dates* step: the same calendar, so a new plan starts around those days.
- **Changed:** a rebuild for a setting or a marked day starts from the analysis the plan was last built on, so it changes what you changed; only `tl plan rebuild` starts from your fitness now.
- **Added:** for assistants, `get_your_time` and `propose_key_dates`.

### Plan builder 1.17, dashboard 1.46 · one plan at a time, a rebuild from now, a phase bar to open (ADR 0063)
- **Changed:** one plan holds each day. A new plan ends the plan running at its start the day before: its later sessions are taken out (kept in its revisions), and its `plan.json` says `ended` and `replaced_by`. A plan can't start on or before one already made, and an undo can't bring back days a later plan holds.
- **Added:** `tl plan end [--on DATE]` ends a plan; by default the first that runs into a later one, the day before that one starts. For plans made before this, it removes the overlap.
- **Added:** `tl plan rebuild` (the Plan page's *Rebuild*) builds a generated plan again from this week, from the fitness and recent training of the latest analysis, for its goal, with its settings, availability and pinned sessions. The weeks before stay. The preview shows each week's hours and TSS, and the fitness on the goal's day, before and after. It's undone like any plan change.
- **Added:** on the Plan page each phase of the timeline opens what is in it: its dates, what it is for, a bar for each week's hours (each opening that week in the calendar) and its hard sessions. A note offers a rebuild when today's fitness is 5 or more off what the plan expected, and *End it* when a plan still runs into the next.
- **Changed:** a plan's revisions keep `plan_targets.csv` and `plan_decisions.json` too, so an undo puts back a rebuilt plan's targets.

### Dashboard 1.45 · the fitness chart follows the next plan (ADR 0062)
- **Changed:** the fitness chart's planned CTL, form and daily TSS, its day panel, weekly volume's planned weeks, the what-if's plan line and the date the plan reaches your goal CTL follow a plan that starts later from the day it takes over, to its end, instead of the plan it replaces. A day of the later plan is labelled with it.

### Dashboard 1.44 · the next plan in the calendar (ADR 0062)
- **Changed:** the plan calendar shows a plan that starts later from the day it takes over, with its own week numbers, instead of the old plan's sessions; the month view says when each plan holds, and the Plan page until when the current one is in force.
- **Fixed:** *Move*, *Skip*, *Edit* and *Add* on a day of a later plan (and `tl plan move|skip|edit|add` without `--plan`) changed the plan in force instead; they now change the plan that holds the day. A move into another plan's days, or one edit across two plans, is refused.

### Plan builder 1.16, dashboard 1.43 · a plan builder and a Plan page (ADR 0061)
- **Added:** a *Plan* page: the plan in force (or the next one) with its phases on a timeline, today and the goal marked; this week; the plan calendar (moved from Training); and every plan, with whether it is in force, starts later or is past.
- **Added:** under `tl serve`, *+ New plan* builds a plan step by step: goal, dates, sports and thresholds, the hours you have on weekdays and at the weekend with rest days and the long day, hard sessions a week, strength sessions and equipment, the approach (suggested from your last four weeks), then a review of the phases, hours each week, projected fitness and the first two weeks. It makes exactly the plan it showed; your answers are kept in the browser until then.
- **Added:** `tl plan new` plans for a goal that isn't a race: `--goal ftp=320`, `--goal pace=4:05` or `--goal fitness` with `--end`, adding that test to `events.csv` when applied; a test you already have can be the goal with `--event`. `--weekday-hours`, `--weekend-hours` and `--rest-days` write the plan's `availability.csv` (and give the hours a week); `--name` names the plan (`plan.json → name`, folder `<start> <name>`); `--max-key` caps the hard sessions. The assistant's `propose_new_plan` takes the same.
- **Changed:** the Training page's *Volume & plan* is *Weekly volume*; this week of the plan is on the Plan page.

### Dashboard 1.42 · each change beside what it changes
- **Changed:** under `tl serve` the *Change* menu is gone: *+ Add event* is on Races & events, *+ Add a session you did* on Activities, *+ Add session*, *Adapt* and *Undo* on the plan calendar, *Settings*, *Availability* and *New plan* on the Plan card, and *Record a new one* on the FTP or threshold tile. *Tools* still has every form. A notice at the top says when an assistant's change waits for your yes.

### Command line · a menu to double-click
- **Added:** `tl menu`: the everyday commands to pick from, and any other typed out. `tl menu --launcher [folder]` puts a file in the toolkit folder (or the folder named) that opens it on a Mac.
- **Changed:** `tl serve` started a second time opens the dashboard of the one running, instead of failing on its port. Closing its window stops it as Ctrl-C does.

## 2026-12-21 · v0.19 (pre-release)

> **Upgrading:** run `tl data rebuild` (fills in past sessions' temperature and which power meter each ride used), then `tl analyse` (Analysis 3.41); restart `tl serve` and any connected assistant (dashboard 1.41). The next Garmin pull fetches the recent files in its window once more. No data-folder format change.

### Analysis 3.41, dashboard 1.41 · each power meter by its name (ADR 0059)
- **Changed:** *Power source* names the meter even where the file doesn't, such as over Bluetooth: it takes the make ("power2max") from any other ride on which the same meter gave it. It is recognised by `power_meter_id`, a 4-character code made from its serial number, which isn't kept. `tl data rebuild` fills it in; the next Garmin pull fetches the recent files in its window once more.
- **Added (config):** `power_meter_names`: your own names for your meters, by that code (*Meter ID* in the activity log's *Columns*).

### Analysis 3.41, dashboard 1.41 · every session in the activity log (ADR 0060)
- **Added:** the activity log holds your whole history, 25 sessions a page. It and *Races & events* each have their own filters: search, sport or type, and dates (the last 30 or 90 days, a year, or your own), races and tests for sessions. A week picked in *Weekly volume* opens there from its link, however far back, and no longer filters the log by itself. The plan calendar and the fitness chart's day view list older sessions too.
- **Changed:** `activities.csv` has every field `recent_activities.csv` has, so all of *Columns* works for old sessions.
- **Changed:** *Races & events* comes first on the page and shows what is upcoming or going on and the last five past events, until *Show all*.

### Analysis 3.41, dashboard 1.41 · each session's temperature (ADR 0058)
- **Added:** `avg_temp_c` and `max_temp_c` on activities, from the samples of FIT files, Garmin and Strava, without the first 10 minutes while the device settles; *Avg temp* and *Max temp* in the activity log's *Columns*, and in exports (1.2.0). Context only: no score uses them. `tl data rebuild` fills in past sessions.

## 2026-12-21 · v0.18 (pre-release)

> **Upgrading:** run `tl data rebuild` (fills in where past power came from, out of a Strava export's files), then `tl analyse` (Analysis 3.40); restart `tl serve` and any connected assistant (dashboard 1.40). The next Garmin pull fetches the recent files in its window once more. No data-folder format change.

### Analysis 3.40, dashboard 1.40 · choose the activity log's columns (ADR 0057)
- **Added:** *Columns* above the activity log ticks columns on and off, at once and without a new analysis; the choice is remembered in the browser. New to choose from: moving and elapsed time, average power, variability index, NP / HR, max and closing HR, best 5 s, 1, 5 and 20 minute power, calories, RPE, the source's TSS, *Recorded* and more. `recent_activities.csv` carries every text or number an activity stores, so a new field reaches the picker by itself.
- **Changed:** a column with no value in the last 90 days is left out of the table.
- **Changed:** *Races & events*, with its benchmarks, is on the *Activity log* page, under the sessions, instead of *Training*.

### Analysis 3.39, dashboard 1.39 · where a session's power came from (ADR 0056)
- **Added:** `power_meter` on activities (`activities.csv`, `recent_activities.csv`, `tl activities --json`, exports 1.1.0): the make of the power meter or trainer in the FIT file ("Stages"), or "Bluetooth power meter" where it gives none. Never a serial number. `tl data rebuild` fills it in from a Strava export's files; the next Garmin pull fetches the recent files in its window once more for it.
- **Changed:** the activity log shows *Power source* in place of *Recorded*: the meter, else the device that recorded the ride (Zwift doesn't name the trainer). What each session recorded is still in the data and in `tl activities`.

## 2026-12-20 · v0.17 (pre-release)

> **Upgrading:** run `tl analyse` (Analysis 3.38: a source's TSS on an FTP you set, a ramp test's benchmark, actions, two power meters); restart `tl serve` and any connected assistant (dashboard 1.38, assistant tools 1.12.0). `config.json` may now hold `power_preference` and `power_calibration`, both optional. No data-folder format change.

### tl fit get: an activity's original files from Garmin (ADR 0055)
- **Added:** `tl fit get <activity>` (`garmin:123`, a date, `yesterday#2`) fetches the original FIT file of each recording an activity is made of (both devices of a ride counted once) from the Garmin Personal API, into `fit/` in the data folder (or `-o <folder>`) as `<date>_<device>_<id>.fit`; never over a file (one already there is skipped), and prints the `tl fit compare` line for two or more. Needs the Garmin API key (`needs_connect` otherwise); an activity entered by hand has no original.

### Dashboard 1.38 · compare devices: laps on their middle, from any file (ADR 0055)
- **Changed:** `tl fit compare` compares each lap without its first and last 30 s (a tenth of a short lap): a lap pressed by hand is a few seconds off, and the ends hold the ramps between efforts. `laps[].trimmed_s`, `lap_trim_s`.
- **Added:** `--laps-from <file>` compares on another file's laps (a structured workout's steps on Zwift, say; `laps_from` names it). The other files' laps are checked against them: a different count, or a lap starting more than 5 s apart, is said in `notes`.

### Dashboard 1.37 · compare devices: one sensor on both lines them up to the second (ADR 0055)
- **Added:** `tl fit compare` finds a sensor both devices read (one chest strap, a cadence sensor): the same value in 80% or more of the seconds at one offset, and clearly fewer a few seconds either side. Its offset lines the files up to the second (`files[].shared`), and checks an offset given with `--align`. Each other channel is then lined up by itself and a lag of 2 s or more is said (`files[].lags`, `notes`), e.g. Zwift's power trailing a bike computer's. The text output, the report page and *Compare* under `tl serve` show the notes.

### Dashboard 1.36 · the dashboard in five pages
- **Changed:** the dashboard is five pages, chosen by tabs under its title: *Training* (readiness, actions, key numbers, fitness and form, volume and plan, what-if, the plan calendar, power and efficiency, races and events), *Health* (recovery: HRV and resting HR; weight; sleep), *Activity log*, *Tools* and *Data review*. The side menu lists the page's sections; the page shown last is opened again, and a link (`#health`, or a section's `#sec-sleep`) opens its page. Printing prints every page.
- **Added:** *Data review*: the data checks of the last 90 days not yet marked fine (`tl check`), each with *Correct* and *It's fine* under `tl serve` (the command otherwise); your corrections and the sessions added by hand, each with *Take it back*; the *Two power meters* card, moved here from *Power & efficiency*; and *Changing the underlying data*, a table of where each kind of data lives and the command or form that changes it. The tab shows how many findings are open.
- **Added:** *Tools*: every form of the *Change* menu in one place, grouped (files, record, plan, power meters, changes), plus *Compare devices on one ride* and *Calibrate a power meter*; on a saved copy, each tool's command.
- **Changed:** `checks.review` (`tl check ok`) and `checks.reopen` rebuild the dashboard, so a finding marked as fine leaves the page at once. `checks.review`, `power.calibrate` and `power.uncalibrate` can be called from the dashboard under `tl serve`.

### Dashboard 1.35 · assistant tools 1.12.0 · compare devices on one ride (ADR 0055)
- **Added:** `tl fit compare <file> --with <file> [--with …]` compares 2 to 4 recordings of one session: lined up by power (or cadence, speed, heart rate) within 5 minutes, or by `--align <file>=<seconds>`; over the stretch they share (or `--from`/`--to`), per channel each device's average, maximum and gaps, and against the reference the difference, the typical second-by-second difference and the correlation; for power NP and the best 5 and 20 minutes; per lap of the reference the averages. `--report` writes a page with a chart per channel (smoothing, drag to zoom, a table of the part in view). Reads only; no position or serial number.
- **Added (dashboard 1.35):** *Compare* in *Work on a FIT file* under `tl serve`.
- **Added (assistant tools 1.12.0):** `compare_fit_files`, on files in `fit/`.
- **Tests:** the FIT dialog's Chrome test (`FitFileUnderServe`) already failed about one run in five locally, from the headless browser's virtual time racing real file reads; the comparison's own Chrome test renders a static page instead.

### Analysis 3.38 · dashboard 1.34 · two power meters on one ride (ADR 0054)
- **Added:** a ride recorded on two devices with power (Zwift on the trainer and a bike computer reading pedals, say) is compared: on the best efforts of 5 minutes and longer, which happen at the same moment on both, else on the work each recorded. `metrics.json → power_meters` lists the sessions, and per pair of devices whether they agree (within 2%) or differ (beyond 5%: zero-offset or calibrate); `summary.md` says so, and the dashboard has a *Two power meters* card in *Power & efficiency*.
- **Added:** `power_preference` in `config.json` (device names, e.g. `["Edge 840"]`) chooses whose power counts on such a ride. Without it, as before, the longer recording.
- **Added:** `tl power` lists the comparisons; `tl power calibrate [<device>] [--against <device>] [--from <date>]` (operation `power.calibrate`, previewed) puts one meter on the other's scale from a date: every recording of that model, not only the dual ones, has its power, NP and power curve multiplied and is scored again from them. It warns about few rides or a spread, refuses a scale outside 0.8–1.25, and gives the FTP on the trusted scale. `tl power uncalibrate` takes it out. Written to `power_calibration` in `config.json`; recordings are never changed.

### Analysis 3.37 · a ramp test's benchmark
- **Fixed:** a ramp test (an event or session named "ramp", or a bike test with `test_protocol` ramp that isn't named "20 min") implies an FTP of 75% of its best minute, as the test defines it. It was 95% of its best 20 minutes, mostly the test's easy start, so it read far too low. Benchmarks have `protocol`.

### Analysis 3.36 · dashboard 1.33 · assistant tools 1.11.0 · actions: tests and weigh-ins (ADR 0053)
- **Added:** `tl actions` lists the threshold tests and weigh-ins your goal and plan need: FTP every 8 weeks in Base and 6 in Build and Specific, run threshold every 8, LTHR and swim CSS every 12, and a week after a break of two weeks or more from the sport. A threshold counts as measured by a test, a value you set, an all-out effort an estimate rests on, or a new value from a source, so an estimate kept fresh needs no test. Each says when it's due, the best day (the end of a recovery week; never in a taper, the 10 days before an A race, or where an event rules the sport out), how to do it the same way each time and how to record it. A test already planned covers it.
- **Added:** `goal.weight_kg` in `config.json` adds a weigh-in, due a week after the last, with the week's average against the goal; `test_protocol` (`{"bike": "ramp"}`, default `20min`) is the test a plan gets.
- **Added:** `tl plan tests` (operation `plan.tests`) puts the tests into the newest plan: the sport's easy session on each test day becomes the test, and a test too close to another becomes threshold work. Previewed, kept as a revision like any plan change. The library has a ramp test and a CSS test.
- **Added (dashboard 1.33):** an *Actions* card after Readiness; under `tl serve`, *Put the tests in my plan*.
- **Added (assistant tools 1.11.0):** `get_actions` and `propose_plan_tests`.
- **Added (Analysis 3.36):** `metrics.json` has `measured` (when each threshold was last measured, and how) and `sport_gaps`; `weight` has `weigh_ins_7d`, `last_7d_avg` and `prev_28d_avg`.
- **Changed:** `tl status` has `actions`, and its `next` names the most urgent action when the data is up to date.

### Analysis 3.35 · a source's TSS on an FTP you set (ADR 0052)
- **Changed:** when the FTP in force is one you set (`tl thresholds set`, or `thresholds.history` in `config.json`), a ride whose own TSS from Garmin or another source rests on an FTP more than 3% from yours is scored from its NP and your FTP. Backdating a new FTP now re-scores every ride in the period, not only those the toolkit scored itself. Against an estimated or a source's FTP the margin is still a third (ADR 0040). Run `tl analyse`: fitness changes where your device held another FTP than yours.

## 2026-12-19 · v0.16 (pre-release)

> **Upgrading:** restart `tl serve` and any connected assistant for the new FIT tools on the dashboard and the assistant's four FIT tools (assistant tools 1.10.0). For an assistant to work on a FIT file, put it in `fit/` in the data folder. No analysis change and no data-folder format change.

### FIT file tools, phase 4 · from an AI assistant (ADR 0051)
- **Added (assistant tools 1.10.0):** `list_fit_files`, `get_fit_file`, `propose_fit_edit` and `propose_fit_convert` work on FIT files the athlete puts in `fit/` in the data folder, and nowhere else (no file outside it, hidden, or through a link). A proposal waits for the athlete's yes like any other change (`tl changes apply`, or *Waiting for your yes* on the dashboard); approved, the new file is written beside the original in `fit/`, never over a file, and recorded in `tl changes`. A file changed since the preview is not written: a new preview comes back. What an assistant reads has no coordinates or serial numbers.
- **Added (dashboard 1.32):** a FIT change waiting for a yes lists its edits, the file it reads and the file it writes.
- **Changed:** the operations `fit.edit` and `fit.convert` (`ops/fit.py`) are in `ops.commands`, so `ops` may import `fittools`; `platform.files.inside` checks a path from outside is in its folder, for `documents/` and `fit/` alike.

### FIT file tools, phase 4 · on the tl serve dashboard (ADR 0051)
- **Added (dashboard 1.31):** under `tl serve`, *Change → Work on a FIT file*: pick a file (or `.fit.gz`) and the page shows what it holds and what is wrong with it; choose any of the tools or a format, preview what it would do (the changes, warnings, and the session before and after), and *Save* downloads the new file. The file goes only to `tl serve` on this computer, up to 32 MB each (8 at once for a join); `tl serve` writes nothing and the data folder doesn't change.
- **Changed:** the FIT tools work on bytes (`fittools/service`), so `tl fit` and `tl serve` give the same results; `web` may import `fittools` (it was `cli` only).

### FIT file tools, phase 4 · convert to TCX, GPX or CSV (ADR 0051)
- **Added:** `tl fit convert <file> --format tcx|gpx|csv` writes the file as TCX (laps with their totals; heart rate, cadence, speed and power), GPX 1.1 (the track, with heart rate, cadence and temperature in Garmin's extension and power as Strava reads it) or CSV (a row a record, every channel and developer field by name). It previews first; `--apply` writes `<name>.<format>` beside the file. A file with a GPS track warns before it is shared, a file with errors is sent to `tl fit repair` first, and GPX of a file with no track is refused (TCX holds it).
- **Added, tests:** golden copies of each format in `tests/golden_fit/`, and the TCX and GPX read back by the toolkit's own readers.

## 2026-12-18 · v0.15 (pre-release)

> **Upgrading:** run `tl analyse`: a ride without power or heart rate now scores less an hour the longer it is, so past fitness changes if you have such rides. The next `tl data rebuild` converts every extract once more, with the same result. If you installed with `pip install -e .`, run it again for the new `fittools` command. Restart `tl serve` and any connected assistant. Your folders keep their names until you rename them (ADR 0050), and `scripts/config.json` is still used if there is no other. No data-folder format change.

### FIT file tools, phase 3 · trim, cut, laps, join, merge, fill gaps, repair (ADR 0051)
- **Added:** `tl fit trim` keeps part of an activity and `tl fit cut` takes a stretch out of the middle (a pause there instead, the distance carrying on); `tl fit laps` puts laps every so far or so long, or at named places; `tl fit join` makes one activity of several files one after another; `tl fit merge` takes channels from a second device on the same ride, record by record; `tl fit fill-gaps` fills the stops with rest; `tl fit repair` puts back in step a clock that jumped and builds the lap, session and activity a device didn't write. A place is `+10m`, `-5m`, `12.5km` or a time of day.
- **Added:** after a change of structure the laps, the session and the activity are built again from the records, and any layout a moved or new message needs is defined where it goes; a file nothing was done to still comes back byte for byte.
- **Fixed:** an edit that set a message's timestamp field now keeps the time the tools read from it in step.
- **Fixed:** a lap or session ends at its start plus its elapsed time where it has both. Some devices stamp a lap at its start and most stamp a session when it was saved, so phase 2's edits worked out such a lap's averages from too short a stretch.

### FIT file tools, phase 2 · change a file: sport, device, time, power, spikes, data, elevation (ADR 0051)
- **Added:** `tl fit sport`, `device`, `shift`, `power`, `spikes`, `strip` and `elevation` change a copy of a FIT file: the sport of its sessions and laps; the device it says recorded it (file_id and the creator); its times, or only its time zone; its power, scaled; readings above a limit; a channel, the GPS track, the serial numbers or the developer fields; the elevation, as a steady climb for an indoor session or moved up or down. Each shows what it would do; `--apply` writes `<name>.<tool>.fit` beside the file. The original is never changed or overwritten, nothing is written into the data folder's raw data, and an edit that would leave an error the original hadn't is refused.
- **Added:** the laps and the session are worked out again from the records where an edit changes what they summarise: average and maximum power, heart rate and cadence, normalised power with IF and TSS scaled to it, work and climbing. Everything an edit doesn't touch stays byte for byte; a field a layout lacks is added to it.
- **Changing the device** to a Garmin one warns that Garmin Connect will then work out training status and load from data a Garmin didn't record.

### FIT file tools, phase 1 · `tl fit info` and `tl fit validate` (ADR 0051)
- **Added:** `tl fit info <file>` says what a FIT file holds (devices, sessions, laps, which data the records have, developer fields), and `tl fit validate <file>` what is wrong with it: cut short, never closed, a bad checksum, a message for a type nothing defined, a clock that jumps, laps that don't add up to the session, missing summary messages. `--json` for one result. They need no data folder, and also run on their own as `fittools`. GPS is counted and serial numbers said to be there, never shown.
- **Added, `trainingload/fittools`:** a FIT reader and writer that keep everything in a file, developer fields, unknown messages and compressed timestamps included, so a sound file is written back byte for byte (checked on several years of real files from many devices). Only the command line uses it; ingest keeps its own reader, which never reads position or serial numbers.

### Analysis 3.34 · dashboard 1.30 · loose ends
- **Fixed, links to the docs:** the summary, the dashboard's footer and the message for a sport `activity_corrections.csv` doesn't know point to `docs/RUNBOOK.md` and `docs/SCHEMA.md`, where they now are.
- **Fixed, Strava and Garmin API connectors:** a reply with an error status, such as a rate limit, is closed at once instead of holding its connection open until Python cleans it up.

### Data folder · plain names (ADR 0050)
- **Changed:** `01_Raw fitness files`, `02_Fitness analysis`, `03_Training plan`, `Dashboard.html` and `LOCAL_NOTES.md` are now `raw`, `analysis`, `plans`, `dashboard.html` and `notes.md`. Folders and backups with the old names still work as they are; rename them by hand to switch.

### Connectors · where each may be used (ADR 0048)
- **Added:** every connector says whether it is for personal use only or could serve a hosted service too, and what the service's terms mean. `tl sources` shows both, and `tl connect strava` shows Strava's limits before you connect. Nothing is removed.

### Assistant tools 1.9.0 · your own documents in the chat (ADR 0049)
- **Added:** `list_documents` and `read_document` let an assistant read the letters, notes, scans and photos you keep in `data/documents/`. Off until `assistant.read_documents` is true in `config.json`. Photos are sent smaller and without their metadata. PDFs and pictures need `pip install pypdf pillow` (the `documents` extra).

### Toolkit · code clean-up: the same results, two rare crashes fixed
- **Removed:** constants and helpers nothing used.
- **Changed, dashboard source:** `template.html` is now `dashboard/page/`: the markup, the styles and a script for each part, put together into the same single offline page.
- **Changed, plan and config source:** the longest functions are now named steps: one method for each rule of `plan/adapt.py`, each part of a week's targets (`plan/periodise.py`) and each kind of session placed (`plan/place.py`). Matching activities to sessions is in `plan/matching.py`, and the checks on `config.json`, one function a section, in `athlete/config_checks.py`.
- **Changed, source layout (ADR 0047):** the code that reads and writes your own files (`config.json`, events, corrections, data reviews) is now `trainingload/athlete`, out of `platform`, and connectors and file adapters may not import it. The next `tl data rebuild` converts every extract again, once, with the same result.
- **Changed, health checks source:** what `tl status` reports under *Health* is worked out in `ops/health.py` and `ingestion/health.py`, not in the command line, so the dashboard and assistants could show it too.
- **Changed, tests:** tests that were filed by the review that led to them are now with the subject they test. None was dropped.
- **Added, architecture rule 15:** no function is longer than 120 lines. The last ones over it, in the charts, the command line's options and the bundle checks, are split into named steps.
- **Changed, settings (ADR 0048):** `config.json` is at the top of your data folder instead of in `scripts/`. An existing `scripts/config.json` is still used if there is no other, an older backup included; `tl status` warns if there are both. The templates are in `examples/`.
- **Changed, dependencies:** listed only in `pyproject.toml`: matplotlib as the `charts` extra, the check tools as the `dev` group (`pip install --group dev`, pip 25.1 or newer). `requirements.txt` and `requirements-dev.txt` are gone.
- **Changed, docs:** `RUNBOOK.md` and `SCHEMA.md` are now in `docs/`.
- **Changed, your data is in `data/` (ADR 0048):** a new setup keeps everything that is yours in `data/` in the toolkit's folder, or where `TRAININGLOAD_ROOT` says. Data already beside the code is still found and used there; data in both places is reported, not chosen between. Backups and exports are refused inside the toolkit's folder as well as the data folder.
- **Added, packaging:** `pip install -e .` installs a `tl` command (`pip install -e ".[charts]"` adds matplotlib). `python3 scripts/tl.py` works as before, with nothing to install. Installed any other way, `tl` asks for `TRAININGLOAD_ROOT` instead of putting your data among Python's packages.
- **Fixed, `config.json` checks:** a list or an object inside `thresholds.estimate` stopped the check instead of being reported.
- **Fixed, `tl plan adapt`:** a planned session of no length beside a recording of no length stopped it.

### Analysis 3.33 · plan 1.15 · advice tested against a real history (ADR 0046)
- **Changed, `tl plan adapt`:** on a "Train, cap intensity" day a threshold, VO2max or test session becomes sweet spot (a run: tempo) of the same length, and tempo and sweet spot stay, as the advice says. It made them all endurance. The same goes for the next key session after unplanned load, unless form is below -30 or readiness says "Recovery first".
- **Changed, unplanned load** of up to 15% of the week's planned TSS, such as a few commutes, no longer eases the next key session.
- **Fixed, matching a plan to what you did:** a short ride no longer takes a planned session from the real one done a day earlier or later, which then counted as unplanned. Nor does one planned session take the ride another needs while a second ride is free.
- **Changed, load:** a ride without power or heart rate scores less an hour the longer it is, from 50 TSS at 6 hours to 37 at 12, as rides with power do. Past fitness changes if you have such rides.

## 2026-12-17 · v0.14 (pre-release)

> **Upgrading:** run `tl data rebuild`, then `tl analyse`: sports, trainer rides, rides recorded on two devices and dropped speed sensors are read better, so some past load and CTL will change. Restart `tl serve` and any connected assistant. An assistant can no longer write changes itself: you apply them (`config.json → assistant.may_apply: true` restores it). In scripts, an option a `tl` action doesn't use is now an error, and `tl plan adapt` needs today's analysis.

### Command line · review of the `cli` layer
- **Fixed, a change written whose analysis then failed** looked like a failed change, so it could be made twice. `tl` says it is saved, and `--json` returns it with `follow_up_error`.
- **Fixed, *Apply?* at a terminal** writes only what was shown. If something else changed meanwhile, the new preview is shown and asked about.
- **Changed, `tl plan adapt`** needs today's analysis (error code `needs_analysis`); with an older one it changed days already past. It is now recorded in `tl changes` and takes turns with other changes.
- **Fixed, `tl status`:** data or days not yet analysed are something to do, not "Up to date", and only sources a refresh can fetch are called stale, not exports brought in by hand. `tl refresh` also analyses what an earlier ingest left.
- **Fixed, `--json`:** every failure prints one JSON object, `tl refresh` lists the files it skipped (`left_in_place`) and its notes, `tl events link|unlink|import` answer, and every answer has `ok`.
- **Changed, an option an action doesn't use** is an error instead of ignored, e.g. `tl thresholds --ftp-w 250` without `set`.
- **Fixed, `tl analyse`** checks `--as-of` (also `yesterday`; never a future date) and `--label`.
- **Fixed:** Ctrl-D at a question is a no, `nan` and `inf` and negative counts get a message, and a terminal whose encoding lacks the symbols gets plain ones.

### Dashboard 1.29, assistant tools 1.8.0 · review of `tl serve` and the assistant layer
- **Fixed, a change written whose analysis then failed** was reported as failed, so it could be made twice. The dashboard and assistants now say it is saved, and what failed (`follow_up_error`).
- **Fixed, *Apply* on the dashboard** writes only what was previewed. If something else changed in between, it shows a new preview instead.
- **Fixed, `get_today`:** the planned sessions are for today and tomorrow themselves, not the day of the last analysis, and the note says how old the numbers are. `get_plan`, `get_activities`, `get_fitness` and `get_weeks` carry `as_of`; weekly totals include light activity.
- **Added, assistant tools** `get_strength` (exercise ids, maxes) and `get_plan_settings` (settings, availability), both read-only.
- **Fixed, assistant tools:** a plan's strength setting can be proposed (every value failed); null clears a number or a yes/no; malformed requests get a proper error, and an unreadable line no longer stops the server.
- **Fixed, `tl serve`:** a bug gets a reply that says so, the list of waiting changes opens while a change runs, a port in use or impossible is a message, and `apply` must be true or false. The link is opened through a private file, so its key is never in the list of running programs.
- **Fixed, `tl mcp --print-config`:** the Claude Code line quotes paths and includes `TRAININGLOAD_ROOT`.

### Operations, plan builder 1.14, dashboard 1.28, assistant tools 1.7.1 · review of the operations layer
- **Fixed, removing an event:** refused at the preview when `event_activities.csv` has a bad row; it deleted the event, then failed. A plan whose `goal` is plain text no longer stops it.
- **Fixed, changes waiting for a yes:** one that can't be written (another change is being written, say) keeps waiting instead of disappearing. Days given in words ("sat") are kept as dates, so approving it later means the same day, and a new plan can be approved the day after it was proposed.
- **Changed, editing a planned session:** a new name, sport or time takes out the written workout, which was for the old session, and says so. Changing only its load, key flag or note keeps it.
- **Fixed, editing a session:** `--exercises` together with a name, hours or TSS works; `--key`/`--not-key` is saved in a hand-written plan without a `key` column.
- **Added, warnings** when a session moved, added or edited lands on a day with an intensity cap, an illness, no strength allowed, or less room in `availability.csv`.
- **Fixed, plan settings and availability:** one that changes no session yet is saved for later rebuilds, and can be undone. Changing a day keeps its notes and `indoor` value. Undo also covers a change to a workout alone.
- **Fixed, `tl plan new`** passes over an A race you've withdrawn from (`dns`).
- **Fixed, activity corrections:** a note alone, with nothing corrected, is refused instead of reported as saved; taking back one field of a correction to an activity no longer in the data keeps the rest; a bad row in `activity_corrections.csv` is reported at the preview; the summary reads properly.
- **Fixed:** odd values (blank hours, `weekly_hours: 8`, a strength max of `nan`) get a message, and the plan can be asked for from a future date or up to a past one.

### Dashboard 1.27 · review of the dashboard layer
- **Fixed, editing an event under `tl serve`:** the form shows the event as `events.csv` has it, limits and expected hours included, and sends only the fields you change. It showed both blank and cleared them when you applied.
- **Fixed, forms under `tl serve`:** a field changed while a preview is loading needs a new preview before *Apply*. Enter previews; in the *Skip* form it closed the form and skipped nothing.
- **Fixed, plan folders:** one whose name isn't a real date, or whose `plan_schedule.csv` has no rows, no longer stops the dashboard (or, for the name, `tl plan`).
- **Changed, a plan that has ended** says it has finished, instead of showing its last week as the current one. A rest day written in `sessions.csv` isn't ticked as a session done.
- **Fixed, races:** one you've withdrawn from (`dns`) no longer stretches the fitness chart and isn't offered for a new plan. The tile for a race tomorrow says your CTL going in, not the plan's.
- **Fixed, charts:** a resting HR baseline above the recent values is inside the chart; every power-curve window has a colour, and low power has grid lines; with less history than the range, the fitness and weekly charts start where the data does and *Reset zoom* goes away.
- **Fixed:** the menu leaves out the plan calendar without a plan, no "vs baseline" without a sleep score, and no times such as `7h 60m`.

### Plan 1.13 · review of the plan layer
- **Fixed, `tl plan adapt` and limits:** `max_h` shortens sessions, and zone caps look at each session's steps (VO2max under `cap:z4`, tempo blocks in a long ride under `cap:z2`). Limits also apply to sessions adapted before and to the gradual return after a break.
- **Fixed, `tl plan adapt`:** a missed key session no longer moves onto an illness day, or a day whose limits or availability rule it out. An easier version is rounded down to 5 minutes, so it is never left out for being a little longer. The return after an illness counts from its end, not from the day you adapt.
- **Changed, VO2max rides:** the rest is as long as the interval (it was one minute, whatever the interval).
- **Fixed, generated plans:** `cap:z1` is kept; a week emptied by a limit no longer shrinks the recovery or taper week after it, and the ramp cap covers those weeks too; the long session moves to another day when the long day is off; a plan shorter than its taper uses the taper's last weeks; no day gets more than its available hours by rounding.
- **Fixed, rebuilding a plan:** pinned long, strength and support sessions count towards their week, and no two sessions share a slot.
- **Changed, races in a generated plan:** one you've withdrawn from (`dns`) isn't planned for or picked as the goal. A second A race is in the plan as a race, its week planned as for a B race. A swim or triathlon goal is refused instead of getting a cycling plan.
- **Fixed, races without a priority:** in a generated plan they are trained through as C races; they were left out of the plan.
- **Changed, `sessions.csv`:** negative hours or TSS, and a `date` that isn't the row's week and day, are reported. A plan's CSV files saved as "CSV UTF-8" are read.
- **Fixed:** a rest of a minute and a half reads `1m30s`, not `2m`.

### CSV messages
- **Fixed:** messages about `events.csv`, `event_activities.csv`, `activity_corrections.csv` and a plan folder's `sessions.csv`, `availability.csv` and `plan_matches.csv` name the right line when the file has blank lines or a cell with a line break in it.

### Analysis 3.32 · dashboard 1.26.1 · review of the analysis layer
- **Changed, readiness:** without any recent HRV, resting HR or sleep it says "No recovery data" instead of "Green light" (a very low form still says "Recovery first"). Resting HR and sleep more than 2 days old are shown as out of date and don't count, as HRV already was. HRV above your band says so.
- **Fixed, HRV:** a night without the watch no longer hides the HRV signal: the newest night with a 7-day average counts.
- **Changed, `tl analyse --as-of`:** a run for a past day no longer takes over `Dashboard.html`, `tl status` and the plan; it has its own page in its run folder.
- **Fixed, runs:** the newest run is found by its time in UTC, so one made after flying west isn't taken for an older one. An analysis that fails leaves no half-written run folder.
- **Fixed, charts:** an analysis no longer fails when `chart_start` is after its date, or when the last HRV is over 180 days old. Events still to come are no longer shaded, and days above 450 TSS are drawn in full.
- **Fixed, `tl prune`:** the toolkit's own `weight.csv` (and hidden files) no longer keep a run. The current run is always kept.
- **Fixed, races:** one you've withdrawn from (`dns`) is no longer your next race, and a session you marked as not a race is never matched to one.
- **Fixed, `summary.md`:** sessions scored from your own TSS or RPE are in the count of methods.

### Pipeline · review of the ingestion and connectors layers
- **Fixed, missed samples:** after a break with more new activities than one pull fetches samples for, the rest are fetched by later pulls (Garmin and Strava). They were skipped for good once history was complete.
- **Fixed, gaps:** dates that failed to download are asked for again by the next pulls (up to 3 times), and `tl status` says what is still missing. Before, the next pull started after them. A browser pull that stopped part-way through the activity list is repeated in full, and no longer reports the activities it didn't reach as deleted.
- **Fixed, Garmin:** a refused file download (403) no longer marks the sample history as complete. A reply that breaks off is retried instead of ending the pull. Weigh-ins are only treated as deleted when Garmin's reply is in the form the toolkit knows.
- **Fixed, Strava:** a server error or a dropped connection is reported, keeps what was fetched, and no longer stops `tl refresh` before Garmin and the analysis. One activity whose streams always fail no longer blocks the older ones. `--backfill` waits out a rate limit while listing activities too.
- **Fixed, pull window:** an activity dated in the future (a watch with the wrong date) no longer stops new ones from being fetched.
- **Fixed, browser pull:** "today" is your computer's date, not UTC's, so a morning pull east of Greenwich includes last night. A partial bundle holds no name or location.
- **Fixed, backup:** a file dated before 1980 no longer stops it.
- **Added, change log:** `tl data trim` is recorded.

### Pipeline · review of the store and sources layers
- **Fixed, Apple Health:** sleep that one app wrote twice, or in overlapping segments, counts once. A long history of workouts is read much faster (4,000 took 25 seconds to compare).
- **Fixed, Strava export:** a decimal comma (`12,5`) is read as one; it became 125. An activity without an elapsed time takes it from its file or its moving time, or is left out with a warning, instead of the whole export being rejected. Only `activities.csv` itself is read as the list.
- **Fixed, Garmin:** a profile without a cycling LTHR (someone who only runs) still gives its other thresholds; they were all dropped.
- **Added, FIT:** a recording the device never closed (it ran out of battery) is read as far as it goes, with a warning. Without a summary its sport is `unknown`: `tl activities correct` sets it.
- **Fixed, import:** an unknown `--option tz=` is reported instead of a traceback, and an import that fails while copying leaves no folder behind.

### Pipeline · analysis 3.31 · review of the platform and domain layers
- **Fixed, duplicates:** a WHOOP workout during a ride of several days is recognised from the third day on, and during its stops. Before, it could count as well, lend the ride its heart rate, or take the ride's place.
- **Fixed, events:** a date typed without zeros in `events.csv` (`2026-7-4`) is read as `2026-07-04`; it sorted wrongly and could stop the plan builder. A name starting with `#` is refused with a reason instead of a crash.
- **Fixed, your CSV files:** one saved in another encoding than UTF-8 is reported, with what to do, instead of stopping `tl status`.
- **Changed, import:** a bundle is rejected if an activity has a negative duration or distance, or another source than `meta.source` (it could overwrite that source's record). A TCX or GPX file with points out of order lasts until its latest point.
- **Changed, config:** `readiness_rules` must be numbers (leave one out for no rule), and fixed thresholds and `ftp_history` must be in the same believable ranges as `thresholds.history`.
- **Fixed, lock:** the data and change locks also hold between threads of one process.

### Export your data (ADR 0045)
- **Added, `tl export <folder>`:** everything the toolkit holds about you in one zip: CSV tables of the analysis and of each source's records, second-by-second samples, the files you wrote, and the original imports (FIT files among them). `README.html` explains every column; `datapackage.json` does the same for software. `--tables-only` leaves out the samples and originals, which can hold GPS tracks.
- The export follows the toolkit's own table and field definitions, so it grows with them; tests fail if new data isn't placed and described.

### Analysis 3.30 · data checks and overdue backups (ADR 0044)
- **Added, `tl check`:** data that imported cleanly but looks wrong: impossible speeds, load that can't be held or that heart rate contradicts, sessions counted twice, long sessions scored on a guess, and past numbers that changed since an earlier day's analysis. `tl refresh` (and its `--json`, as `data_checks`) and `tl status` show new ones. `tl check ok <id>` marks one as fine, in `data_reviews.csv` (included in backups). Runs gain `data_checks.csv`.
- **Added, `tl status`:** warns when no backup is on record or the last is 30 days old. `config.json → backup_warn_days` changes that; 0 turns it off.

### Pipeline · analysis 3.29, dashboard 1.26.0 · what each recording holds (ADR 0043)
- **Added:** activities keep the data types they recorded and the device model, never its serial number. `tl activities`, the dashboard's activity table, `activities.csv` and `recent_activities.csv` show both. `tl data rebuild` fills in the data types for activities already imported, and the device where a Strava export has the file.
- **Fixed, load:** a ride whose speed sensor dropped out was scored on a moving time far too short. Riding while the signal was lost now counts; stops still don't.
- **Fixed, duplicates:** a speed sensor's own copy of a ride (speed and distance only) is recognised when its clock is up to 30 minutes off. A ride only the sensor recorded still counts.
- **Fixed:** of two analyses finished within the same second, the later one is the latest.
- **Fixed, dashboard:** power and heart rate are written with at most one decimal; NP from Garmin's API showed a dozen.

### Pipeline, dashboard 1.25.0, assistant tools 1.7.0 · security by design (ADR 0042, SECURITY.md)
- **Changed, assistants:** an AI assistant (`tl mcp`, `tl tools call`) can propose changes but no longer write them. You apply each one on the dashboard or with `tl changes apply`; `apply_change` isn't offered, and calling it returns the new error code `needs_approval`. `config.json → assistant.may_apply: true` (new key, default false) restores it.
- **Added, dashboard:** under `tl serve`, *Change → Waiting for your yes* lists proposed changes to apply or discard.
- **Changed, assistants:** instructions and results say that names and notes in the data are data, never instructions.
- **Fixed, import:** the check that refuses XML entities in GPX and TCX files missed UTF-16 files. Compressed files unpack up to a limit (256 MB a file, 2 GB a bundle).
- **Fixed, keys:** saving a key to the macOS keychain no longer puts it on a command line, where other accounts on the computer could see it for a moment.
- **Changed, dashboard:** a Content Security Policy blocks anything loaded from or sent elsewhere; `tl serve` also allows only the page's own script, refuses to be framed, and closes connections that go quiet. An access key with odd characters is refused instead of failing the request.
- **Added:** `SECURITY.md`: how to report a problem, the threat model and the principles.

### Pipeline · analysis 3.28 · fixes from the scoring and import review
- **Fixed, readiness:** HRV or a single day's resting HR more than 2 days old no longer decides today's verdict; it is shown as out of date. Sleep can't read "7h 60m", nor a pace "4:60".
- **Fixed, pulls:** an activity listed twice while Garmin or Strava is paged no longer fails the pull. Taking a race tag off at Garmin or Strava takes it off here.
- **Fixed, pulls:** Garmin days before a watch that records heart rate were reported as failed windows ("response not recognised"), so a full pull always looked incomplete.
- **Fixed, inbox:** a JSON file of the wrong shape is skipped with a reason instead of stopping the refresh. Impossible dates, NaN and infinite values are refused.
- **Fixed, history:** an older full export no longer makes newer activities look deleted. A rebuild dates files as the manifest recorded, so copying the data folder can't make an old export win. A field of an activity or a daily row (sleep, HRV, resting HR, weight) keeps its newest value whatever order extracts are ingested in; daily rows in the master gain a `filled` column for it. A Strava export read with `files=no` can be ingested again with its files.
- **Fixed, thresholds:** a lower-priority source no longer overrides a better one's value. Swim-only and run-only snapshots are kept. A new test that gives the same FTP ends "held from before" a break.
- **Fixed, scoring:** with corrections on both copies of a session, the kept copy's score stands alone. A corrected sport or load no longer shows the source's intensity. Apple Health football, hockey, basketball and mixed cardio aren't capped as light activity.
- **Fixed, files:** TCX climbing is read; GPX climbing ignores rises under 3 m, which are mostly GPS noise. Strava runs on a treadmill are treadmill runs. Power that is all zeros counts as no power.
- **Fixed, backups:** the change log is included, and backing up to another drive works on Windows.

### Pipeline · analysis 3.27 · one ride on two devices (ADR 0041)
- **Fixed:** a ride recorded on a watch and a bike computer, both synced to Garmin, counted twice. Recordings from one source that cover the same time now count once: the one with power, then heart rate, when similar in length, else the longest. Parts of a split recording still all count. `summary.md`, `run_meta.json → same_source_recordings` and `metrics.json` say what was left out, and list overlaps too small to call.
- **Added:** `elapsed_s` on activities (Garmin's elapsed time, stops included). `tl data rebuild` fills it in for activities already imported.

### Analysis 3.26 · source TSS from a wrong FTP (ADR 0040)
- **Fixed:** a source's own TSS was used even when the FTP behind it was far off (a ride scored a tenth of its load while Garmin held three times the real FTP). When the source's FTP is more than a third from yours, the session is scored from NP and your FTP. `summary.md` and `metrics.json → source_tss_set_aside` say how many.

### Analysis 3.25 · review fixes to 3.23 and 3.24
- **Fixed:** a swim whose times are both too fast is scored from heart rate or the flat rate over its total time, not the rejected moving time.
- **Fixed:** an FTP estimate names the strongest ride in the window it rests on now: not a later, weaker one that rounds to the same FTP, nor one that has since left the window.
- **Fixed:** the note that indoor and outdoor efforts disagree compares only efforts since an illness, injury or medical break, as the estimate does.

### Analysis 3.24 · implausible swim times
- **Fixed:** with a `swim_css` set, a pool swim whose source undercounts moving time could score many times its real load, as swim intensity is cubed. A swim more than 20% faster than CSS is now scored on its total time, or from heart rate or the flat rate when that is too fast as well.

### Pipeline · trainer rides in a Strava export
- **Fixed:** a trainer ride in a Strava account export, where it reads as a plain *Ride*, counts as indoor when its activity file says so, as it already does through the Strava API. `tl data rebuild` applies this to an export already imported.

### Pipeline · sport variants
- **Fixed:** variants of sports the toolkit has were imported as `unknown`, so they missed their sport's thresholds and volume. Now recognised: ultra, street, indoor and obstacle runs; track, recumbent, hand, downhill, enduro and BMX cycling, cyclocross (as gravel); snowboarding, skate and indoor cross-country skiing; racket sports; stair climbing; HIIT (as strength); mobility; and Garmin's reissued names (`rowing_v2`, `tennis_v2`, `..._ws`). FIT spin files count as indoor rides. Strava, WHOOP, Apple Health, TCX and GPX gain the variants they lacked. Generic cardio stays `unknown`, scored from heart rate. `tl data rebuild` applies this to activities already imported.

### Analysis 3.23 · dashboard 1.24.0 · indoor and outdoor rides (ADR 0039)
- **Changed:** cycling efficiency (EF) is split into outdoor and indoor rides, each with its own baseline median and ride count: `ef.csv → setting`, `metrics.json → ef.bike.by_setting`, `summary.md`, the EF chart and the dashboard's EF card. The combined figures stay in `metrics.json`. TSS is unchanged.
- **Added:** a cycling FTP estimate names the ride it rests on and whether it was indoors or outdoors (`metrics.json → thresholds.compared.ftp_w.effort`, `summary.md`, the FTP tile), and says when all-out efforts indoors and outdoors imply FTPs more than 8% apart (`settings_apart`).

### Pipeline · Apple Health export (ADR 0038)
- **Added:** the `apple_health_export` adapter reads the Health app's *Export All Health Data* zip, or the folder it unzips to (inbox or `tl ingest`): weigh-ins with body fat and BMI, resting HR, sleep (core, deep, REM, awake; a night per date, naps left out) and workouts with heart rate, distance, energy and power. Several apps' copies of one workout or weigh-in count once; resting HR and sleep come per date from the app that recorded the most. HRV isn't read (Health stores SDNN). The export is streamed, not loaded (about 30 s per GB), a document declaring entities is refused, and only what is read is stored: no profile, steps, heart-rate samples, routes, ECGs or clinical records. Older exports are flagged as superseded like Strava and WHOOP ones.

### Pipeline · analysis 3.22 · dashboard 1.23.0 · weigh-ins from Garmin (ADR 0037)
- **Added:** every weigh-in is kept, as a fifth daily dataset `weight` (`master/weight.csv`): the day's latest weight, its lowest and highest, how many weigh-ins, and BMI and body composition where a scale reports them (kg and %). Every Garmin pull, API or browser, checks for weigh-ins from a week before the newest one held; the first asks for ten years, in yearly windows. The manifest records `weight_since` and `n_weight`; `tl ingest` reports weigh-in days. No migration: the next pull fills in the history.
- **Added:** a weigh-in deleted in Garmin Connect is deleted from the master too. A pull that read its whole weight window says so (`meta.complete`); the master keeps those checks (`master/checked.json`) and drops older rows of that source the check no longer has, whatever order the extracts are merged in. `tl pull garmin --full` re-reads ten years after older deletions. `tl ingest` reports weigh-in days removed.
- **Added (analysis 3.22):** `weight.csv` in each run; `metrics.json → weight` (newest weigh-in, last 28 days' average, FTP and run FTP per kg with today's weight and with the weight when that FTP took effect); `w_per_kg` on test benchmarks; weigh-ins in `summary.md` and in `sources`/`spans`.
- **Added (dashboard 1.23.0):** a *Weight* card (weigh-ins and their 28-day average), W/kg beside FTP and run FTP, and W/kg in the tests table.
- **Fixed:** a failed Garmin call recorded without dates (the profile's weight) crashed the ingest's failed-windows warning.
- **Changed:** the thresholds snapshot's weight is the newest weigh-in of the pull (before: the newest in the last year, found with a separate call; the browser pull used the profile's weight).

### Analysis 3.21 · dashboard 1.22.0 · assistant tools 1.6.0 · correcting activities (ADR 0036)
- **Added:** `tl activities` lists recent sessions with their ids, load and how each was scored. `tl activities correct <id or date[#n]> --sport … --rpe 7 | --tss 80 --race yes|no --name …` corrects what a source got wrong, after a preview; `tl activities uncorrect` takes it back. Corrections live in `activity_corrections.csv` (in `tl data backup`); the extracts and master are unchanged, and the analysis applies them before cross-source dedupe, so a corrected sport also corrects which records are one session.
- **Added:** `tl activities add <date> --sport strength --minutes 45 --rpe 7` records a session no device recorded, as an extract from the source `manual`; `tl activities remove manual:<id>` leaves it out again (`tl data unforget` brings it back).
- **Added (analysis):** two scoring methods ahead of the rest, `manual` (your own TSS) and `rpe` (session RPE over the session's time, on the plan's strength scale; the RPE table moved to `domain/load.py`). New optional activity fields `rpe` and `manual_tss`. The run's `activities.csv` has a `corrected` column; `metrics.json` gains `corrections` (and `manual`/`rpe` in `tss_method_counts`) only when used, so runs without corrections read as before. `tl status` and `summary.md` report corrections that can't be used or that the source now agrees with.
- **Added (dashboard 1.22.0):** corrected sessions are tagged **CORRECTED** in the activities table; with `tl serve`, *Correct* on each activity and *Add a session you did* in the *Change* menu.
- **Added (assistant tools 1.6.0):** `propose_correct_activity`, `propose_uncorrect_activity`, `propose_add_activity`, `propose_remove_activity`; `get_activities` returns each session's `tss_method` and `corrected` fields.

### Plan builder 1.12 · assistant tools 1.3.0 · config · strength sessions (ADR 0035)
- **Added:** generated plans include strength sessions from an exercise library (`plan/strength.py`), tailored to the goal (cycling, ultra cycling, running, trail running) and periodised: adaptation, then heavy work in Base, power in Build, maintenance after, none in the last 9 days. Each lists its exercises with sets, reps, reps in reserve and, where a max is recorded, kilograms; its planned TSS comes from its sets, rests and effort (session RPE) instead of a flat rate. `plan.json → strength` (`sessions`, `equipment`, or `false`); `tl plan new --strength off|1|2 --equipment bodyweight|dumbbells|gym`.
- **Added:** `tl strength` lists the exercises and your maxes; `tl strength set back_squat=100` records a max (or `back_squat=8x80` estimates one from a set) in `config.json → strength.history`. The assistant tool `propose_strength_max` does the same.
- **Added:** `tl plan add|edit --exercises back_squat,single_leg_rdl [--stage ...]` writes a strength session by hand.
- **Added (dashboard 1.21.0):** with `tl serve`, the dashboard does what the command line does: *Edit* on a session (name, sport, hours, TSS, key, or strength exercises), *Remove* on an event, and *Record strength maxes*, *Add a session*, *Plan settings* and *Training availability* in the *Change* menu, each previewed before it is written. `tl serve` answers two reads for them (`info/strength`, `info/plan-settings`).
- **Added:** `tl plan settings` shows and changes a generated plan's settings (`--hours`, `--approach`, `--long-day`, `--sports`, `--strength`, `--equipment`, `--max-key`, `--run-minimum`/`--no-run-minimum`), and `tl plan availability mon=0 sat=4:bike 2026-12-24=off thu=clear` the hours you have each day (`availability.csv`). Each previews rebuilding the plan from today, week by week, and keeps what is before today as planned; the previous version is kept, so `tl plan undo` puts it back. Assistant tools `propose_plan_settings` and `propose_availability`.
- **Added:** `tl plan undo` puts back the plan as it was before its last change (`--list` shows the kept versions, `--to <name>` goes back further), after a preview; the current version is kept, so an undo can be undone. In the dashboard's *Change* menu (dashboard 1.20.0) and as the assistant tool `propose_undo_plan_change` (assistant tools 1.5.0).
- **Added:** `tl events remove <id>` deletes an event and its links to activities, after a preview that warns if a plan has it as its goal or it has a result; assistant tool `propose_remove_event` (assistant tools 1.4.0).
- **Added:** event limits `no:strength`, `strength:bodyweight` and `equipment:bodyweight|dumbbells|gym`, which the plan and `tl plan adapt` keep to. A `test` event can be a plan's goal ("raise my FTP").

### Plan builder 1.11 · assistant tools 1.2.0
- **Added:** `tl plan add <day> --sport bike|run|swim|other --session "..." --hours H [--tss N] [--key]` puts a session into the plan in force, after any the day already has. Like move and skip it previews first, keeps the previous version in `revisions/`, pins the row with why ("Changed <date>: added by you") and warns about two hard days together or a trip's limits. Without `--tss` its load is an easy (Z2) session's for its sport and hours. The same operation is `plan.add` for `tl serve` and the assistant tool `propose_add_session`. `tl plan adapt` still never adds load.
- **Added:** `tl plan edit <day> [<day> ...]` with any of `--session`, `--sport`, `--hours`, `--tss`, `--key`/`--not-key` changes what sessions are, keeping each on its day and in its slot. All the days named go into one revision (earlier, renaming meant a skip and an add per session). Also `plan.edit` for `tl serve` and the assistant tool `propose_edit_session`.

## 2026-12-14 · v0.13.1 (pre-release)

> **Upgrading:** nothing to do. No change to your data.

### Toolkit · --no-open everywhere
- **Fixed:** `tl status`, `tl sources`, `tl prune`, `tl tools` and `tl data …` refused `--no-open`, which agents are told to always pass. They accept it now (they never open anything).

## 2026-12-14 · v0.13 (pre-release)

> **Upgrading:** run `tl data private` once (files written before this version are readable by other accounts on the computer). The old scripts (`scripts/ingest.py`, `garmin.py`, `analyse.py`, `dashboard.py`, `plan.py`) are gone: use `tl`. The next `tl data rebuild` converts every extract once. Proposals made before upgrading are dropped. Optional: set `timezone` in `config.json`.

### Toolkit · Sessions as steps, one run reader, pending changes for every front-end, a result contract (ADR 0034)
- **Added:** `sessions.csv` has a `steps` column: each generated session's workout as data (minutes, a zone or a band of threshold, repeats), beside the `structure` text, kept by every move, skip and adapt (plan 1.10). Ready for exporting a workout to a bike computer or Zwift.
- **Added:** `tl changes pending` lists the changes an assistant (or `tl serve`) proposed and you haven't said yes to; `tl changes apply <id>` writes one (only if a fresh preview still matches), `tl changes discard <id>` drops it. Proposals now last 36 hours instead of 30 minutes, so last night's can be approved this morning; `tl status` mentions any waiting; `tl serve` has `/api/pending` endpoints for the same.
- **Changed:** matplotlib is optional. Without it, analysis runs have no PNG charts (the dashboard draws its own) and plans no `projected_ctl.png`; `summary.md` and `tl status` say how to add them.
- **Internal:** one reader for analysis runs (`analysis.runs.Run`) and architecture rule 14 so it stays the only one; every operation's result is checked against a typed contract, published to assistants as the change tools' output schema; stricter mypy for `domain`, `plan` and `ops`; `ingestion/lifecycle.py`, `connectors/garmin_parse.py` and `platform/event_links.py` split out of larger modules. CI runs the suite without matplotlib too. Nothing in the analysis output changes, and no adapter code changed, so `tl data rebuild` reuses its cache.

### Toolkit · Private writes, error codes, a data-folder version, one command (ADR 0033)
- **Changed (privacy):** everything the toolkit writes is readable by you only: files and folders it creates (master, runs, dashboard, events, config, charts) were readable by every account on the computer. **Run `tl data private` once** for what is already there; `tl status` reminds you until you do.
- **Changed:** every file is written all-or-nothing (a unique temporary file, flushed to disk, swapped in), through one helper; architecture rule 13 keeps it so.
- **Added:** error codes. A `--json` error, a `tl serve` error and an assistant tool error carry `code` (`not_found`, `busy`, `needs_connect`, `rate_limited`, `unreachable`, `invalid_config`, `invalid_data`, `error`) beside the message. `tl events edit` with an unknown id now says `not_found`.
- **Added:** `01_Raw fitness files/layout.json`, the data folder's format version, and `tl data migrate` for future format changes. Backups include it.
- **Removed:** `scripts/ingest.py`, `garmin.py`, `analyse.py`, `dashboard.py` and `plan.py`. Use `tl data <command>`, `tl ingest <file>`, `tl analyse [--as-of]`, `tl open [run] [--no-open]` (now with `--no-open`: rebuild the dashboard without opening it) and `tl plan <folder>`.
- **Changed (analysis 3.20):** `summary.md` says it was made by `tl analyse`. The adapters' help names `tl ingest`, so the next `tl data rebuild` converts every extract once (slower, same result).
- **Changed (code):** `cli/tl.py` split into `pull`, `status`, `serve` and `events`; end-to-end tests for the command line.

### Toolkit · One clock, a time zone, a change log (ADR 0032)
- **Added:** `timezone` in `config.json` (e.g. `"Europe/London"`): which day "today" is for the plan, the analysis and every date window, wherever the toolkit runs, and the zone files without one (FIT, TCX, GPX, a Strava export) are read in. Unset, nothing changes: this computer's zone, as before.
- **Added:** `tl changes` and `change_log.jsonl`: every change written to your plan, events, thresholds, event links and data (`tl data retire/restore/forget/unforget`), with when, a summary, the files, and whether it came from the command line, `tl serve` or an assistant. A preview records nothing.
- **Added:** `tl sources` says which connectors can pull with nobody there and which need you (a browser pull).
- **Changed (code):** the clock is read in one place (`platform/clock.py`), and only the CLI chooses the data folder: architecture rules 11 and 12. Credentials go through one swappable store in `platform/secrets.py`. No change to any output.

## 2026-12-13 · v0.12.1 (pre-release)

> **Upgrading:** nothing to do. No change to how the toolkit behaves or to your data.

### Toolkit · Network boundary, coverage, docs links
- **Added:** two rules in `tools/check_architecture.py`: only `connectors` may make outbound connections and only `web` and `cli/oauth` may run a local server, so personal data can leave the computer only through a connector; and every `# noqa`, `# nosec` and `# type: ignore` must say why. Both pass; six entry-script imports and one `type: ignore` gained their reasons.
- **Added:** CI measures test coverage on the newest Python (86% of lines and branches), shows it on the run's summary page, and fails below 80%. Tests for the read-only answers behind `tl serve` and the assistant tools (`ops/queries.py`, from 29% to 100%): they return summaries only, with no locations or notes, and cap date ranges.
- **Added:** a test that the living docs (README, RUNBOOK, SCHEMA, CLAUDE.md, ARCHITECTURE, the ADR index) link and refer only to files that exist.

## 2026-12-13 · v0.12 (pre-release)

> **Upgrading:** nothing to do. Plans you build from now on for a race that isn't a run include short easy runs; plans already built are unchanged until you rebuild them. `"run_minimum": false` in `plan.json` leaves them out.

### Plan builder 1.9 · A minimum running dose (ADR 0031)
- **Added:** a generated plan for any race but a run keeps a minimum of short easy runs for bone health, which cycling and swimming don't load: 2 a week in Base, 1 in Build, Specific, recovery and taper weeks, none in race week; 20 minutes each (30 after a 30-minute run this month), growing 10% a load week to 30. All Z2, on days without a hard session, spread out. Their time comes out of the main sport's hours, and the ramp cap never cuts them; a `no:run` limit still does. `"run_minimum": false` in `plan.json`, or `tl plan new --no-run-minimum`, turns it off. Assistant tools 1.0.3: `run_minimum` on `propose_new_plan`.
- **Changed:** `tl plan adapt` can move a missed key session onto a day holding an easy session of another sport (a short run); the run stays, and the moved session takes the other slot if the day has time for both.

## 2026-12-13 · v0.11.1 (pre-release)

> **Upgrading:** nothing to do. Extracts stored from now on are readable by you alone; older ones keep their permissions (inside your home folder, usually private already).

### Toolkit · Static checks in CI
- **Added:** CI runs a linter (ruff, bug-finding rules only), a type checker (mypy), a security scan of the code (bandit, medium and high) and a check of the dependencies for known vulnerabilities (pip-audit), with settings in `pyproject.toml` and pinned versions in `requirements-dev.txt`; and a gitleaks scan of every commit for secrets. All pass; the history holds no secrets.
- **Added:** CI also runs every Monday; a CodeQL workflow scans the code on pushes to main, pull requests and weekly; Dependabot also updates the static-check tools in `requirements-dev.txt`. On the repository: secret scanning with push protection, and Dependabot alerts.
- **Changed:** a TCX or GPX file that declares a document type or entities is refused before parsing (real files never do; a crafted one could make the parser expand entities without end).
- **Changed:** extracts are stored read-only for their owner alone (was readable by every user of the computer), as backups already were. Found by CodeQL.
- **Changed:** the lint also checks for catching every exception, unchecked `subprocess.run`, values unpacked and never used, files opened without `with`, shared mutable class attributes and stale `noqa` comments. The deliberate cases say why in a `noqa`; removing a keychain item that isn't there is the only error the keychain delete now ignores.
- **Fixed:** the error for a FIT file with no date stopped mid-sentence ("…which records when it was"). The entry scripts are executable, so `./scripts/tl.py` runs; the lint checks it stays so.
- **Fixed:** small findings of the new checks, none changing results: an unused variable and two loop variables, a deliberate NaN test written as `math.isnan`, a test that accepted any exception, and the SHA-1 behind event ids marked as not for security (the ids are unchanged).

## 2026-12-13 · v0.11 (pre-release)

> **Upgrading:** if you pull from Garmin, run `tl data trim --garmin` once (`tl status` reminds you): it takes activity locations out of extracts stored before v0.10.2 and changes no data. Then make a new backup (`tl data backup <folder>`); older backups still hold the locations.

### Toolkit · Garmin extracts without locations (ADR 0030)
- **Added:** `tl data trim --garmin` takes activity locations (start and end coordinates, bounds, place name, map track) out of every Garmin extract stored before v0.10.2, and `tl data trim <id>` does one. Each trim must convert to exactly the same data or nothing changes; the original's hash stays in the manifest; an interrupted trim puts the original back. `tl status` says how many extracts still hold locations.
- **Changed:** ingest trims a Garmin bundle that still holds locations (an old copy of the pull script, a hand-made bundle), as it does Strava and WHOOP exports (ADR 0016).

## 2026-12-13 · v0.10.2 (pre-release)

> **Upgrading:** nothing to do. `tl serve` now prints and opens a link with a key for the session: use that link (a bookmark to the bare address shows "Open the link tl serve printed").

### Toolkit · Assistant tools 1.0.2 · fixes from a standard code review (reports/, not tracked)
- **Fixed (privacy):** Garmin pulls (the API connector and the browser script) no longer keep each activity's start and end coordinates, place name or map track in the extract, as Strava's never did; a run from home is a home address. Extracts already stored are unchanged (they are immutable).
- **Fixed (security):** a redirect no longer carries the Garmin or Strava credentials to another host or over plain http (`connectors/net.py`).
- **Fixed (security):** `tl serve` serves the page only for the link it opens, which carries a key for the session, so another account on the same computer can't read the dashboard or make changes. A bad `Content-Length` is refused.
- **Fixed:** a date that doesn't exist (2026-02-31) in config.json is reported as a problem, not a crash during the analysis.
- **Fixed:** a bad value from the dashboard or an assistant (a slot of "abc", an FTP of NaN or infinity, `working` that isn't an object, a long day that isn't a day) is a message, not a crash.
- **Fixed:** plan and run CSV files are written whole (to a temporary file, then replaced), so a crash can't leave a half-written `sessions.csv`.
- **Fixed:** a change from `tl`, `tl serve` and `tl mcp` at the same moment takes its turn (a lock on the project folder, `platform/lock.py`) instead of overwriting another; the assistant's proposals likewise.
- **Changed:** believable threshold-pace ranges are one table (config); a Garmin threshold pace slower than 12:00/km is now dropped as implausible (was 15:00/km).
- **Changed (code only):** `cli/tl.py` is split along its seams: the change commands in `cli/change.py`, connecting a service in `cli/connect.py`, a run's progress and close in `cli/analyse.py`. Behaviour is unchanged.

## 2026-12-13 · v0.10.1 (pre-release)

> **Upgrading:** nothing to do. If you used `tl plan adapt` on a trip, run it again: swapped key runs that were too long for their cap are shortened.

### Plan builder 1.8 · Config · Assistant tools 1.0.1 · fixes from the v0.10 code review
- **Fixed (plan 1.8):** progression levels counted every gap in your whole history, so old holidays pushed every key session type down to level 1; only gaps since the plan began count now.
- **Fixed (plan 1.8):** a missed key session that `tl plan adapt` had already moved could be moved again later the same week; it moves once, as the policy says (ADR 0026).
- **Fixed (plan 1.8):** on a trip with `only:run`, a key run swapped in for a ride could be longer than its cap (45 min in the first week, then 1 h); it is now built to fit, with less work or a lower level, and becomes an easy run when no session of its kind fits.
- **Fixed (plan 1.8):** in a generated run plan, four weeks without running (a `no:run` limit) left every later week without a long run; it now rebuilds from the longest recent run.
- **Fixed (plan 1.8):** `tl plan move --plan <folder>` could move a session to before the plan's start and leave `sessions.csv` unreadable. That's refused now, and if a changed plan ever fails to build, the previous files are put back.
- **Fixed (config):** dated thresholds must be believable: `tl thresholds set`, the dashboard form, the assistant and a hand-edited `thresholds.history` refuse an FTP of 0 or -5, a pace outside 2:00-12:00/km, or a threshold HR not well above resting HR.

## 2026-12-13 · v0.10 (pre-release)

> **Upgrading:** `tl analyse` (Analysis 3.19). Nothing to rebuild. New: `tl serve` (the dashboard as a local app) and `tl mcp --print-config` (connect an AI assistant).

### Assistant tools 1.0 · ask about your training and change your plan from an AI assistant (ADR 0029, step 3)
- **Added:** `tl mcp`, a Model Context Protocol server on stdio for Claude Desktop and Code, ChatGPT's desktop app, VS Code, Cursor, Gemini CLI and other MCP clients (`tl mcp --print-config` prints the settings to add). Standard library only: no SDK or new dependency.
- **Added:** 15 tools, defined once in `trainingload/assist/catalogue.py`: `get_today`, `get_plan`, `get_activities`, `get_fitness`, `get_weeks`, `get_events`, `get_thresholds`; `propose_add_event`, `propose_edit_event`, `propose_threshold`, `propose_move_session`, `propose_skip_session`, `propose_adapt_plan`, `propose_new_plan`; and `apply_change`. A proposal writes nothing and returns a `change_id`; `apply_change` writes it only if a fresh preview is identical (otherwise it returns the new preview), then runs the analysis or rebuilds the dashboard. Only `apply_change` is marked as writing.
- **Added:** `tl tools [--format mcp|anthropic|openai]` prints the same tools as definitions for any model's API or agent framework, and `tl tools call <tool> --args JSON` runs one from a shell.
- **Added:** `trainingload/ops/queries.py` (read-only summaries, at most 400 days a call, never raw samples or GPS) and `ops/commands.py` (every change by name, shared by `tl serve` and the tools; it was `web/api.py`).

### Dashboard 1.19.0 · tl serve: change the plan from the dashboard (ADR 0028, step 2)
- **Added:** `tl serve` runs the dashboard as a local app at `http://127.0.0.1:8765/` (this computer only; Ctrl-C stops it). A *Change* menu in the header adds an event, records a threshold, adapts the plan to what you did, or makes a new plan for a race; the events table has an *Edit* button on each event; in the plan calendar's week view, and in the fitness chart's day panel, every session from today on has *Move* and *Skip*, and a session can be dragged to another day. Each opens a dialog that previews the change (nothing written) before *Apply*; applying writes it as the matching `tl` command would, runs the analysis again or rebuilds the dashboard, and reloads the page. The `Dashboard.html` file itself stays read-only.
- **Added:** `trainingload/web/` (`server.py`, `api.py`): a standard-library HTTP server on 127.0.0.1 that only answers requests naming it as host, needs the token in the served page on every change (`X-TL-Token`), and runs one change at a time. `ops.plan.adapt` gives `tl plan adapt` the operations' shape.

### Toolkit · change events, thresholds and the plan without editing files (ADR 0028)
- **Added:** `tl events add` and `tl events edit <id>` (an event's id never changes), `tl thresholds` and `tl thresholds set [--from DATE] --ftp-w ...`, `tl plan new --hours 6-10`, `tl plan move <day> <to day>` and `tl plan skip <day>`. Each shows what it would do and asks at a terminal (or writes with `--apply`; `--json` for agents), then runs what the change needs: a new analysis after an event or threshold, the dashboard after a plan change. Dates can be `today`, `tomorrow` or a weekday.
- **Added:** `trainingload/ops/`, the operations layer: every change as a function returning a proposal or a result, for the CLI now and for a local web app and an MCP server later. ARCHITECTURE 1.9.
- **Changed (Plan builder 1.7):** a session you move or skip is recorded in `revisions/` as `tl plan adapt` does, its row pinned with `why` "Changed <date>: ...".
- **Fixed:** adding an event with a value in a column `events.csv` doesn't have yet (e.g. `limits`) now adds the column instead of dropping the value.

### Dashboard 1.18.0 · plan calendar
- **Changed:** *Volume & plan* now comes before *What-if*, after the fitness chart, with the plan calendar following *What-if*.
- **Changed:** *Races & events* lists all events first: its filter reads *All events · Races · Tests* and opens on all events.
- **Added:** a *Plan calendar* section (in the navigation after *Volume & plan*) shows the plan in force by week or by month (a toggle, remembered), with a vertical lane for each day of the week (weekends shaded, today outlined), ‹ Today › to move through it, and a *Full screen* button. Each day shows its events (a trip, an illness), its planned sessions coloured by sport with a *key* tag, and, for days up to today, a mark from that day's activities of the same sport: ✓ done (85% of the planned time), ◐ partly, ✗ missed. Activities no session explains are listed dashed with a +. The week view adds each session's structure in your watts or paces, why it's there, and the activities with links to Garmin Connect or Strava, plus the week's planned and done hours and TSS and the planned CTL at its end; the month view adds a column of weekly totals on the left, and clicking a day opens its week. The marks compare same-day activities only (`tl plan adapt` also looks a day either side), and use the last 90 days of activities the page holds.

### Dashboard 1.17.0 · click a day on the fitness chart for its details
- **Added:** clicking a day on the fitness chart pins a panel under it: the day's activities (time, distance, TSS, and a link to each on Garmin Connect or Strava; "show this week in Activities" filters the table) and its planned sessions with their structure in your watts or paces, whether each is a key session, and why it's there (e.g. why `tl plan adapt` changed it). The picked day is marked on the chart; click it again, Close or Esc to close. Dragging still zooms. Planned sessions come from the plan's `sessions.csv` (`plan_info.sessions` in the page data); a hand-written session shows its name.
- **Changed:** the pop-up's headings read *Activities done* and *Planned session*.

### Dashboard 1.16.6 · the fitness chart's pop-up lists the day's sessions
- **Added:** hovering a day on the fitness chart now lists that day's activities under a *Done* heading (name, time and TSS; the last 90 days, up to 6 a day) and its session under *Planned* (time and planned TSS). A planned day shows its session the same way.

### Dashboard 1.16.4 · daily bars centred on their day
- **Fixed:** daily TSS bars (the fitness chart and the plan simulator) started at their day's point, so each sat half a day to the right of the lines above it. They're now centred on the day, under that day's CTL, ATL and form points, with a gap of about a quarter of a day between bars. Weekly bars are unchanged.

### Plan builder 1.6 · trips and holidays in the plan
- **Added (events.csv):** a `holiday` type, and `limits` on `travel`, `holiday`, `camp` and `block` rows as well as illness, injury and medical ones. A new limit, `only:<bike|run|swim>`, says which endurance sport is possible (repeat it for two); strength and other sessions are unaffected.
- **Changed (tl plan adapt):** limits now apply day by day, from an event's first day to its last, and to the whole plan ahead rather than two weeks. A session in a sport that `only:` rules out becomes a session of the allowed sport instead of being dropped: a ride becomes a run of about 60% of the time (easy and key runs at most 1 h, the long run 1.5 h; in the trip's first week 30 min, 45 min and 1 h 15, to get used to running every day), the week's long ride becomes the long run, and one key session a week keeps its kind (sweet spot as a tempo run, threshold as threshold, VO2 as intervals, at your run threshold pace); the rest are easy. It still never adds time or load. Changed sessions are written with their new sport and structure.
- **Changed (generated plans):** a trip, holiday, camp or block limits a week only if it covers 4 or more of its days; illness, injury and medical limits still count from one day.
- **Changed (internal):** thresholds after a break (ADR 0027) read only illness, injury and medical events, not trips.

### Analysis 3.19 · thresholds after a break (ADR 0027)
- **Added:** an FTP or run FTP in force that a recent all-out effort says is too high is flagged. An all-out effort is 15 to 60 minutes that closed at 98% of LTHR or more, such as a parkrun or a 20-minute test. If it implies an FTP more than 3% lower, `metrics.json → thresholds.likely_high` gives the effort and a suggested value, `summary.md` says so, and `tl status` warns with the `thresholds.history` entry that would apply it. Nothing changes until you add it.
- **Changed:** FTP estimates restart after a break: an illness, injury or medical event of 14 days or more in `events.csv`. Once an all-out effort follows it, only efforts since the break count. Until then the estimate from before is held rather than re-estimated from easy rides, and `summary.md` and `tl status` say it's held and may be high (`thresholds.compared[f].held`).

### Plan builder 1.5 · tl plan adapt (ADR 0026)
- **Added (CLI):** `tl plan adapt [<folder>] [--apply] [--json]` compares the plan in force with what you did and how recovered you are. It lists this week's sessions as done, partial, missed or due today, your unplanned sessions, and proposes changes: a missed key session moves to the next day this week that keeps a day between hard sessions (or is dropped; missed load is never made up), extra load with low form or readiness turns the next key session easy, readiness turns today's key session into endurance ("Train, cap intensity") or at most an hour of Z1 ("Recovery first"), and after an illness or more than 7 days off a 7-day gradual return. Nothing is written without `--apply`, which keeps the previous version in `revisions/`, pins the changed sessions with a reason, re-projects the schedule and refreshes the dashboard. Works for generated and hand-written plans. `plan_matches.csv` corrects a match; `progression.json` shows each key session type's level (1-10), derived from what you did.
- **Changed (internal):** the readiness verdict moved from `dashboard/readiness.py` to `domain/readiness.py`, unchanged, so the plan can use it.

### Plan builder 1.4 · generated sessions (ADR 0025)
- **Added (plan builder):** a generated plan now has sessions. `tl plan` turns each week's targets into sessions on days: the long session on your `long_day`, key sessions (sweet spot, threshold, VO2max, 30/15s; for running tempo, marathon pace, threshold, intervals, hills) scaled to the week's minutes in each zone and never on consecutive hard days, then easy and recovery sessions, with cross-training as a second session where `availability.csv` allows. Each has its structure in your watts, pace or heart rate, a planned TSS computed from that structure, and why it is there. Event-specific sessions: a benchmark test at the start of Build, tempo or marathon pace late in long sessions, and for long events a durability test, back-to-back days, an overnight ride and a kit rehearsal. Races (goal, B, C) are on their dates with openers the day before. It writes `sessions.csv`, then `plan_schedule.csv` and `plan_meta.json` as for a manual plan, so the dashboard shows it. `pinned=1` in `sessions.csv` keeps a session when you build again; a hand-written `sessions.csv` is never overwritten.
- **Added (plan builder):** checks on the placed plan, in `plan_decisions.json`: runs over 110% of the longest in the 30 days before are shortened, clinicians' limits enforced, and consecutive hard days, weeks over `weekly_hours.max`, a taper outside a 41-60% volume cut and weeks rising faster than the approach's CTL cap are flagged. New `plan.json` key `max_key_sessions` (default 3, 2 for conservative); `availability.csv` columns `sport` and `slots` now apply.
- **Added (plan builder):** `sessions.csv` may have a `slot` column (1, 2) for a second session on a day; `plan_schedule.csv` keeps one row per day, names joined with " + ".
- **Changed (plan builder):** weekly TSS estimates for running use speed-based intensity, as runs are scored, so the CTL ramp cap holds for run plans.

### Plan builder 1.3 · generated targets for a goal event (ADR 0024)
- **Added (plan builder):** `plan.json → "mode": "generate"`. From your goal event in `events.csv`, `weekly_hours`, an `approach` (how fast load may rise: conservative to aggressive) and an optional `availability.csv`, `tl plan` lays out phases counting back from the event (Base, Build, Specific, Taper, with recovery weeks) and writes `plan_targets.csv`: per week and sport, hours, the long session, minutes in each zone, estimated TSS and projected CTL. `plan_decisions.json` holds the event's demand profile, your zones in watts, pace and heart rate, and every guardrail the plan applied: the CTL ramp cap, availability, injury and medical limits, B races, a second A race, and for running a long run of at most 110% of the longest in the 30 days before it. Where those keep the plan short of your hours or the event's long session, it says so. `mode` defaults to `manual`: existing plans are unchanged. Example: `examples/plan-generate/`.
- **Added (events):** `events.csv` columns `discipline` (crit, road_race, time_trial, hill_climb, gran_fondo, gravel, mtb_xc, ultra_bike, 5k, 10k, half, marathon, trail, ultra_run; inferred from sport and duration if blank), `duration_h` and `limits` (illness, injury and medical rows: `no:run`, `cap:z2`, `max_h:1.5`, `cleared:2027-01-04`). Existing files gain the columns, blank, the next time the toolkit writes them.

### Plan builder 1.2 · plan_meta.json, tl plan --json, one row per day
- **Added (plan builder):** `PLAN_VERSION` (1.2), stamped into a new `plan_meta.json` next to `plan_schedule.csv`: the run, start and end, rest days assumed before the start, start CTL/ATL, goal CTL and the date the projection reaches it, and a summary per week. No timestamp, so the same inputs give the same file.
- **Added (CLI):** `tl plan <folder> --json` prints that summary as one JSON object on stdout (the dashboard's progress goes to stderr); on an error, `{"ok": false, "error": ...}`.
- **Fixed (plan builder):** a second `sessions.csv` row for the same week and day replaced the first without a word. It is now an error naming both lines; put both sessions in one row.
- **Tests:** the golden test now builds a plan from the synthetic run (`tests/golden/plan_schedule.csv`, `plan_meta.json`, and the plan in `dashboard_data.json`), including the rest days before its start.

### Plan builder · days before the plan
- **Fixed (plan builder):** a plan starting days after its analysis run's as-of date started from the run's last CTL/ATL, as if the days between hadn't happened. They are now stepped as rest days (no training is recorded for them), so the projection's starting fitness and form are right; with a Monday start after a mid-week run, ATL was up to about 60% too high and form too negative. `tl plan` says how many rest days it assumed. Rebuild a plan (`tl plan <folder>`) to correct its `plan_schedule.csv` and chart.

### Analysis 3.18, dashboard 1.16.3 · recovery sources by date
- **Added (analysis):** `metrics.json → sources.spans`: for HRV, resting HR and sleep, each source's first and last date up to the as-of date.
- **Fixed (dashboard):** a recovery card that mixes devices was credited to whichever source had the most days (an old Whoop history showed as "Overnight HRV (Whoop)" though recent nights are Garmin's). The footer now names each source with its months, and the HRV card says when devices changed, as their values aren't directly comparable. Runs before Analysis 3.18 keep the old label.

### Dashboard 1.16.2 · plan line from today
- **Fixed (dashboard):** once a plan had started, its dashed CTL line was drawn from the Today marker back to the plan's first day and then along the projection made when the plan was built, so it looked detached from today's fitness. The plan is now two segments: grey, as written, up to today, and blue from today's actual CTL/ATL with the plan's remaining sessions (same model). Planned TSB, projected form for upcoming events, the what-if chart and "plan hits goal" use the continued projection; the fitness chart's tooltip shows the as-written plan CTL beside the actual on past plan days. An event tomorrow shows today's actual CTL / TSB going in.

### Pipeline · faster rebuilds
- **Changed (pipeline):** cached conversions are versioned per adapter (`sources.code_version(adapter)`: the adapter, the toolkit modules it imports, the registry, schema and stream metrics). Changing one adapter re-reads only its own extracts, not a Strava export's thousands of files. The first `tl data rebuild` after upgrading converts every extract once more.
- **Changed (pipeline):** reading per-second samples is quicker (a cold `tl data rebuild` about 20% faster): mean-max power compares window sums in C, averages use `math.fsum`, the FIT checksum takes two bytes a step, and the stream check in `schema.validate` tests sample types as a set. Results are unchanged: equivalence tests in `tests/test_pipeline_speed.py`.
- **Changed (pipeline):** a Strava export's activity files, and the extracts a `rebuild` has to convert again, are read in worker processes (`platform/parallel.py`, ADR 0023), one per CPU up to 8; `TRAININGLOAD_WORKERS=1` runs them serially. The merge still runs in manifest order, so the master is the same byte for byte. On a 4-core Mac a cold rebuild took about half the time.

## 2026-12-08 · v0.9 (pre-release)

> **Upgrading:** `tl data rebuild` (fills in each activity's 15-minute best power from its samples, and re-reads closing heart rate), then `tl analyse`.

### Analysis 3.17 · Dashboard 1.16.1 · fixes from a full code review
- **Fixed (analysis 3.17):** a test event's session is the hardest of its sport that day (by the FTP it implies, then IF, then TSS per hour), not the longest, so a warm-up or cool-down recorded on its own isn't benchmarked (`matched_by` `hardest`). Benchmark time and pace use moving time.
- **Fixed (pipeline):** `hr_close_10min` is the closing 10 minutes of the session's effort: its best 20 minutes of power, or the whole session if it lasts 15–35 minutes. A longer session without power has none (its end may be a cool-down). Run `tl data rebuild`.
- **Fixed (analysis 3.17, dashboard 1.16.1):** a benchmark line in `summary.md` with no power or closing HR says the time and distance instead of ending in ": ."; the Benchmarks table says "multisport", not "multi".
- **Fixed (data):** `tl data retire` or `forget` that removed every row of a daily dataset (HRV, resting HR, sleep) left the old rows in the master; the master now always rewrites them.
- **Fixed (data):** an analysis that gave an `events.csv` row its id rewrote the whole file, re-sorting it, replacing your header and dropping commented-out (`#`) rows. Ids are now filled in place and the rest of the file is left as you wrote it; `tl events import` appends the same way.
- **Fixed (data):** a single FIT/TCX/GPX file's observed time was the time it was read, so a rebuild could reorder its values against other extracts; it is now the file's own time, as for exports.
- **Fixed (pipeline):** an activity with Garmin's own power curve also gets the durations Garmin doesn't report (15 minutes) from its samples, so the run-FTP and critical-power estimates see them; Garmin's values are kept. Samples with heart rate but no power are kept too. Run `tl data rebuild`.
- **Fixed (connectors):** `tl pull --backfill` stops when a tranche brings nothing in or the same activities fail again, instead of repeating up to 500 tranches. A Garmin FIT file that can't be read is counted as done, not fetched on every pull. A Strava rate limit while listing older activities is waited out, not reported as "history complete". A persistent Garmin rate limit on the activity list, or during `tl connect garmin --check`, is a clear message, not a traceback.
- **Fixed (analysis):** an LTHR not above resting HR (a typo, a bad snapshot) no longer divides by zero in heart-rate TSS; the session is estimated, and `config.json` reports the pair. A resting-HR readiness signal set off by the single-day rule names that rule (it failed when only that rule was configured). A `sessions.csv` without a `phase` column works. A source's `run_ftp_date` is validated like `ftp_date`.

## 2026-12-08 · v0.8 (pre-release)

> **Upgrading:** `tl data rebuild` (adds each activity's 15-minute best power and closing 10-minute heart rate), then `tl analyse`.
> To check a source's FTP independently, list it under `thresholds.compare` in `config.json`, e.g. `"compare": ["run_ftp_w"]`.
> For benchmarks, add a `test` row with a `sport` to `events.csv` for each key test, e.g. a parkrun at the start of every block.

### Analysis 3.16 · Dashboard 1.16.0 · benchmarks and test events
- **Added (analysis 3.16, dashboard 1.16.0):** benchmarks. A `test` event with a sport is found the way a race is and measured alike every time: time, distance, pace, power, the FTP it implies (95% of its best 20-minute equivalent; rides, of its best 20 minutes), the FTP in force that day, the change since the previous test of the sport, average and closing 10-minute heart rate beside the LTHR in force, and form going in. `metrics.json → benchmarks`, a Benchmarks table under Races and events, and a line in `summary.md`.
- **Added (dashboard 1.16.0):** test events are signposted like races: a *Tests* view in the Races and events table (Races · Tests · All events), a **TEST** tag on their sessions in the activities list, and "no session found" for a past test with none.
- **Added (pipeline):** `hr_close_10min`, the average heart rate over a session's last 10 minutes (15 minutes or more), filled at ingest from samples. Run `tl data rebuild` to add it to existing activities.

### Analysis 3.15 · Dashboard 1.15.0 · a run FTP comparable to Garmin's (ADR 0022)
- **Added (analysis 3.15, dashboard 1.15.0):** `thresholds.compare` computes an estimate independently and shows it beside the source's value (FTP and Run FTP tiles, `summary.md`, `metrics.json → thresholds.compared`, with `in_use: false`) without scoring with it. An FTP estimate is flagged *likely too low* (`likely_low`) when a session of 30 minutes or more in the last 42 days scores above IF 1.05 against it (ADR 0022).
- **Changed (analysis 3.15):** the run FTP estimate defaults to `riegel`: 95% of the best 20-minute equivalent, an effort of 15 to 60 minutes scaled to 20 minutes by Riegel's endurance law, so a 5 km race counts; comparable to an hour-based FTP such as Garmin's (ADR 0022). Critical power (`cp`) is now fitted over 2–15 minutes with W′ at most 25 kJ, which rejects fits that mix all-out short bests with an easier long one, and falls back to `riegel`.
- **Added (pipeline):** power curves include a 15-minute best (`mean_max_power['900']`). Run `tl data rebuild` to add it to existing activities.

## 2026-12-08 · v0.7 (pre-release)

> **Upgrading:** once, in this order:
> 1. **Extract names:** `tl data relabel` renames your extracts to `YYYY-MM-DD-HH-MM_<source>_<method>[_full|_incremental]` and rebuilds the master. Every former name still works.
> 2. **Garmin API key (optional):** create a Personal API Key in Garmin Connect and run `tl connect garmin` in your own terminal. Then `tl pull garmin --backfill` fetches every activity's per-second data in tranches (Ctrl-C stops; run it again to continue).
> 3. **Estimates (optional):** add `"estimate": ["ftp_w", "run_ftp_w"]` under `thresholds` in `config.json`, then `tl analyse`.
>
> Settings renamed: `connectors.garmin.max_fit` is now `tranche` (Strava's `max_streams` is still read).

### Connectors · Garmin Personal API (ADR 0018)
- **Added:** Garmin through the **Garmin Personal API**. Create a personal API key in Garmin Connect (Settings → Personal API Key) and run `tl connect garmin` once in your own terminal: the key is checked with Garmin and kept in your keychain (access tokens are never stored). `tl refresh` and `tl pull garmin` then fetch activities, HRV, resting HR, sleep and thresholds without a browser. Without a key, the browser pull works as before. `tl connect garmin --check` lists which API paths answer, with field names only; `--disconnect` removes the key. `tl status` warns 10 days before the key expires. A personal key isn't offered FTP or the running threshold pace: earlier snapshots and `config.json → thresholds` still apply. Sleep respiration arrives rounded, and overnight Body Battery is absent.
- **Added (pipeline):** a `garmin_api` adapter for the API pull's bundle (the browser bundle's layout, recognised by `meta.source`). Activities keep their `garmin:<id>` uids and daily rows their `garmin` source, so API and browser pulls update the same records.
- **Added (config):** `connectors.garmin.method`: `auto` (default: the API when a key is connected, else the browser), `api` or `browser`.
- **Changed (CLI):** `tl sources` shows garmin's kind as `api` once a key is connected. `tl connect` takes `--check` and `--json`.
- **Fixed:** a Garmin API call that times out or loses its connection is retried, then recorded as a failed window, instead of stopping the pull.

### Connectors · per-second data, never GPS (ADR 0020)
- **Added:** with a Garmin API key, **every** activity's original FIT file is downloaded once and its per-second power, heart rate, cadence, speed, distance, altitude and temperature are kept in the extract; GPS position is never read and the file isn't kept. Ingest computes the power curve from them where Garmin gives none (about half of runs). Bundles with samples are stored as `.json.gz`.
- **Changed:** Strava API pulls ask for every stream kind except GPS (`latlng`, dropped if sent): adds cadence, speed, distance, altitude, temperature, grade and moving. Activities whose streams were fetched before (power and HR only) are fetched again.
- **Changed (pipeline):** the FIT reader moved from `trainingload/sources/fit.py` to `trainingload/platform/fit.py`, so connectors can use it; it also reads cadence, speed, altitude and temperature (never position). Extracts and `sources.load` accept gzipped JSON bundles (`.json.gz`).

### Connectors · downloads in tranches (ADR 0021)
- **Added:** API connectors download history in tranches. Everyday pulls take a small tranche of per-second samples (`connectors.<key>.tranche`: Garmin 50, Strava 80), new activities first; `tl pull garmin|strava --backfill` repeats larger tranches (`backfill_tranche`: 400, 90), each stored as it arrives, until history is complete, waiting out rate limits (Garmin's Retry-After, Strava's 15-minute window); Ctrl-C stops and keeps finished tranches. A tranche stopped by a rate limit or a refused key keeps what it fetched. Garmin slows its calls after a 429. `tl status` shows history still being fetched, or a pull that stopped early; `tl refresh --json` reports `more` and `left`. Replaces `max_fit` (and `max_streams`, still read).

### Pipeline · extract names with the time
- **Changed:** extract folders, which are also their ids, are named `YYYY-MM-DD-HH-MM_<source>_<method>[_full|_incremental]`, e.g. `2026-12-07-22-27_garmin_api_incremental`: the time is when the data was pulled (a UTC time converted to local), else when it was ingested. `tl data relabel` renames older extracts (date-only, and `<date>_<source>_<method>`) and rebuilds the master; every former id is kept in `renamed_from` and still works in `tl data` commands. `tl status` mentions extracts with an older name.

### Analysis 3.13–3.14 · Dashboard 1.14.0–1.14.1 · threshold estimates (ADR 0019, 0022)
- **Changed (3.13):** a threshold estimate you switch on (`thresholds.estimate`) is now used **ahead of** the sources' values, not only where none applies. Before your first qualifying effort, the source's value still applies. Re-scores past sessions for anyone with estimates switched on.
- **Added (3.13):** a running FTP estimate, `"run_ftp_w"`. `thresholds.estimate_window_days` changes the FTP windows. `metrics.json → thresholds.compared` and `summary.md` give each estimate beside the source's value.
- **Changed (3.14):** the run FTP estimate is critical power, fitted to the best 2-, 5-, 10- and 20-minute run power in its window (150 days), falling back to 95% of the best 20 minutes when the efforts don't fit. A heart-rate check (power at run LTHR from steady runs) is shown beside it, and the estimate is flagged uncertain when they differ by more than 8%. `thresholds.estimate_method` chooses `cp` or `20min` per field.
- **Changed (dashboard):** the FTP and Run FTP tiles say when an estimate is in use, with the source's value and the heart-rate check beside it; a run FTP estimate leads the running tile.

## 2026-12-07 · v0.6 (pre-release)

> **Upgrading:** once, in this order:
> 1. **Races:** copy `scripts/events.example.csv` to `events.csv` in the project folder and list your races, or run `tl events import` to start it from the `events` and `markers` in your `config.json` (they keep working until you delete them). Then run `tl events`; it writes an id into each row. Keep the ids when you edit the file.
> 2. **Extract names:** `tl data relabel` renames your extracts to `<date>_<source>_<method>`. The old names still work.
> 3. **Rebuild and analyse:** `tl data rebuild` (so activities you tagged as races in Garmin are recognised), then `tl analyse`.
>
> New this version: drop a Strava or WHOOP export (zip or unzipped folder) into the inbox and run `tl refresh --source inbox`. With a Strava subscription, `tl connect strava` once makes `tl refresh` pull Strava too.

### Connectors · Strava API
- **Added (connectors):** a `strava` API connector. After a one-time `tl connect strava`, `tl refresh` and `tl pull strava` fetch new activities from the pull window, with their time, power and heart-rate streams (newest first, up to `max_streams`, within Strava's rate limits, each activity once), plus FTP and weight. Maps, GPS points, descriptions and the athlete's identity are removed before anything is written. ADR 0017.
- **Added (CLI):** `tl connect <connector>` (and `--disconnect`). It asks for the API app's credentials in your own terminal only, approves access through a one-shot redirect on 127.0.0.1, and keeps the client ID, secret and refresh token in the OS keychain (`platform/secrets.py`).
- **Changed (CLI):** `tl refresh` runs inbox, strava, garmin. A connector that isn't set up yet is skipped with a note, unless it was asked for by name.

### Pipeline · extract names
- **Changed (pipeline):** a new extract's folder, which is also its id, is named `<date>_<source>_<method>`, e.g. `2026_12_07_garmin_browser_full`, `2026_12_07_strava_export` or `2026_12_08_wahoo_file`. The method is `browser`, `api`, `export`, `file` or `bundle`, and pulls add `_full` or `_incremental`.
- **Added (CLI):** `tl data relabel` renames extracts named by date alone and rebuilds the master. Each keeps its old id as `renamed_from`, which every `tl data` command still accepts. No file changes, so every hash still verifies. If it is interrupted, every folder is put back.

### Pipeline · WHOOP data export
- **Added (pipeline):** a `whoop_export` adapter for the zip the WHOOP app emails, or the folder it unzips to, ingested from the inbox or with `tl ingest`. Resting HR, HRV and sleep are dated by the morning the night ended. Workouts keep their average and max HR, with uid `whoop:<UTC start>`, and are matched with the same session from Garmin or Strava. Only `physiological_cycles.csv` and `workouts.csv` are stored; journal answers never reach `extracts/` (ADR 0016). A zip is recognised as WHOOP's by its contents (`claims()`), so Strava zips still go to `strava_export`.
- **Added (analysis, config):** `fallback_sources` (default `["whoop"]`). A fallback source's workouts count only where no other source recorded anything at the time. One that overlaps another source's activity by any amount is dropped and fills in none of its fields. Wrist heart rate is worse than a chest strap's.
- **Changed (CLI):** without a terminal, a job that finishes within 2 s prints no progress lines.

### CLI · terminal output
- **Changed (CLI):** `tl` output uses one terminal grammar, ported from Ultraroute's `scripts/lib/term.mjs`, `progress.mjs` and `prompts.mjs` into `trainingload/cli/term.py`. Commands now use ✓ / ! / ✗ / ▸ marks, bold section headings and aligned tables. `tl status` shows readiness signals as a checklist and health items with their fix underneath. Refresh, analyse and ingest close with a footer: the verdict, today's numbers and the dashboard. Formatting matches Ultraroute's shared fixtures (`tests/test_term.py`).
- **Added (CLI):** on a terminal, long work gets a live line that redraws in place: reading a Strava export (files done, a bar, time left), `tl data rebuild` (per extract), the analysis, and the wait for the Garmin bundle (time elapsed of the 15 minutes). When output isn't a terminal, a line is printed every 10% or 3 s instead.
- **Added (CLI):** `tl prune --delete` asks once on a terminal before deleting; `--yes` skips the question. Agents and scripts (no terminal) are not asked, as before.
- Colour appears only on a terminal and is off with `NO_COLOR`. Plain ASCII marks and bars are used with `NO_UNICODE`, `NO_COLOR` or `TERM=dumb`. `--json` output on stdout is unchanged. Adapters report progress through an optional `progress(done, total)` callback and never print.

### Analysis 3.12 · Strava export beside Garmin
- **Fixed (analysis):** when two sources call one session different sports, the kept record no longer takes the other's power, NP, TSS or other fields: a ride's numbers say nothing about the hike.
- **Fixed (pipeline):** a Strava export with a damaged activity file is ingested with that file left out and a warning (it used to stop with a traceback). Repeats are also recognised by their contents (`content_sha256`), so a Python or zlib upgrade can't store the same export twice. `tl data trim` refuses a damaged export cleanly and, if interrupted, puts the original back.
- **Fixed (CLI):** the inbox leaves folders that aren't an unzipped export alone. An inbox file matching a retired extract stays, with the `tl data restore` hint. `tl ingest` reports HRV, resting HR and sleep rows again. `tl status` no longer suggests retiring an export read with its activity files in favour of a newer one read without them.
- **Changed (analysis):** a session re-typed in one app (Garmin says hike, Strava says ride) is now one session: records from different sources in different sport groups are matched when they start within 10 minutes and overlap by 80% of the shorter. Records in the same sport group match as before.
- **Fixed (pipeline):** FIT files whose activity message has a `local_timestamp` of 0, as some indoor apps write, were placed on 30 Dec 1989 (the offset to local time came out as minus 34 years). A local timestamp is used only if it is a real date within 14 hours of UTC; otherwise local time comes from the time zone.
- **Fixed (pipeline):** FIT times below the format's 0x10000000 threshold count from when the device was switched on, not from 1989. Such a file in a Strava export keeps the export's date and gives its samples; a lone one is refused with the reason.
- **Changed (pipeline):** a Strava export is stored cut down to `activities.csv` (without descriptions, private notes or gear) and its activity files; messages, contacts, logins, photos and routes never reach `extracts/`. `tl data trim <id>` does the same to an export stored whole, after checking it gives the same activities. ADR 0016.
- **Added (pipeline):** an unzipped Strava export folder is read, by `tl ingest` and from the inbox.
- **Changed (pipeline):** a file already ingested is recognised before it is read (seconds, not minutes), zipped or unzipped; the inbox removes such a repeat instead of failing on it every refresh.
- **Added (CLI):** `tl status` notes a Strava export stored whole (`tl data trim`) and one a newer full export supersedes (`tl data retire`).
- **Added (tests):** a Strava account export as Strava writes it (the full `activities.csv` with repeated headers, files at the top level) ingested beside Garmin: one session from both, linked to both, with Strava-only history added.

### Analysis 3.11 · Dashboard 1.13.0 · event keys and links
- **Added (config):** every event in `events.csv` has an `id` (first column), its permanent key: filled in by `tl events` and every analysis for rows without one, or chosen by you. Renaming or re-dating an event keeps its links. ADR 0015.
- **Added (config):** `event_activities.csv` beside it links events to activities, one row per event id and activity uid. An event with links has exactly those sessions, whatever the automatic match would pick; any event type can have them. Bad links are reported by `tl status` and left out.
- **Added (CLI):** `tl events link <id> <uid>...` and `tl events unlink <id> [uid...]`, which check that the event and the activities exist. `tl events` shows each event's id and how many activities are linked.
- **Changed (analysis):** a run writes three related tables: `events.csv` keyed by `id`, `activities.csv` (every session analysed, keyed by `uid`) and `event_activities.csv` (`event_id`, `uid`, `matched_by`). `act_uids` is gone from `events.csv`; the pairs replace it. Sessions linked to an event are no longer suggested as races.
- **Added (dashboard):** in Races and events, a race's time links to its activity in Garmin Connect or Strava; over several sessions it opens a list of them, each linked, with how it was matched.
- **Changed (backup):** `tl data backup` includes `event_activities.csv`.

### Analysis 3.10 · Dashboard 1.12.0 · races and events
- **Added (config):** `events.csv` in the project folder: one row per race, camp, illness, injury, test or other event, with optional end date, priority (A/B/C, as in TrainingPeaks), sport, distance, climb, target, result, status (finished/DNF/DNS) and notes. Validated on load with every problem listed by line. It replaces `config.json → events` and `markers`, which still work and are merged in; `tl events import` copies them across. ADR 0014.
- **Added (CLI):** `tl events` lists and checks `events.csv` (`--json` for agents); `tl events import`. `tl status` warns when `events.csv` has problems, says when `config.json` still holds old events, lists sessions tagged as races that aren't in the file, and shows the next race.
- **Added (analysis):** past races are matched to the sessions recorded on their dates (tagged races first, else the longest session and its split parts, not warm-ups), and every started event gets the CTL, ATL and TSB going in. Each run writes `events.csv` with these, and `metrics.json → races` has the next race, the next A race and the suggestions. `summary.md` has a Races section.
- **Added (pipeline):** an optional canonical `race` field, set from Garmin's event type and Strava's workout type. Additive: `CANONICAL_SCHEMA` stays 2; `tl data rebuild` fills it in for activities already held.
- **Added (dashboard):** a Races and events table (upcoming with days to go and the plan's projected CTL / TSB, then past with time, TSS and form going in; races or all events), race flags on the fitness chart by priority with a legend key to highlight them (a one-day race also gets a dashed line; a race over several days is shaded grey on every chart, like camps and illness), a *Next A race* countdown tile, and a RACE badge on matching rows in Recent activities. The fitness chart runs on to the next A race within 26 weeks.
- **Changed (backup):** `tl data backup` includes `events.csv`.
- **Fixed (prune):** `tl prune` no longer treats a run's own `events.csv` as a file you added, which kept every run from Analysis 3.10 on.

### Dashboard 1.11.0 · browsers, motion and print
- **Fixed (dashboard):** the light/dark theme choice is remembered in the browser, like units and the nav. It's applied before the page draws, so there's no flash. Picking the theme your system already uses goes back to following the system.
- **Changed (dashboard):** the menu and theme buttons use drawn icons instead of the ☰ and ◐ characters, so they look the same in every browser and on every OS.
- **Added (dashboard):** respects the system "reduce motion" setting: no animated nav or smooth scrolling.
- **Added (dashboard):** a print / save-as-PDF layout: no nav or controls, light colours, data tables expanded, charts scaled to the page and cards not split across pages.
- **Added (dashboard):** click a legend key to highlight that series and fade the rest; click it again or press Esc to clear, hover to preview. Works on weekly volume (each sport and planned), sleep stages, fitness & form and the power-duration curve. The tooltip fades the other rows too, and the highlight stays when you change the range, zoom or theme.
- **Added (dashboard):** click a week in Weekly volume to select it: the bar is marked and Recent activities lists only that week's sessions. Clear it with the chip above the table, the "clear" link under the chart, or by clicking the week again.
- **Added (dashboard):** Recent activities sorts by any column: click a header, and click again to reverse. Pace / speed sorts fastest first. The table holds the last 90 days (it was cut to 20 before, despite the "last 90 days" label) and shows the newest 20 until you click "Show all".
- **Added (dashboard):** the key-number tiles show the change over 7 days for CTL, ATL and TSB, and the change in hours against the 28 days before for "Last 28 days". A rise in CTL is green and a fall red; the others are neutral.
- **Changed (Garmin pull):** the instructions give the console shortcut for Chrome/Edge, Firefox and Safari, and say what to do if the browser asks where to save the download. README and RUNBOOK updated to match.

---

## 2026-12-07 · v0.5 (pre-release)

> **Upgrading:** nothing to rebuild; the master and the run format are unchanged, and runs from earlier versions still open. Run `tl refresh` once so the Garmin pull records your running thresholds. Until a sport-specific threshold is known, every score is unchanged; once one is, only that sport's sessions are rescored. Rides score as before.

### Analysis 3.9 · Dashboard 1.10.0 · display units
- **Added (dashboard):** display units at the bottom of the page: distance and speed (km/mi), elevation (m/ft), running pace (min/km or min/mi), swimming pace (per 100 m or 100 yd), plus "All metric" / "All imperial". Display only: the data and run files stay metric. Remembered in the browser.
- **Added (dashboard):** the activity table shows pace for runs and swims, speed for rides, and elevation.
- **Added (analysis):** `recent_activities.csv → moving_hours` (time in motion), so pace and speed aren't diluted by stops. Older runs fall back to elapsed time.

### Dashboard 1.9.0 · plans for any sport (ADR 0013)
- **Added (plan builder):** `plan.json → sport`, and `working` for the thresholds your sessions are written against, in any sport: `{"ftp_w": 250}`, `{"run_threshold_pace": "4:15", "run_lthr": 172}`, ... The older `working_ftp` still works. Invalid values are reported with the rest of plan.json's problems.
- **Added (plan builder):** an optional `sport` column in `sessions.csv` for multisport plans, carried into `plan_schedule.csv` (new last column `sport`).
- **Changed (dashboard):** the plan card lists the plan's working thresholds and test days (no longer "FTP tests"); a multisport plan names each session's sport; the running tile shows a plan's working pace or run FTP as a working estimate.

### Analysis 3.8 · Dashboard 1.8.0 · outputs per sport (ADR 0013)
- **Added (analysis):** volume per sport group: `daily_load.csv` gains `run_hours`, `swim_hours`, `low_hours`, `other_hours`; `weekly_summary.csv` gains hours and km for each. `metrics.json → sports` ranks your sports by hours over 90 days; `baseline.weekly_hours_by_sport` and `last_28d.hours_by_sport` split the totals.
- **Added (analysis):** running efficiency: speed (m/min) ÷ average HR on steady, flat road and track runs ≥ 30 min. `ef.csv` gains a `sport` column; `metrics.json → ef` gives each sport's unit, baseline median and recent values.
- **Fixed (analysis):** power curves are kept per sport. A run with running power could raise the cycling curve; runs now get their own curve (`power_curve.csv → sport`, `metrics.json → power_curve_by_sport`, `charts/power_curve_run.png`). `metrics.json → power_curve` stays cycling only.
- **Changed (dashboard):** weekly volume is stacked by sport; efficiency and power curve cards switch between sports; a threshold tile for each sport with at least 10% of your hours (running: threshold pace, run FTP or run LTHR); the what-if calculator speaks of sessions and seeds from your main sport's latest session.
- **Changed (dashboard):** readiness advice no longer assumes cycling ("keep quality below threshold: tempo or sweet spot").
- Runs from earlier versions still open: their volume shows as cycling and other, and their EF and power curve as cycling.

### Analysis 3.7 · Dashboard 1.7.1 · scoring beyond cycling (ADR 0013)
- **Changed (analysis):** each sport is scored with its own thresholds. Runs: running power against a running FTP (`run_ftp_w`), else pace against threshold pace on flat runs (`run_threshold_pace`, new method `pace`), else heart rate against a running LTHR (`run_lthr`) when known. Swims: pace against critical swim speed (`swim_css`). Rides are scored as before. With no sport-specific thresholds known, every score is unchanged.
- **Added (config):** `thresholds.run_lthr`, `run_ftp_w`, `run_threshold_pace` and `swim_css`, fixed or dated in `thresholds.history`; paces as `"4:30"` or seconds.
- **Changed (analysis):** FTP is now optional (only `lthr` and `resting_hr` are required); without one, rides are scored from heart rate.
- **Changed (pipeline):** swims have their own sport group, `swim` (same flat rate as before). Threshold snapshots may carry the new fields (SCHEMA.md → Thresholds).
- **Added (pipeline):** the Garmin pull reads your running LTHR, running FTP and lactate-threshold pace. Run `tl refresh` once to pick them up.
- **Added:** `tl status` notes runs scored from heart rate with the general (cycling) LTHR.
- **Changed (dashboard):** method and provenance texts name the sport-specific thresholds; without an FTP the FTP tile shows LTHR.

---

## 2026-12-07 · v0.4 (pre-release)

> **Upgrading:** run `tl data rebuild` once (`python3 scripts/tl.py data rebuild`). The master moves to schema 4; it is re-derived from your extracts and nothing is lost. With default settings, analysis results only change where your sources hold dated threshold values (Analysis 3.6). `scripts/garmin_pull.js` moved to `trainingload/connectors/`; `tl pull garmin` fills it in for you.

### Fixes from the pre-release review
- **Fixed (pipeline):** a pull that repeats a value now advances its observation time, so an older pull ingested afterwards can't overwrite it; before, the master could still depend on ingest order in that case.
- **Fixed (analysis):** a threshold pulled in the evening west of UTC counted from the next day (Garmin's pull time is UTC), so it was left out of that day's analysis. Snapshot dates are now local dates.
- **Fixed (all):** `tl open <run name>` crashed; it now finds the run by the name `tl status` shows. `tl data unforget` with a repeated id crashed. `tl status` counted a retired pull as fresh.
- **Fixed (pipeline):** a backup that failed while writing left a partial file; a lifecycle command whose rebuild failed late could leave the master "out of step". Both now clean up.

### Backup · pruning
- **Added (all):** `tl data backup <folder>`: one zip of everything rebuild can't regenerate (extracts, manifest, connector state, inbox, config, plans, notes; `--with-runs` adds runs), taken as one consistent state, verified against the manifest hashes, readable only by you, with restore steps inside (ADR 0012).
- **Added (all):** `tl prune` lists old analysis runs that could go, `--delete` removes them; it keeps the newest 10, one per month, any run a plan uses and any run you added files to.
- **Fixed (plans):** the plan builder checks a run's format before reading it, like the dashboard.

### Connector state · pipeline health
- **Added (pipeline):** connectors keep state between pulls in `ctx.state` (e.g. an API's sync cursor), saved to `01_Raw fitness files/connectors/<key>.json` only after everything the pull returned was ingested; anything credential-like is refused. Each connector's recent runs are logged there too (ADR 0010).
- **Added (all):** `tl status` has a **Health** section (and `--json → health`): failed, partial or file-skipping pulls, incomplete extracts and an analysis that misses current data as warnings, and data-quality notes (activities deleted at the source, flat-rate TSS, back-filled thresholds) as information, each with its fix.
- **Fixed (analysis):** `run_meta.json → extracts_in_master` lists only the extracts the master was built from (not retired ones).
- **Docs:** ADR 0011 proposes a derived stream store, to build with its first consumer.

### Analysis 3.6 · Dashboard 1.7.0 · dated thresholds
- **Changed (analysis):** each session is scored with the FTP, LTHR and resting HR in force on its own day, not today's (ADR 0009). Values come from `config.json → thresholds.history` (new: dated values from tests, for any of the three), a fixed config value, your sources' snapshots, then optional estimates; before the first known value, the earliest is back-filled. With the defaults, results only change where dated values exist.
- **Added (analysis):** `thresholds.estimate: ["ftp_w", "resting_hr"]` estimates history from your data (FTP from the best 20-minute power over 90 days, resting HR from the 28-day median). Off by default because it changes past scores.
- **Added (analysis, dashboard):** `metrics.json → thresholds.scored_with` and `thresholds.history`; the run summary and the dashboard's Provenance say how many sessions used each basis and how much rests on back-filled values.
- **Changed (config):** a fixed `ftp_override_w` now applies to every day, like `lthr` and `resting_hr`. Previously a dated FTP from a source won over it after its date. After a test, add a dated `thresholds.history` entry instead.
- **Added (pipeline):** the run folder format is versioned (`run_meta.json → run_format`) and declared in `analysis/runs.py`. The dashboard checks a run before reading it, so an older or broken run gives a clear message instead of an error deep in the page builder.

### Extract lifecycle
- **Added (pipeline):** correcting data without editing files (ADR 0008). `tl data retire <extract>` leaves a bad import out of the master, `tl data forget <uid>` leaves single activities out (as tombstones in the manifest), and `tl data deleted` lists activities the latest full pull no longer returned, with `tl data forget --deleted` to apply them. All are recorded with a reason, survive rebuild and can be undone (`restore`, `unforget`). `tl status` mentions activities no longer at their source.

### Store consistency · master schema 4
- **Fixed (pipeline):** the master no longer depends on the order extracts were ingested. Each value records when it was observed at the source (`meta.pulled_at`), and the most recently observed value wins; an older export ingested later only fills gaps. Ingest reports these as `activities_superseded` / `daily_rows_superseded`. Threshold snapshots are ordered the same way (ADR 0007).
- **Fixed (pipeline):** an ingest interrupted between writing the master and the manifest is now detected: the master records the manifest state it was built from, and every command refuses an out-of-step master with "run `tl data rebuild`". A deleted master is no longer mistaken for an empty one.
- **Added (pipeline):** a store lock, so two `tl` processes (e.g. an agent's background refresh and yours) take turns instead of interleaving writes. Readers wait for a running ingest. A crashed process never leaves it held.

### tl command · connectors
- **Added (all):** `scripts/tl.py`, one command for everything (`tl --help`). `tl refresh` pulls from each connector, ingests, analyses when there's something new (or today isn't analysed yet), prints the readiness verdict and opens the dashboard. Also `tl status` (data freshness per source, today's numbers, what to do next), `tl pull <connector>` (`--full` re-requests all history, `--print-script` prints the Garmin script), `tl ingest`, `tl analyse`, `tl plan`, `tl open`, `tl sources` and `tl data` (extract management). The existing scripts are unchanged.
- **Added (pipeline):** connectors, which fetch data, separate from adapters, which convert it (ADR 0006). `garmin` fills in the pull script, copies it to the clipboard, opens Garmin Connect and waits for the download: one paste instead of six steps. `inbox` ingests anything dropped into `01_Raw fitness files/inbox/`, including files an agent saves from an MCP connector. New connectors (an API, an MCP server) are one module each (SCHEMA.md → Adding a connector). `config.json → connectors` sets which ones `tl refresh` runs and their settings.
- **Added (agents):** `CLAUDE.md`, which Claude Code reads automatically: how to refresh, answer "how am I doing", bring in MCP connector data, and the rules for changing the code. `tl status --json` and `tl refresh --json` print one JSON result (stdout; progress goes to stderr). `--no-open` now touches nothing on screen: no dashboard, browser tab or clipboard.
- **Changed (pipeline):** `garmin_pull.js` moved from `scripts/` to `trainingload/connectors/`. `tl pull garmin --print-script` prints it filled in.
- **Fixed (analysis):** the power-curve chart no longer warns when no source has power data.

### Analysis 3.5 · Dashboard 1.6.0
- **Added (analysis):** `recent_activities.csv` has a new last column, `source_ids`: every source record behind the row, e.g. `garmin:12345678901 strava:16345678901` for a session both recorded. Every other column is unchanged.
- **Added (dashboard):** the Recent activities table links each source to the activity's page on Garmin Connect or Strava (opens in a new tab). A row recorded by both gets both links. Activities from FIT/TCX/GPX files have no web page and stay plain text, as do runs made before Analysis 3.5. The Source column now shows whenever there's a link, even with one source.
- **Added (dashboard):** zoom on the Performance management chart. Drag across the chart to zoom in on those dates. Below it, a navigator strip shows all of your history: drag its window to move along the timeline, drag the window's edges to resize it, or drag or click on an empty part of the strip to pick a new span. Double-click the chart, press Reset zoom or choose a range button to go back. The window can be used from the keyboard (arrows move it, Shift+arrows move it a whole window, Up/Down zoom, Home/End jump, Esc resets) and on touch screens. Zoom affects only this chart; the range buttons still control every chart.

---

## 2026-12-06 · v0.3 (pre-release)

### Platform upgrade · no output changes
- **Changed (all):** the minimum Python is now 3.11, the oldest version still getting security fixes (3.9 and 3.10 are end of life). CI tests 3.11 and 3.15. No code changes were needed.
- **Changed (all):** `requirements.txt` asks for matplotlib 3.6 or later, the first release that supports Python 3.11. CI uses `actions/checkout` v7.0.1, still pinned by commit, and Dependabot opens a monthly pull request when a CI action has a new release.
- **Added (tests):** a test that draws every chart. CI runs it on Python 3.11 with matplotlib 3.6, the oldest supported, and on Python 3.15 with the newest.

---

## 2026-12-06 · v0.2 (pre-release)

### Architecture · Analysis 3.4 · Dashboard 1.5.1 · Plan builder 1.1
- **Changed (all):** the code is now a package, `trainingload/`. It is split into contexts (ingestion, analysis, dashboard, plan) over a store, source adapters, a pure domain core and a platform layer. `scripts/*.py` are thin entry points, so every command and option is unchanged. See `docs/ARCHITECTURE.md`, and ADRs 0001–0004 in `docs/adr/`.
- **Added (all):**
  - `tools/check_architecture.py` enforces the dependency law: layering, no import cycles, a pure core, only the CLI printing or exiting, and file ownership.
  - A unittest suite covers the load model, stream metrics, HRV fill, dedupe, the schema, every adapter (FIT through an in-code encoder, TCX, GPX, Strava API, canonical), master merge, ingest/rebuild/verify, the analysis, readiness, the plan projection and config validation.
  - GitHub Actions run both on Python 3.9 and 3.13, each in the official Python container.
- **Added (config):** `config.json` is validated when loaded, and every problem is listed at once (e.g. `goal.ctl: required number`, `events[0].kind: "block" or "medical"`) instead of a `KeyError` deep inside the analysis. Optional keys get documented defaults.
- **Changed (all):** user-fixable problems are reported as `Error: …` (with details) and exit status 1, never a traceback: a missing file, a rejected bundle, a hash mismatch, no runs yet, an invalid `plan.json`. `plan.py` and `dashboard.py` accept `--help`.
- **Changed (analysis 3.4):** every result is byte-identical to 3.3 on the reference data. Only `run_meta.json` changes:
  - `script_sha256` is replaced by `code_sha256`, a hash of the whole `trainingload` package including the dashboard template (the dashboard still reads older runs).
  - `config` records the effective config (comment keys removed, defaults filled).
- **Fixed (plan builder 1.1, dashboard 1.5.1):** the plan projection and the what-if calculator used `1/42` and `1/7` as daily weights, while the analysis uses `1 − e^(−1/42)` and `1 − e^(−1/7)`. All three now use one model (`domain/load.py`, ADR 0004), so projections continue the history exactly. The difference is at most about 0.1 CTL; rebuild a plan with `plan.py` to pick it up.
- **Fixed (pipeline):** files read by adapters and the dashboard are now closed after use.

### Fixes from the first standard code review (all tests in `tests/test_review_fixes.py`)
- **Fixed (pipeline):** ingest now validates **daily rows** (a `YYYY-MM-DD` date, number columns numeric or blank), **thresholds** (numbers; `ftp_date` a date) and the **`meta` fields** that name files and ids (`source`, `pulled_at`, `mode`, `since`). Before, a bad date or a text FTP was accepted, broke every later analysis, and came back on every `rebuild` from the immutable extract. A canonical bundle's `pulled_at` could also place the extract outside `extracts/`; the store now refuses that whatever reaches it.
- **Fixed (analysis):** cross-source dedupe no longer collapses one source's separate activities. A ride the watch saved as two files, held as one by another source, counted as only one of the two files (ADR 0005).
- **Fixed (pipeline):** a failed ingest no longer leaves an extract the manifest doesn't list; it is removed and the master restored. Merged daily rows always carry every column, as they do after a reload.
- **Changed (pipeline):** `ingest` keeps your own files (FIT, TCX, GPX, zips, JSON) by default; `--remove` deletes them. Garmin bundle downloads are still deleted by default (`--keep` keeps them). A read-only copy is always filed in `extracts/`.
- **Changed (pipeline):** the FIT reader is about 3.4× faster, with identical output on 44 test files. `rebuild` reuses each extract's converted bundle from `01_Raw fitness files/cache/` (derived, safe to delete) until the adapter code or options change.
- **Changed (pipeline):** damaged FIT files inside a Strava export are now reported as warnings, as they are for a single file.
- **Fixed (config, plan builder):** malformed `config.json` shapes (e.g. `"events": ["x"]`), `plan.json` (bad JSON, no `start`) and `sessions.csv` values are reported as errors instead of tracebacks.
- **Fixed (dashboard 1.5.1):** without `goal.ftp_w` the FTP tile no longer reads "goal undefined W".
- **Added (all):**
  - a golden-output test (`tests/test_golden.py`), so CI checks every data file and the dashboard payload, not just a one-off manual comparison;
  - tests for the Strava export adapter;
  - architecture rule 8: no unused imports;
  - CI runs with a read-only token, and its actions are pinned by commit.

### Pipeline: canonical schema 2, master schema 3 · Analysis 3.3 · Dashboard 1.5.0 · data-agnostic sources
- **Added (pipeline):** a canonical data model (`scripts/schema.py`, documented in `SCHEMA.md`). Activities, daily HRV / resting HR / sleep and threshold snapshots have one source-neutral shape, with a canonical sport list and a validator that lists every problem in a rejected bundle.
- **Added (pipeline):** `scripts/ingest.py`, a source-agnostic version of `garmin.py` (`status`, `window --source`, `ingest --source`, `rebuild`, `verify`). It ingests a canonical bundle from any source, e.g. one an agent writes from an MCP connector, or a raw export through an adapter in `scripts/sources/`.
- **Added (pipeline):** `scripts/sources/garmin.py`, the Garmin adapter (field mapping, Garmin type → canonical sport, owner-field stripping, pull checks). Extracts stay stored raw; `rebuild` re-runs the adapter.
- **Changed (pipeline):** the master is now canonical schema 2. Activities are keyed by `uid` (`<source>:<id>`), daily CSVs gain a `source` column, and `profile_history.json` is replaced by `thresholds.json` (`lthr_cycling` → `lthr`). **Run `python3 scripts/ingest.py rebuild` once**; analysis refuses a schema-1 master until you do.
- **Changed (pipeline):** `garmin.py` is now an alias for `ingest.py`. `window` reports per source (default `garmin`).
- **Changed (analysis):** `analyse.py` reads only canonical fields. On Garmin data every number is unchanged (verified against a 2.4 run: daily load, weekly, power curve, EF, HRV, RHR, sleep and metrics are identical). Visible differences: `recent_activities.csv` → `type` holds the canonical sport (`ride`, not `road_biking`), and the summary says "latest snapshot from extract …".
- **Changed (analysis):** each threshold is taken from the latest snapshot that has a value, so FTP and LTHR can come from different sources. If no source and no config value provides one, analysis stops with a clear message. HRV is optional, as RHR and sleep already were.
- **Added (analysis 3.1):** `scripts/metrics.py`, the toolkit's own metrics. Bike rides with NP but no source TSS get power TSS (hours × IF² × 100) instead of HR or flat-rate TSS (method `np`, counted in `tss_method_counts`), with IF computed for the recent-activities table. On the reference Garmin data this re-scores 206 rides: CTL today +0.1, largest shift on any day +5.2.
- **Added (analysis 3.1):** an HRV 7-day average and baseline band (mean ± 1 SD of the previous 60 days of 7-day averages) for sources that don't supply them. `metrics.json` reports `hrv_latest.baseline_source` and `hrv_computed`.
- **Added (pipeline):** optional `streams` (`time`, `watts`, `heartrate`) on canonical activities. Ingest computes average power, NP, mean-max power and average and max HR from them, keeps the samples in the extract, and stores only the summary fields in the master.
- **Added (config):** `thresholds.ftp_history` (the FTP in force from each date, for NP-based TSS) and `tss_from_np` (default true).
- **Changed (dashboard 1.4.1):** the readiness verdict names the HRV band's origin (source or computed) and handles a missing band. The coverage footer counts NP-based TSS.
- **Added (pipeline):** adapters for Strava API JSON (`strava`, e.g. saved from a Strava connector: activities, streams, athlete FTP; estimated power dropped; maps, coordinates and athlete details never read), the Strava account-export zip (`strava_export`: `activities.csv` plus each FIT/TCX/GPX file), and single FIT/TCX/GPX files (`file`). Both Strava adapters use `strava:<id>`, so they update the same records.
- **Added (pipeline):** `scripts/sources/fit.py`, a FIT decoder using only the standard library (sessions, records, local-time offset, multisport, compressed timestamps, CRC check). It matches the `fitdecode` library record for record on its 23 sample files. Computed NP is within 1 W of the device's figure on two sample rides and 2% lower on a third (a long ride with stops).
- **Added (pipeline):** `ingest --option key=value` (`tz`, `files`, `source`). Options are recorded in the manifest and reused by `rebuild`. Non-JSON exports are kept as `extracts/<id>/source.<ext>`.
- **Changed (pipeline):** master schema 3. Daily rows are kept per date and source, so two sources can hold the same night. **Run `python3 scripts/ingest.py rebuild` once.**
- **Changed (pipeline):** a later pull of an activity updates its fields but no longer drops fields the new pull lacks (e.g. a power curve from an earlier file export).
- **Added (analysis 3.2):** `scripts/combine.py`. The same session from different sources (same sport group, ≥ 80% time overlap) is counted once: the preferred record, with missing fields filled from the others. Daily data uses the preferred source per date. `metrics.json → sources`, `run_meta.json → cross_source_merges` and a `source` column in `recent_activities.csv` show what was combined. On Garmin-only data, outputs are identical to 3.1.
- **Added (config):** `source_priority` (one list, or per dataset).
- **Added (dashboard 1.5.0):** the dashboard adapts to what your sources provide. Cards with no data (HRV, resting HR, sleep, sleep score, power curve, EF) are hidden, empty sections leave the page and the navigation, and a section with one card left goes full width. Sleep need, stage legends and the HRV band legend appear only when a source has them.
- **Changed (dashboard 1.5.0):** wording names the real source instead of assuming Garmin: the HRV band ("Garmin band" or "computed"), the FTP tile's source, the sleep-score owner, and per-dataset sources in the footer, with Garmin's "not pulled" list shown only when Garmin is a source. There's a Source column in Recent activities with more than one source, and baseline-window values are left out when the window has no data.
- **Added (analysis 3.3):** `metrics.json` records each dataset's sources (`sources.hrv/rhr/sleep`), each threshold's source (`thresholds.sources`: a source key or `config`) and `hrv_latest.source`. A baseline window with no data gives empty baseline values instead of a crash, e.g. for a new source with short history.
- **Added (config):** optional `sport_groups`, which overrides a sport's analysis group (e.g. `{"strength": "low"}`).

---

## 2026-12-06

### Toolkit packaging · Dashboard 1.4.0 · Plan builder 1.0
- **Added:** `scripts/plan.py`, a general plan builder. `plan.json` (start Monday, pinned analysis run, working FTP) and `sessions.csv` (week, phase, day, session, hours, TSS) produce `plan_schedule.csv` and a projected-CTL chart using the same 42/7-day model as the analysis. An example 4-week block is in `examples/plan/`.
- **Added:** `scripts/config.example.json`, a commented template. `config.json` is now personal and git-ignored, and `analyse.py` explains how to create it if it's missing.
- **Added:** `README.md`, `LICENSE` (MIT), `requirements.txt`, and a whitelist `.gitignore`: only toolkit files are tracked, and all data, runs, plans, config and dashboards stay local.
- **Added (docs):** a first-time setup section in `RUNBOOK.md`. Personal context moved to a git-ignored `LOCAL_NOTES.md`.
- **Changed (dashboard):** working FTP is read from the plan's `plan.json`, falling back to a `FTP0 = …` line in a hand-written `plan.py`. The disclaimer is no longer specific to one person.

### Dashboard 1.3.2 · Hide pre-2023 sleep
- **Changed:** the dashboard only shows sleep from `config.json → dashboard_sleep_start`. Older watches used movement-only tracking, which isn't comparable. They stay in the master and in each run's `sleep.csv`.
- **Changed:** grey "No stage data" bars now only mark nights with a total and no stage breakdown. Nights with zero REM but with deep and light sleep keep their colours.
- **Changed:** display-only settings fall back to the live `config.json` when the run's config snapshot lacks them, so rebuilding the dashboard picks them up without a new analysis run.
- **Config:** added `dashboard_sleep_start`.

### Dashboard 1.3.1 · Long-range sleep views
- **Changed:** sleep charts show weekly averages for ranges over 1 year and monthly averages for ranges over 2 years. Nightly bars become unreadable beyond a year.
- **Changed:** the sleep-stage y-axis is capped at 12 h, with taller nights clipped (hover shows the real value).

### Analysis 2.4 · Dashboard 1.3 · Pipeline · Sleep
- **Added (pipeline):** nightly sleep summary as a fourth daily dataset: score, quality, time asleep, deep/light/REM/awake, sleep need, bedtime and wake time, average HR, respiration and Body Battery change. Pulled from `sleep-service/stats/sleep/daily` in 28-day windows, backfilling 2 years on the first pull (`SLEEP_SINCE` can be set earlier by hand). `SLEEP_SINCE` placeholder added. Manifest records `n_sleep` and `sleep_since`.
- **Added (analysis):** `sleep.csv` in each run, plus a sleep block in `metrics.json` (7-day hours, score and need, and baseline-window averages). Sleep is in the `summary.md` coverage and headline table.
- **Added (dashboard):** a Sleep section with nightly stacked stages against sleep need, sleep score with a 7-day average and baseline, and a 30-night table. A fourth readiness signal, "Sleep 7-day", can only raise the verdict to amber.
- **Config:** added `readiness_rules.sleep_7d_min_score` (60) and `sleep_7d_max_shortfall_h` (1.0).
- **Fixed (pipeline):** renamed the pull script's delay helper to `sleep_` so it doesn't clash with the sleep data array.

### Dashboard 1.2 · CTL what-if calculator
- **Added:** inputs for TSS per ride, rides per week (1–7, rest days spread out), target CTL and an optional weekly % increase. The inputs are remembered in the browser.
- **Added:** outputs for the date the target is reached (compared with the plan's date), the ceiling CTL (weekly TSS ÷ 7), the lowest form in the first 4 weeks against the plan's TSB rule, peak ATL, and the TSS per ride needed to hit the plan's date.
- **Added:** a chart of actual CTL for the last 6 weeks, then the what-if CTL and ATL against the plan projection, with form and daily TSS panels.
- **Changed:** `readiness_rules` is passed to the page.

### Dashboard 1.1 · Navigation
- **Added:** the header (title, date range, theme) stays locked at the top while scrolling.
- **Added:** a collapsible left sidebar that links to each section, highlights the current one, and remembers whether it's collapsed. On narrow screens it becomes a drawer. Each section has a link anchor (e.g. `#sec-recovery`).
- **Changed:** charts resize with the main column (ResizeObserver), including when the sidebar collapses.

### Dashboard 1.0.1 · QA fixes
- **Fixed:** the daily TSS panel's y-axis is capped at the 98th percentile (a single multi-day ride can flatten the rest), and taller bars are clipped.
- **Fixed:** overlapping chart marker labels are hidden. Identical power-curve windows are merged into one legend entry. January ticks show the year.
- **Changed:** the weekly chart is taller, and event shading in dark mode is softer.

### Analysis 2.3 · Dashboard 1.0 · Interactive dashboard
- **Added:** `Dashboard.html`, a self-contained page that works offline, with layout ideas from Whoop and TrainingPeaks:
  - a readiness verdict and signals
  - KPI tiles
  - the performance management chart (PMC) with the plan projection
  - weekly volume against plan, and the current plan week
  - HRV and resting HR
  - power curve and EF
  - recent activities
  - coverage and provenance
- **Added:** 6W–All date ranges, crosshair tooltips, light and dark themes, and table views.
- **Added (analysis):** `ef.csv`, `hrv.csv`, `rhr.csv` and `recent_activities.csv` in each run. `analyse.py` builds the dashboard at the end of every run.
- **Config:** added `readiness_rules` (HRV, resting HR and TSB thresholds that mirror the plan's adjustment rules).

### Analysis 2.2 · Pipeline · Daily resting HR
- **Added (pipeline):** daily resting HR from `userstats-service/wellness/daily` in 1-year windows, backfilling 10 years on the first pull.
- **Changed (pipeline):** the pull now runs in the background (`window.__garminPull`) to avoid automation timeouts. It re-reads the session token on every retry, retries 400/401/429/5xx with backoff, makes profile calls optional, saves a `_PARTIAL` bundle on error, and records `failed_windows`.
- **Added (analysis):** a resting-HR chart, and 7-day and baseline-window averages in `metrics.json`.

### Analysis 2.1 · Data-coverage foreword
- **Added:** a "what this data includes and doesn't" foreword in `RUNBOOK.md` and in each `summary.md`.

### Analysis 2.0 · Pipeline · Repeatable, dated runs
- **Added (pipeline):**
  - immutable extracts (read-only, SHA-256 hashed) with a `manifest.json` register
  - a derived master (`master/`) that can be rebuilt from the extracts
  - incremental pulls of new data only (14-day overlap for activities, 7 days for daily data)
  - validation at ingest: schema, counts, duplicates, required fields and owner-field stripping, with duplicate bundles refused
  - `garmin.py` commands `status`, `window`, `ingest`, `rebuild` and `verify`
- **Added (analysis):** one self-contained dated folder per run, with provenance in `run_meta.json` (hashes, extracts and config copy). `--as-of` reproduces past runs.
- **Added:** `RUNBOOK.md`.
- **Fixed (pipeline):** unchanged records are kept byte-identical when Garmin returns fields in a different order.


### Analysis 1.x · Initial assessment (not versioned)
- **Added:** a one-off fitness assessment: CTL/ATL/TSB, power curve, EF and HRV from a full Garmin pull.
