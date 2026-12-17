"""Pure: what an event demands (ADR 0024). One profile per events.csv discipline, and the zone tables that turn a
plan's zone minutes into watts, pace and heart rate.

The numbers are editable defaults, not evidence: peer-reviewed time-in-zone data doesn't exist for most event types
(data/reports/Adaptive training plan design.md, "Event demands"). What is evidenced: a taper of about two weeks that cuts
volume by 41-60% and keeps intensity (Bosquet 2007); polarised and pyramidal distributions do equally well (Rosenblat
2025), so the distributions below are soft targets; for long events, volume and long-session time matter more than
intensity. Zones are the same six buckets for every sport; each sport anchors them to its own threshold.
"""
from typing import Any

from trainingload.platform.errors import DataError

ZONES = ('z1', 'z2', 'z3', 'z4', 'z5', 'z6')
ZONE_NAMES = {'z1': 'Recovery', 'z2': 'Endurance', 'z3': 'Tempo / sweet spot', 'z4': 'Threshold', 'z5': 'VO2max',
              'z6': 'Anaerobic / sprint'}
# intensity factor at a typical effort in each zone, to estimate TSS (100 x IF^2 per hour): cycling and other sports
# by power (IF = NP / FTP), running by speed (IF = speed / threshold speed, as rTSS scores it)
ZONE_IF = {'z1': 0.50, 'z2': 0.65, 'z3': 0.83, 'z4': 0.97, 'z5': 1.12, 'z6': 1.35}
ZONE_IF_RUN = {'z1': 0.72, 'z2': 0.83, 'z3': 0.915, 'z4': 0.985, 'z5': 1.06, 'z6': 1.15}
# zone bounds as fractions of the anchor, each zone starting where the one below ends: power (% FTP; Coggan), running speed (% threshold speed; close to Daniels'
# E/M/T/I/R) and heart rate (% LTHR; Friel). A bound of None is open.
BOUNDS = {
    'power': {'z1': (None, 0.55), 'z2': (0.55, 0.75), 'z3': (0.75, 0.90), 'z4': (0.90, 1.05), 'z5': (1.05, 1.20), 'z6': (1.20, None)},
    'speed': {'z1': (None, 0.78), 'z2': (0.78, 0.88), 'z3': (0.88, 0.95), 'z4': (0.95, 1.02), 'z5': (1.02, 1.10), 'z6': (1.10, None)},
    'hr': {'z1': (None, 0.81), 'z2': (0.81, 0.89), 'z3': (0.89, 0.93), 'z4': (0.93, 0.99), 'z5': (0.99, 1.06), 'z6': (1.06, None)},
}

# zone time fractions per phase (taper keeps the specific phase's intensity, with less volume)
_BASE = {'z1': .10, 'z2': .80, 'z3': .08, 'z4': .02}
STEADY_LONG = {'base': _BASE, 'build': {'z1': .10, 'z2': .70, 'z3': .12, 'z4': .06, 'z5': .02},
               'specific': {'z1': .10, 'z2': .68, 'z3': .15, 'z4': .05, 'z5': .02}}
MARATHON = {'base': _BASE, 'build': {'z1': .10, 'z2': .68, 'z3': .12, 'z4': .07, 'z5': .03},
            'specific': {'z1': .10, 'z2': .63, 'z3': .17, 'z4': .07, 'z5': .03}}
MIXED = {'base': _BASE, 'build': {'z1': .10, 'z2': .66, 'z3': .10, 'z4': .08, 'z5': .05, 'z6': .01},
         'specific': {'z1': .10, 'z2': .64, 'z3': .10, 'z4': .09, 'z5': .05, 'z6': .02}}
SURGY = {'base': _BASE, 'build': {'z1': .12, 'z2': .68, 'z3': .04, 'z4': .07, 'z5': .07, 'z6': .02},
         'specific': {'z1': .12, 'z2': .66, 'z3': .03, 'z4': .06, 'z5': .09, 'z6': .04}}
STEADY_HARD = {'base': _BASE, 'build': {'z1': .10, 'z2': .68, 'z3': .08, 'z4': .10, 'z5': .04},
               'specific': {'z1': .10, 'z2': .64, 'z3': .08, 'z4': .13, 'z5': .05}}

# discipline -> sport group, typical duration (h), taper weeks, long session (fraction of the event's duration, and a
# cap in hours; a fixed target in hours where the event is short), distribution, what the specific phase is for
PROFILES = {
    'crit':       dict(sport='bike', duration_h=1.0,  taper_weeks=1, long_h=2.5, dist=SURGY,
                       specific='30/15s, sprints and over-unders; repeated surges'),
    'mtb_xc':     dict(sport='bike', duration_h=1.5,  taper_weeks=1, long_h=3.0, dist=SURGY,
                       specific='short climbs at VO2max, surges, technical skills'),
    'time_trial': dict(sport='bike', duration_h=0.75, taper_weeks=1, long_h=2.5, dist=STEADY_HARD,
                       specific='long threshold at race power, in race position'),
    'hill_climb': dict(sport='bike', duration_h=0.5,  taper_weeks=1, long_h=2.5, dist=STEADY_HARD,
                       specific='threshold and VO2max climbs at race duration'),
    'road_race':  dict(sport='bike', duration_h=3.5,  taper_weeks=2, long_frac=1.0, long_cap_h=5.0, dist=MIXED,
                       specific='threshold and VO2max efforts after 2-3 h of riding'),
    'gran_fondo': dict(sport='bike', duration_h=5.0,  taper_weeks=2, long_frac=0.85, long_cap_h=6.0, dist=STEADY_LONG,
                       specific='tempo and sweet spot, climbs at threshold, fuelling practice'),
    'gravel':     dict(sport='bike', duration_h=6.0,  taper_weeks=2, long_frac=0.8, long_cap_h=6.0, dist=STEADY_LONG,
                       specific='tempo and sweet spot on rough terrain, fuelling practice'),
    'ultra_bike': dict(sport='bike', duration_h=24.0, taper_weeks=2, long_frac=0.5, long_cap_h=10.0, dist=STEADY_LONG,
                       specific='back-to-back long days, an overnight ride, efforts late in long rides, kit and '
                                'fuelling rehearsal'),
    '5k':         dict(sport='run', duration_h=0.4,  taper_weeks=1, long_h=1.25, dist=SURGY,
                       specific='intervals at 5k-3k pace, threshold runs, strides'),
    '10k':        dict(sport='run', duration_h=0.8,  taper_weeks=1, long_h=1.5, dist=SURGY,
                       specific='intervals at 10k-5k pace, threshold runs, strides'),
    'half':       dict(sport='run', duration_h=1.8,  taper_weeks=2, long_frac=1.0, long_cap_h=2.25, dist=MIXED,
                       specific='threshold intervals, half-marathon pace in long runs'),
    'marathon':   dict(sport='run', duration_h=3.8,  taper_weeks=2, long_frac=0.8, long_cap_h=3.0, dist=MARATHON,
                       specific='marathon-pace blocks inside long runs, threshold'),
    'trail':      dict(sport='run', duration_h=4.0,  taper_weeks=2, long_frac=0.6, long_cap_h=4.5, dist=STEADY_LONG,
                       specific='climbing and descending on race-like terrain, fuelling'),
    'ultra_run':  dict(sport='run', duration_h=12.0, taper_weeks=2, long_frac=0.5, long_cap_h=5.0, dist=STEADY_LONG,
                       specific='back-to-back long runs, race terrain and vert, night running, gut training'),
}
# a race without a discipline: a guess from its sport and duration
DEFAULT_BY_SPORT = {'bike': [(1.5, 'crit'), (4.0, 'road_race'), (8.0, 'gran_fondo'), (None, 'ultra_bike')],
                    'run': [(0.5, '5k'), (1.2, '10k'), (2.5, 'half'), (4.5, 'marathon'), (None, 'ultra_run')]}


def discipline_for(event):
    """(discipline, how it was chosen) for an events.csv race."""
    if event.get('discipline'):
        return event['discipline'], 'events.csv'
    if event.get('type') == 'test':   # a test as the goal (ADR 0035): threshold work, as for a short steady race
        return ('10k' if event.get('sport') == 'run' else 'time_trial'), 'a test: threshold work'
    sport = event.get('sport') if event.get('sport') in DEFAULT_BY_SPORT else 'bike'
    dur = event.get('duration_h')
    if dur is None:   # no duration either: the most common long event of that sport
        return ('marathon' if sport == 'run' else 'gran_fondo'), f'guessed from sport {sport} (no duration_h)'
    name = next(n for upto, n in DEFAULT_BY_SPORT[sport] if upto is None or dur <= upto)
    return name, f'guessed from sport {sport} and {dur:g} h'


def require_supported(event):
    """A goal the generator has no plan for (swimming, triathlon) is refused rather than planned as a bike event."""
    if event.get('sport') in ('swim', 'multi', 'other') and not event.get('discipline'):
        raise DataError(f"Plans can be generated for cycling and running events; {event['name']} is sport "
                        f"{event['sport']}. Write its plan by hand (examples/plan/), or give the event a discipline "
                        'to plan for that part of it.')


def profile(event):
    """The event's demand profile: the discipline's defaults with the event's own duration."""
    disc, how = discipline_for(event)
    p = dict(PROFILES[disc], discipline=disc, chosen_by=how)
    p['duration_h'] = event.get('duration_h') or p['duration_h']
    p['duration_from'] = 'events.csv' if event.get('duration_h') else 'typical for the discipline'
    p['long_target_h'] = round(p['long_h'] if 'long_h' in p else min(p['long_frac'] * p['duration_h'], p['long_cap_h']), 2)
    return p


def zone_table(sport, th):
    """Zones in units the athlete trains by, from thresholds th (ftp_w, lthr, run_threshold_pace in s/km, run_ftp_w,
    run_lthr): {zone: {'name', 'watts': (lo, hi), 'pace_s_per_km': (slow, fast), 'hr': (lo, hi)}}; units without a
    threshold are left out."""
    ftp = th.get('run_ftp_w') if sport == 'run' else th.get('ftp_w')
    lthr = (th.get('run_lthr') or th.get('lthr')) if sport == 'run' else th.get('lthr')
    pace = th.get('run_threshold_pace') if sport == 'run' else None
    scale = lambda anchor, b: tuple(None if f is None else round(anchor * f) for f in b)
    out = {}
    for z in ZONES:
        row: dict[str, Any] = {'name': ZONE_NAMES[z]}
        if ftp:
            row['watts'] = scale(ftp, BOUNDS['power'][z])
        if pace:   # faster than threshold speed = a smaller number of seconds per km
            lo, hi = BOUNDS['speed'][z]
            row['pace_s_per_km'] = (None if lo is None else round(pace / lo), None if hi is None else round(pace / hi))
        if lthr:
            row['hr'] = scale(lthr, BOUNDS['hr'][z])
        out[z] = row
    return out


def tss_per_hour(dist, sport='bike'):
    """Estimated TSS per hour of a zone distribution, scored as the analysis scores the sport."""
    table = ZONE_IF_RUN if sport == 'run' else ZONE_IF
    return sum(f * 100 * table[z] ** 2 for z, f in dist.items())
