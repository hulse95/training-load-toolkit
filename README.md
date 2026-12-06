# training-load-toolkit

Pull your own Garmin Connect history, analyse it the way TrainingPeaks does, and view it all in one offline dashboard laid out like Whoop and TrainingPeaks:
- fitness, fatigue and form
- readiness from HRV, resting HR and sleep
- a CTL what-if calculator
- a projected training plan

Everything runs on your machine. Your data never leaves it, and git never sees it.

## What you get

- **A repeatable data pipeline.** Each pull is saved as a read-only, hashed extract with a manifest entry. Pulls fetch only new data, with a safety overlap. A derived master dataset can be rebuilt from the extracts at any time. Datasets: activity summaries, overnight HRV with Garmin's baseline band, daily resting HR, nightly sleep, and a thresholds snapshot.
- **Dated, reproducible analysis runs:**
  - CTL/ATL/TSB, from power TSS, HR TSS or a fallback estimate
  - weekly volume, power-duration curve and aerobic efficiency (EF)
  - HRV, resting HR and sleep against a baseline window you choose
  - each run records its provenance (hashes, extracts, config), and `--as-of` reproduces past runs
- **`Dashboard.html`**, a single offline page:
  - a readiness verdict and KPI tiles
  - the performance management chart with your plan projection, and a CTL what-if calculator
  - weekly volume against plan, HRV, resting HR, sleep stages and score, power curve, EF and recent activities
  - light and dark themes, tooltips and table views
- **A plan builder.** Write your weeks as a CSV and get a dated schedule with the projected fitness curve, which feeds the dashboard.

## Quick start

```bash
pip install -r requirements.txt
cp scripts/config.example.json scripts/config.json   # then edit: baseline window, goal, readiness thresholds, events
python3 scripts/garmin.py window                      # what to pull ("full" the first time)
```

1. Sign in at [connect.garmin.com](https://connect.garmin.com) in your browser. Open the DevTools console and run `scripts/garmin_pull.js`, with the `__SINCE__` placeholders replaced by the window values. It downloads one `garmin_bundle_<timestamp>.json`. The script uses your existing browser session and never reads or stores credentials.
2. Ingest the bundle, then analyse:
   ```bash
   python3 scripts/garmin.py ingest ~/Downloads/garmin_bundle_<timestamp>.json
   python3 scripts/analyse.py
   ```
3. Open `Dashboard.html`.

## Other sources

The analysis doesn't read Garmin's fields directly. Every source is converted to one canonical schema ([`SCHEMA.md`](SCHEMA.md)) at ingest.

```bash
python3 scripts/ingest.py ingest ~/Downloads/export_12345.zip       # Strava account export (summaries + FIT/TCX/GPX files)
python3 scripts/ingest.py ingest strava_pull.json                   # Strava API JSON, e.g. saved from a Strava connector
python3 scripts/ingest.py ingest ride.fit --option source=wahoo     # any FIT / TCX / GPX file
python3 scripts/ingest.py ingest my_bundle.json                     # a canonical bundle from anything else
# your files are kept after ingest (--remove deletes them); a read-only copy goes into extracts/
```

Sources can be mixed. A ride recorded by both Garmin and Strava is counted once, and you choose which source wins in `config.json → source_priority`. Power TSS, NP and the power curve are computed from the samples when a source doesn't provide them.

[`RUNBOOK.md`](RUNBOOK.md) covers the full workflow: first-time setup, the routine refresh, plans, method, config, troubleshooting and the Garmin endpoints used. [`CHANGELOG.md`](CHANGELOG.md) lists every capability by version.

## Development

The code is the `trainingload/` package, organised in layers with rules about which may import which. Every push to GitHub runs these checks in CI:

```bash
python3 tools/check_architecture.py                 # layering, no import cycles, pure core, file ownership
python3 -m unittest discover -s tests -t .          # unit + golden-output tests (standard library only, no personal data)
```

[`docs/ARCHITECTURE.md`](docs/ARCHITECTURE.md) describes the structure and its rules, and [`docs/adr/`](docs/adr/) records the decisions behind it. `scripts/*.py` are thin entry points, so the commands above work exactly as before.

## Privacy by design

- **`.gitignore` is a whitelist.** Only the toolkit (code, tests, docs, examples) is tracked. Raw extracts, the master dataset, analysis runs, plans, `config.json`, `Dashboard.html`, `LOCAL_NOTES.md` and any personal folders are ignored by default, including new files you add later.
- **Owner and profile fields** (name, display name, profile images, IDs) are stripped at pull time and again at ingest.
- **Credentials:** no password, token or cookie is ever written to disk.

Check `git status` before committing. If a data file ever shows up, add it to `.gitignore` instead of committing it.

## Notes

- **Unofficial API:** this uses Garmin Connect's web endpoints through your logged-in browser session, not an official API. Garmin can change them, and `RUNBOOK.md → API endpoints` lists what's used. Respect Garmin's terms of use, and only pull your own data.
- **Not medical advice:** the readiness verdict is training guidance based on your own thresholds. If you're returning from illness, injury or surgery, your clinician's guidance takes priority.
- **Works well with Claude Code:** the runbook is written so an agent with browser access can run the refresh end to end.

## License

[MIT](LICENSE)
