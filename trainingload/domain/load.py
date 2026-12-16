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

CTL_DAYS, ATL_DAYS = 42, 7
K_CTL = 1 - math.exp(-1 / CTL_DAYS)   # daily update weight
K_ATL = 1 - math.exp(-1 / ATL_DAYS)
MODEL = {'ctl_days': CTL_DAYS, 'atl_days': ATL_DAYS, 'k_ctl': K_CTL, 'k_atl': K_ATL}   # for the dashboard

# TSS rules, in order of preference for each sport group (see tss_for)
FALLBACK_TSS_PER_H = {'bike': 50, 'run': 60, 'swim': 40, 'low': 20, 'other': 40}
LOW_INTENSITY_CAP_PER_H = 30   # yoga, walking and similar never score more than this from heart rate
HR_TSS_MIN_ABOVE_RHR = 10      # below resting HR + 10 bpm the HR is too low to say anything about load
PACE_MAX_CLIMB_M_PER_KM = 20   # pace says little about effort on hilly runs (no grade adjustment): use HR there
PACE_SPORTS_EXCLUDED = {'trail_run'}
# a whole swim faster than this against CSS has a wrong time, not a fast swimmer: watches undercount moving time in the
# pool, and the cube in swim TSS multiplies the error (a 1.05 km swim recorded as 9 minutes scored 180)
SWIM_MAX_IF = 1.2
SOURCE_TSS_GROUPS = {'bike', 'run', 'swim'}   # groups whose source TSS (power- or pace-based) is used as given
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


def power_tss(np_w, ftp_w, seconds):
    """TSS = hours x IF^2 x 100, with IF = NP / FTP. Returns (tss, if) or (None, None)."""
    if not (np_w and ftp_w and seconds):
        return None, None
    i_f = np_w / ftp_w
    return seconds / 3600 * i_f * i_f * 100, i_f


def hr_tss(hours, avg_hr, rhr, lthr):
    """hrTSS from heart-rate reserve: hours x 100 x ((HR - RHR) / (LTHR - RHR))^2."""
    return hours * 100 * ((avg_hr - rhr) / (lthr - rhr)) ** 2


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


def lthr_for(group, th):
    """The LTHR field that scores this group from heart rate: a run-specific one when known."""
    return 'run_lthr' if group == 'run' and th.get('run_lthr') else 'lthr'


def tss_for(a, group, th, tss_from_np=True):
    """TSS for one canonical activity, given th = {threshold field: value in force that day}. Returns a Score.

    Methods (TSS_METHODS), tried in order:
      manual the athlete's own TSS for the session (manual_tss: a correction or a manual activity, ADR 0036)
      rpe    the athlete's session RPE (rpe, 0-10) over its time, on the RPE_IF scale
      power  the source's own TSS (bike, run, swim; Garmin gives it only from power)
      np     NP and the FTP for the sport: ftp_w (bike) or run_ftp_w (run)
      pace   speed against threshold pace: run_threshold_pace (s/km; flat, road and treadmill runs only, as
             pace without grade adjustment understates hills) or swim_css (s/100 m, IF cubed; a swim
             faster than SWIM_MAX_IF uses its total time, and goes on to hr or est if that is too fast as well)
      hr     heart-rate reserve against the LTHR (run_lthr for runs when known, else lthr); capped for low intensity
      est    a flat rate per hour for the group"""
    secs = a.get('moving_s') or a.get('duration_s') or 0
    hours = secs / 3600
    if a.get('manual_tss') is not None:
        return Score(float(a['manual_tss']), 'manual')
    if a.get('rpe') is not None:
        t, i_f = rpe_tss(secs, a['rpe'])
        return Score(t, 'rpe', (), i_f)
    if group in SOURCE_TSS_GROUPS and a.get('vendor_tss'):
        return Score(a['vendor_tss'], 'power', (), a.get('intensity_factor'))
    ftp_field = {'bike': 'ftp_w', 'run': 'run_ftp_w'}.get(group)
    if ftp_field and tss_from_np and a.get('np_w') and th.get(ftp_field):
        t, i_f = power_tss(a['np_w'], th[ftp_field], secs)
        if t is not None:
            return Score(t, 'np', (ftp_field,), i_f)
    dist = a.get('distance_m') or 0
    if dist and secs:
        speed = dist / secs
        climb = (a.get('elev_gain_m') or 0) / (dist / 1000)
        if (group == 'run' and th.get('run_threshold_pace') and a.get('sport') not in PACE_SPORTS_EXCLUDED
                and climb <= PACE_MAX_CLIMB_M_PER_KM):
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
        t = hr_tss(hours, hr, rhr, th[lthr_f])
        return Score(min(t, hours * LOW_INTENSITY_CAP_PER_H) if group == 'low' else t, 'hr', (lthr_f, 'resting_hr'))
    return Score(hours * FALLBACK_TSS_PER_H.get(group, FALLBACK_TSS_PER_H['other']), 'est')
