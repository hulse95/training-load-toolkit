# Architecture decision records

One file per significant decision: `NNNN-short-title.md`, with sections **Status**, **Context**, **Decision** and
**Consequences**. An accepted ADR is never edited. To change a decision, write a new ADR that supersedes it, and
set the old one's status to "Superseded by NNNN". See `docs/ARCHITECTURE.md → Governance`.

| ADR | Decision | Status |
|---|---|---|
| [0001](0001-immutable-extracts-derived-master.md) | Raw extracts are immutable; the master is derived and rebuildable | Accepted |
| [0002](0002-canonical-schema.md) | One canonical schema; sources plug in as adapters | Accepted |
| [0003](0003-modular-monolith-and-dependency-law.md) | A `trainingload` package of bounded contexts with an enforced dependency law | Accepted |
| [0004](0004-single-training-load-model.md) | One training-load model shared by analysis, plan and dashboard | Accepted |
| [0005](0005-dedupe-keeps-separate-activities.md) | Cross-source dedupe never collapses one source's separate activities | Accepted |
| [0006](0006-connectors.md) | Connectors fetch, adapters convert, the CLI hosts the interaction | Accepted |
| [0007](0007-store-consistency.md) | The store orders by observation, checks itself against the manifest, and admits one process at a time | Accepted |
| [0008](0008-extract-lifecycle.md) | Extracts are never deleted; retirement and tombstones are manifest records | Accepted |
| [0009](0009-dated-thresholds-and-run-format.md) | Thresholds are dated series; the run folder is a versioned contract | Accepted |
| [0010](0010-connector-state-and-health.md) | Connectors keep state between pulls; `tl status` reports pipeline health | Accepted |
| [0011](0011-stream-store.md) | A derived stream store, built when the first consumer needs it | Superseded by 0072 |
| [0012](0012-backup-and-pruning.md) | One verified backup of what can't be regenerated; pruning keeps the record | Accepted |
| [0013](0013-sport-specific-scoring.md) | Each sport is scored with its own thresholds | Accepted (amended by 0046) |
| [0014](0014-events-csv.md) | Races and other events live in events.csv; the analysis matches past races to their sessions | Accepted; superseded in part by 0024 |
| [0015](0015-event-keys-and-links.md) | Events have permanent ids; event_activities.csv links them to activities | Accepted |
| [0016](0016-store-only-the-activities-of-an-export.md) | A Strava export is stored cut down to its activities | Accepted |
| [0017](0017-strava-api-connector.md) | Strava API connector: OAuth on this machine, tokens in the keychain | Accepted |
| [0018](0018-garmin-personal-api.md) | Garmin through the Personal API, with the browser pull as fallback | Accepted |
| [0019](0019-estimates-ahead-of-sources.md) | Threshold estimates you switch on come before the sources' values; a run FTP estimate | Accepted |
| [0020](0020-richest-samples-never-gps.md) | Connectors fetch the richest per-second data a service offers, never GPS | Accepted |
| [0021](0021-api-downloads-in-tranches.md) | API connectors download history in tranches | Accepted |
| [0022](0022-run-ftp-critical-power-and-hr-check.md) | Run FTP from a 20-minute equivalent or critical power, cross-checked against heart rate | Accepted |
| [0023](0023-parallel-conversion.md) | Conversions run in worker processes; caches are versioned per adapter | Accepted |
| [0024](0024-event-anchored-plan-generation.md) | The plan builder can generate weekly targets for a goal event: hours, a long session and time in each zone | Accepted |
| [0025](0025-session-library-and-computed-load.md) | A generated plan's sessions come from a library, are placed on days, and their load is computed from their structure | Accepted |
| [0027](0027-thresholds-after-a-break.md) | Thresholds after a break: FTP estimates restart, and an all-out effort flags an FTP that's too high | Accepted |
| [0026](0026-plan-adaptation.md) | A plan adapts to what was done and to readiness: readiness only subtracts, missed load isn't made up, changes are proposed before they are applied | Accepted (amended by 0046) |
| [0028](0028-operations-layer.md) | One operations layer for every change; the CLI, a local web app and an MCP server are thin front-ends | Accepted |
| [0029](0029-assistant-tools.md) | Tools for AI assistants: one provider-neutral catalogue, served over MCP; changes are proposed, then applied by id | Accepted |
| [0030](0030-garmin-extracts-without-locations.md) | Garmin extracts are stored without locations; `tl data trim` removes them from older ones | Accepted |
| [0031](0031-minimum-running-dose.md) | A plan for any sport but running keeps a minimum of short easy runs, for bone health | Accepted |
| [0032](0032-seams-for-other-hosts.md) | One clock in the athlete's time zone, the data folder chosen at the edge, a change log, a swappable secrets store | Accepted |
| [0033](0033-private-safe-writes-error-codes-layout.md) | Owner-only, all-or-nothing writes; error codes; a data-folder format version; `tl` the only entry script | Accepted |
| [0034](0034-steps-run-reader-pending-result-contract.md) | Sessions stored as steps; one reader for analysis runs; pending changes shared by every front-end; a typed result contract; optional matplotlib | Accepted |
| [0035](0035-strength-sessions.md) | Strength sessions from an exercise library, tailored to the goal, prescribed against maxes or reps in reserve, scored by effort | Accepted |
| [0036](0036-activity-corrections.md) | Activities corrected in a file the athlete owns and applied by the analysis; unrecorded sessions added as manual extracts | Accepted |
| [0037](0037-weigh-ins.md) | Weigh-ins are a daily dataset, checked on every pull | Accepted |
| [0038](0038-apple-health-export.md) | An Apple Health export is read as a stream and stored cut down to weigh-ins, resting HR, sleep and workouts | Accepted |
| [0039](0039-indoor-and-outdoor-rides.md) | Indoor and outdoor rides: one load, separate efficiency baselines, and an FTP estimate that names its ride | Accepted |
| [0040](0040-source-tss-from-a-wrong-ftp.md) | A source's TSS isn't used when the FTP behind it is more than a third from the athlete's | Accepted |
| [0041](0041-one-ride-two-devices.md) | Recordings from one source that cover the same time are one session | Accepted (amended by 0043) |
| [0042](0042-security-by-design.md) | Security by design: the athlete applies an assistant's changes, and input is limited at the edge | Accepted |
| [0043](0043-what-a-recording-holds.md) | Keep what each recording holds, and use it: lost speed signals, speed-sensor copies, device | Accepted |
| [0044](0044-data-checks.md) | Look for data that imported cleanly but can't be right; warn when a backup is overdue | Accepted |
| [0045](0045-data-export.md) | One export of everything, described by the toolkit's own definitions | Accepted |
| [0046](0046-advice-against-history.md) | Advice tested against a real history: a cap means a cap, scraps aren't sessions, long rides score less | Accepted |
| [0047](0047-athlete-package.md) | A package for the athlete's own files: settings, events, corrections, reviews | Accepted |
| [0048](0048-data-folder-and-connector-use.md) | The athlete's data in a folder of its own, and where each connector may be used | Accepted |
| [0049](0049-documents-for-an-assistant.md) | The athlete's own documents, readable by an assistant only where they allow it | Accepted |
| [0050](0050-names-in-the-data-folder.md) | Plain names in the data folder; the old ones still work | Accepted |
| [0051](0051-fit-file-tools.md) | FIT file tools: a separate toolkit inside the package | Accepted |
| [0052](0052-source-tss-against-an-ftp-you-set.md) | A source's TSS is scored again on an FTP you set | Accepted |
| [0053](0053-actions-tests-and-weigh-ins.md) | Actions: threshold tests and weigh-ins when the goal needs them | Accepted |
| [0054](0054-two-power-meters-on-one-ride.md) | Two power meters on one ride: compared, and the athlete chooses whose counts | Accepted |
| [0055](0055-compare-devices-on-one-ride.md) | Compare devices on one ride: second by second, from the files | Accepted |
| [0056](0056-where-the-power-came-from.md) | Say which sensor a session's power came from | Accepted |
| [0057](0057-choose-the-activity-columns.md) | The activity log's columns are chosen in the browser | Accepted |
| [0058](0058-ride-temperature.md) | Keep each session's temperature, as context only | Accepted |
| [0059](0059-name-each-power-meter.md) | Name each power meter, by a code made from its serial number | Accepted |
| [0060](0060-the-whole-history-in-the-activity-log.md) | The activity log holds every session | Accepted |
| [0061](0061-a-plan-builder-and-a-plan-page.md) | Plans are made step by step, and have a page of their own | Accepted |
| [0062](0062-a-later-plan-holds-its-own-days.md) | A plan that starts later holds its own days, in the calendar and in changes | Accepted |
| [0063](0063-one-plan-at-a-time-and-a-rebuild-from-now.md) | One plan at a time, and a rebuild from where you are | Accepted |
| [0064](0064-your-time-days-you-cant-train.md) | Your time: the days you can't train, on a calendar, for every plan | Accepted |
| [0065](0065-a-trips-time-zone.md) | A trip's time zone: today and file times follow the athlete | Accepted |
| [0066](0066-weeks-you-set-and-skips-that-stay.md) | Work inside the long ride, weeks you set, and skips that stay skipped | Accepted |
| [0067](0067-replace-archive-and-fill-a-trip.md) | A plan replaced, archived or built around what you kept; trips filled with the sport they allow | Accepted |
| [0068](0068-workouts-written-by-hand.md) | Workouts written as text | Accepted |
| [0069](0069-is-the-goal-likely.md) | Saying whether a goal is likely | Accepted |
| [0070](0070-a-manifest-that-can-be-put-back.md) | A manifest that can be put back together | Accepted |
| [0071](0071-undo-any-change.md) | Undo any change to your own files | Accepted |
| [0072](0072-time-in-zones-and-the-sample-store.md) | Time in zones, and the sample store it needs | Accepted |
| [0073](0073-runs-share-what-is-the-same.md) | Runs share the files that are the same | Accepted |
| [0074](0074-how-closely-a-session-was-kept-to.md) | How closely a session was kept to: one matching, a mark by TSS and a score | Accepted |
| [0075](0075-the-dashboard-on-a-phone.md) | The dashboard on a phone: the same page, laid out again below 700 px | Accepted |
| [0076](0076-your-own-calendar.md) | Your own calendar: read whole, and only what you choose matters | Accepted |
| [0077](0077-old-data-reviewed-on-the-page.md) | Old data reviewed on the page, and rides scored on an FTP the source had wrong | Accepted |
| [0078](0078-refresh-and-each-interval-on-the-page.md) | Refreshing from the page, and each interval of a planned session | Accepted |
| [0079](0079-six-pages-a-question-each.md) | Six pages, a question each | Accepted |
| [0080](0080-a-recording-with-a-wrong-clock.md) | A recording with a wrong clock is left out, not merged | Accepted |
| [0081](0081-readiness-against-recent-weeks.md) | Readiness is judged against recent weeks, and said beside the session it affects | Accepted |
| [0082](0082-what-a-plan-leaves-short.md) | The plan page says how likely the goal is, and what the plan leaves out | Accepted |
| [0083](0083-undo-covers-what-counts.md) | Undo covers which activities count, and a write cut short can be undone | Accepted |
| [0084](0084-no-chart-images.md) | No chart images: the dashboard draws the charts | Accepted |
| [0085](0085-tiles-on-a-canvas.md) | Every card is a tile on a 12-column canvas that the athlete can move, resize and send to another page | Accepted |
| [0086](0086-durability-and-drift.md) | Durability and heart-rate drift: how a long ride's second half compares with its first | Accepted |
| [0087](0087-injury-history.md) | An injury history that reminds and never limits | Accepted |
| [0088](0088-training-blocks.md) | Training blocks beside what came after, and a pattern only if it holds | Accepted |
| [0089](0089-heat-and-efficiency.md) | What heat costs, measured from the athlete's own sessions | Accepted |
| [0090](0090-heat-exposure.md) | Time in the heat, a guide to adaptation, and an event's expected temperature | Accepted |
| [0091](0091-runs-by-graded-pace.md) | Flat runs are scored by graded pace, not a watch's power | Accepted |
| [0092](0092-ratings-from-garmin.md) | The athlete's ratings come from Garmin, and are shown, not scored | Accepted |
| [0093](0093-threshold-preview.md) | A threshold's preview says which past sessions change | Accepted |
| [0094](0094-connecting-on-the-page.md) | Services are connected on the page, and keys go only to the keychain | Accepted |
| [0095](0095-zones-you-choose.md) | The training zones are set by a method you choose, or by your own limits | Accepted |
| [0096](0096-lab-tests.md) | Lab tests are a record, used only through the usual previews | Accepted |
| [0097](0097-reading-a-labs-report.md) | A lab's report is read on this computer, and only its results are kept | Accepted |
| [0098](0098-suggested-thresholds.md) | A hard session suggests a new threshold; the athlete records it | Accepted |
| [0099](0099-thresholds-after-a-break.md) | A break puts a threshold in doubt; the first sessions back and a test settle it | Accepted |
| [0100](0100-targets-follow-thresholds.md) | Planned targets follow a threshold | Accepted |
| [0101](0101-ratings-from-any-platform.md) | Ratings from any platform, on one scale | Accepted |
| [0102](0102-no-platform-is-special.md) | No platform is special: each device judged against itself | Accepted |
| [0103](0103-until-the-temperature-settles.md) | A temperature counts once it has settled | Accepted |
| [0104](0104-wait-only-for-those-who-use-it.md) | A refresh waits for a browser pull only for those who use it | Accepted |
| [0105](0105-start-from-any-platform.md) | Start from any platform: imports on the dashboard, and `tl setup` | Accepted |
| [0106](0106-the-dashboard-opens-on-today.md) | The dashboard opens on today | Accepted |
| [0107](0107-a-refresh-every-day-by-itself.md) | A refresh every day by itself | Accepted |
| [0108](0108-one-table-of-plan-operations.md) | One table of what plan operations take | Accepted |
| [0109](0109-plan-operations-in-modules.md) | The plan operations in modules of their own kind | Accepted |
| [0110](0110-forms-without-codes.md) | Forms that write the codes for you | Accepted |
| [0111](0111-a-fit-file-from-a-gpx.md) | A FIT file from a GPX | Accepted |
| [0112](0112-the-same-on-mac-windows-and-linux.md) | The same on a Mac, Windows and Linux | Accepted |
| [0113](0113-a-races-details-and-routes.md) | A race's details and routes | Accepted |
| [0114](0114-a-later-plan-starts-where-the-last-leads.md) | A later plan starts where the one before it leads | Accepted |
| [0115](0115-heart-rate-second-by-second.md) | Heart rate scores a session second by second | Accepted |
| [0116](0116-alcohol-explains-and-never-scores.md) | Alcohol explains the recovery numbers and never scores | Accepted |
| [0117](0117-on-the-day-it-happened.md) | An activity belongs to the day it happened | Accepted |
