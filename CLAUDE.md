# Working on this project with Claude Code

A training-load toolkit: it pulls fitness data (Garmin, Strava, device files), keeps it as immutable extracts and a
derived master, and analyses it into dated runs and a dashboard. README.md explains it for people; this file is for
agents. The data folders hold the user's personal health data. They are in `data/` (git-ignored), with `events.csv`
and `config.json`, unless `TRAININGLOAD_ROOT` names another folder or they are still beside the code as before;
`tl` finds them by itself. Paths below such as `raw/inbox/` are in that folder.

## Running it: use `tl`

`python3 scripts/tl.py` (the user may have a `tl` alias; don't rely on it). As an agent, **always pass `--no-open`**
(no dashboard, browser tab or clipboard) and **prefer `--json`** where offered: one JSON object on stdout, progress on
stderr.

| The user asks | Do |
|---|---|
| "connect my training to Claude / ChatGPT / my AI assistant" | `python3 scripts/tl.py mcp --print-config` shows the settings for each client; for Claude Code the `claude mcp add` line. Tell them what the tools can read (summaries, sent to that provider) and that an assistant can only propose changes: they apply each one themselves on the `tl serve` dashboard or with `tl changes apply` (ADR 0042). Don't set `assistant.may_apply` unless they ask. |
| "let my assistant read my letters / notes / photos" | They go in `documents/` in the data folder, in any sub-folders. Say that what it opens goes to that assistant's provider and that the setting covers the whole folder; only on their yes set `assistant.read_documents: true` in `config.json` (ADR 0049; docs/RUNBOOK.md, 6e). Don't open files there yourself unless they ask about one. |
| "I want to change my plan from the dashboard" | Suggest `python3 scripts/tl.py serve` in their own terminal (it runs until Ctrl-C): the dashboard then has buttons beside what each changes (*+ Add event*, *+ Add session*, *Adapt*, *Undo*, plan *Settings*), a ⋯ menu on each planned session (edit, move, skip), and every form on *Tools*. Or the menu: `tl menu`, on a Mac a double-click with `tl menu --launcher`. |
| "how am I doing / should I train today" | `tl status --json`: freshness per source, readiness verdict and signals (judged against recent weeks, ADR 0081), a `plan` item in `health` when a session clashes with readiness or an event, CTL/ATL/TSB, `next`, `health`. If `next` says refresh, offer it. Mention `health` items of level `warn` with their `fix`; `info` items only if relevant. |
| "did I do the intervals?" / "was that easy ride easy?" / "how much time at threshold?" | `tl activities --json`: each ride and run's `zones` (minutes in Z1 to Z6; `basis` says by power, speed or heart rate, which lags on short efforts). Against the plan: `tl plan adapt --no-open --json` (a preview) → `matched[].work` (`zone`, `planned_min`, `done_min` at that zone or harder; null for an easy session or one without steps). Each interval by itself is in the session's pop-up on the plan calendar under `tl serve` (ADR 0078). |
| "refresh my data" / "run a new analysis" | The Garmin refresh below. Under `tl serve` they can press *Refresh* themselves (with a Garmin key; ADR 0078). |
| "connect Garmin" / they have a Garmin API key | Ask the user to run `python3 scripts/tl.py connect garmin` themselves in a separate terminal window (not with `!`: it needs a real terminal, so it refuses there). It opens Garmin's Personal API Key page and reads the key without echo. Never ask for, see or type the key; if they paste it in chat, tell them to delete that key at Garmin and create a new one. Then `tl connect garmin --check --json` (field names only) shows what the key can reach. |
| "connect Strava" | Ask the user to run `python3 scripts/tl.py connect strava` themselves in a separate terminal window (not with `!`, which it refuses). It asks for their Strava app's client ID and secret. Never ask for, see or type those values. Afterwards `tl pull strava --no-open` (or `tl refresh`) fetches. |
| Something from an MCP connector (e.g. Strava) | Fetch it, save it into `raw/inbox/` in a format an adapter reads (docs/SCHEMA.md → Getting data from an MCP connector), then `tl refresh --source inbox --no-open --json`. |
| A file they have (export zip, FIT/TCX/GPX) | `tl ingest <file> --analyse --no-open`. |
| "what's in this FIT file?" / "why won't it upload?" | `tl fit info <file> --json` / `tl fit validate <file> --json` (ADR 0051): read-only, no data folder needed. Explain each finding by its `level` and `code` (docs/RUNBOOK.md → A FIT file that won't upload). Output never has coordinates or serial numbers; don't go looking for them in the file. |
| "compare my trainer and power meter" / "is my watch's heart rate right?" (one ride on 2–4 devices) | With the Garmin key, `tl fit get <activity> --json --no-open` saves each device's original into `fit/` and gives the `compare` line; then `tl fit compare <file> --with <file> [--with …] --json --no-open` (ADR 0055): read the `files` (offset, what lined them up, `shared`: one sensor both read, `lags`) and `notes`, and per channel each device's `against` (diff_pct, median_abs_diff, correlation) and `gaps_s`. `--report` writes a page with the charts beside the first file (ask before writing one). Reads only. A steady power difference over several rides: `tl power calibrate` (below). |
| "make this a virtual ride" / "my watch had the wrong date" / "my power meter read high" / "take the GPS out before I share it" / "cut off the drive home" / "join these two" / "add 5 km laps" / "fix this broken file" | `tl fit sport|shift|power|strip|spikes|elevation|device|trim|cut|laps|join|merge|fill-gaps|repair <file> [options] --json` (join and merge: `--with <file>`), or `tl fit convert <file> --format tcx|gpx|csv --json` for "I need a GPX / TCX", previews (README → Your FIT files); show `changes`, `warnings` and the `before`/`after` sessions, and only on the user's yes run it again with `--apply`, which writes `output` (a new file; the original is kept). Under `tl serve` the user can do the same themselves: *Tools → Work on a FIT file*. An assistant on `tl mcp` works only on files in `fit/` in the data folder and proposes; the user approves with `tl changes apply`. For `device`, say what the warning says. To bring it into the toolkit, `tl ingest <output>`, and ask before `tl data forget` of the activity it replaces. A wrong sport or TSS only in the analysis is `tl activities correct`, not a file edit. |
| A Strava, WHOOP or Apple Health export in the inbox (zip or unzipped folder) | `tl refresh --source inbox --no-open --json` (not a plain refresh, which waits for Garmin). It analyses straight after, so for a first export check `source_priority` in config.json beforehand and ask if it's unset. Only its activities are stored; a repeat is recognised and removed. `tl status` suggests `tl data trim` / `tl data retire` for old exports: ask before retiring. |
| "adjust my plan" / "I missed a session" / "I'm ill" | `tl plan adapt --no-open --json` (record an illness first, as below). Show the proposed `changes` with their reasons; only on the user's yes, `tl plan adapt --apply --no-open --json`. It never adds load; the previous version is kept in the plan's `revisions/`. `needs_analysis`: the last analysis is from an earlier day, so refresh (or `tl analyse`) first. |
| "move Thursday's ride to Saturday" / "skip tomorrow" / "add a run on Sunday" / "make Thursday's ride shorter" | `tl plan move thu sat --no-open --json`, `tl plan skip tomorrow --no-open --json`, `tl plan add sun --sport run --session "Easy run 40 min" --hours 0.7 --tss 35 --no-open --json` or `tl plan edit thu [fri ...] --session "…" [--hours …] [--tss …] --no-open --json` (change sessions in place, several days in one revision; prefer it to a skip plus an add): show the `summary` and any `warnings`, and only on the user's yes run it again with `--apply`. Don't edit `sessions.csv` by hand. |
| "give me 4x8 min at threshold on Tuesday" / "make it 5x5 instead" | `tl plan add tue --sport bike --workout "15m z2, 4x(8m 95-100% / 4m z1), 10m z1" --no-open --json`, or `tl plan edit tue --workout "…"` for a session already there (ADR 0068): steps separated by commas, repeats as `4x(work / rest)`, each a time and a zone, % of threshold, watts (ride) or pace (run). Its time, TSS, name and key come from the steps, so no `--hours`. Show the `structure` and `warnings`; on the user's yes `--apply`. |
| "make me a plan for <race>" / "a plan to raise my FTP" | `tl plan new --hours <min-max> [--event <id>] --no-open --json`, or without a race `--goal ftp=<W>|pace=<m:ss>|fitness --end <date>`; the hours as `--weekday-hours H --weekend-hours H [--rest-days mon]` if they think in days; `--name`, `--max-key`, `--strength`, `--equipment gym` as they say. It previews (weeks, phases, warnings); on the user's yes, `--apply` (a goal it adds goes into `events.csv`). If `goal_check` says ambitious or more, say so with its numbers: a rule of thumb (ADR 0069). Ask for the hours if they haven't said. Under `tl serve` the Plan page's *+ New plan* does it step by step. |
| "my FTP / threshold is now …" (a test or race) | `tl thresholds set --from <date> --ftp-w <W> --no-open --json` (or `--lthr`, `--run-threshold-pace m:ss`, …); on the user's yes, `--apply`, which re-runs the analysis. Remind them to update Zwift or their bike computer. |
| "when should I test?" / "what do I need to do?" / "should I weigh in?" | `tl actions --json` (ADR 0053): each threshold test and weigh-in the goal and plan need, with `status` (overdue, due, soon, planned, ok), `due`, `day` (the best day), `why`, `how` and `record`. `tl status --json` has the same `actions`. To put the tests into the plan, `tl plan tests --no-open --json` previews, and on the user's yes `--apply`. After a test, record it as under "my FTP is now". |
| "I recorded it on two devices" / "do my trainer and power meter agree?" | The ride counts once by itself (ADR 0041). `metrics.json → power_meters` of the latest run (ADR 0054) compares the meters; explain its `summary`. `tl power --json` lists them. To choose whose power counts, `power_preference` in `config.json` (device names, e.g. `["Edge 840"]`): ask which first, then `tl analyse --no-open`. To calibrate one to the other, `tl power calibrate [<device>] [--against <device>] --no-open --json` previews: show the scale and `warnings` (few rides, a spread, the FTP on the trusted scale), and only on the user's yes `--apply`. `tl power uncalibrate <device>` takes it out. |
| "my squat max is …" / "I did 8 reps at 80 kg" | `tl strength set back_squat=100 --no-open --json` (or `back_squat=8x80` to estimate; `tl strength --json` lists the exercise ids); on the user's yes, `--apply`. Plans use it when next built. A strength session by hand: `tl plan add|edit <day> --exercises a,b [--stage max] --no-open --json`. |
| "add a race" / an illness, injury, camp, trip or test | `tl events add --name … --start YYYY-MM-DD [--end …] --type … [--priority A --limits only:run …] --no-open --json` (README → Races and events), show it, and on the user's yes run it again with `--apply`: that writes `events.csv`, fills in the id and re-runs the analysis. A trip in another time zone gets `--timezone <zone>` (where they are; ADR 0065): "today" and file times follow it on its days, and `tl status` warns of a trip without one. Change one with `tl events edit <id> --field … --apply` (the id never changes; it's the key `event_activities.csv` and runs use), or delete one with `tl events remove <id>` (preview first: it warns about links, a plan's goal or a result); ask before changing or removing rows they wrote. Don't edit `events.csv` by hand. |
| "I can't train on the 14th" / "I'm away that weekend" / "only an hour on Thursday evening" | `tl availability set 2027-01-14=off 2027-01-16..2027-01-17=1.5[:run][/1] --note "why" --no-open --json` (ADR 0064): days in the athlete's own `availability.csv`, which every generated plan reads. Show the `changes`, the `weeks` that change and `warnings` (a hand-written plan's sessions those days), and on the user's yes `--apply`. `=clear` takes a day back; `tl availability --json` lists them. A recurring evening is the plan's usual week (`tl plan availability`), and a trip of several days an event (`tl events add --type travel`). Under `tl serve`: the Plan page's *Your time* calendar. |
| "connect my Google Calendar" | Ask the user to run `python3 scripts/tl.py connect google-calendar` themselves in a separate terminal window (not with `!`). Never ask for, see or type the client ID or secret. Afterwards `tl pull google-calendar --no-open` (or `tl refresh`) reads the events (ADR 0076). Tested only against a stand-in for Google so far: if connecting is refused, ask for the error message (never the ID or secret). Nothing in them affects training until chosen. |
| "what's in my calendar that matters?" / "that dinner means no training" / a `calendar` warning in `health` | Suggest *My calendar* on the Plan page (`tl serve`). `tl calendar --json` lists every event with its title, so running it sends their calendar to you: ask first, unless they asked you to look. `tl calendar choose <key>=off` (or `limit:1.5:run`, `trip:only:run`, `show`, `ignore`, `clear`, `keep`; `--first`/`--last` for other days) `--no-open --json` previews: show the `summary`, `changes`, `weeks` and `warnings`, and on the user's yes `--apply`. `state` `changed` or `gone`: it moved or was cancelled since they chose it; `moved` has the days to offer. `tl calendar ignore-rest` ignores all not chosen. Don't save what's in it to memory. |
| "I can only do 8 hours a week now" / "long rides on Sunday" / "no training on Mondays" / "I'm away the 24th" | For a generated plan: `tl plan settings --no-open --json` shows its settings and availability; `tl plan settings --hours 6-8 [--long-day Sun --approach … --strength 1 --equipment gym --max-key 2] --no-open --json` or `tl plan availability mon=0 sat=4:bike 2026-12-24=off thu=clear --no-open --json` preview a rebuild from today (what is before today stays). Show the week-by-week hours and TSS, and on the user's yes `--apply`. A hand-written plan has no settings: use `tl plan edit/add/move/skip`. |
| "make next week easier" / "only 7 hours the week I'm back" | `tl plan week 2027-01-04=7:easy --no-open --json` (any day of the week; `=5` hours only, `=easy`, `=normal` where a recovery week was due, `=clear` as the plan has it, with what was skipped in it) for a generated plan: show the `weeks` that change and `warnings`, and on the user's yes `--apply`. Later rebuilds keep it, and leave out what they skipped (ADR 0066). A hand-written plan: `tl plan edit/skip`. |
| "why do I have two plans?" / "get rid of the old plan" / "start over with a new plan" | `tl plan list --json`, then `tl plan archive "<plan>" --no-open --json` (ADR 0067): show the `summary` and `warnings`, and on the user's yes `--apply`. It is kept whole in `plans/archive/`; `tl plan restore` brings it back. `tl plan delete` takes an archived plan only and can't be undone: ask separately. For a new plan in place of one, `tl plan new … --replace --keep-mine` (archives what is in the way; keeps their own sessions and set weeks): show `archives`, `ends`, `own`, `before`. |
| "rebuild my plan" / "I'm ahead of / behind the plan" / "recalculate it from now" | `tl plan rebuild --no-open --json` (ADR 0063) previews a generated plan built again from this week, from the latest analysis's fitness and recent training, for its goal: show the summary, the `weeks` that change and `fitness` (CTL on the goal's day before and after), and on the user's yes `--apply`. Refresh first if the analysis is from an earlier day. Hand-written plans are refused: use `tl plan edit/add/move/skip` or `adapt`. One plan holds each day: `tl plan new` ends the plan it takes over from; for two plans that still overlap, `tl plan end --no-open --json`, then `--apply` on their yes. |
| "undo that" (any change: an event, a threshold, a correction, their time, a plan, an activity left out, brought back or added by hand) | `tl undo --no-open --json` previews putting their files back as they were before the last change (`tl undo --list --json`, then `tl undo <id>`, for an earlier one; ADR 0071): show the `summary`, `changes` and `warnings`, and on the user's yes `--apply`. If it says later changes build on it, show them which. Never edit `history/`. |
| "put the plan back" (to an older version) | `tl plan undo --no-open --json` previews putting back the plan as it was before its last change (`tl plan undo --list` for older versions, then `--to <name>`); on the user's yes, `--apply`. The current version is kept, so an undo can be undone. |
| "what did you / the assistant change?" | `tl changes --json`: every change written (plan, events, thresholds, data), when, and through which front-end (`cli`, `web`, `assistant`). |
| "what's waiting for my yes?" | `tl changes pending --json`: changes proposed (by an assistant or `tl serve`) and not yet written, for 36 hours. Show the `summary` and `warnings`; only on the user's yes `tl changes apply <id> --no-open --json` (it writes only if a fresh preview matches, else returns the new one), or `tl changes discard <id>`. |
| "that session was strength, not 'other'" / "my power meter was off, it was about 80 TSS" / "that was a race" | `tl activities --json` for the uid (or use `<date>[#n]`), then `tl activities correct <uid> --sport strength [--rpe 7 | --tss 80] [--race yes] [--name …] [--timezone America/New_York] --no-open --json`: show the `summary` and `warnings`, and only on the user's yes run it again with `--apply` (writes `activity_corrections.csv`, then re-analyses; the source data is untouched). `tl activities uncorrect <uid> [--field sport]` takes it back. Don't edit the extracts or the master; durations, distance, HR and power can't be corrected (a start on the wrong zone's clock can: `--timezone`). |
| "my Garmin FTP was wrong for those rides" / a `source_ftp` finding | `tl activities rescore <uid> ... --no-open --json` (ADR 0077) scores rides from their power and the user's FTP that day: show the `changes` and `effect` (CTL on the day it changes most, and today), and on the user's yes `--apply`. Under `tl serve` the *Data & tools* page does this, and leaving out, for their whole history. |
| "I did strength yesterday but didn't record it" | `tl activities add yesterday --sport strength --minutes 45 --rpe 7 [--time 18:30] --no-open --json`; on the user's yes, `--apply` (a `manual:` extract, then re-analyses). Ask for the minutes and how hard (RPE 0–10) if they haven't said. `tl activities remove manual:<id>` takes one out. |
| "does my data look right?" / a refresh returns `data_checks` | `tl check --json` (90 days; `--all` for everything). Explain each finding; check it against the activity before suggesting a fix. If it is fine, `tl check ok <id> --note "why" --no-open --json`, and on the user's yes `--apply`; if not, `tl activities correct`, or `tl data forget` after asking. |
| "export my data" / "give me all my data" / "something to send my coach" | Ask which folder, unless they named one (not a cloud-synced or shared one unless they ask), then `tl export <folder> --no-open --json`: a minute or two with a long history. For a copy to share, `--tables-only`: the full one can hold GPS tracks. It still has their notes and illness or injury events in `your-files/`: say so before they share it. Say where it is, that `README.html` inside explains it, and that it isn't encrypted. It can't be restored from: that is `tl data backup`. |
| "that race picked the wrong activities" | `tl events --json` for the event id, find the activity uids (`garmin:<activity number>`), show the user, then `tl events link <id> <uid>... --no-open --json` (or `unlink <id>` to go back to automatic): it previews; on the user's yes run it again with `--apply`, which re-runs the analysis. Prefer this to `tl data forget`, which hides an activity from everything. |

### Garmin refresh

**With a Garmin API key connected** (`tl sources` shows garmin as `api`), `tl refresh --no-open --json` pulls Garmin
itself: run it in the foreground (or background for a long first pull) and report, as in step 4. No browser. If it
says the key was refused or `tl status` warns it expires soon, ask the user to create a new key and run
`python3 scripts/tl.py connect garmin` in their own terminal window. A note `response not recognised` means a parser needs fixing: run
`tl connect garmin --check --json` and compare (RUNBOOK → API endpoints).

**Without a key**, the browser pull:

1. Start `python3 scripts/tl.py refresh --no-open --json` **in the background**. It ingests the inbox, then waits
   (up to 15 min) for `garmin_bundle_*.json` in `~/Downloads`.
2. `python3 scripts/tl.py pull garmin --print-script` gives the pull script with the dates filled in.
3. In the browser (Claude in Chrome): use a tab on `https://connect.garmin.com/` where the user is signed in (a
   `meta[name="csrf-token"]` is present). If they aren't, ask them to sign in; never enter credentials. Run the script
   with the JavaScript tool, then poll `window.__garminPull` until `status` is `done` (or `error`).
4. Wait for the background `tl` to exit and read its JSON: `ok`, what each connector ingested (`left_in_place`: files it couldn't read, and why), `today` (readiness and
   numbers). Report those. If `ok` is false, say which connector failed and why.

`tl refresh` re-runs the analysis only if something new arrived or today isn't analysed yet; to force a new run, use
`tl analyse --no-open`. Quarterly or after editing old activities in Garmin: `tl pull garmin --full`.

API connectors fetch history's per-second samples in tranches (ADR 0021). If `tl status` says history is still being
fetched, offer `tl pull <key> --backfill --no-open` and run it **in the background** (it can take an hour or more,
waiting out rate limits); it keeps every finished tranche if stopped.

## Rules

- **Personal data never leaves the machine and is never committed.** `.gitignore` is a whitelist (only the toolkit
  is tracked); don't widen it for data. Don't put the user's numbers in screenshots, issues, commits or public files.
  Test with scratch copies or the synthetic data in `tests/`.
- **Invent every example.** A date, time, weight, power, pace, place, event or activity number in a test, document,
  comment, changelog entry or commit message is made up, never copied from the user's data or from this conversation,
  not even when a fix came from a real case. `tools/check_private.py` runs before each commit and push (`git config
  core.hooksPath` should say `tools/hooks`; if not, run it with `--install`). It finds exact values only. On a match, change
  the value; use `--no-verify` only if the user agrees it is a coincidence.
- Everything the toolkit writes is readable by the user only. If `tl status` warns the project folder is open to
  other accounts, offer `tl data private`. A `--json` error has a `code` (`not_found`, `busy`, `needs_connect`,
  `rate_limited`, ...): act on it (a result with `follow_up_error` is saved, only the analysis after it failed: run `tl analyse`, never the
  change again; wait and retry on `busy` or `rate_limited`; ask the user to run `tl connect` on
  `needs_connect`; on `needs_approval` show the change and let the user apply it).
- If `tl status` says the data folder needs a format change, ask before `tl data migrate`, and suggest
  `tl data backup <folder>` first.
- **Never store credentials** (no passwords, tokens or cookies on disk or in config). Future API connectors use the
  OS keychain (docs/SCHEMA.md → Adding a connector).
- **Don't edit `raw/extracts/`** or the manifest by hand; extracts are immutable. Use `tl data`.
- **Ask before `tl prune --delete`** (show the `tl prune` list first) and before writing a backup anywhere but a
  folder the user named; never to a cloud-synced or shared folder unless they ask for it.
- **Ask before `tl data retire` or `tl data forget`.** They're reversible, but they change what the analysis counts.
  Show the user what `tl data deleted` (or the activity) is first.
- If `tl` says the manifest is missing, damaged or has lost extracts, run `tl data recover`, show what it says, and on the user's yes `tl data recover --apply` (ADR 0070). Never write a manifest by hand.
- If `tl` says the master is an old schema or **out of step with the manifest**, run `tl data rebuild` (derived
  data only; nothing is lost). If it says the data folder is **busy**, another `tl` is running: wait, don't delete `.lock`.
- **Commit, push or release only when the user asks.**

## Changing the code

- Layers: `docs/ARCHITECTURE.md`. Connectors fetch (`trainingload/connectors/`), adapters convert
  (`trainingload/sources/`), the CLI is the only layer that prints. Decisions: `docs/adr/`.
- Before finishing a change, run both checks (CI runs them on Python 3.11 and 3.15):
  ```bash
  python3 tools/check_architecture.py
  python3 -m unittest discover -s tests -t .
  ```
  CI also runs ruff, mypy, bandit, pip-audit and a gitleaks scan of the history (README → Development). If you have
  them (`pip install --group dev` in a scratch virtual environment), run them too; settings are in
  `pyproject.toml`. Fix findings rather than widening the ignores; a `# nosec` or `# noqa` needs its reason (the
  architecture check enforces it). CI also measures test coverage and fails below the floor in `pyproject.toml`.
- **Pair a fix with a test that fails without it.** Check it: undo the fix (or plant the bug), watch the test fail,
  then restore.
- Golden outputs (`tests/golden/`): if an intended change alters them, regenerate with `UPDATE_GOLDEN=1` and review
  the diff.
- When analysis output changes, bump `ANALYSIS_VERSION` (`trainingload/analysis/report.py`); for the dashboard,
  `DASHBOARD_VERSION` (`trainingload/dashboard/build.py`). Add a CHANGELOG entry under `[Unreleased]`.
- Keep README/RUNBOOK/SCHEMA in step with behaviour changes.
