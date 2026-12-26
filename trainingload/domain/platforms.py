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


# How to get your history out of each platform as a file, for tl setup and Import on the dashboard: (source, what to do,
# what comes with it). No key or developer account needed for any of these.
EXPORTS = (
    ('garmin', 'On garmin.com, sign in and open Account → Data Management → Export Your Data, then Request Data Export. Garmin emails a link to a zip, '
               'usually within a few days.', 'Every activity’s summary, sleep and resting heart rate. A Garmin key gives more: HRV, power curves and second-by-second data.'),
    ('strava', 'On strava.com, open Settings → My Account → Download or delete your account → Request your archive (nothing is deleted). Strava emails a link to a '
               'zip, usually within hours.', 'Every activity, with its recording.'),
    ('trainingpeaks', 'On trainingpeaks.com, open Settings → Export Data → Workout Summary, choose up to 12 months and press Export. Once for each year.',
     'The workouts you did, by day: time, distance, power, heart rate and how you rated them.'),
    ('whoop', 'In the WHOOP app, open App Settings → Data Export. WHOOP emails a link to a zip.', 'HRV, resting heart rate, sleep and workouts.'),
    ('apple_health', 'On your iPhone, open Health, tap your profile picture, then Export All Health Data, and send the zip to this computer.',
     'Workouts, weigh-ins, sleep and resting heart rate.'),
)
FILES = 'Activity files from any watch or app: FIT, TCX or GPX.'


def exports():
    """EXPORTS for a page: [{source, name, steps, gives}]."""
    return [dict(source=k, name=label(k), steps=steps, gives=gives) for k, steps, gives in EXPORTS]
