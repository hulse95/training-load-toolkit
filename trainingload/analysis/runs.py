"""Analysis run folders: finding them, and the format the dashboard and plan builder read (ADR 0009).

RUN_FORMAT versions that format. report.py writes these files with exactly these columns; check() is how a reader
makes sure a folder has them before using it. Additive changes (a new optional column or file) keep the format
number; removing or renaming anything a reader needs bumps it.
"""
import os, shutil
from datetime import date, datetime, timezone

from trainingload.analysis.compute import SLEEP_COLS
from trainingload.domain import measures
from trainingload.domain.actions import names_test
from trainingload.domain.schema import ACTIVITY_FIELDS, GROUPS
from trainingload.domain.zones import ZONES
from trainingload.platform import files, plan_folders
from trainingload.platform.errors import DataError
from trainingload.platform.numbers import to_float

RUN_FORMAT = 1
OTHER_GROUPS = [g for g in GROUPS if g != 'bike']
# recent_activities.csv, for the dashboard's column picker (Analysis 3.40+, ADR 0057): every text or number an activity
# stores that has no column of its own there, so a new schema field reaches the picker by itself; and its best powers
_RECENT_HAS = {'uid', 'source', 'source_id', 'start_local', 'start_utc', 'sport', 'name', 'duration_s', 'moving_s', 'distance_m',
               'elev_gain_m', 'avg_hr', 'avg_power_w', 'np_w', 'intensity_factor', 'device', 'power_meter'}
SESSION_FIELDS = tuple(k for k, (kind, _) in ACTIVITY_FIELDS.items() if kind in (str, float) and k not in _RECENT_HAS)
SESSION_PEAKS = {f'best_{s}s_w': str(s) for s in (5, 60, 300, 1200)}   # column -> its key in mean_max_power
COLUMNS = {   # file -> columns, in the order written
    'daily_load.csv': ['date', 'tss', 'ctl_fitness', 'atl_fatigue', 'tsb_form', 'hours', 'bike_hours']
                      + [f'{g}_hours' for g in OTHER_GROUPS],
    'weekly_summary.csv': ['week_start', 'activities', 'hours', 'bike_hours', 'bike_km', 'tss', 'ctl_end_of_week']
                          + [f'{g}_{u}' for g in OTHER_GROUPS for u in ('hours', 'km')],
    'ef.csv': ['date', 'ef', 'sport', 'setting', 'avg_temp_c', 'ef_cool'],   # sport: the group (EF is in its own unit); setting: indoor or outdoor (rides); ef_cool: with heat's cost taken out
    'hrv.csv': ['date', 'last_night_avg', 'weekly_avg', 'baseline_low', 'baseline_high'],
    'rhr.csv': ['date', 'resting_hr'],
    'sleep.csv': SLEEP_COLS,
    'recent_activities.csv': ['start', 'name', 'type', 'hours', 'km', 'tss', 'tss_method', 'np', 'avg_power', 'avg_hr',
                              'if', 'elev_m', 'source', 'source_ids', 'moving_hours', 'recorded', 'device',
                              'power_meter', *SESSION_FIELDS, *SESSION_PEAKS],
    'power_curve.csv': None,   # 'window', one column per duration (compute.DUR), then 'sport' (Analysis 3.8+)
}
OPTIONAL_COLUMNS = {   # added later; older runs lack them and readers fall back
    # recent_activities.csv: source_ids (Analysis 3.5), moving_hours (below)
    'daily_load.csv': {f'{g}_hours' for g in OTHER_GROUPS},                          # Analysis 3.8: volume per sport
    'weekly_summary.csv': {f'{g}_{u}' for g in OTHER_GROUPS for u in ('hours', 'km')},
    'ef.csv': {'sport', 'setting', 'avg_temp_c', 'ef_cool'},   # older runs: bike only; setting from Analysis 3.23 (ADR 0039), the heat's from 3.54 (0089)
    # Analysis 3.9: time in motion, so pace and speed aren't diluted by stops
    # recorded, device: Analysis 3.29 (ADR 0043); power_meter: 3.39 (ADR 0056)
    'recent_activities.csv': {'source_ids', 'moving_hours', 'recorded', 'device', 'power_meter', *SESSION_FIELDS,
                              *SESSION_PEAKS},
}
# Three related tables, each optional (older runs lack them and readers fall back). Keys: an event's id, an
# activity's uid (its key in the master, e.g. "garmin:123").
# events.csv (Analysis 3.10+; id from 3.11, when act_uids moved to event_activities.csv): one row per event, the
# user's events.csv columns, then what the data says about it (athlete/events.py, compute.event_results).
EVENT_COLUMNS = ['id', 'name', 'start', 'end', 'type', 'priority', 'sport', 'distance_km', 'elevation_m', 'target',
                 'result', 'status', 'notes', 'days_to_go', 'ctl_before', 'atl_before', 'tsb_before',
                 'act_n', 'act_hours', 'act_km', 'act_elev_m', 'act_tss',
                 'expected_temp_c']   # Analysis 3.55+ (ADR 0090)
# activities.csv (Analysis 3.11+): one row per session analysed, keyed by uid. source_ids: the uid and those of
# duplicates from other sources merged into it (each has a web page, schema.activity_url).
ACTIVITY_COLUMNS = ['uid', 'start', 'name', 'type', 'sport', 'hours', 'moving_hours', 'km', 'elev_m', 'tss',
                    'tss_method', 'np', 'avg_power', 'avg_hr', 'if', 'race', 'source', 'source_ids', 'corrected',
                    'recorded', 'device', 'power_meter', *SESSION_FIELDS, *SESSION_PEAKS]
# SESSION_FIELDS, SESSION_PEAKS: Analysis 3.41+ (ADR 0060), as in recent_activities.csv
# corrected (Analysis 3.21+): the fields the athlete corrected (activity_corrections.csv, ADR 0036), e.g. "sport tss"
# recorded, device (Analysis 3.29+, ADR 0043): the data types it holds, e.g. "hr speed distance", and the model
# power_meter (Analysis 3.39+, ADR 0056): the sensor its power came from, where the file names one
# event_activities.csv (Analysis 3.11+): which sessions each event was, one row per (event_id, uid) pair. matched_by:
# linked (event_activities.csv in the project folder) or how compute.race_matches found it.
EVENT_LINK_COLUMNS = ['event_id', 'uid', 'matched_by']
# weight.csv (Analysis 3.22+, ADR 0037): one row per day with a weigh-in, from the preferred source. Optional like the
# tables above: older runs lack it.
WEIGHT_COLUMNS = ['date', 'weight_kg', 'min_kg', 'max_kg', 'body_fat_pct', 'muscle_mass_kg']
# data_checks.csv (Analysis 3.30+, ADR 0044): data that looks wrong (domain/checks.py). Optional like the tables above
CHECK_COLUMNS = ['id', 'check', 'date', 'uids', 'message']
# zones.csv (Analysis 3.44+, ADR 0072): one row per session with samples (3.52+; rides and runs before); basis: power, speed or hr; anchor: the
# FTP (W), threshold speed (m/s) or LTHR its zones are fractions of. Optional like the tables above
ZONE_COLUMNS = ['uid', 'date', 'sport', 'basis', 'anchor', *(f'{z}_min' for z in ZONES)]
# durability.csv (Analysis 3.53+, ADR 0086): one row per ride of 75 minutes or more with power, second by second. fresh: started
# before 1,000 kJ; tired: after 1,500 kJ; blank without such an effort. The drift and its halves: steady rides only
DURABILITY_COLUMNS = ['uid', 'date', 'setting', 'work_kj', 'fresh_300s_w', 'tired_300s_w', 'fresh_1200s_w', 'tired_1200s_w',
                      'drift_pct', 'np_half1', 'np_half2', 'hr_half1', 'hr_half2']
# heat.csv (Analysis 3.55+, ADR 0090): the days with time in the heat, or with some adaptation left
HEAT_COLUMNS = ['date', 'warm_hours', 'heat_adapted']
METRICS_KEYS = ('as_of', 'thresholds', 'now', 'goal', 'gap_to_goal_ctl', 'baseline', 'last_28d', 'last_session',
                'tss_method_counts')
OTHER_FILES = ('metrics.json', 'run_meta.json', 'config_used.json')


# ---------------------------------------------------------------- reading a run (ADR 0034)
TABLES = {   # name -> file: every table a reader may ask for (rule 14: only trainingload.analysis names the files)
    'daily': 'daily_load.csv', 'weekly': 'weekly_summary.csv', 'ef': 'ef.csv',
    **{k: f'{k}.csv' for k in measures.DAILY}, 'recent': 'recent_activities.csv', 'power_curve': 'power_curve.csv',
    'events': 'events.csv', 'activities': 'activities.csv', 'event_links': 'event_activities.csv',
    'checks': 'data_checks.csv', 'zones': 'zones.csv', 'durability': 'durability.csv',
    'heat': 'heat.csv',
}
CONFIG_USED = 'config_used.json'


class Run:
    """One analysis run folder, read through its format. Every reader (the dashboard, the plan builder, the
    operations, the CLI) uses this rather than opening the run's files, so the format has one owner and a change to
    it shows up here and in its tests, not as a KeyError somewhere else.

      run = runs.Run(folder)      # or runs.latest(paths); check=True raises unless this toolkit can read it
      run.metrics, run.config, run.meta, run.as_of
      run.rows('daily')           # a table by name (TABLES): [] if this run has none
    """

    def __init__(self, folder, check_format=False):
        self.folder = os.path.abspath(folder)
        self.name = os.path.basename(self.folder.rstrip(os.sep))
        if check_format:
            check(self.folder)
        self._json = {}

    def _read(self, name):
        if name not in self._json:
            self._json[name] = files.read_json(os.path.join(self.folder, name)) or {}
        return self._json[name]

    @property
    def metrics(self):
        return self._read('metrics.json')

    @property
    def config(self):
        """The config the run was made with (config_used.json)."""
        return self._read(CONFIG_USED)

    @property
    def meta(self):
        return self._read('run_meta.json')

    @property
    def as_of(self):
        return self.metrics.get('as_of')

    def has(self, table):
        return os.path.exists(os.path.join(self.folder, TABLES[table]))

    def rows(self, table):
        """A table's rows as dicts, [] if this run has none (an older run). An unknown name is a bug: KeyError."""
        path = os.path.join(self.folder, TABLES[table])
        return files.read_csv(path) if os.path.exists(path) else []

    def zones(self):
        """{uid: dict(basis, minutes {zone: minutes})}: time in zones per session (Analysis 3.44+; sports
        other than rides and runs 3.52+), {} without."""
        return {r['uid']: dict(basis=r['basis'], minutes={z: float(r[f'{z}_min']) for z in ZONES}) for r in self.rows('zones')}

    def done(self):
        """The sessions done, as domain.matching reads them; event: 'test' or 'race' for one that was."""
        types = {e['id']: e['type'] for e in self.rows('events') if e.get('type') in ('test', 'race')}
        was = {x['uid']: types[x['event_id']] for x in self.rows('event_links') if x['event_id'] in types}
        return [dict(uid=a['uid'], date=date.fromisoformat(a['start'][:10]), sport=a['sport'], hours=to_float(a['hours']) or 0.0,
                     tss=to_float(a['tss']), name=a.get('name') or '',
                     event=was.get(a['uid']) or ('test' if names_test(a.get('name')) else None))
                for a in self.rows('activities')]

    def header(self, table):
        """A table's column names, also when it has no rows."""
        return files.read_csv_header(os.path.join(self.folder, TABLES[table]))

    def path(self, name):
        """Where a run file lives, for a writer (cli/analyse.py's config snapshot) or a page link."""
        return os.path.join(self.folder, name)


def is_run(folder):
    return os.path.isfile(os.path.join(folder, 'run_meta.json'))


def _made(paths, name, meta):
    """When a run was made, for ordering: (UTC time, the file's own time), as run_at is to the second. Runs before
    Analysis 3.32 recorded only local time, read in this computer's zone."""
    at = datetime.min.replace(tzinfo=timezone.utc)
    try:
        at = datetime.fromisoformat(meta.get('run_at_utc') or meta['run_at']).astimezone(timezone.utc)
    except (KeyError, TypeError, ValueError, OverflowError):
        pass   # no usable time: the oldest
    return at, os.stat(os.path.join(paths.runs, name, 'run_meta.json')).st_mtime_ns


def latest(paths, check_format=False):
    """The current run (latest_run), as a Run."""
    return Run(latest_run(paths), check_format)


def latest_run(paths):
    """The current run: the one made last. One made for a past day (tl analyse --as-of) counts only if nothing covers
    a later day, so looking back never replaces today's numbers."""
    found = _runs(paths)
    if not found:
        raise DataError('No analysis runs yet: run `tl analyse` first, or `tl setup` if you are starting out.')
    as_of = lambda r: str(r[1].get('as_of') or '')
    current = next((r for r in found if not r[1].get('back_dated')), None)   # newest first
    past = [r for r in found if r[1].get('back_dated') and (current is None or as_of(r) > as_of(current))]
    best = max(past, key=lambda r: (as_of(r), _made(paths, *r))) if past else current
    return os.path.join(paths.runs, best[0])


def latest_before(paths, day):
    """The newest run made before day ('YYYY-MM-DD'), as a Run, or None."""
    name = next((name for name, meta in _runs(paths) if '' < str(meta.get('run_at') or '')[:10] < day), None)
    return Run(os.path.join(paths.runs, name)) if name else None


def check(run_dir):
    """Raise DataError, saying what to do, unless run_dir is a run folder this toolkit can read. Runs written before
    the format was versioned count as format 1 when they have everything format 1 needs."""
    name = os.path.basename(run_dir.rstrip(os.sep))
    missing = [f for f in list(COLUMNS) + list(OTHER_FILES) if not os.path.exists(os.path.join(run_dir, f))]
    if missing:
        raise DataError(f'{name} is not a complete analysis run (missing {", ".join(missing)}). Run `tl analyse`.')
    meta = files.read_json(os.path.join(run_dir, 'run_meta.json')) or {}
    fmt = meta.get('run_format', 1)
    made_by = f"Analysis {meta.get('analysis_version', '?')}"
    if fmt > RUN_FORMAT:
        raise DataError(f'{name} was written by a newer toolkit ({made_by}, run format {fmt}); this one reads format '
                        f'{RUN_FORMAT}. Update the toolkit, or run `tl analyse` with this one.')
    problems = []
    for f, cols in COLUMNS.items():
        if cols is None:
            continue
        have = set(files.read_csv_header(os.path.join(run_dir, f)))
        gone = [c for c in cols if c not in have and c not in OPTIONAL_COLUMNS.get(f, ())]
        if gone:
            problems.append(f'{f} lacks {", ".join(gone)}')
    m = files.read_json(os.path.join(run_dir, 'metrics.json')) or {}
    gone = [k for k in METRICS_KEYS if k not in m]
    if gone:
        problems.append(f'metrics.json lacks {", ".join(gone)}')
    if problems:
        raise DataError(f'{name} ({made_by}) is not in the run format this toolkit reads: {"; ".join(problems)}. '
                        'Run `tl analyse` for a new run.')
    return fmt


# ---------------------------------------------------------------- pruning (ADR 0012)
KEEP_LAST = 10
WRITTEN = set(COLUMNS) | set(OTHER_FILES) | {'summary.md', 'dashboard.html', 'charts'} | set(TABLES.values())   # what a run holds when we write it


_heads: dict = {}   # {run_meta.json: ((its time, its size), what _runs needs of it)}


def _head(path):
    """What says when a run was made and for which day. Read once while the file stays the same: finding the current run
    reads every run's, several times a command."""
    try:
        s = os.stat(path)
    except OSError:
        return None
    if path not in _heads or _heads[path][0] != (s.st_mtime_ns, s.st_size):
        meta = files.read_json(path) or {}
        _heads[path] = (s.st_mtime_ns, s.st_size), {k: meta[k] for k in ('as_of', 'run_at', 'run_at_utc', 'back_dated') if k in meta}
    return _heads[path][1]


def _runs(paths):
    """[(folder name, those of its run_meta)] for every folder that is an analysis run (has run_meta.json), newest first."""
    out = []
    if os.path.isdir(paths.runs):
        for name in os.listdir(paths.runs):
            meta = _head(os.path.join(paths.runs, name, 'run_meta.json'))
            if meta:
                out.append((name, meta))
    return sorted(out, key=lambda r: _made(paths, *r), reverse=True)


def _pinned_by_plans(paths):
    """Run folder names a plan names in plan.json -> analysis_run (its projection starts from that run)."""
    out = set()
    if os.path.isdir(paths.plans):
        for folder in [os.path.join(paths.plans, n) for n in os.listdir(paths.plans)] + plan_folders.archived(paths):
            try:
                pj = files.read_json(os.path.join(folder, 'plan.json')) or {}
            except ValueError:
                continue
            if isinstance(pj, dict) and isinstance(pj.get('analysis_run'), str):
                out.add(pj['analysis_run'])
    return out


def prune_plan(paths, keep_last=KEEP_LAST):
    """Which runs to keep and which could go. Kept: the newest keep_last; the newest run of each month (by as-of
    date), so the long-term record stays; any run a plan is pinned to; any run holding files the toolkit didn't
    write (your commentary). Returns (keep: [(name, reason)], drop: [(name, bytes)])."""
    keep_last = max(1, keep_last)   # never the newest: dashboard.html is built from it
    all_runs = _runs(paths)
    now = os.path.basename(latest_run(paths)) if all_runs else None   # not always the newest made (--as-of)
    pinned = _pinned_by_plans(paths)
    month_seen, keep, drop = set(), [], []
    for i, (name, meta) in enumerate(all_runs):
        month = str(meta.get('as_of', ''))[:7]
        extra = sorted(n for n in set(os.listdir(os.path.join(paths.runs, name))) - WRITTEN if not n.startswith('.'))
        why = ('one of the newest' if i < keep_last else
               'the current one' if name == now else
               'a plan starts from it' if name in pinned else
               f'has your files ({", ".join(extra[:2])})' if extra else
               f'newest run of {month}' if month not in month_seen else None)
        month_seen.add(month)
        if why:
            keep.append((name, why))
        else:
            drop.append((name, _size(os.path.join(paths.runs, name))))
    return keep, drop


def _size(folder):
    """The bytes deleting it frees: not those of a file another run shares (share)."""
    at = [os.stat(os.path.join(d, f)) for d, _, fs in os.walk(folder) for f in fs]
    return sum(s.st_size for s in at if s.st_nlink < 2)


def share(paths):
    """Keep one copy of a table or chart that several runs hold byte for byte (ADR 0073): most of a run is the history
    the day before's had too. Each run still has all its files, under the same names, and deleting one leaves the
    others' alone. Returns the bytes freed. Only what report.py writes and nobody edits: never your notes, the summary
    or the dashboard."""
    by_size, freed = {}, 0   # (name, size) -> [path of each different content]
    for name, _ in reversed(_runs(paths)):
        folder = os.path.join(paths.runs, name)
        charts = os.path.join(folder, 'charts')
        held = [t for t in TABLES.values()] + [os.path.join('charts', c) for c in
                                               (sorted(os.listdir(charts)) if os.path.isdir(charts) else ()) if c.endswith('.png')]
        for f in held:
            p = os.path.join(folder, f)
            if not os.path.isfile(p) or os.path.islink(p):
                continue
            size = os.path.getsize(p)
            twins = by_size.setdefault((f, size), [])
            if any(files.share(p, t) for t in twins if not os.path.samefile(p, t)):
                freed += size
            elif not any(os.path.samefile(p, t) for t in twins):
                twins.append(p)
    return freed


def discard(folder):
    """Remove a run folder whose analysis failed part-way."""
    shutil.rmtree(folder, ignore_errors=True)


def delete(paths, names):
    """Delete these run folders (names from prune_plan's drop list). Refuses anything that isn't a run folder."""
    for name in names:
        folder = os.path.join(paths.runs, name)
        if os.path.dirname(os.path.abspath(folder)) != os.path.abspath(paths.runs) or \
                not os.path.exists(os.path.join(folder, 'run_meta.json')):
            raise DataError(f'{name} is not an analysis run folder; not deleted.')
        shutil.rmtree(folder)
