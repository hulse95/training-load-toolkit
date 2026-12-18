"""Change the sport: every session and lap, and the sport message, get the same sport and sub-sport."""
from trainingload.fittools import edit, profile as P
from trainingload.platform import fit
from trainingload.platform.errors import DataError


def codes(name=None, numbers=None):
    """(sport, sub_sport) from a toolkit sport name ('virtual_ride') or 'sport,sub_sport' numbers ('2,58')."""
    if numbers:
        try:
            sp, sub = (int(x) for x in str(numbers).split(','))
        except ValueError:
            raise DataError(f'--sport-numbers is "sport,sub_sport", e.g. 2,58; got {numbers!r}.') from None
        return sp, sub
    if name not in P.SPORTS:
        raise DataError(f'No sport called {name!r}; one of: {", ".join(sorted(P.SPORTS))} (or --sport-numbers 2,58).')
    return P.SPORTS[name]


def change(f, sp, sub):
    before = sorted({fit.sport(m.get('sport'), m.get('sub_sport')) for m in f.messages(P.SESSION)
                     if m.get('sport') is not None})
    if f.first(P.SESSION) is None:
        raise DataError('The file has no session to change the sport of.')
    out, sessions = edit.set_fields(f, P.SESSION, {5: sp, 6: sub})
    laps = 0
    if any(25 in m.raw() for m in f.messages(P.LAP)):
        out, laps = edit.set_fields(out, P.LAP, {25: sp, 39: sub})
    if f.first(P.SPORT_MESSAGE):
        out, _ = edit.set_fields(out, P.SPORT_MESSAGE, {0: sp, 1: sub})
    name = fit.sport(sp, sub)
    return edit.Edited(out, [f"sport: {', '.join(before) or 'unknown'} -> {name} ({sp},{sub}) in {sessions} session(s)"
                             + (f' and {laps} lap(s)' if laps else '')])
