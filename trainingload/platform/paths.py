"""The folder layout, in one place. Everything that reads or writes the user's folders gets a Paths.

Pass a Paths built on another root (Paths('/tmp/x')) to run the toolkit against a different tree; tests do this.
Only trainingload.store may use the raw-data attributes (raw, extracts, master, manifest), only
trainingload.athlete.config may use config_file (and the clock, for the time zone), only trainingload.athlete.events may use events_file (and the clock, for trips' zones; and
event_links its event_links_file), only trainingload.athlete.activity_corrections may use activity_corrections_file, and
only trainingload.athlete.data_reviews may use data_reviews_file, and only trainingload.athlete.availability may use
availability_file, and only trainingload.athlete.dashboard_layout may use dashboard_layout_file, only
trainingload.athlete.injuries injuries_file, only trainingload.athlete.alcohol alcohol_file, and only trainingload.athlete.lab_tests lab_tests_file:
tools/check_architecture.py enforces them.
"""
import os
from dataclasses import dataclass

from trainingload.platform import windows
from trainingload.platform.errors import ConfigError

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

# the names used until 2026-12-17 (ADR 0050)
BEFORE = {'raw': '01_Raw fitness files', 'analysis': '02_Fitness analysis', 'plans': '03_Training plan',
          'dashboard.html': 'Dashboard.html', 'notes.md': 'LOCAL_NOTES.md'}


@dataclass(frozen=True)
class Paths:
    root: str = REPO_ROOT

    def _named(self, name):
        """The folder or file of this name, or the one under its name before (BEFORE) where that is the only one: an
        older data folder or backup works as it is."""
        here, old = os.path.join(self.root, name), os.path.join(self.root, BEFORE[name])
        return old if not os.path.exists(here) and os.path.exists(old) else here

    # ---- raw data: owned by trainingload.store
    @property
    def raw(self): return self._named('raw')

    @property
    def extracts(self): return os.path.join(self.raw, 'extracts')

    @property
    def master(self): return os.path.join(self.raw, 'master')

    @property
    def manifest(self): return os.path.join(self.raw, 'manifest.json')

    # ---- incoming files, before ingest: read by trainingload.connectors.inbox
    @property
    def inbox(self): return os.path.join(self.raw, 'inbox')

    # ---- the athlete's letters, notes and photos, in any sub-folders: read by trainingload.ops.documents (ADR 0049)
    @property
    def documents(self): return os.path.join(self.root, 'documents')

    # ---- FIT files the athlete puts here for the FIT tools to work on (ADR 0051): read and written by trainingload.ops.fit
    @property
    def fit_files(self): return os.path.join(self.root, 'fit')

    @property
    def notes(self): return self._named('notes.md')   # the athlete's own notes; nothing reads them but a backup

    # ---- outputs
    @property
    def runs(self): return self._named('analysis')

    @property
    def plans(self): return self._named('plans')

    @property
    def dashboard_copy(self): return self._named('dashboard.html')
    @property
    def serve_link(self): return os.path.join(self.root, 'tl-serve-open.html')   # tl serve's link, while it runs

    # ---- configuration: owned by trainingload.athlete.config
    @property
    def config_file(self):
        """config.json, or scripts/config.json where it was kept before and there is no other (ADR 0048): an older
        data folder or backup works as it is."""
        here = os.path.join(self.root, 'config.json')
        return self.config_file_before if not os.path.exists(here) and os.path.exists(self.config_file_before) else here

    @property
    def config_file_before(self): return os.path.join(self.root, 'scripts', 'config.json')

    # ---- races and other events (a spreadsheet the user edits): owned by trainingload.athlete.events
    @property
    def events_file(self): return os.path.join(self.root, 'events.csv')

    @property
    def routes(self): return os.path.join(self.root, 'routes')   # their GPX files: trainingload.athlete.routes (ADR 0113)

    @property
    def availability_file(self): return os.path.join(self.root, 'availability.csv')   # your time (ADR 0064)

    # ---- the athlete's own calendar (ADR 0076): owned by trainingload.athlete.personal_calendar
    @property
    def calendar_events_file(self): return os.path.join(self.root, 'calendar_events.json')   # as last fetched

    @property
    def calendar_choices_file(self): return os.path.join(self.root, 'calendar_choices.csv')

    @property
    def event_links_file(self): return os.path.join(self.root, 'event_activities.csv')

    # ---- the athlete's corrections to activities (ADR 0036): owned by trainingload.athlete.activity_corrections
    @property
    def activity_corrections_file(self): return os.path.join(self.root, 'activity_corrections.csv')

    # ---- data-check findings the athlete calls fine (ADR 0044): owned by trainingload.athlete.data_reviews
    @property
    def data_reviews_file(self): return os.path.join(self.root, 'data_reviews.csv')

    # ---- past and recurring injuries (ADR 0087): owned by trainingload.athlete.injuries
    @property
    def injuries_file(self): return os.path.join(self.root, 'injuries.csv')

    # ---- days with alcohol, or none (ADR 0116): owned by trainingload.athlete.alcohol
    @property
    def alcohol_file(self): return os.path.join(self.root, 'alcohol.csv')

    # ---- tests done in a laboratory (ADR 0096): owned by trainingload.athlete.lab_tests
    @property
    def lab_tests_file(self): return os.path.join(self.root, 'lab_tests.csv')

    # ---- how the athlete arranged the dashboard (ADR 0085): owned by trainingload.athlete.dashboard_layout
    @property
    def dashboard_layout_file(self): return os.path.join(self.root, 'dashboard_layout.json')

    # ---- every change written to the files above or a plan, one line each: owned by trainingload.platform.changelog
    @property
    def change_log(self): return os.path.join(self.root, 'change_log.jsonl')

    # ---- those files as they were before each change (ADR 0071): owned by trainingload.ops.history
    @property
    def history(self): return os.path.join(self.root, 'history')

    # ---- when the daily refresh last ran, and how it went (ADR 0107): trainingload.cli.schedule
    @property
    def schedule_file(self): return os.path.join(self.root, '.tl-schedule.json')

    # ---- held while a change is written to the files above or a plan (ops, platform/lock.py)
    @property
    def changes_lock(self): return os.path.join(self.root, '.tl-changes.lock')


def default():
    """The data folder: TRAININGLOAD_ROOT, else data/ in the toolkit's folder (made here the first time). Data kept
    beside the code, as it was before data/ (ADR 0048), is used where it is. Data in both places is an error: choosing
    one would look as if the rest had gone. Installed without -e, the code is among Python's own packages, which is no
    place for anyone's data: then it has to be said."""
    root = os.environ.get('TRAININGLOAD_ROOT')
    if root:
        return Paths(root)
    if not os.path.isfile(os.path.join(REPO_ROOT, 'scripts', 'tl.py')):
        raise ConfigError('tl is installed without a project folder. Set TRAININGLOAD_ROOT to the folder for your data, '
                          'or install from the toolkit\'s folder with: pip install -e .')
    data = os.path.join(REPO_ROOT, 'data')
    beside, inside = _holds(REPO_ROOT), _holds(data)
    if beside and inside:
        raise ConfigError(f'There is data in two places: {", ".join(beside)} in {REPO_ROOT}, and {", ".join(inside)} in '
                          f'{data}. Move what you want to keep into data/, or set TRAININGLOAD_ROOT to the folder to use.')
    if beside:
        return Paths(REPO_ROOT)
    if not os.path.isdir(data):
        os.makedirs(data, mode=0o700)
        if windows.here:   # which ignores the mode
            windows.make_private(data)
    return Paths(data)


def unused_names(paths):
    """The old names still beside the new ones, which are the ones used: [(old, new)]. Not where they are one and the same
    (Dashboard.html and dashboard.html, on most Macs)."""
    pairs = [(os.path.join(paths.root, old), os.path.join(paths.root, new)) for new, old in BEFORE.items()]
    return [(os.path.basename(o), os.path.basename(n)) for o, n in pairs
            if os.path.exists(o) and os.path.exists(n) and not os.path.samefile(o, n)]


def _holds(folder):
    """Which of the athlete's files and folders are in this folder."""
    p = Paths(folder)
    return [os.path.relpath(x, folder) for x in (p.raw, p.runs, p.plans, p.config_file, p.events_file, p.event_links_file,
                                                 p.activity_corrections_file, p.data_reviews_file, p.availability_file, p.calendar_choices_file, p.dashboard_layout_file, p.injuries_file, p.lab_tests_file, p.alcohol_file,
                                                 p.change_log)
            if os.path.exists(x)]
