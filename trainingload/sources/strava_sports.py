"""Strava's sport names as the toolkit's: for the Strava adapters and others that use the same names (WHOOP), without
the rest of the Strava API adapter."""
import re

# Strava sport_type / type (letters only, lowercased, so "Virtual Ride" and "VirtualRide" match) -> canonical sport
SPORT_MAP = {
    'ride': 'ride', 'virtualride': 'virtual_ride', 'mountainbikeride': 'mtb_ride', 'gravelride': 'gravel_ride',
    'ebikeride': 'ebike_ride', 'emountainbikeride': 'ebike_ride', 'velomobile': 'ride', 'handcycle': 'ride',
    'run': 'run', 'trailrun': 'trail_run', 'virtualrun': 'virtual_run',
    'walk': 'walk', 'hike': 'hike', 'yoga': 'yoga', 'pilates': 'pilates', 'workout': 'other',
    'swim': 'swim', 'rowing': 'row', 'virtualrow': 'row', 'weighttraining': 'strength', 'crossfit': 'strength',
    'highintensityintervaltraining': 'strength', 'elliptical': 'elliptical', 'stairstepper': 'elliptical',
    'alpineski': 'alpine_ski', 'backcountryski': 'alpine_ski', 'snowboard': 'alpine_ski', 'nordicski': 'nordic_ski',
    'rollerski': 'nordic_ski', 'snowshoe': 'snowshoe', 'rockclimbing': 'climb', 'tennis': 'racket',
    'pickleball': 'racket', 'badminton': 'racket', 'squash': 'racket', 'racquetball': 'racket', 'tabletennis': 'racket',
    'padel': 'racket',
}


def sport(name, trainer=False):
    s = SPORT_MAP.get(re.sub(r'[^a-z]', '', (name or '').lower()), 'unknown')
    return {'ride': 'indoor_ride', 'run': 'treadmill_run'}.get(s, s) if trainer else s
