"""The folder layout, in one place. Everything that reads or writes the user's folders gets a Paths.

Pass a Paths built on another root (Paths('/tmp/x')) to run the toolkit against a different tree; tests do this.
Only trainingload.store may use the raw-data attributes (raw, extracts, master, manifest), only
trainingload.athlete.config may use config_file (and the clock, for the time zone), only trainingload.athlete.events may use events_file (and
event_links its event_links_file), only trainingload.athlete.activity_corrections may use activity_corrections_file, and
only trainingload.athlete.data_reviews may use data_reviews_file:
tools/check_architecture.py enforces them.
"""
import os
from dataclasses import dataclass

from trainingload.platform.errors import ConfigError

POINTER = 'data-folder.txt'
REPO_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))


@dataclass(frozen=True)
class Paths:
    root: str = REPO_ROOT

    # ---- raw data: owned by trainingload.store
    @property
    def raw(self): return os.path.join(self.root, '01_Raw fitness files')

    @property
    def extracts(self): return os.path.join(self.raw, 'extracts')

    @property
    def master(self): return os.path.join(self.raw, 'master')

    @property
    def manifest(self): return os.path.join(self.raw, 'manifest.json')

    # ---- incoming files, before ingest: read by trainingload.connectors.inbox
    @property
    def inbox(self): return os.path.join(self.root, '01_Raw fitness files', 'inbox')

    # ---- outputs
    @property
    def runs(self): return os.path.join(self.root, '02_Fitness analysis')

    @property
    def plans(self): return os.path.join(self.root, '03_Training plan')

    @property
    def dashboard_copy(self): return os.path.join(self.root, 'Dashboard.html')
    @property
    def serve_link(self): return os.path.join(self.root, 'tl-serve-open.html')   # tl serve's link, while it runs

    # ---- configuration: owned by trainingload.athlete.config
    @property
    def config_file(self): return os.path.join(self.root, 'scripts', 'config.json')

    # ---- races and other events (a spreadsheet the user edits): owned by trainingload.athlete.events
    @property
    def events_file(self): return os.path.join(self.root, 'events.csv')

    @property
    def event_links_file(self): return os.path.join(self.root, 'event_activities.csv')

    # ---- the athlete's corrections to activities (ADR 0036): owned by trainingload.athlete.activity_corrections
    @property
    def activity_corrections_file(self): return os.path.join(self.root, 'activity_corrections.csv')

    # ---- data-check findings the athlete calls fine (ADR 0044): owned by trainingload.athlete.data_reviews
    @property
    def data_reviews_file(self): return os.path.join(self.root, 'data_reviews.csv')

    # ---- every change written to the files above or a plan, one line each: owned by trainingload.platform.changelog
    @property
    def change_log(self): return os.path.join(self.root, 'change_log.jsonl')

    # ---- held while a change is written to the files above or a plan (ops, platform/lock.py)
    @property
    def changes_lock(self): return os.path.join(self.root, '.tl-changes.lock')


def default():
    """The data folder: TRAININGLOAD_ROOT, else the one data-folder.txt names, else the folder this code is in.
    Installed without -e, the code is among Python's own packages, which is no place for anyone's data: then it has to
    be said."""
    root = os.environ.get('TRAININGLOAD_ROOT') or _named()
    if not root and not os.path.isfile(os.path.join(REPO_ROOT, 'scripts', 'tl.py')):
        raise ConfigError('tl is installed without a project folder. Set TRAININGLOAD_ROOT to the folder for your data, '
                          'or install from the toolkit\'s folder with: pip install -e .')
    return Paths(root or REPO_ROOT)


def _named():
    """The folder data-folder.txt (beside this code, git-ignored) names, or None without one. A folder that isn't there
    is an error: starting afresh somewhere else would look as if all the data had gone (ADR 0048)."""
    pointer = os.path.join(REPO_ROOT, POINTER)
    try:
        with open(pointer, encoding='utf-8-sig') as f:
            named = f.read().strip()
    except FileNotFoundError:
        return None
    folder = os.path.join(REPO_ROOT, os.path.expanduser(named))
    if not named or not os.path.isdir(folder):
        raise ConfigError(f'{pointer} names the data folder {named!r}, which is not there. Correct it if the folder '
                          'has moved, or connect the disk it is on.')
    return os.path.normpath(folder)
