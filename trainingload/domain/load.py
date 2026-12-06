"""The training-load model: how an activity becomes TSS, and how daily TSS becomes fitness, fatigue and form.

The one definition of the model. The analysis (history), the plan builder (projection) and the dashboard's
what-if calculator (which receives MODEL in its data) all use it, so their curves continue each other exactly.

  CTL (fitness)  exponentially weighted daily TSS, 42-day time constant
  ATL (fatigue)  the same, 7-day time constant
  TSB (form)     yesterday's CTL - ATL, i.e. form going into the day
"""
import math
from datetime import timedelta

CTL_DAYS, ATL_DAYS = 42, 7
K_CTL = 1 - math.exp(-1 / CTL_DAYS)   # daily update weight
K_ATL = 1 - math.exp(-1 / ATL_DAYS)
MODEL = {'ctl_days': CTL_DAYS, 'atl_days': ATL_DAYS, 'k_ctl': K_CTL, 'k_atl': K_ATL}   # for the dashboard

# TSS rules, in order of preference (see tss_for)
FALLBACK_TSS_PER_H = {'bike': 50, 'run': 60, 'low': 20, 'other': 40}
LOW_INTENSITY_CAP_PER_H = 30   # yoga, walking and similar never score more than this from heart rate
HR_TSS_MIN_ABOVE_RHR = 10      # below resting HR + 10 bpm the HR is too low to say anything about load
TSS_METHODS = ('power', 'np', 'hr', 'est')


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


def ftp_on(day, history, default):
    """FTP in force on a date: the latest (date, watts) history entry on or before it, else default."""
    best = None
    for d, w in history:
        if d <= day and (best is None or d >= best[0]):
            best = (d, w)
    return best[1] if best else default


def tss_for(a, group, ftp_w, rhr, lthr, tss_from_np=True):
    """TSS for one canonical activity. Returns (tss, method), method one of TSS_METHODS:
    power  the source's own power TSS (bike)
    np     NP and the FTP in force that day (bike, when the source gives no TSS)
    hr     heart-rate TSS (capped for low-intensity activities)
    est    a flat rate per hour for the activity's group"""
    hours = (a.get('moving_s') or a.get('duration_s') or 0) / 3600
    if group == 'bike' and a.get('vendor_tss'):
        return a['vendor_tss'], 'power'
    if group == 'bike' and tss_from_np and a.get('np_w'):
        t, _ = power_tss(a['np_w'], ftp_w, hours * 3600)
        if t is not None:
            return t, 'np'
    hr = a.get('avg_hr')
    if hr and hr > rhr + HR_TSS_MIN_ABOVE_RHR:
        t = hr_tss(hours, hr, rhr, lthr)
        return (min(t, hours * LOW_INTENSITY_CAP_PER_H) if group == 'low' else t), 'hr'
    return hours * FALLBACK_TSS_PER_H[group], 'est'
