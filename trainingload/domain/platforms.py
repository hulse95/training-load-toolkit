"""The platforms and devices data comes from: each one's name, and which of them a week's readings are from. Pure.

A source is a short key ("garmin", "apple_health"). One without an entry in NAMES works all the same, under its key's
own words. Two devices measure one night differently (WHOOP takes HRV in deep sleep, Garmin over the whole night), so a
reading is only judged against others from the same device (ADR 0102).
"""
from collections import Counter
from datetime import timedelta

NAMES = {'garmin': 'Garmin', 'strava': 'Strava', 'apple_health': 'Apple Health', 'whoop': 'WHOOP', 'coros': 'COROS',
         'trainingpeaks': 'TrainingPeaks', 'intervals': 'Intervals.icu', 'config': 'config.json', 'computed': 'computed',
         'file': 'activity files', 'manual': 'added by hand'}


def label(source):
    """Source key -> display name: garmin -> Garmin, polar_flow -> Polar Flow, None -> ''."""
    return NAMES.get(source, (source or '').replace('_', ' ').title())


def of_the_week(sources, as_of):
    """The device most of the last 7 days' readings are from (the newest, when equal), else the newest reading's.
    sources: {date: source}; None when there are none."""
    days = sorted((day for day in sources if day <= as_of), reverse=True)
    week = [sources[day] for day in days if day > as_of - timedelta(days=7)]
    return Counter(week).most_common(1)[0][0] if week else sources[days[0]] if days else None
