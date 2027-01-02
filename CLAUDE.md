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

**Before acting on a request below, read its section** in `docs/AGENT_TASKS.md` (`sed -n '/^## events$/,/^## /p' docs/AGENT_TASKS.md`):
the exact options, what to show, and what to ask first. What holds for all of them:

- **A change is previewed, then applied.** Run it with `--no-open --json`, show the `summary`, `changes` and `warnings`,
  and only on the user's yes run it again with `--apply`. Don't edit `sessions.csv`, `events.csv` or `history/` by hand.
- **Never ask for, see or type a key, client ID or secret.** The user connects a service themselves, under *Data & tools →
  Connections* in `tl serve` or with `tl connect <service>` in a separate terminal window (not with `!`).
- **Private: ask before you look**, unless they asked you to: `tl calendar`, `tl injuries`, `tl alcohol`, `tl lab` and
  files in `documents/` send what they hold to you. Don't save any of it to memory.
- Don't set `assistant.may_apply` or `assistant.read_documents` in `config.json` unless they ask or say yes.

| The user asks about | Section | Starts with |
|---|---|---|
| Start out, set it up | `setup` | `tl setup --json` |
| Connect an AI assistant | `connect-assistant` | `tl mcp --print-config` |
| Letters, notes, photos for an assistant | `documents` | `documents/`; a setting |
| Change things on the dashboard | `dashboard` | `tl serve` |
| How am I doing, should I train today | `how-am-i-doing` | `tl status --json` |
| Did I do the intervals, was it easy, time in zones | `intervals` | `tl activities --json` |
| Refresh, a new analysis | `refresh` | Garmin refresh, below |
| Refresh every day by itself | `schedule` | `tl schedule` |
| Connect Garmin, a Garmin key | `connect-garmin` | the user does it |
| Connect Strava | `connect-strava` | the user does it |
| Data from an MCP connector | `mcp-data` | `raw/inbox/` |
| A file they have (export, FIT/TCX/GPX) | `file` | `tl ingest` |
| What's in a FIT file, why won't it upload | `fit-look` | `tl fit info`, `validate` |
| Compare devices on one ride | `fit-compare` | `tl fit get`, `compare` |
| Change, cut, join, repair or convert a FIT file | `fit-edit` | `tl fit <tool>`, `convert` |
| A ride the device lost, a GPX route or track as a FIT file | `fit-from-gpx` | `tl fit from-gpx` |
| A Garmin, Strava, TrainingPeaks, WHOOP or Apple Health export | `export-inbox` | `tl refresh --source inbox` |
| Adjust the plan, missed a session, ill | `plan-adapt` | `tl plan adapt` |
| Move, skip, add or edit a session | `plan-sessions` | `tl plan move`, `skip`, `add`, `edit` |
| A workout with intervals | `plan-workout` | `tl plan add`, `edit` with `--workout` |
| A plan for a race or goal | `plan-new` | `tl plan new` |
| A new FTP or threshold | `thresholds` | `tl thresholds set` |
| Training zones | `zones` | `tl zones` |
| A lab test, VO2max (private) | `lab` | `tl lab` |
| When to test or weigh in, a suggested threshold | `actions` | `tl actions --json` |
| Two devices or power meters that differ | `power-meters` | `tl power` |
| Strength maxes and sessions | `strength` | `tl strength` |
| A race, illness, injury, camp, trip or test | `events` | `tl events add`, `edit`, `remove` |
| Days they can't train | `availability` | `tl availability set` |
| Connect Google Calendar | `connect-calendar` | the user does it |
| What in the calendar matters (private) | `calendar` | `tl calendar` |
| Hours a week, long day, rest days | `plan-settings` | `tl plan settings`, `availability` |
| One week easier or shorter | `plan-week` | `tl plan week` |
| Two plans, an old plan, start over | `plan-archive` | `tl plan list`, `archive` |
| Rebuild the plan from now | `plan-rebuild` | `tl plan rebuild` |
| Undo a change | `undo` | `tl undo` |
| An older version of the plan | `plan-undo` | `tl plan undo` |
| What was changed, and by whom | `changes` | `tl changes --json` |
| What waits for their yes | `pending` | `tl changes pending --json` |
| A wrong sport, load, race flag or name | `correct` | `tl activities correct` |
| Rides scored on a wrong FTP | `rescore` | `tl activities rescore` |
| A session not recorded | `add-session` | `tl activities add` |
| Does the data look right, `data_checks` | `data-checks` | `tl check --json` |
| Alcohol, drinks (private) | `alcohol` | `tl alcohol` |
| Old or recurring injuries (private) | `injuries` | `tl injuries` |
| Export the data, something for a coach | `export` | `tl export` |
| A race with the wrong activities | `race-activities` | `tl events link` |

### Garmin refresh

**With a Garmin API key connected** (`tl sources` shows garmin as `api`), `tl refresh --no-open --json` pulls Garmin
itself: run it in the foreground (or background for a long first pull) and report, as in step 4. No browser. If it
says the key was refused or `tl status` warns it expires soon, ask the user to create a new key and run
`python3 scripts/tl.py connect garmin` in their own terminal window. A note `response not recognised` means a parser needs fixing: run
`tl connect garmin --check --json` and compare (RUNBOOK → API endpoints).

**Without a key**, the browser pull (if none of their data is from Garmin, `tl refresh` skips it: offer it only if they use Garmin):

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
