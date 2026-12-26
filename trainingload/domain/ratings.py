"""The athlete's own rating of a session, from each platform's scale to one (ADR 0092, 0101): effort 0 to 10, and feel from
1 (very weak) to 5 (very strong).

Platforms ask the same two questions and write the answers differently, some with feel the other way round, so each scale
is written down here and no adapter does its own sums. A value off its scale is no rating: 255 is a FIT file's "not
given", and an effort of 0 is one nobody chose."""

EFFORT_MAX = {'garmin': 100, 'strava': 10, 'trainingpeaks': 10}   # the number that means as hard as it gets
FEEL_ENDS = {'garmin': (0, 100), 'suunto': (1, 5), 'trainingpeaks': (9, 1)}   # (worst, best); worst is the larger where 1 is best
FIELDS = ('rated_effort', 'rated_feel', 'rated_source')  # one answer: kept, lent and shown together


def convert(platform, effort=None, feel=None):
    """{rated_effort, rated_feel}, those given, from numbers on the platform's scales. A FIT file's are Garmin's."""
    number = lambda v: isinstance(v, (int, float)) and not isinstance(v, bool)
    out = {}
    if number(effort) and 0 < effort <= EFFORT_MAX[platform]:
        out['rated_effort'] = round(10 * effort / EFFORT_MAX[platform], 1)
    if number(feel):
        worst, best = FEEL_ENDS[platform]
        if min(worst, best) <= feel <= max(worst, best):
            out['rated_feel'] = round(4 * (feel - worst) / (best - worst)) + 1
    return out


def rated(a):
    return any(a.get(k) is not None for k in FIELDS[:2])
