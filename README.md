# training-load-toolkit

Bring your own training data (Garmin Connect, Strava, Apple Health, WHOOP, FIT/TCX/GPX files or anything else), analyse it the way TrainingPeaks does, and view it all in one offline dashboard laid out like Whoop and TrainingPeaks.

It answers the questions an endurance athlete asks every week: *How fit am I, and is that going up? Am I recovered enough to train hard today? Will my plan get me to my goal in time?* Everything runs on your machine. Your data never leaves it, and git never sees it.

**Who it's for:** cyclists and other endurance athletes who want TrainingPeaks-style fitness tracking without a subscription, without handing their health data to another service, and with every number traceable to the data and method behind it. You need to be comfortable running a few commands in a terminal, or have an AI agent such as Claude Code run them for you.

## How it works

```
 your data          ingest                  analyse                   look
───────────    ───────────────────    ──────────────────────    ─────────────────
Garmin pull ─┐
Strava       ├─▶ read-only extracts ──▶ dated analysis run ───▶ dashboard.html
FIT/TCX/GPX  │   + one combined         (CSV, JSON,              (readiness, fitness,
other bundle ┘   master dataset          summary, provenance)     sleep, plan)
                                               ▲
                        your plan (CSV) ───────┘  projected fitness to your goal
```

1. **Ingest** files each download or file as an extract that is never changed, and merges it into a master dataset of activities, HRV, resting HR, sleep, weigh-ins and thresholds.
2. **Analyse** turns the master into a dated run folder: fitness, fatigue and form for every day, weekly volume, time in zones, power curve, efficiency, and recovery trends against a baseline period you choose.
3. **The dashboard** puts the latest run on one offline page, with a readiness verdict for today and your plan's projection.

Repeat the cycle whenever you want an update: weekly, or every morning before training.

## How you might use it

**A weekly check-in (about 5 minutes).** Run `tl refresh`: it pulls new data, analyses it and opens the dashboard. Start at the top: the readiness verdict says whether today is a day to train as planned, ease off, or recover, and the readiness signals underneath say why (HRV, resting HR, sleep, form). Then glance at the fitness chart to see whether the trend is going the way you want.

**Training towards a goal.** Set a goal fitness (CTL) in `config.json`, and a baseline window: a period you'd like to get back to or beat. Have a plan made for your goal (`tl plan new`, or *+ New plan* under `tl serve`), or write one week by week in a CSV (start from `examples/plan/`). The dashboard then draws your projected fitness to the goal, shows this week's sessions, and compares actual weekly hours with the plan. Use the **CTL what-if** calculator to test alternatives, e.g. *"four 75-TSS rides a week: when do I reach CTL 80?"*

**Coming back from a break, illness or injury.** Add the period to your events (`tl events add --type medical`, or `illness` or `injury`) so it's shaded on every chart. Set your baseline window to the period before it, so resting HR, HRV, sleep and efficiency are compared against your normal. Set conservative readiness rules: the verdict turns amber or red when recovery signals slip. Your clinician's advice always comes first.

**Several devices or apps.** Ingest Garmin, a Strava export and files from other devices side by side: drop files into the inbox folder and the next `tl refresh` picks them up. A ride recorded by more than one source is counted once, and `source_priority` decides which source wins. Each row in Recent activities links back to the activity on Garmin Connect or Strava.

**Looking back.** Every run is kept as a dated folder recording exactly which data, config and code produced it. `tl analyse --as-of 2026-06-30` reproduces how things looked on any past date, in a run and page of its own (your dashboard stays on the newest day). You can add your own commentary as a `.md` file in a run folder, for a training diary next to the numbers. On the fitness chart, drag across a period to zoom in, and use the navigator strip underneath to move through your whole history.

**Let an agent do it.** With Claude Code, just ask: *"refresh my training data"* or *"should I train hard today?"*. [`CLAUDE.md`](CLAUDE.md) tells it how: it runs `tl` with `--no-open` (nothing pops up on your screen) and `--json` (results it can read exactly), pulls Garmin (through the Personal API if you've connected a key, otherwise by running the pull script in your signed-in Garmin tab), and reports back. An agent using an MCP connector (e.g. Strava) saves what it fetched into the inbox, and `tl refresh` does the rest.

## Requirements

- Python 3.11 or newer (3.15 recommended). On a Mac there is nothing else to install. On Windows, run `python -m pip install -e .` in the project folder once (time zones and saved API keys need it); on Linux the same, only if you save API keys
- For Garmin pulls: a desktop browser with a developer console (Chrome, Edge, Firefox or Safari), and your Garmin Connect account
- A Mac, Windows or Linux (CI tests all three). On Windows type `python` where this says `python3`. Nothing else to set up: no database, server or sign-up

## Your first hour

1. **Run the setup.** From the project folder:
   ```bash
   python3 scripts/tl.py setup
   ```
   It asks where your training data is (Garmin, Strava, TrainingPeaks, WHOOP, Apple Health, or FIT, TCX and GPX files) and tells you how to get it from there. Then it suggests a goal fitness, a period to compare against and heart-rate thresholds from your own sessions, and opens your dashboard. If you have to wait for an export, run it again when the file arrives. To bring in more later, use *Import files* on the dashboard's *Data & tools* page.

2. **Make `tl` a command** (optional, so you can type `tl` instead of `python3 scripts/tl.py`). From the project folder:
   ```bash
   echo "alias tl='python3 \"$PWD/scripts/tl.py\"'" >> ~/.zshrc && source ~/.zshrc
   ```
   Or, if you use a virtual environment, `python3 -m pip install -e .` from the project folder installs the same command there. Keep the `-e`, so that it still finds your data.

   **Where your data is:** in `data/`, which git ignores: your settings, `events.csv`, `dashboard.html`, and the folders `raw`, `analysis` and `plans`. "The project folder" below means that folder. To keep it elsewhere, set `TRAININGLOAD_ROOT` to its path. If you started before `data/` existed, your files beside this README still work as they are; to switch, move them all into `data/`.
3. **Refresh.** `tl refresh` fetches what is new from what you connected and analyses it. With a Garmin or Strava connection it does so by itself (*Other sources*, below). From Garmin without a key, it opens Garmin Connect in your browser and copies a small script to your clipboard: sign in if needed, open the browser console, paste and press Enter. The console is Cmd-Opt-J (Mac) or Ctrl-Shift-J in Chrome and Edge, Cmd-Opt-K or Ctrl-Shift-K in Firefox, and Cmd-Opt-C in Safari once Settings → Advanced → "Show features for web developers" is on. The browser may ask you to type `allow pasting` first. The script uses your existing browser session; the toolkit never sees or stores your Garmin password.
4. **Look around.** `dashboard.html` in the project folder works offline and can be bookmarked; `tl status` summarises your data and today's numbers. The dashboard has six pages: *Today* (readiness, today's session, tests due, key numbers), *Plan* (your plan's phases, the calendar, races and events, your time, a what-if, every plan), *Progress* (fitness and form, weekly volume, time in zones, power), *Health* (HRV, resting heart rate, sleep, weight), *Activity log*, and *Data & tools* (every change and file tool in one place, what looks wrong in your data, your corrections, and where each kind of data lives).
5. **Optional, a training plan:** copy `examples/plan/` to `plans/<YYYY_MM_DD> plan`, edit `plan.json` (start date, sport, working thresholds such as FTP or threshold pace) and `sessions.csv` (your weeks), then run `tl plan "plans/<YYYY_MM_DD> plan"`. Or let the toolkit lay the plan out for your A race: copy `examples/plan-generate/` instead, set `weekly_hours` and an `approach`, and optionally say how long each day can be in `availability.csv`. `tl plan` then writes the sessions, each with its structure in your watts or pace and why it is there, the weekly targets behind them (hours, the long session and minutes in each zone), and every rule it applied. Pin a session you want to keep (`pinned` = 1 in `sessions.csv`) and build again. **From an AI assistant.** `tl mcp --print-config` prints what to add to Claude Desktop, Claude Code, VS Code, Cursor or another MCP client; the assistant can then read your readiness, plan, activities, fitness, events and thresholds, and propose changes (add a trip, move a session, record an FTP, adapt the plan, make a new plan). Nothing is written until you say yes to its preview, there or later in the terminal: `tl changes pending` lists what an assistant proposed, `tl changes apply <id>` writes one. `tl tools --format openai` (or `anthropic`) gives the same tools for any other model. What a tool returns goes to that assistant's provider, so connect only one you trust with your training data. It can also read your own files (medical letters, notes, photos) in `data/documents/`, if you turn that on: RUNBOOK, step 6e. And it can work on FIT files you put in `data/fit/`: say what each holds and propose an edit or a conversion, which, once you approve it, writes a new file beside the original there (README → Your FIT files).

**Every day by itself.** Once Garmin or Strava is connected with a key, `tl schedule on` refreshes every morning, and notifies you only if
something goes wrong. `tl schedule off` turns it off.

**From the dashboard.** `tl serve` opens the dashboard as a local app (on this computer only; Ctrl-C stops it; or pick it from `tl menu`, which `tl menu --launcher` puts in the toolkit folder to double-click): buttons beside each part add an event (*Races & events*), a session you did (*Activities*), a session to the plan, adapt it or undo a change (*Plan calendar*), change a generated plan's settings and training availability (*Plan*), and record a threshold (its tile); *Tools* on the *Data & tools* page has all of these and strength maxes, or works on a FIT file you pick (README → Your FIT files); each event has *Edit* and *Remove*, and in the plan calendar you can drag a session to another day, or press ⋯ on it to edit, move or skip it. Every change is previewed before you apply it. It opens on today: on a new day it first analyses it, from the data you have. *Refresh* at the top fetches your new data and analyses it (Garmin with its API key connected; without one, run `tl refresh`), and says what came in. Click the mark on a planned session you have done to see each interval: its power or pace and heart rate against the target.

**Your zones.** *Time in zones* (*Progress* page) lists your training zones for each sport, by power, pace and heart rate. Under `tl serve`, *Change* sets them by another method, such as Friel's or a percentage of your maximum heart rate, or to your own limits, for example from a lab or coach; `tl zones` does the same. The preview has the old and new zones side by side and the time in each. Time in zones (past sessions too) and the targets of planned sessions follow; no session's TSS changes, because that comes from your thresholds.

**Making a plan.** The *Plan* page shows your plan: its phases on a timeline with today and the goal marked, the plan calendar, your races and events, and every plan you have made. Under `tl serve`, *+ New plan* builds one step by step, as TrainerRoad's Plan Builder does: the goal (a race or test you have, a new race with the time you are after, an FTP or threshold pace to reach by a date, or general fitness), the dates, the sports and thresholds, the hours you have on weekdays and at the weekend with your rest days and long-session day, strength sessions and whether you have a gym, how fast load may rise (it suggests one from your last four weeks), then a review before anything is written: whether the goal is likely by its day, every week and its sessions beside the plan it replaces, and the chance to make a week easier or give it other hours. Or from the command line: `tl plan new --hours 6-10` makes a plan for your next A race in `events.csv` (`--event <id>` for another race or test; `--goal ftp=320 --end 2027-04-30`, `--goal pace=4:05` or `--goal fitness` without a race, which adds the goal to your events; `--weekday-hours 1.5 --weekend-hours 4 --rest-days mon` for the hours by day; `--name`, `--approach`, `--sports bike,run`, `--max-key 2`, `--strength 2 --equipment gym`, `--start`; `--replace` archives a plan in its way, `--keep-mine` builds around the sessions you added or changed in the old one). To change a plan by hand, `tl plan move thu sat` moves a session (dates as `2026-12-17`, `today`, `tomorrow` or a weekday) `tl plan skip tomorrow` takes one out, and `tl plan add sun --sport run --session "Easy run 40 min" --hours 0.7 --tss 35` puts one in (without `--tss`, an easy session's load), and `tl plan edit thu fri --session "Strength 45 min" --hours 0.75` changes what sessions are, in place (any of `--session`, `--sport`, `--hours`, `--tss`, `--key`/`--not-key`; several days at once). To plan intervals, write the workout: `tl plan add tue --sport bike --workout "15m z2, 4x(8m 95-100% / 4m z1), 10m z1"`, or the *Workout* field of the session forms; its time, TSS and name come from the steps. Each keeps the previous version and warns you about two hard days together or a session a trip rules out. To change a generated plan's settings without editing `plan.json`, `tl plan settings --hours 6-8 --long-day Sun` (also `--approach`, `--sports`, `--strength`, `--equipment`, `--max-key`), and for the time you have, `tl plan availability mon=0 sat=4 2026-12-24=off` (`thu=clear` goes back to the usual; `sat=4:bike` allows only that sport, `thu=1/1` one session): each previews the plan rebuilt from today, week by week, and leaves the past as it was. For one week, *Set this week* in the plan calendar (or `tl plan week 2027-01-04=7:easy`; `=clear` puts it back) sets its hours or makes it an easy one. Rebuilds keep the weeks you set and leave out what you skipped, moved to another week or cut short. When a week calls for three hard sessions, the third's work goes inside the long ride (`--max-key 2` keeps it easy). When training has gone better or worse than planned, `tl plan rebuild` (*Rebuild* on the Plan page) builds the plan again from this week, from your fitness and recent training now, for its goal; the Plan page suggests it when your fitness is 5 or more off the plan. The Plan page's *Your time* is a month calendar of the days you can't train or have less time for (a work dinner, a weekend away), with your trips, holidays and camps shown over it: drag across days, say how much time you have and preview the plan rebuilt around them. The plan builder asks for them too (*Key dates*), and every plan you make plans around them; from the command line, `tl availability set 2027-01-14=off 2027-01-16..2027-01-17=1.5 --note "away"`. You have one plan at a time: a new plan ends the one it takes over from the day before it starts (`tl plan end` does it for plans made before), and each phase on the Plan page's timeline opens its weeks and hard sessions. *Archive* under *All plans* (`tl plan archive <plan>`) puts a plan away whole; `tl plan restore` brings it back, and `tl plan delete` deletes an archived one. On a trip that allows only running (`only:run`), a cycling plan has easy runs in place of the rides. `tl plan undo` puts back the plan as it was before its last change (`tl plan undo --list` shows the versions kept, `--to <name>` goes back further), and can itself be undone. After a test or a race, `tl thresholds set --ftp-w 280` (or `--from <date>`, `--lthr`, `--run-threshold-pace 4:20`) records the new value, and the analysis rescores your sessions from that date. As the weeks go by, `tl plan adapt` compares the plan with what you did and today's readiness and proposes changes (a missed key session moved, today's session eased off, a gradual return after illness); `tl plan adapt --apply` writes them, keeping the previous version. It never adds load. `tl changes` lists every change written, when, and whether it came from the command line, `tl serve` or an assistant, and `tl undo` (*Tools → Undo a change*) puts your files back exactly as they were before any of them: events, thresholds, corrections, your time or a plan.

**Strength.** A generated plan includes strength sessions (ADR 0035), chosen for the goal: heavy squats, hinges and single-leg work for cycling, adding trunk and back work for ultras; single-leg, calf and plyometric work for running, adding eccentric work for trails. They follow the phases: a few weeks of adaptation, heavy work twice a week in Base, power in Build, one maintenance session a week after that, and none in the last 9 days before the race. The calendar shows each exercise with its sets, reps and reps in reserve, e.g. `Back squat 4x5 @ ≈80 kg (82%, 2 RIR)`. The kilograms need a max: `tl strength set back_squat=100`, or estimate one from a set with `tl strength set back_squat=8x80`. `tl strength` lists the exercises. Choose what you have with `tl plan new --equipment gym` (or `bodyweight`, or the default `dumbbells`), and the number of sessions with `--strength 1` (or `off`). To write one by hand: `tl plan add thu --exercises single_leg_rdl,bulgarian_split_squat` (or `tl plan edit` an existing session the same way). A session's planned TSS comes from its sets, rests and effort, not a flat rate.

**Settings.** `tl setup` writes `data/config.json`. You can change it any time: `examples/config.example.json` explains every setting, such as when the readiness verdict should warn (`readiness_rules`). Run `tl --help` for every command.

## Races and events

Keep your races, and anything else that explains your training (camps, illness, injury, tests), in `events.csv` in
the project folder. It's a plain spreadsheet: start from the example, then open it in Excel, Numbers or a text editor.

```bash
tl events add --name "Spring fondo" --start 2027-04-17 --type race --priority A --sport bike --duration-h 6
tl events add --name "Skiing" --start 2027-02-06 --end 2027-02-14 --type holiday --limits only:run \
              --timezone America/Los_Angeles                           # where you are: today and file times follow it
tl events edit <id> --result 5:01:10 --status finished   # tl events lists the ids
tl events edit <id> --website hills.example.org --start-time 08:00 --place "Upper Town"
tl events route <id> "day one.gpx"                       # its route: length, climbing and profile
tl events show <id>                                      # all of it
tl events remove <id>                                    # a duplicate or cancelled event, with its links and routes
```

Each shows what it will write and asks first (elsewhere, `--apply` writes), then runs the analysis again so the
dashboard shows the change. Or edit the file yourself: start from `cp examples/events.example.csv data/events.csv`.

**Lab tests.** *Lab tests and VO2max* on the *Progress* page (or `tl lab add --date 2026-03-14 --sport bike --vo2max 52 --lt2 240 --lt2-hr 168`) keeps what a laboratory measured: VO2max, both thresholds with their heart rates, maximum heart rate and its zones, for cycling and running. A test changes nothing by itself: *Use as thresholds* and *Use its zones* fill in the usual forms, which show what would change first. VO2max is charted beside Garmin's estimate. *+ From a report* (or `tl lab read report.pdf`) reads a PDF or photos of the report and fills in the form for you to check. It is read on your computer, by the Mac's own text recognition (on Linux, by `pdftotext` and `tesseract` if you have them); the report itself isn't kept. Assistants can't read the list, and `tl export --tables-only` leaves it out.

**Alcohol.** *Alcohol log* on the *Health* page (or `tl alcohol set yesterday --drinks 2`, `--none` for a day without) keeps the days you
drank. When HRV, resting HR or sleep is off, *Today* says on how many of the last 7 days you logged it. It explains and never scores:
readiness, load and the plan stay as they are. Use the day of the drinking, not the morning after; a day left out is *not logged*, which is
not the same as none. Assistants can't read the log, and `tl export --tables-only` leaves it out.

**Old injuries.** *Injury history* on the *Health* page (or `tl injuries add --area ankle --what sprain --when 2012`) keeps
a list of past and recurring injuries, with what helps. Tick the kinds of session that can set one off and the dashboard
reminds you before them. It never changes your plan: an injury that limits you now is an event with limits.

| Column | What to put |
|---|---|
| `id` | Leave blank: the toolkit fills it in, and it stays the event's key when you rename or re-date it. Or choose one, like `tcr11` |
| `name`, `start` | Required. Dates as `YYYY-MM-DD` (in a spreadsheet, format the column as text so it isn't changed) |
| `type` | Required: `race`, `camp`, `block`, `travel`, `holiday`, `illness`, `injury`, `medical`, `test` or `other` |
| `end` | For events over several days, such as a 100-mile race through the night or a training camp |
| `priority` | Races, as in TrainingPeaks: **A** the goal you peak and taper for, **B** a short taper, **C** a training race you train through. Blank counts as C in a generated plan |
| `sport` | `run`, `bike`, `swim`, `other`, or `multi` for triathlon and adventure racing |
| `distance_km`, `elevation_m`, `target`, `result`, `status`, `notes` | Optional. Numbers with a point for decimals and no commas (`42.195`, `1200`): a spreadsheet's `42,195` is a problem to fix, not a 42,195 km race. `status`: `finished`, `dnf` or `dns` |
| `discipline`, `duration_h` | Races, for a generated plan: `crit`, `road_race`, `time_trial`, `hill_climb`, `gran_fondo`, `gravel`, `mtb_xc`, `ultra_bike`, `5k`, `10k`, `half`, `marathon`, `trail` or `ultra_run`, and how long you expect it to take. Left blank, the discipline is worked out from the sport and duration |
| `website`, `start_time`, `place` | Races: its address, and when (`08:00`, by the clocks there) and where it starts (ADR 0113) |
| `expected_temp_c` | The air temperature you expect, in °C. The dashboard then says what it costs you, from your own rides or runs in the heat, and when to start adapting (ADR 0090) |
| `limits` | Travel, holiday, camp and block rows: what you can do while away, e.g. `only:run` (rides become shorter runs) or `max_h:1`. Illness, injury and medical rows: what your clinician allows, e.g. `no:run cap:z2 max_h:1.5 cleared:2027-01-04` (no running, nothing above zone 2, at most 1.5 h a day, cleared from that date; until then a generated plan stays in zones 1-2). For strength: `strength:bodyweight` (no weights), `no:strength`, and on a trip `equipment:bodyweight` or `equipment:dumbbells` (what's there) |
| `timezone` | Race, travel, holiday, camp and block rows in another time zone: where you are, e.g. `America/Los_Angeles` (ADR 0065). On those days "today" is that place's date, so at 17:00 in Los Angeles `tl plan skip today` is still that day, though it is past midnight at home; a GPX, TCX or FIT file, a Strava export and an Apple Health export date their activities and nights by where you were. Leave it blank for a trip in your own zone. `tl status` warns when your computer's clock is in another zone than the one `tl` dates days in |

**A race's details and routes.** *Details* beside a race on the *Plan* page opens what you wrote about it and its routes, each with its length, climbing and profile. Add a GPX file there under `tl serve`, or with `tl events route`; a race can have several, such as one for each day. They are kept in `routes/` in the data folder, are in your backups, and are sent nowhere. `tl export --tables-only`, the copy to share, leaves them out.

You don't type the race's numbers: the analysis finds the sessions recorded on its dates and fills in the time,
distance, TSS, and your fitness and form going in. Races appear as flags on the fitness chart (so a 600-TSS ultra day
has a label), with races over several days shaded on every chart and one-day races as a dashed line, in a Races and events table on the dashboard, and as a *Next A race* countdown. Garmin activities you
tagged as races, but that aren't in the file, are listed for you to add. `tl events` checks the file and lists it;
if your `config.json` has the older `events` and `markers`, `tl events import` copies them across.

In the dashboard, a race's time links to the activity in Garmin Connect or Strava; a race over several sessions opens
a list of them, each linked. If the analysis picked the wrong sessions (say a race recorded both as whole legs and as
checkpoint segments), say which ones it was: *Activities* beside it under `tl serve`, or by event id and activity id (the number in the Garmin Connect address):

```bash
tl events link tcr11 garmin:19408187409 garmin:19408187783   # these are the race (event_activities.csv)
tl events unlink tcr11                                        # back to matching it automatically
```

Each shows the change first, like every other; `--apply` (or a yes at the terminal) writes it and runs the analysis
again.

**Benchmarks.** A `test` event with a `sport` (say an all-out parkrun at the start of every training block) is found
the way a race is, and measured the same way each time in a Benchmarks table on the dashboard and in `summary.md`:
time, distance, pace, power, the FTP it implies (95% of its best 20-minute equivalent: runs of 15–60 minutes scaled
by Riegel's law, so a 5 km counts; rides, the best 20 minutes, or 75% of the best minute for a ramp test: one whose
event or session name says "ramp", or any with `"test_protocol": {"bike": "ramp"}` that doesn't say "20 min"), the FTP in force that day, the change since your
previous test, average and closing 10-minute heart rate (at or just above LTHR in a hard 15–30 minute effort) and
your form going in. Same course, warm-up and freshness make them comparable. On the dashboard, the events table has a
*Tests* view beside *Races*, and the session is tagged **TEST** in the activities list (as races are tagged **RACE**).
Name it as you like (`FTP test`, `Parkrun benchmark`); if the day has several sessions of its sport, point it at the
right one with `tl events link <id> <uid>`.

```csv
,Parkrun benchmark,2027-01-09,,test,,run,5,,,,,All-out 5 km
```

The links live in `event_activities.csv` beside `events.csv`, one row per event and activity, which you can also edit
by hand. Any event can have them, a test or a camp as well as a race.

## Tests and weigh-ins: actions

Thresholds go stale as you get fitter, and your goal needs measuring along the way. `tl actions` lists what is due
(the dashboard's *Actions* card shows the same): an FTP test every 8 weeks in Base and 6 in Build and Specific, a run
threshold test every 8, LTHR and swim CSS every 12, and after two weeks or more off the sport, a week after you're
back. Before you record a new value, the preview says how many past sessions it rescores and what that does to your fitness. A threshold counts as measured by a test, a value you set with `tl thresholds set`, an all-out effort your
estimate rests on, or a new value from your device, so hard rides that keep an estimate fresh mean no test. Each
action says when it's due, the best day (the end of a recovery week, never in a taper or the 10 days before an A
race), how to do it the same way each time, and how to record the result. With `"weight_kg": 72` in `goal`, it also
reminds you to weigh in a few mornings a week and shows the weekly average against the goal.

A hard run or ride can also suggest a new threshold pace, FTP or threshold heart rate, with what it rests on: *Preview the
change*, or *Not now*. Your thresholds and zones change only when you apply it (ADR 0098).

After two weeks or more off a sport, or a month of much less of it, its threshold is marked as not confirmed, with the
sessions scored by it. If your first sessions back show a clear drop, a temporary value is offered; and when you test, you
can date the result back to your first day back, so the sessions between are scored right (ADR 0099).

`tl plan tests` puts the tests into your plan: an easy session on each test day becomes the test, and a test too close
to another becomes threshold work. It previews first; `--apply` writes it. Set `"test_protocol": {"bike": "ramp"}` in
`config.json` if you test with a ramp test rather than 20 minutes all-out (ADR 0053).

## Two power meters on one ride

Recording an indoor ride on two devices (Zwift on the trainer and a bike computer reading power pedals, say) is a way
to check that your power is the same indoors and out. The toolkit counts the ride once, and compares the two meters on
their best efforts of 5 minutes and longer, which happen at the same moment on both, so a device started a minute
early doesn't skew it. After a few such rides, the dashboard's *Two power meters* card (on the *Data & tools* page) and
the run's `summary.md` say whether they agree: within 2% they do, beyond 5% one needs a zero offset or calibration.
To choose whose power counts on those rides, list the device first in `config.json`:
`"power_preference": ["Edge 840"]` (a part of the model name will do). Without it, the longer recording counts
(ADR 0041, 0054). `tl power` lists the comparisons.

**Calibrating one meter to the other.** Once a few rides show a steady difference, `tl power calibrate Zwift
--against "Edge 840"` previews putting Zwift's power on the Edge's scale: from the first of those rides, every Zwift
ride (not only the dual-recorded ones) has its power multiplied by the scale, and its TSS scored again from that and
your FTP. It warns when there are fewer than three rides or they disagree with each other, and gives your FTP on the
trusted scale in case you tested on the other one. `--apply` writes it to `config.json` (`power_calibration`);
`tl power uncalibrate Zwift` takes it out. Your recordings themselves are never changed.

## Correcting activities

Sometimes a source gets a session wrong: a strength session saved as "other", a hike saved as a ride, a ride with a
faulty power meter, a race it didn't tag. Correct it, and the analysis uses your version; the source's data is kept as
it was, so a pull or a rebuild never undoes it.

```bash
tl activities                                            # the last 30 days, with ids, load and how it was scored
tl activities correct 2026-12-14 --sport strength --rpe 7 --note "gym"   # or the id: garmin:123; a day's 2nd: 2026-12-14#2
tl activities correct garmin:123 --tss 85                # your own TSS, e.g. when the power meter dropped out
tl activities correct garmin:123 --race yes --name "Club 10"
tl activities correct garmin:123 --timezone America/New_York   # the watch was on another zone's time: its start and day by the clocks there
tl activities uncorrect garmin:123 [--field sport]       # take it back: the source's values stand again
```

`--rpe` (0-10, how hard the session felt) scores it over its time on the same scale as the plan's strength sessions:
45 minutes at RPE 7 is about 42 TSS, where a flat rate gives a strength session far less. A corrected sport changes
how the session is scored, which volume bar it counts in, and which planned session it matches. Corrections live in
`activity_corrections.csv` in the project folder (one row per activity, readable and editable), are in
`tl data backup`, and are marked **CORRECTED** in the dashboard's activities table. Durations, distance, heart rate and
power can't be corrected: fix those at the source, or leave the activity out with `tl data forget`. If the source
later says the same as your correction, `tl status` says the correction can go.

**Data that looks wrong.** After each refresh the toolkit lists sessions that imported cleanly but can't be right: an
impossible speed, a load heart rate contradicts, a ride counted twice, a file with a wrong clock, a long session scored on a guess, or past numbers
that changed. `tl check` shows them. Correct or forget the wrong ones, and mark the others as fine with
`tl check ok <id>`. Under `tl serve`, the *Data & tools* page does all of it for your whole history: each finding beside
the sessions around it, what a change would do to your fitness before you save it, and a group marked as fine in one go.
Rides your watch scored on a wrong FTP can be scored on yours (`tl activities rescore <id> ...`). `tl status` also warns when your last `tl data backup` is 30 days old.

**Take your data with you.** `tl export <folder>` writes one zip of everything: spreadsheets (CSV) of your sessions, load,
sleep and recovery, second-by-second recordings, your own files, and the original FIT/GPX files, ready to upload elsewhere.
Open `README.html` inside it first. It isn't encrypted, and the originals can hold GPS tracks: for a copy to share with a
coach or an AI assistant, use `--tables-only`, and look through `your-files/`
first: it has your notes and any illness or injury in your events (your *Injury history* is left out). To restore the toolkit itself, you need a backup, not an export.

**A session your watch didn't record** (strength without starting it, a run with a flat battery):

```bash
tl activities add yesterday --sport strength --minutes 45 --rpe 7 --time 18:30
tl activities remove manual:2026-12-14-1830              # take it out again (tl undo brings it back)
```

It is stored like an import, from the source `manual`, counts in the analysis and matches your plan. Each command
shows what it will write first; elsewhere `--apply` writes, then the analysis runs again. With `tl serve`, the
dashboard has *Correct* on each activity and *Add a session you did* above the activities.

## Your FIT files

`tl fit` works on a FIT file you name, anywhere on your computer: a ride that won't upload, a file from someone else,
one before you ingest it. It needs no data folder, and runs on its own as `fittools` (`python3 scripts/fittools.py`).

```bash
tl fit info ride.fit         # devices, sessions, laps, which data the records have (GPS counted, never shown)
tl fit validate ride.fit     # what is wrong with it: cut short, a bad checksum, a clock that jumps, laps that don't
                             # add up to the session; --json for one result an agent can read

tl fit sport ride.fit --sport virtual_ride            # a Zwift ride saved as a road ride
tl fit device ride.fit --device "Edge 1040"           # the device it says recorded it (see below)
tl fit shift ride.fit --by -1d                        # a watch with the wrong date; --utc-offset +01:00 for the zone
tl fit power ride.fit --percent -8                    # a power meter that read 8% high
tl fit spikes ride.fit --power-max 2000 --hr-max 210  # readings no rider or heart makes
tl fit strip ride.fit --what gps --what serial        # before you share it; also power, heart_rate, cadence, developer
tl fit elevation ride.fit --gain 450 [--height 100]   # a climb for an indoor ride; --offset 25 moves one up or down

tl fit trim ride.fit --to -12m                        # the drive home recorded after it; also --from
tl fit cut ride.fit --from 31km --to 33.5km           # a ferry or a lift in the middle: a pause there instead
tl fit laps ride.fit --every 5km                      # or --every 10m (minutes), or --at +10m,+25m,40km
tl fit join part1.fit --with part2.fit                # a ride split in two by a flat battery or a café stop
tl fit merge ride.fit --with watch.fit --take heart_rate   # a channel from a second device on the same ride
tl fit fill-gaps ride.fit [--over 5]                  # the stops filled with rest: averages count them
tl fit repair broken.fit                              # a clock that jumped, a file cut short, a missing session

tl fit convert ride.fit --format tcx                  # for a site or app that won't take FIT; also gpx, csv

tl fit from-gpx ride.gpx                              # a GPX recording as a FIT file
tl fit from-gpx route.gpx --start 2026-05-16T07:30+02:00 --finish 2026-05-16T15:10 --stop 40km=30m   # a lost ride

tl fit get yesterday                                  # its original file(s) from Garmin, into fit/ (with the API key)
tl fit compare zwift.fit --with edge.fit --report     # one ride on 2 to 4 devices, lined up and charted
```

**Comparing devices.** With the Garmin API key connected, `tl fit get <activity>` (an id, a date, `yesterday#2`) saves the original file of each device that recorded it into `fit/` in the data folder, as the device recorded it (GPS included: `tl fit strip --what gps` before you share one), and prints the line to compare them. `tl fit compare` takes 2 to 4 recordings of the same session (Zwift on the trainer and a bike
computer reading pedals, a watch's optical heart rate and a chest strap) and lines them up by their power, or failing
that cadence, speed or heart rate, as device clocks differ by seconds (`--align edge.fit=-7` sets an offset by hand).
If both devices read one sensor, such as one chest strap, its values match second for second at one offset: that
lines them up exactly and is said ("Lined up to the second by the same heart rate sensor: 98% of seconds identical"),
and a channel that then lags the other (Zwift's power trailing a bike computer's by 2 s, say) is said too. Laps are
compared on their middle (without their first and last 30 s), as a lap pressed by hand is a few seconds off; they are
the first file's laps unless `--laps-from zwift.fit` names another's, and laps of the files that don't match are said.
Over the stretch they all cover (`--from +10m --to +50m` for part of it), it gives per channel each device's average,
maximum and gaps, and against the first file (the reference) the difference in percent, the typical second-by-second
difference and how closely they follow each other; for power also NP and the best 5 and 20 minutes; and per lap of the
reference the averages. `--report` writes a page beside the first file (`zwift.compare.html`) with a chart per channel:
smoothing, and drag across a chart to zoom in, with a table that follows the part in view. It reads only, and has no
GPS track or serial number in it. Under `tl serve` it is *Compare* in *Work on a FIT file*. A steady power difference
across several rides is what `tl power calibrate` acts on (above) ([ADR 0055](docs/adr/0055-compare-devices-on-one-ride.md)).

**A ride your device lost.** Draw the route in a planner (Ride with GPS, Komoot, Strava), export it as GPX, and
`tl fit from-gpx` makes a FIT file to upload: say when you started and finished (or `--moving 6h20m`), with the offset
from UTC where you were, and each stop: `--stop 40km=30m`, or at a position copied from a map, `--stop=<lat>,<lon>=2h`.
The times between are estimated, slower uphill and faster down, to fit yours. Heart rate and power are not made up, and
no device is named. Climbing is counted from smoothed heights, so it can differ from the planner's. Its speeds are
estimates: call it reconstructed, and keep it out of segments and records. A GPX *recording* needs none of this: it
keeps its own times, heart rate, power, cadence and temperature. `--sport mtb_ride` (or `run`, `hike`...) says what it
was. After uploading a ride more than two weeks old to Garmin, `tl pull garmin --full` fetches it; a refresh looks at
recent days only ([ADR 0111](docs/adr/0111-a-fit-file-from-a-gpx.md)).

A place in the file is `+10m` (that long after the start), `-5m` (before the end), a distance (`12.5km`, `3mi`) or a
time of day (`2026-12-18T07:30`, UTC unless it has an offset). A bare `10m` is refused: minutes or metres? After a
trim, cut or join the laps and the session are built again from the records that are left, and the distance carries
on across a cut or a join. Join refuses files that overlap (that is merge) or are more than a day apart; merge
matches records within 5 s and keeps a record's own reading where the second device had none. Repair can't bring
back what was cut off the end: it keeps what reads, and builds the lap, session and activity the device didn't
write.

A change shows what it would do; `--apply` writes it to a new file, `ride.sport.fit` beside the original (or `-o`).
The original is never changed or overwritten, and nothing is written into the data folder's raw data: `tl ingest`
takes a new file in. The laps and the session are worked out again from the records where an edit changes what they
summarise (averages, maxima, normalised power with its IF and TSS, work, climbing). Everything else in the file is
kept byte for byte, developer fields included.

To upload a changed file, delete the original activity on Garmin Connect or Strava first: both refuse a second one
with the same start. **Changing the device** to a Garmin one makes Garmin Connect count a trainer app's ride towards
training status and load, worked out from data a Garmin didn't record; keep the original. Nothing is sent anywhere.
`convert` writes `ride.tcx` (laps, heart rate, cadence, power), `ride.gpx` (the track, with heart rate, cadence and
power as Strava reads them; GPX has no laps, and an indoor ride has no track) or `ride.csv` (a row a second, every
channel and developer field). A file with a GPS track says so before you share it: `tl fit strip --what gps` takes it
out first. **From the dashboard:** under `tl serve`, *Tools → Work on a FIT file* does all of this but `from-gpx` in the browser: pick
a file, see what it holds and what is wrong with it, choose a tool, preview, and *Save* downloads the new file. The file
goes only to `tl serve` on your computer, files up to 32 MB (larger ones with `tl fit`), and nothing in your data
folder changes ([ADR 0051](docs/adr/0051-fit-file-tools.md)). **From an AI assistant:** put the files in a folder called
`fit` in your data folder. A connected assistant (`tl mcp`) can list them, say what each holds and what is wrong with
it, and propose any of these edits or a conversion; you approve it like any other change (`tl changes apply <id>`, or
*Waiting for your yes* on the dashboard), and the new file is written beside the original in `fit/`. It can't open a
file anywhere else, and what it reads has no GPS track or serial number in it.
For how the toolkit counts an activity, use `tl activities correct` above: that changes the analysis, not the file.

## Reading the numbers

| Term | Meaning |
|---|---|
| **TSS** | Training stress of one session: duration × intensity². One hour at your threshold (FTP) = 100. Your own figure or RPE where you gave one (Correcting activities), else from power where available, otherwise heart rate, otherwise an estimate from duration |
| **CTL, fitness** | Your average daily TSS over about the last 6 weeks (42-day weighted average). Rises slowly with consistent training |
| **ATL, fatigue** | The same over the last week (7-day). Rises quickly after hard days and drops quickly with rest |
| **TSB, form** | Yesterday's fitness minus fatigue. Negative while you're building: *Productive* from −10 to −30, *Overreaching risk* below −30. Positive when you're fresh: *Fresh* above +5, *Transition* above +25, where fitness starts to fade |
| **HRV band** | Your normal overnight heart-rate-variability range. A 7-day average below it suggests incomplete recovery |
| **EF** | Efficiency factor: normalised power ÷ heart rate on steady rides. Rising EF means more power for the same effort |
| **Readiness verdict** | *Green light*, *Train, cap intensity* or *Recovery first*, from your recent weeks and your own `readiness_rules`. A planned session it clashes with says so |

The RUNBOOK's *Method* section gives the exact formulas.

## Other sources

The analysis doesn't read Garmin's fields directly. Every source is converted to one canonical schema ([`docs/SCHEMA.md`](docs/SCHEMA.md)) at ingest. The easy way: *Import files* on the *Data & tools* page under `tl serve`, or drop the file into `raw/inbox/` and run `tl refresh`. Or ingest it directly:

```bash
tl ingest ~/Downloads/garmin_export.zip      # Garmin account export (below), zipped or unzipped
tl ingest ~/Downloads/workouts.csv           # TrainingPeaks Workout Summary (below), CSV or zip
tl ingest ~/Downloads/export_12345.zip       # Strava account export (below), zipped or unzipped
tl ingest ~/Downloads/my_whoop_data_<date>.zip     # WHOOP data export (below), zipped or unzipped
tl ingest ~/Downloads/export.zip                   # Apple Health export (below), zipped or unzipped
tl ingest strava_pull.json                   # Strava API JSON, e.g. saved from a Strava connector
tl ingest ride.fit --option source=wahoo     # any FIT / TCX / GPX file
tl ingest my_bundle.json                     # a canonical bundle from anything else
# your files are kept after `tl ingest` (--remove deletes them); inbox files are moved into extracts/
```

`tl sources` lists the connectors (where `tl refresh` pulls from) and the formats ingest reads. New connectors, e.g. a service's API or an MCP server, plug in as one module each (docs/SCHEMA.md → Adding a connector).

Sources can be mixed. A ride recorded by both Garmin and Strava is counted once, and you choose which source wins in `config.json → source_priority`. Power TSS, NP and the power curve are computed from the samples when a source doesn't provide them.

### Garmin without the browser (Personal API key)

Under `tl serve`, *Data & tools → Connections* connects, tests and disconnects Garmin, Strava and Google Calendar in the
dashboard (ADR 0094): what you paste goes to `tl serve` on this computer and into the keychain, and nowhere else.

Garmin lets you create a personal API key for your own data. Use *Connections*, or once, in your own terminal, run
`python3 scripts/tl.py connect garmin`. It opens Garmin Connect's **Personal API Key** page
(connect.garmin.com/app/settings/personalApiToken): choose *Create Key*, accept the terms and pick an expiry (30 days to
a year). Garmin shows the key once; paste it at the prompt (it isn't shown as you type). It is checked with Garmin and
kept in your keychain, never a file. From then on `tl refresh` and `tl pull garmin` fetch Garmin directly: no browser,
console or clipboard. The activities are the same records as a browser pull's, plus each activity's per-second data from its FIT file (power, heart rate, cadence, speed, altitude, temperature; never GPS), backfilled over your first few pulls. Where an activity started and ended isn't kept either; for pulls from before v0.10.2, `tl data trim --garmin` takes it out (`tl status` reminds you).

`tl status` warns before the key expires; create a new one and run `tl connect garmin` again. `tl connect garmin
--check` shows what Garmin offers the key (field names only), and `--disconnect` removes it (delete it on Garmin's page
too). To use the browser pull anyway, set `"connectors": {"garmin": {"method": "browser"}}` in `config.json`.

### Strava, kept up to date

Needs a Strava subscription: since June 2026 Strava only lets subscribers create the API app this uses, and
Claude's Strava connector needs one too. Without one, request a new Strava export now and then (below); repeats
and overlaps are handled.

Use *Connections* (above), or once, in your own terminal, run `python3 scripts/tl.py connect strava`. It walks you through creating a free Strava API
app (strava.com/settings/api, callback domain `127.0.0.1`), asks for its client ID and secret, and opens Strava to
approve access. The credentials go into your keychain, never a file. From then on `tl refresh` (or `tl pull strava`)
fetches new Strava activities with their per-second data (power, heart rate, cadence, speed, altitude and more). GPS maps, tracks and descriptions are left out.
`tl connect strava --disconnect` removes the credentials.

**Know Strava's terms first:** its API policy (June 2026) allows keeping API data for 7 days only, and bars using it for
analytics or with AI assistants. The toolkit keeps what it pulls, analyses it, and `tl mcp` shows it to assistants. A
Strava export (below) isn't API data.

### Google Calendar

Your own calendar can say which days you can't train. Nothing in it affects training until you choose it.

**Not yet tried with a real Google account** (December 2026): it is tested against a stand-in for Google. Google's pages
don't say outright that a Personal mode app may read a calendar, so connecting is the step that could be refused.

1. Use *Connections* (above), or once, in your own terminal, run `python3 scripts/tl.py connect google-calendar`. It opens Google's page to make an app
   of your own in *Personal mode* (free, no review; only your account can use it), asks for its client ID and secret, opens
   Google to approve two read-only permissions, and asks which calendars to read. The credentials go into your keychain.
2. `tl pull google-calendar`, or any `tl refresh`, reads the next six months: titles and times, never guests, notes or places.
3. Under `tl serve`, *Plan → My calendar* lists the events. For each, choose *Can't train*, *Limited* (hours, one sport),
   *Trip* (goes into your events, with limits such as running only), *Just show it* or *Ignore*; then ignore the rest in one
   go. A repeating event is one choice, or open it to choose one date. In the terminal: `tl calendar`.

If an event you chose is moved or cancelled, the list says so and offers to move its mark, take it
out or leave it. The whole list stays on this computer; only the events you choose are in the dashboard file and visible to
an assistant. `tl calendar use Home Work` changes which calendars are read, and
`tl connect google-calendar --disconnect` ends the access.

### Your Strava history

1. On strava.com: **Settings → My Account → Download or delete your account → Request your archive**. Strava emails a
   link to a zip (`export_<number>.zip`), usually within a few hours.
2. Put the zip, or the folder it unzips to (Safari unzips downloads), into **`raw/inbox/`**. Not
   `raw/` itself: only the `inbox` folder is read.
3. Run `tl refresh --source inbox` (just the inbox; a plain `tl refresh` also waits for a browser pull if you use Garmin without an API key), or
   `tl ingest ~/Downloads/export_<number>.zip` without moving it. Or ask Claude to do it.

Reading every activity file takes a few minutes for a few thousand activities. What you get:

- **One session, two links.** A session on both Garmin and Strava is counted once and links to both. Set
  `"source_priority": ["garmin", "strava"]` in `config.json` to keep Garmin's record (its ids, race tags and sport
  labels) with Strava filling gaps; without it, whichever record holds more data wins. A session given a different
  sport in each app (a hike in one, a ride in the other) still counts once.
- **History only Strava has** (older rides, Zwift, phone-recorded sessions) is added.
- **Only the activities are kept.** The toolkit stores `activities.csv` (without descriptions, private notes or gear)
  and the activity files (which include your GPS tracks). Messages, contacts, logins, photos, routes and the rest of
  your account are left out. The zip you downloaded is yours: it's kept unless it came through the inbox, so delete
  it when you're done if you don't want it around.
- **Safe to repeat.** Ingesting the same export again, as a zip or a folder, is recognised in seconds and changes
  nothing. A newer export brings in what's new; `tl status` then suggests retiring the older one
  (`tl data retire <id>`), since the newest holds your whole history.

### Your Garmin export

Without an API key or a browser pull, Garmin will email you everything it has: on garmin.com, **Account → Data Management →
Export Your Data → Request Data Export**, usually within a few days. The toolkit reads each activity's summary, your sleep and
your resting heart rate. A key gives more (HRV, power curves, second-by-second data), and what it gives always wins over the
export. Garmin doesn't document this format, and it hasn't been tried on a real export here yet: check a few activities.

### Your TrainingPeaks history

On trainingpeaks.com: **Settings → Export Data → Workout Summary**, up to 12 months at a time, so once for each year. The
workouts you did come in with their time, distance, power, heart rate and your ratings; planned ones and every comment are left
out. The file gives the day of a workout but not the time, so one you also have from a watch or Strava is matched by day, sport and
length, and counted once. This too hasn't been tried on a real export yet.

### Your WHOOP history

In the WHOOP app: **App Settings → Data Export**. WHOOP emails a link to a zip (`my_whoop_data_<date>.zip`). Drop it, or
the folder it unzips to, into `raw/inbox/` and run `tl refresh --source inbox`, or `tl ingest` it.

- **Resting HR, HRV and sleep** for every night WHOOP recorded, dated by the morning, as Garmin dates them. WHOOP
  measures HRV in deep sleep and Garmin over the whole night, so the two read differently: where both have a night,
  `source_priority` picks one (WHOOP ranks after the sources you list). WHOOP's sleep performance isn't a sleep
  score, so the sleep score stays empty for WHOOP nights.
- **Workouts** with their average and max heart rate, used only where Garmin and Strava recorded nothing: wrist heart
  rate is worse than a strap's. A WHOOP workout that overlaps another source's activity at all is dropped and lends
  it nothing (`config.json → fallback_sources`, default `["whoop"]`). WHOOP exports no second-by-second heart
  rate, so a WHOOP-only workout is scored from its average.
- **Only cycles and workouts are kept.** Your journal answers and the duplicate sleep list never reach `extracts/`.

### Your Apple Health history

On your iPhone, open the **Health** app, tap your profile picture, then **Export All Health Data**, and send the
`export.zip` to your computer (AirDrop, Files). Drop it, or the `apple_health_export` folder it unzips to, into
`raw/inbox/` and run `tl refresh --source inbox`, or `tl ingest` it. A large export takes a minute
or two.

- **Weigh-ins** from any scale app that writes to Health (Withings, Renpho, Eufy, Fitbit, Garmin Connect) or typed in
  by hand, with body fat and BMI where recorded. The same weigh-in written by two apps counts once.
- **Resting HR and sleep** (core, deep, REM, awake), dated by the morning. Where several apps write them, each date
  comes from the app that recorded the most. **HRV isn't read**: Health stores SDNN, which reads differently from the
  overnight HRV the readiness rules use.
- **Workouts** with average and max heart rate, distance, energy and power. One session written by several apps
  (Zwift, Strava, Garmin Connect) counts once; so does a workout also pulled from Garmin or Strava (`source_priority`).
- **Only those are kept** (ADR 0038). Your profile (date of birth, sex), steps, heart-rate samples, routes, ECGs and
  clinical records never reach `extracts/`.

## Documentation

| Document | Read it for |
|---|---|
| [`docs/RUNBOOK.md`](docs/RUNBOOK.md) | The full workflow: first-time setup, the routine refresh, other sources, plans, the method behind every number, the dashboard, config, troubleshooting, and the Garmin endpoints used |
| [`docs/SCHEMA.md`](docs/SCHEMA.md) | The canonical data format, what ingest checks, how sources are combined, and how to add a new source |
| [`CLAUDE.md`](CLAUDE.md) | For AI agents (Claude Code reads it automatically): how to run a refresh, answer "how am I doing", bring in data from an MCP connector, and the rules for working on the code. [`docs/AGENT_TASKS.md`](docs/AGENT_TASKS.md) has the steps for each request |
| [`CHANGELOG.md`](CHANGELOG.md) | Every change, by version. [Releases](../../releases) have upgrade notes |
| [`docs/ARCHITECTURE.md`](docs/ARCHITECTURE.md), [`docs/adr/`](docs/adr/) | How the code is organised, the rules CI enforces, and the decisions behind them |

## What's in this repository

| Path | What it is |
|---|---|
| `scripts/` | `tl.py`, the command you run for everything |
| `trainingload/` | The toolkit's code, a Python package (see Development). `trainingload/connectors/` holds the connectors, including the Garmin pull script |
| `examples/config.example.json`, `examples/events.example.csv` | Templates for your settings and events |
| `examples/plan/` | A 4-week example plan to copy |
| `examples/plan-generate/` | An example generated plan: goal, weekly hours and availability |
| `tests/`, `tools/` | The automated tests, the architecture checker CI runs, and the check that keeps your data out of commits |
| `.github/` | CI and Dependabot settings |

Your data lives next to these in `data/` (`raw/`, `analysis/`, `plans/`), which git ignores; the RUNBOOK's *Folder layout* describes them.

## Development

The code is the `trainingload/` package, organised in layers with rules about which may import which. Every push to GitHub runs these checks in CI:

```bash
python3 tools/check_architecture.py                 # layering, no import cycles, pure core, file ownership
python3 -m unittest discover -s tests -t .          # unit + golden-output tests (standard library only, no personal data)
```

CI also runs static checks, with their settings and versions in `pyproject.toml`. To run them yourself, `pip install --group dev` (in a virtual environment, with pip 25.1 or newer; the toolkit doesn't need them), then:

```bash
ruff check trainingload tools scripts tests                       # lint: rules that find bugs, not style
mypy trainingload tools scripts                                   # types
bandit -q -ll -c pyproject.toml -r trainingload tools scripts     # security scan of the code (medium and high)
pip-audit                                                         # known vulnerabilities in what is installed there
```

The tests on the newest Python also measure coverage, shown on each run's summary page, with a floor in `pyproject.toml` that fails only on a real drop. A further CI job scans every commit in the history for secrets with [gitleaks](https://github.com/gitleaks/gitleaks). CI also runs every Monday, so a newly published vulnerability or leak pattern is found even when nothing is pushed, and [CodeQL](https://codeql.github.com/) scans the code on each push to main and weekly (Security → Code scanning). On GitHub, secret scanning with push protection refuses a push that contains a known kind of token, and Dependabot raises alerts for vulnerable dependencies and keeps the Action and tool pins current.

[`docs/ARCHITECTURE.md`](docs/ARCHITECTURE.md) describes the structure and its rules, and [`docs/adr/`](docs/adr/) records the decisions behind it. `scripts/tl.py` is the one entry point.

## Privacy by design

[`SECURITY.md`](SECURITY.md) has the threat model, what isn't protected, and how to report a problem.

- **`.gitignore` is a whitelist.** Only the toolkit (code, tests, docs, examples) is tracked. Raw extracts, the master dataset, analysis runs, plans, `config.json`, `dashboard.html`, `notes.md` and any personal folders are ignored by default, including new files you add later.
- **Owner and profile fields** (name, display name, profile images, IDs) are stripped at pull time and again at ingest.
- **Credentials:** no password, token or cookie is ever written to disk.
- **Backups** (`tl data backup`) are readable only by you and refuse to be written inside the project folder or the toolkit's. They hold health data: keep them on your own drive, not a shared one.

- **A check before every commit and push**, for anyone who commits from a clone with their data beside it: `python3 tools/check_private.py --install`, once. It compares the change and its message with your data folder, on your computer only, and stops a real date, start time, activity number or weigh-in from being typed into a test or a document. It can't know a fact in other words or a rounded number, so still use made-up values.

Check `git status` before committing. If a data file ever shows up, add it to `.gitignore` instead of committing it.

## Notes

- **Terminal output:** colour and the live progress line appear only in a terminal. Set `NO_COLOR=1` for plain text, or `NO_UNICODE=1` for ASCII marks and bars. `--json` prints only the JSON result on stdout.

- **Garmin endpoints:** with a personal API key, pulls use Garmin's Personal API, which is for your own data only. Without one, the browser pull uses Garmin Connect's web endpoints through your logged-in session, not an official API, and Garmin can change them. `docs/RUNBOOK.md → API endpoints` lists what's used. Respect Garmin's terms of use, and only pull your own data.
- **Not medical advice:** the readiness verdict is training guidance based on your own thresholds. If you're returning from illness, injury or surgery, your clinician's guidance takes priority.

## License

[MIT](LICENSE)
