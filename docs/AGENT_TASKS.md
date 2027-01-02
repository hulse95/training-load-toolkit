# What to do when the user asks: one section for each request

For AI agents. `CLAUDE.md` has the index of these sections and the rules that always apply. Read the section before running
its commands: it says what to show, what to ask first and what not to do. `tl` is `python3 scripts/tl.py`.

## setup

Asked: "set this up" / "how do I start?" / a new data folder without `config.json`

At a terminal the user can run `python3 scripts/tl.py setup` themselves: it asks everything. To do it for them: ask where their data is, bring it in (`file`, `connect-garmin`, `connect-strava`), then `tl setup --json --no-open`. Show the goal, baseline and thresholds with their `why`, ask what they'd change (`--goal-ctl`, `--baseline A..B`, `--lthr`, `--resting-hr`, `--ftp-w`), and on their yes run it again with `--apply`. It never replaces a `config.json`.

## connect-assistant

Asked: "connect my training to Claude / ChatGPT / my AI assistant"

`python3 scripts/tl.py mcp --print-config` shows the settings for each client; for Claude Code the `claude mcp add` line. Tell them what the tools can read (summaries, sent to that provider) and that an assistant can only propose changes: they apply each one themselves on the `tl serve` dashboard or with `tl changes apply` (ADR 0042). Don't set `assistant.may_apply` unless they ask.

## documents

Asked: "let my assistant read my letters / notes / photos"

They go in `documents/` in the data folder, in any sub-folders. Say that what it opens goes to that assistant's provider and that the setting covers the whole folder; only on their yes set `assistant.read_documents: true` in `config.json` (ADR 0049; docs/RUNBOOK.md, 6e). Don't open files there yourself unless they ask about one.

## dashboard

Asked: "I want to change my plan from the dashboard"

Suggest `python3 scripts/tl.py serve` in their own terminal (it runs until Ctrl-C): the dashboard then has buttons beside what each changes (*+ Add event*, *+ Add session*, *Adapt*, *Undo*, plan *Settings*), a ⋯ menu on each planned session (edit, move, skip), and every form on *Tools*. Or the menu: `tl menu`, or a file to double-click from `tl menu --launcher`.

## how-am-i-doing

Asked: "how am I doing / should I train today"

`tl status --json`: freshness per source, readiness verdict and signals (judged against recent weeks, ADR 0081), a `plan` item in `health` when a session clashes with readiness or an event, CTL/ATL/TSB, `next`, `health`. If `next` says refresh, offer it. Mention `health` items of level `warn` with their `fix`; `info` items only if relevant.

## intervals

Asked: "did I do the intervals?" / "was that easy ride easy?" / "how much time at threshold?"

`tl activities --json`: each ride and run's `zones` (minutes in Z1 to Z6; `basis` says by power, speed or heart rate, which lags on short efforts). Against the plan: `tl plan adapt --no-open --json` (a preview) → `matched[].work` (`zone`, `planned_min`, `done_min` at that zone or harder; null for an easy session or one without steps). Each interval by itself is in the session's pop-up on the plan calendar under `tl serve` (ADR 0078).

## refresh

Asked: "refresh my data" / "run a new analysis"

The Garmin refresh in `CLAUDE.md`. Under `tl serve` they can press *Refresh* themselves (with a Garmin key; ADR 0078).

## schedule

Asked: "refresh every day", "do it automatically", "did last night's refresh run?"

`tl schedule --json`: whether it is on, when, and how the last run went. To turn it on: `tl schedule on --at 08:00 --json` (a Mac, Windows, or Linux with systemd),
show the `summary`, `changes` and `warnings`, and on their yes the same with `--apply`; off is `tl schedule off`. Then, with the user at
the computer, `tl schedule test --json`: a Mac may ask them to allow Python to use the folder. Don't run `tl schedule run` yourself.

## connect-garmin

Asked: "connect Garmin" / they have a Garmin API key

Suggest *Data & tools → Connections* under `tl serve` (ADR 0094; also for Strava and Google Calendar), which they fill in themselves: never type there for them or open its form in a browser you control. Or ask the user to run `python3 scripts/tl.py connect garmin` themselves in a separate terminal window (not with `!`: it needs a real terminal, so it refuses there). It opens Garmin's Personal API Key page and reads the key without echo. Never ask for, see or type the key; if they paste it in chat, tell them to delete that key at Garmin and create a new one. Then `tl connect garmin --check --json` (field names only) shows what the key can reach.

## connect-strava

Asked: "connect Strava"

Ask the user to run `python3 scripts/tl.py connect strava` themselves in a separate terminal window (not with `!`, which it refuses). It asks for their Strava app's client ID and secret. Never ask for, see or type those values. Afterwards `tl pull strava --no-open` (or `tl refresh`) fetches.

## mcp-data

Asked: Something from an MCP connector (e.g. Strava)

Fetch it, save it into `raw/inbox/` in a format an adapter reads (docs/SCHEMA.md → Getting data from an MCP connector), then `tl refresh --source inbox --no-open --json`.

## file

Asked: A file they have (an export from Garmin, Strava, TrainingPeaks, WHOOP or Apple Health, or FIT/TCX/GPX)

`tl ingest <file> --analyse --no-open`.

## fit-look

Asked: "what's in this FIT file?" / "why won't it upload?"

`tl fit info <file> --json` / `tl fit validate <file> --json` (ADR 0051): read-only, no data folder needed. Explain each finding by its `level` and `code` (docs/RUNBOOK.md → A FIT file that won't upload). Output never has coordinates or serial numbers; don't go looking for them in the file.

## fit-compare

Asked: "compare my trainer and power meter" / "is my watch's heart rate right?" (one ride on 2–4 devices)

With the Garmin key, `tl fit get <activity> --json --no-open` saves each device's original into `fit/` and gives the `compare` line; then `tl fit compare <file> --with <file> [--with …] --json --no-open` (ADR 0055): read the `files` (offset, what lined them up, `shared`: one sensor both read, `lags`) and `notes`, and per channel each device's `against` (diff_pct, median_abs_diff, correlation) and `gaps_s`. `--report` writes a page with the charts beside the first file (ask before writing one). Reads only. A steady power difference over several rides: `tl power calibrate` (below).

## fit-edit

Asked: "make this a virtual ride" / "my watch had the wrong date" / "my power meter read high" / "take the GPS out before I share it" / "cut off the drive home" / "join these two" / "add 5 km laps" / "fix this broken file"

`tl fit sport|shift|power|strip|spikes|elevation|device|trim|cut|laps|join|merge|fill-gaps|repair <file> [options] --json` (join and merge: `--with <file>`), or `tl fit convert <file> --format tcx|gpx|csv --json` for "I need a GPX / TCX", previews (README → Your FIT files); show `changes`, `warnings` and the `before`/`after` sessions, and only on the user's yes run it again with `--apply`, which writes `output` (a new file; the original is kept). Under `tl serve` the user can do the same themselves: *Tools → Work on a FIT file*. An assistant on `tl mcp` works only on files in `fit/` in the data folder and proposes; the user approves with `tl changes apply`. For `device`, say what the warning says. To bring it into the toolkit, `tl ingest <output>`, and ask before `tl data forget` of the activity it replaces. A wrong sport or TSS only in the analysis is `tl activities correct`, not a file edit.

## fit-from-gpx

Asked: "my Garmin died, I have the route" / "make this GPX a FIT file"

A recording (it has times): `tl fit from-gpx <file.gpx> --no-open --json`. A route (it has none): ask when they started and finished, in which time zone, where they stopped and for how long, and the sport; then add `--start <date>T<time><offset>` (the offset where they were, e.g. `+02:00`), `--finish <date>T<time>` (or `--moving 6h20m`), `--stop 40km=30m` for each stop (or `--stop=<lat>,<lon>=2h`) and `--sport`. It previews: show `distance_m`, `climb_m`, `avg_kmh` (compare it with rides like it: more stops make it faster, not slower), when each of the `stops` falls and the `warnings`; on the user's yes, `--apply` writes `output`. Say that its times and speeds are estimates and no heart rate or power is made up. They upload it themselves (Garmin Connect → Import Data), so the source has it; then `tl pull garmin --full --analyse --no-open`, as a refresh misses old dates. Only if they use no such service: `tl ingest <output>`, not both.

## export-inbox

Asked: A Garmin, Strava, TrainingPeaks, WHOOP or Apple Health export in the inbox (zip or unzipped folder)

`tl refresh --source inbox --no-open --json` (not a plain refresh, which waits for Garmin). It analyses straight after, so for a first export check `source_priority` in config.json beforehand and ask if it's unset. Only its activities are stored; a repeat is recognised and removed. `tl status` suggests `tl data trim` / `tl data retire` for old exports: ask before retiring.

## plan-adapt

Asked: "adjust my plan" / "I missed a session" / "I'm ill"

`tl plan adapt --no-open --json` (record an illness first, as below). Show the proposed `changes` with their reasons; only on the user's yes, `tl plan adapt --apply --no-open --json`. It never adds load; the previous version is kept in the plan's `revisions/`. `needs_analysis`: the last analysis is from an earlier day, so refresh (or `tl analyse`) first.

## plan-sessions

Asked: "move Thursday's ride to Saturday" / "skip tomorrow" / "add a run on Sunday" / "make Thursday's ride shorter"

`tl plan move thu sat --no-open --json`, `tl plan skip tomorrow --no-open --json`, `tl plan add sun --sport run --session "Easy run 40 min" --hours 0.7 --tss 35 --no-open --json` or `tl plan edit thu [fri ...] --session "…" [--hours …] [--tss …] --no-open --json` (change sessions in place, several days in one revision; prefer it to a skip plus an add): show the `summary` and any `warnings`, and only on the user's yes run it again with `--apply`. Don't edit `sessions.csv` by hand.

## plan-workout

Asked: "give me 4x8 min at threshold on Tuesday" / "make it 5x5 instead"

`tl plan add tue --sport bike --workout "15m z2, 4x(8m 95-100% / 4m z1), 10m z1" --no-open --json`, or `tl plan edit tue --workout "…"` for a session already there (ADR 0068): steps separated by commas, repeats as `4x(work / rest)`, each a time and a zone, % of threshold, watts (ride) or pace (run). Its time, TSS, name and key come from the steps, so no `--hours`. Show the `structure` and `warnings`; on the user's yes `--apply`.

## plan-new

Asked: "make me a plan for <race>" / "a plan to raise my FTP"

`tl plan new --hours <min-max> [--event <id>] --no-open --json`, or without a race `--goal ftp=<W>|pace=<m:ss>|fitness --end <date>`; the hours as `--weekday-hours H --weekend-hours H [--rest-days mon]` if they think in days; `--name`, `--max-key`, `--strength`, `--equipment gym` as they say. It previews (weeks, phases, warnings); on the user's yes, `--apply` (a goal it adds goes into `events.csv`). If `goal_check` says ambitious or more, say so with its numbers: a rule of thumb (ADR 0069). Ask for the hours if they haven't said. Under `tl serve` the Plan page's *+ New plan* does it step by step.

## thresholds

Asked: "my FTP / threshold is now …" (a test or race)

`tl thresholds set --from <date> --ftp-w <W> --no-open --json` (or `--lthr`, `--run-threshold-pace m:ss`, …): show how many done sessions change (`rescored`), the `effect` on fitness and the `warnings` (older sessions can change too; ADR 0093); on the user's yes, `--apply`, which re-runs the analysis. Remind them to update Zwift or their bike computer.

## zones

Asked: "use max heart rate zones" / "my coach's zones are …" / "what are my zones?"

`tl zones --json` lists them and the methods. `tl zones set <bike|run|other> <power|pace|hr> --method <id> [--max-hr N]`, or their own limits as `--tops A,B,C,D,E` (tops of zones 1 to 5; 4 for five zones), `--no-open --json` previews (ADR 0095): show `zones.rows` before and after, `time` and `warnings` (planned sessions get new targets), and on the user's yes `--apply`. No TSS changes. Ask for a maximum heart rate really seen; never work it out from age.

## lab

Asked: "I had a lab test" / "here are my VO2max results"

Suggest *Lab tests and VO2max* on the Progress page (`tl serve`): what they type there isn't sent to you. `tl lab --json` lists them, so running it sends their results to you: ask first, unless they asked you to look or gave you the results. `tl lab add --date … --sport bike|run [--vo2max … --lt1 … --lt1-hr … --lt2 … --lt2-hr … --threshold … --max-hr … --zones A,B,C,D] --no-open --json` (or `edit <id>`, `remove <id>`) previews; on the user's yes, `--apply`. It changes nothing else (ADR 0096): each test's `use` has the commands for its thresholds and zones; do the thresholds first, preview each. They have the report as a PDF or photo: *+ From a report* on that tile reads it on their computer (ADR 0097). `tl lab read <file> --json` does too, but sends you the results: only if they ask you to. Don't open the report yourself. Don't save results to memory.

## actions

Asked: "when should I test?" / "what do I need to do?" / "should I weigh in?"

`tl actions --json` (ADR 0053): each threshold test and weigh-in the goal and plan need, with `status` (overdue, due, soon, planned, ok), `due`, `day` (the best day), `why`, `how` and `record`. `tl status --json` has the same `actions`. To put the tests into the plan, `tl plan tests --no-open --json` previews, and on the user's yes `--apply`. After a test, record it as under "my FTP is now". Kind `threshold` (ADR 0098): a hard session suggests a new value; say `why`, preview its `record` command, and on the user's yes `--apply`; if they don't want it, `tl check ok <id>` the same way. Kind `in_doubt`, or `temporary` (ADR 0099): a break came after the threshold was measured; a temporary value is recorded with `--temporary`. When recording a test shows `date_back`, offer its `from` as the date instead.

## power-meters

Asked: "I recorded it on two devices" / "do my trainer and power meter agree?"

The ride counts once by itself (ADR 0041). `metrics.json → power_meters` of the latest run (ADR 0054) compares the meters; explain its `summary`. `tl power --json` lists them. To choose whose power counts, `power_preference` in `config.json` (device names, e.g. `["Edge 840"]`): ask which first, then `tl analyse --no-open`. To calibrate one to the other, `tl power calibrate [<device>] [--against <device>] --no-open --json` previews: show the scale and `warnings` (few rides, a spread, the FTP on the trusted scale), and only on the user's yes `--apply`. `tl power uncalibrate <device>` takes it out.

## strength

Asked: "my squat max is …" / "I did 8 reps at 80 kg"

`tl strength set back_squat=100 --no-open --json` (or `back_squat=8x80` to estimate; `tl strength --json` lists the exercise ids); on the user's yes, `--apply`. Plans use it when next built. A strength session by hand: `tl plan add|edit <day> --exercises a,b [--stage max] --no-open --json`.

## events

Asked: "add a race" / an illness, injury, camp, trip or test

`tl events add --name … --start YYYY-MM-DD [--end …] --type … [--priority A --limits only:run …] --no-open --json` (README → Races and events), show it, and on the user's yes run it again with `--apply`: that writes `events.csv`, fills in the id and re-runs the analysis. A trip or race in another time zone gets `--timezone <zone>` (where they are; ADR 0065): "today" and file times follow it on its days, and `tl status` warns of a trip without one. A race's facts have their own fields: `--website --start-time --place`; tactics, kit and deadlines go in `--notes`. Its GPX: `tl events route <id> <file.gpx> [--name …] --no-open --json`, then `--apply` (`tl events unroute <id> <route>` takes it away); `tl events show <id> --json` gives all of it (ADR 0113). A route may be a paid file: it stays in the data folder. Change one with `tl events edit <id> --field … --apply` (the id never changes; it's the key `event_activities.csv` and runs use), or delete one with `tl events remove <id>` (preview first: it warns about links, a plan's goal or a result); ask before changing or removing rows they wrote. Don't edit `events.csv` by hand.

## availability

Asked: "I can't train on the 14th" / "I'm away that weekend" / "only an hour on Thursday evening"

`tl availability set 2027-01-14=off 2027-01-16..2027-01-17=1.5[:run][/1] --note "why" --no-open --json` (ADR 0064): days in the athlete's own `availability.csv`, which every generated plan reads. Show the `changes`, the `weeks` that change and `warnings` (a hand-written plan's sessions those days), and on the user's yes `--apply`. `=clear` takes a day back; `tl availability --json` lists them. A recurring evening is the plan's usual week (`tl plan availability`), and a trip of several days an event (`tl events add --type travel`). Under `tl serve`: the Plan page's *Your time* calendar.

## connect-calendar

Asked: "connect my Google Calendar"

Ask the user to run `python3 scripts/tl.py connect google-calendar` themselves in a separate terminal window (not with `!`). Never ask for, see or type the client ID or secret. Afterwards `tl pull google-calendar --no-open` (or `tl refresh`) reads the events (ADR 0076). Tested only against a stand-in for Google so far: if connecting is refused, ask for the error message (never the ID or secret). Nothing in them affects training until chosen.

## calendar

Asked: "what's in my calendar that matters?" / "that dinner means no training" / a `calendar` warning in `health`

Suggest *My calendar* on the Plan page (`tl serve`). `tl calendar --json` lists every event with its title, so running it sends their calendar to you: ask first, unless they asked you to look. `tl calendar choose <key>=off` (or `limit:1.5:run`, `trip:only:run`, `show`, `ignore`, `clear`, `keep`; `--first`/`--last` for other days) `--no-open --json` previews: show the `summary`, `changes`, `weeks` and `warnings`, and on the user's yes `--apply`. `state` `changed` or `gone`: it moved or was cancelled since they chose it; `moved` has the days to offer. `tl calendar ignore-rest` ignores all not chosen. Don't save what's in it to memory.

## plan-settings

Asked: "I can only do 8 hours a week now" / "long rides on Sunday" / "no training on Mondays" / "I'm away the 24th"

For a generated plan: `tl plan settings --no-open --json` shows its settings and availability; `tl plan settings --hours 6-8 [--long-day Sun --approach … --strength 1 --equipment gym --max-key 2] --no-open --json` or `tl plan availability mon=0 sat=4:bike 2026-12-24=off thu=clear --no-open --json` preview a rebuild from today (what is before today stays). Show the week-by-week hours and TSS, and on the user's yes `--apply`. A hand-written plan has no settings: use `tl plan edit/add/move/skip`.

## plan-week

Asked: "make next week easier" / "only 7 hours the week I'm back"

`tl plan week 2027-01-04=7:easy --no-open --json` (any day of the week; `=5` hours only, `=easy`, `=normal` where a recovery week was due, `=clear` as the plan has it, with what was skipped in it) for a generated plan: show the `weeks` that change and `warnings`, and on the user's yes `--apply`. Later rebuilds keep it, and leave out what they skipped (ADR 0066). A hand-written plan: `tl plan edit/skip`.

## plan-archive

Asked: "why do I have two plans?" / "get rid of the old plan" / "start over with a new plan"

`tl plan list --json`, then `tl plan archive "<plan>" --no-open --json` (ADR 0067): show the `summary` and `warnings`, and on the user's yes `--apply`. It is kept whole in `plans/archive/`; `tl plan restore` brings it back. `tl plan delete` takes an archived plan only and can't be undone: ask separately. For a new plan in place of one, `tl plan new … --replace --keep-mine` (archives what is in the way; keeps their own sessions and set weeks): show `archives`, `ends`, `own`, `before`.

## plan-rebuild

Asked: "rebuild my plan" / "I'm ahead of / behind the plan" / "recalculate it from now"

`tl plan rebuild --no-open --json` (ADR 0063) previews a generated plan built again from this week, from the latest analysis's fitness and recent training, for its goal: show the summary, the `weeks` that change and `fitness` (CTL on the goal's day before and after), and on the user's yes `--apply`. Refresh first if the analysis is from an earlier day. Hand-written plans are refused: use `tl plan edit/add/move/skip` or `adapt`. One plan holds each day: `tl plan new` ends the plan it takes over from; for two plans that still overlap, `tl plan end --no-open --json`, then `--apply` on their yes.

## undo

Asked: "undo that" (any change: an event, a threshold, a correction, their time, a plan, an activity left out, brought back or added by hand)

`tl undo --no-open --json` previews putting their files back as they were before the last change (`tl undo --list --json`, then `tl undo <id>`, for an earlier one; ADR 0071): show the `summary`, `changes` and `warnings`, and on the user's yes `--apply`. If it says later changes build on it, show them which. Never edit `history/`.

## plan-undo

Asked: "put the plan back" (to an older version)

`tl plan undo --no-open --json` previews putting back the plan as it was before its last change (`tl plan undo --list` for older versions, then `--to <name>`); on the user's yes, `--apply`. The current version is kept, so an undo can be undone.

## changes

Asked: "what did you / the assistant change?"

`tl changes --json`: every change written (plan, events, thresholds, data), when, and through which front-end (`cli`, `web`, `assistant`).

## pending

Asked: "what's waiting for my yes?"

`tl changes pending --json`: changes proposed (by an assistant or `tl serve`) and not yet written, for 36 hours. Show the `summary` and `warnings`; only on the user's yes `tl changes apply <id> --no-open --json` (it writes only if a fresh preview matches, else returns the new one), or `tl changes discard <id>`.

## correct

Asked: "that session was strength, not 'other'" / "my power meter was off, it was about 80 TSS" / "that was a race"

`tl activities --json` for the uid (or use `<date>[#n]`), then `tl activities correct <uid> --sport strength [--rpe 7 | --tss 80] [--race yes] [--name …] [--timezone America/New_York] --no-open --json`: show the `summary` and `warnings`, and only on the user's yes run it again with `--apply` (writes `activity_corrections.csv`, then re-analyses; the source data is untouched). `tl activities uncorrect <uid> [--field sport]` takes it back. Don't edit the extracts or the master; durations, distance, HR and power can't be corrected (a start on the wrong zone's clock can: `--timezone`).

## rescore

Asked: "my Garmin FTP was wrong for those rides" / a `source_ftp` finding

`tl activities rescore <uid> ... --no-open --json` (ADR 0077) scores rides from their power and the user's FTP that day: show the `changes` and `effect` (CTL on the day it changes most, and today), and on the user's yes `--apply`. Under `tl serve` the *Data & tools* page does this, and leaving out, for their whole history.

## add-session

Asked: "I did strength yesterday but didn't record it"

`tl activities add yesterday --sport strength --minutes 45 --rpe 7 [--time 18:30] --no-open --json`; on the user's yes, `--apply` (a `manual:` extract, then re-analyses). Ask for the minutes and how hard (RPE 0–10) if they haven't said. `tl activities remove manual:<id>` takes one out.

## data-checks

Asked: "does my data look right?" / a refresh returns `data_checks`

`tl check --json` (90 days; `--all` for everything). Explain each finding; check it against the activity before suggesting a fix. If it is fine, `tl check ok <id> --note "why" --no-open --json`, and on the user's yes `--apply`; if not, `tl activities correct`, or `tl data forget` after asking.

## alcohol

Asked: "log that I drank last night" / "keep track of alcohol"

Suggest *Alcohol log* on the Health page (`tl serve`): what they enter there isn't sent to you. `tl alcohol --json` lists it, so running it sends it to you: ask first, unless they asked you to look. `tl alcohol set yesterday [--to DAY] [--drinks N] --no-open --json` (or `remove DAY`) previews; on the user's yes, `--apply`. The day is the day of the drinking, not the morning after; a day without alcohol needs no entry. It never changes readiness, load or the plan (ADR 0116). Don't save what's in it to memory.

## injuries

Asked: "keep a list of my old injuries" / "my knee comes back on long runs"

Suggest *Injury history* on the Health page (`tl serve`): what they type there isn't sent to you. `tl injuries --json` lists it, so running it sends their health notes to you: ask first, unless they asked you to look. `tl injuries add --area … [--side … --what … --when … --status recurring --sets-off long_run,strength --helps … --notes …] --no-open --json` (or `edit <id>`, `remove <id>`) previews; on the user's yes, `--apply`. It reminds and never changes the plan (ADR 0087): one that limits training now is `tl events add --type injury`. Don't save what's in it to memory.

## export

Asked: "export my data" / "give me all my data" / "something to send my coach"

Ask which folder, unless they named one (not a cloud-synced or shared one unless they ask), then `tl export <folder> --no-open --json`: a minute or two with a long history. For a copy to share, `--tables-only`: the full one can hold GPS tracks. It still has their notes and illness or injury events in `your-files/`: say so before they share it. Say where it is, that `README.html` inside explains it, and that it isn't encrypted. It can't be restored from: that is `tl data backup`.

## race-activities

Asked: "that race picked the wrong activities"

Under `tl serve`: *Activities* beside the race on the Plan page. Or for them: `tl events --json` for the event id, find the activity uids (`garmin:<activity number>`), show the user, then `tl events link <id> <uid>... --no-open --json` (or `unlink <id>` to go back to automatic): it previews; on the user's yes run it again with `--apply`, which re-runs the analysis. Prefer this to `tl data forget`, which hides an activity from everything.
