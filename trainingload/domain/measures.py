"""The daily measures: everything the toolkit needs to know of each besides its columns, which are part of the format
sources are read into (schema.DAILY; changing that file has every import read again, this one doesn't).

To add one (a core temperature, say): its columns in schema.DAILY and a line here. The store, pulls, the gaps `tl status`
reports, coverage in a run and the export then have it; what the analysis makes of it is up to analysis/compute.py.
"""
from typing import NamedTuple


class Measure(NamedTuple):
    first_pull_days: int   # history asked for when a source is new
    table: str             # its table in an export
    title: str
    row: str               # what one row is


DAILY = {
    'hrv': Measure(365, 'hrv', 'Heart rate variability', 'night'),
    'rhr': Measure(3650, 'resting_hr', 'Resting heart rate', 'day'),
    'sleep': Measure(730, 'sleep', 'Sleep', 'night'),
    'weight': Measure(3650, 'weight', 'Weight', 'day with a weigh-in'),
}
