"""The training-load model: how an activity becomes TSS, and how daily TSS becomes fitness, fatigue and form.

The one definition of the model. The analysis (history), the plan builder (projection) and the dashboard's
what-if calculator (which receives MODEL in its data) all use it, so their curves continue each other exactly.

  CTL (fitness)  exponentially weighted daily TSS, 42-day time constant
  ATL (fatigue)  the same, 7-day time constant
  TSB (form)     yesterday's CTL - ATL, i.e. form going into the day
"""
import math
from typing import NamedTuple, Optional
from datetime import timedelta

from trainingload.domain.graded import speed_of

CTL_DAYS, ATL_DAYS = 42, 7
K_CTL = 1 - math.exp(-1 / CTL_DAYS)   # daily update weight
K_ATL = 1 - math.exp(-1 / ATL_DAYS)
MODEL = {'ctl_days': CTL_DAYS, 'atl_days': ATL_DAYS, 'k_ctl': K_CTL, 'k_atl': K_ATL}   # for the dashboard

# TSS rules, in order of preference for each sport group (see tss_for)
FALLBACK_TSS_PER_H = {'bike': 50, 'run': 60, 'swim': 40, 'low': 20, 'other': 40}
# nobody holds an hour's effort all day: from 6 to 12 hours a ride's flat rate eases to this, what rides of 10 hours
# and more score from power (ADR 0046). Eased, not stepped, so a longer ride never scores less than a shorter one
LONG_RIDE_FROM_H, LONG_RIDE_FULL_H, LONG_RIDE_TSS_PER_H = 6, 12, 37
LOW_INTENSITY_CAP_PER_H = 30   # yoga, walking and similar never score more than this from heart rate
HR_TSS_MIN_ABOVE_RHR = 10      # below resting HR + 10 bpm the HR is too low to say anything about load
PACE_MAX_CLIMB_M_PER_KM = 20   # pace says little about effort on hilly runs (no grade adjustment): use HR there
PACE_SPORTS_EXCLUDED = {'trail_run'}
# a whole swim faster than this against CSS has a wrong time, not a fast swimmer: watches undercount moving time in the
# pool, and the cube in swim TSS multiplies the error (half the real time scores four times the load)
SWIM_MAX_IF = 1.2
SOURCE_TSS_GROUPS = {'bike', 'run', 'swim'}   # groups whose source TSS (power- or pace-based) is used as given
# the source's TSS rests on the FTP it held, which can be wrong for weeks (NP / IF gives it). One more than a third from
# ours isn't used, unless ours would put the session above SOURCE_FTP_MAX_IF: then ours is the doubtful one (ADR 0040)
SOURCE_FTP_OFF, SOURCE_FTP_MAX_IF = 4 / 3, 1.05
# against an FTP the athlete set (a test, `tl thresholds set`) ours is the right one, so the margin is only what the
# source's IF, given to two decimals, leaves unsure of its FTP (ADR 0052)
SOURCE_FTP_OFF_OWN = 1.03
TSS_METHODS = ('power', 'np', 'pace', 'hr', 'est', 'manual', 'rpe')   # manual, rpe: the athlete's own (ADR 0036)
# session RPE -> an IF-like intensity, so effort scores on the same hours x IF^2 x 100 scale as everything else.
# The plan's strength sessions (plan/strength.py) and done sessions given an RPE (ADR 0036) both use it.
RPE_IF = {0: 0.0, 3: 0.50, 4: 0.55, 5: 0.65, 6: 0.70, 7: 0.75, 8: 0.80, 9: 0.88, 10: 0.95}


class Score(NamedTuple):
    tss: float
    method: str              # one of TSS_METHODS
    uses: tuple = ()         # the threshold fields the score rests on
    if_: Optional[float] = None


def step(ctl, atl, tss):
    """One day: returns (ctl, atl, tsb) where tsb is the form going into the day."""
    tsb = ctl - atl
    return ctl + (tss - ctl) * K_CTL, atl + (tss - atl) * K_ATL, tsb


def series(daily_tss, start, end, ctl=0.0, atl=0.0):
    """daily_tss: {date: tss}. Returns [(date, tss, ctl, atl, tsb)] for every day from start to end inclusive."""
    out, day = [], start
    while day <= end:
        t = daily_tss.get(day, 0.0)
        ctl, atl, tsb = step(ctl, atl, t)
        out.append((day, t, ctl, atl, tsb))
        day += timedelta(days=1)
    return out


def effect(daily_tss, moved):
    """What a change to past load does to fitness: daily_tss {date: tss} as analysed, moved {date: TSS more or less}.
    dict(day, before, after: CTL on the day it changes most; now_before, now_after: on the last day; tss: the sum)."""
    if not daily_tss or not any(moved.values()):
        return None
    first, last = min(daily_tss), max(daily_tss)
    was = series(daily_tss, first, last)
    now = series({day: t + moved.get(day, 0.0) for day, t in daily_tss.items()}, first, last)
    a, b = max(zip(was, now), key=lambda x: abs(x[0][2] - x[1][2]))
    return dict(day=str(a[0]), before=round(a[2], 1), after=round(b[2], 1), now_before=round(was[-1][2], 1),
                now_after=round(now[-1][2], 1), tss=round(sum(moved.values())))


def ftp_on(history, day):
    """The FTP in force on a day (text), from a run's thresholds.history.ftp_w ([[from, value, basis, ...]]), or None
    before the first."""
    return next((v for start, v, *_ in reversed(history or []) if str(start) <= day), None)


def power_tss(np_w, ftp_w, seconds):
    """TSS = hours x IF^2 x 100, with IF = NP / FTP. Returns (tss, if) or (None, None)."""
    if not (np_w and ftp_w and seconds):
        return None, None
    i_f = np_w / ftp_w
    return seconds / 3600 * i_f * i_f * 100, i_f


def hr_tss(hours, avg_hr, rhr, lthr):
    """hrTSS from heart-rate reserve: hours x 100 x ((HR - RHR) / (LTHR - RHR))^2."""
    return hours * 100 * ((avg_hr - rhr) / (lthr - rhr)) ** 2


def heart_tss(counts, seconds, rhr, lthr):
    """hrTSS second by second, of {bpm: seconds} (domain/heart.py). Counts for less than the moving time (a strap that dropped
    out) are taken to stand for all of it."""
    known = sum(counts.values())
    return sum(hr_tss(n / 3600, max(float(v), rhr), rhr, lthr) for v, n in counts.items()) * max(1.0, seconds / known)


def pace_tss(seconds, speed, threshold_speed, exponent=2):
    """Pace-based TSS: hours x IF^n x 100 with IF = speed / threshold speed (n = 2 running, 3 swimming)."""
    i_f = speed / threshold_speed
    return seconds / 3600 * i_f ** exponent * 100, i_f


def rpe_intensity(rpe):
    """RPE (0-10) -> an IF-like intensity, interpolated in RPE_IF."""
    keys = sorted(RPE_IF)
    rpe = max(keys[0], min(keys[-1], rpe))
    lo = max(k for k in keys if k <= rpe)
    hi = min(k for k in keys if k >= rpe)
    if lo == hi:
        return RPE_IF[lo]
    return RPE_IF[lo] + (RPE_IF[hi] - RPE_IF[lo]) * (rpe - lo) / (hi - lo)


def rpe_tss(seconds, rpe):
    """Hours x IF^2 x 100 with IF from the session's RPE. Returns (tss, if)."""
    i_f = rpe_intensity(rpe)
    return seconds / 3600 * i_f * i_f * 100, i_f


def fallback_rate(group, hours):
    """TSS per hour for a session with nothing to score it from."""
    rate = FALLBACK_TSS_PER_H.get(group, FALLBACK_TSS_PER_H['other'])
    if group != 'bike':
        return rate
    far = min(1.0, max(0.0, (hours - LONG_RIDE_FROM_H) / (LONG_RIDE_FULL_H - LONG_RIDE_FROM_H)))
    return rate - (rate - LONG_RIDE_TSS_PER_H) * far


def lthr_for(group, th):
    """The LTHR field that scores this group from heart rate: a run-specific one when known."""
    return 'run_lthr' if group == 'run' and th.get('run_lthr') else 'lthr'


def source_ftp_wrong(a, ftp, own=False):
    """True when the FTP behind the source's TSS (NP / its intensity factor) is far from ftp, and ftp is plausible.
    Far is a third (ADR 0040), or only the rounding of the source's IF when ftp is the athlete's own (own, ADR 0052)."""
    np_w, i_f = a.get('np_w'), a.get('intensity_factor')
    if not (ftp and np_w and i_f):
        return False
    off, limit = np_w / i_f / ftp, SOURCE_FTP_OFF_OWN if own else SOURCE_FTP_OFF
    return not 1 / limit <= off <= limit and np_w / ftp <= SOURCE_FTP_MAX_IF


def moving_seconds(a):
    """Seconds under way: the source's moving time plus what it missed while the distance signal was lost
    (signal_gap_s, ADR 0043), never more than the whole session; the session's duration without a moving time."""
    moving, total = a.get('moving_s') or 0, a.get('duration_s') or 0
    if not moving:
        return total
    return max(moving, min(moving + (a.get('signal_gap_s') or 0), total))


def pace_counts(a):
    """True where a run's pace says how hard it was: road, track or treadmill, and flat enough (no grade adjustment)."""
    dist = a.get('distance_m') or 0
    return bool(dist and a.get('sport') not in PACE_SPORTS_EXCLUDED
                and (a.get('elev_gain_m') or 0) / (dist / 1000) <= PACE_MAX_CLIMB_M_PER_KM)


def tss_for(a, group, th, tss_from_np=True, ftp_known=True, ftp_own=False, graded=None, heart=None):
    """TSS for one canonical activity, given th = {threshold field: value in force that day}. Returns a Score.

    Methods (TSS_METHODS), tried in order:
      manual the athlete's own TSS for the session (manual_tss: a correction or a manual activity, ADR 0036)
      rpe    the athlete's session RPE (rpe, 0-10) over its time, on the RPE_IF scale
      pace   a run where pace counts (pace_counts), by its graded speed (graded: domain/graded.py's measure) against
             run_threshold_pace, unless a power meter recorded it: a watch only estimates power, and drifts (ADR 0091)
      power  the source's own TSS (bike, run, swim; Garmin gives it only from power), unless it rests on a wrong FTP
             (source_ftp_wrong; not judged when ftp_known is False: ours is only back-filled; judged closely when
             ftp_own: the FTP is one the athlete set, ADR 0052)
      np     NP and the FTP for the sport: ftp_w (bike) or run_ftp_w (run)
      pace   speed against threshold pace: run_threshold_pace (s/km; flat, road and treadmill runs only, as
             pace without grade adjustment understates hills) or swim_css (s/100 m, IF cubed; a swim
             faster than SWIM_MAX_IF uses its total time, and goes on to hr or est if that is too fast as well)
      hr     heart-rate reserve against the LTHR (run_lthr for runs when known, else lthr), second by second where a
             recording covers the session (heart: domain/heart.py's counted), else from its average; capped for low intensity
      est    a flat rate per hour for the group, lower for a long ride (fallback_rate)"""
    secs = moving_seconds(a)
    hours = secs / 3600
    if a.get('manual_tss') is not None:
        return Score(float(a['manual_tss']), 'manual')
    if a.get('rpe') is not None:
        t, i_f = rpe_tss(secs, a['rpe'])
        return Score(t, 'rpe', (), i_f)
    dist = a.get('distance_m') or 0
    if group == 'run' and graded and th.get('run_threshold_pace') and pace_counts(a) and not a.get('power_meter'):
        ran = min(secs, dist / graded['avg'])   # some watches count standing between repeats as moving
        t, i_f = pace_tss(ran, speed_of(graded), 1000 / th['run_threshold_pace'])
        return Score(t, 'pace', ('run_threshold_pace',), i_f)
    ftp_field = {'bike': 'ftp_w', 'run': 'run_ftp_w'}.get(group)
    if group in SOURCE_TSS_GROUPS and a.get('vendor_tss') and not a.get('_rescore') and not (
            ftp_field and tss_from_np and ftp_known and source_ftp_wrong(a, th.get(ftp_field), ftp_own)):
        return Score(a['vendor_tss'], 'power', (), a.get('intensity_factor'))
    if ftp_field and tss_from_np and a.get('np_w') and th.get(ftp_field):
        t, i_f = power_tss(a['np_w'], th[ftp_field], secs)
        if t is not None:
            return Score(t, 'np', (ftp_field,), i_f)
    if dist and secs:
        speed = dist / secs
        if (group == 'run' and th.get('run_threshold_pace') and pace_counts(a)):
            t, i_f = pace_tss(secs, speed, 1000 / th['run_threshold_pace'])
            return Score(t, 'pace', ('run_threshold_pace',), i_f)
        if group == 'swim' and th.get('swim_css'):
            for s in (secs, a.get('duration_s') or 0):   # moving time, then total time
                if s:
                    t, i_f = pace_tss(s, dist / s, 100 / th['swim_css'], exponent=3)
                    if i_f <= SWIM_MAX_IF:
                        return Score(t, 'pace', ('swim_css',), i_f)
            hours = (a.get('duration_s') or secs) / 3600   # the moving time was wrong: not for hr or est either
    hr, rhr, lthr_f = a.get('avg_hr'), th.get('resting_hr'), lthr_for(group, th)
    # an LTHR not above resting HR (a typo, a bad snapshot) can't scale anything: the estimate below applies
    if hr and rhr and th.get(lthr_f) and th[lthr_f] > rhr + HR_TSS_MIN_ABOVE_RHR and hr > rhr + HR_TSS_MIN_ABOVE_RHR:
        t = heart_tss(heart, secs, rhr, th[lthr_f]) if heart else hr_tss(hours, hr, rhr, th[lthr_f])
        return Score(min(t, hours * LOW_INTENSITY_CAP_PER_H) if group == 'low' else t, 'hr', (lthr_f, 'resting_hr'))
    return Score(hours * fallback_rate(group, hours), 'est')
