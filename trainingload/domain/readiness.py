"""The readiness verdict: today's recovery signals against the plan's rules (config readiness_rules). Pure.
A value older than STALE_DAYS says nothing about today: it is shown as out of date and doesn't count.

Levels: good < warning < serious; the verdict is the worst signal's level. Without any recent HRV, resting HR or sleep
there is nothing to call good: the level is neutral, unless form (TSB) alone is serious.

HRV and resting HR are judged against your own recent weeks (ADR 0081): HRV by its band, resting HR by the 60 days before
this week. How far they are from your best period, or from an HRV mark of your own, is said but changes nothing: a
yardstick from peak form would call every day after a break amber. The resting HR limits in readiness_rules still hold.
"""
from datetime import date

from trainingload.domain.platforms import label

STALE_DAYS = 2   # yesterday's night, and one more for a late sync
TSB_ZONES = [(25, 'Transition', 'Very fresh: fitness is fading. Fine after a break, not for long.'),
             (5, 'Fresh', 'Ready for a key session or event.'),
             (-10, 'Neutral', 'Maintaining.'),
             (-30, 'Productive', 'Building fitness. Typical training load.'),
             (-999, 'Overreaching risk', 'High fatigue. Plan rule: swap the hard session.')]
VERDICTS = {'neutral': ('No recovery data', 'No recent HRV, resting HR or sleep to judge today by. Go by how you feel, and ease off if in doubt.'),
            'good': ('Green light', 'Do the planned session as written.'),
            'warning': ('Train, cap intensity', 'Train as planned but keep quality at tempo or sweet spot, below threshold, and keep an eye on recovery.'),
            'serious': ('Recovery first', 'Swap any hard session for Z1–Z2 or rest today.')}


def status(level, label, detail=''):
    return {'level': level, 'label': label, 'detail': detail}


def tsb_zone(tsb):
    return next((n, d) for t, n, d in TSB_ZONES if tsb > t)


def age(m, day):
    """Days from a value's date to the run's as_of; 0 when either is unknown."""
    try:
        return (date.fromisoformat(str(m['as_of'])[:10]) - date.fromisoformat(str(day)[:10])).days
    except (KeyError, ValueError):
        return 0


def out_of_date(key, day):
    return dict(key=key, value='–', **status('neutral', 'Out of date', f'Last reading {day}; not counted.'))


def hm(hours):
    mins = round(hours * 60)
    return f'{mins // 60}h {mins % 60:02d}m'


def clash(level, key, hard, easy, test):
    """What the verdict means for a session planned today, in words; None when it can go ahead as written. key: a key
    session; hard: it has work above sweet spot (Z4 up); easy: nothing above Z1; test: a threshold test. What *Adapt*
    then proposes is plan/adapt.py's readiness rule."""
    if level not in ('warning', 'serious'):
        return None
    if test:
        return ('A test needs you fresh, and your readiness today says ' + ('recovery first' if level == 'serious' else 'stay below threshold')
                + ': the result would read low. Better a few days from now.')
    if level == 'serious':
        return None if easy else 'Your readiness today says recovery first: an hour of Z1 at most, or rest.'
    return 'Your readiness today says stay below threshold: tempo or sweet spot instead.' if key and hard else None


def assess(m, cfg, rhr):
    """m: metrics.json; cfg: the run's config; rhr: [[date, bpm]]. Returns (signals, level, verdict, advice, zone)."""
    rules = cfg.get('readiness_rules', {})
    sig = []
    h = m.get('hrv_latest')
    if h and h.get('weekly_avg') is not None and age(m, h.get('date')) > STALE_DAYS:
        sig.append(out_of_date('HRV 7-day', h['date']))
    elif h and h.get('weekly_avg') is not None:
        lo, hi = h['baseline']
        v = h['weekly_avg']
        band = (f"{'Computed' if h.get('baseline_source') == 'computed' else label(h.get('baseline_source'))} band {lo:.0f}–{hi:.0f} ms"
                if lo is not None and hi is not None else 'No baseline band yet (needs 3 weeks of nights)')
        least = rules.get('hrv_7d_min_ms') or 0
        if v < least and not lo:   # no band yet: your own mark is all there is
            sig.append(dict(key='HRV 7-day', value=f'{v:.0f} ms', **status('warning', 'Below plan threshold',
                        f'< {least} ms: keep hard sessions below threshold (tempo or sweet spot). {band}.')))
        elif lo and v < lo:
            sig.append(dict(key='HRV 7-day', value=f'{v:.0f} ms', **status('warning', 'Below baseline', band)))
        else:
            sig.append(dict(key='HRV 7-day', value=f'{v:.0f} ms', **status('good', 'Above baseline' if hi and v > hi else 'Within baseline' if lo else 'Above plan threshold',
                        band + (f'. Under your own mark of {least} ms, which is shown but no longer sets the verdict' if v < least else ''))))
    r = m.get('rhr')
    newest = rhr[-1][0] if rhr else ((r or {}).get('latest') or [None])[0]
    if r and r.get('last_7d_avg') is not None and age(m, newest) > STALE_DAYS:
        sig.append(out_of_date('Resting HR 7-day', newest))
    elif r and r.get('last_7d_avg') is not None:
        v, best = r['last_7d_avg'], r['baseline_avg']
        lately = r.get('recent_avg')   # none before Analysis 3.49, or with too few readings
        other = r.get('baseline_from')   # the window's readings are another device's: said, never judged by (ADR 0102)
        base = lately or (None if other else best)
        last = rhr[-1][1] if rhr and age(m, rhr[-1][0]) <= STALE_DAYS else None   # the single-day rule is about now
        window = f"{cfg['baseline_window']['name']} ({best:.1f})" if best else ''
        delta = f'{v - lately:+.1f} bpm vs your last 60 days ({lately:.1f})' if lately else f'{v - best:+.1f} bpm vs {window}' if base else ''
        if other:
            delta += ('; ' if delta else 'Nothing to compare with yet: ') + f'{window} was measured by {label(other)}'
        elif lately and best:
            delta += f'; {v - best:+.1f} vs {window}'
        week_high = v >= rules.get('rhr_7d_max_bpm', 999)
        if week_high or (last and last >= rules.get('rhr_single_day_max_bpm', 999)):   # name the rule that fired
            rule = (f"≥ {rules['rhr_7d_max_bpm']} (7-day)" if week_high
                    else f"≥ {rules['rhr_single_day_max_bpm']} (single day, {last:.0f})")
            sig.append(dict(key='Resting HR 7-day', value=f'{v:.1f} bpm', **status('serious', 'Above plan threshold',
                        f"{rule}: swap hard session for Z2 or rest. {delta}")))
        elif base and v - base > 3:
            sig.append(dict(key='Resting HR 7-day', value=f'{v:.1f} bpm', **status('warning', 'Elevated vs baseline', delta)))
        else:
            sig.append(dict(key='Resting HR 7-day', value=f'{v:.1f} bpm', **status('good', 'Normal', delta)))
    sl = m.get('sleep')
    newest = ((sl or {}).get('latest') or {}).get('date')
    if sl and sl.get('last_7d_hours') is not None and age(m, newest) > STALE_DAYS:
        sig.append(out_of_date('Sleep 7-day', newest))
    elif sl and sl.get('last_7d_hours') is not None:
        hrs, score, need = sl['last_7d_hours'], sl.get('last_7d_score'), sl.get('need_hours')
        short = round(need - hrs, 1) if need else None
        val = hm(hrs)
        ctx = f"score {score:.0f}" if score is not None else ''
        ctx += f" · need {hm(need)}" if need else ''
        ctx += f" · {cfg['baseline_window']['name']}: {sl['baseline_hours']} h" + (f", score {sl['baseline_score']}" if sl.get('baseline_score') is not None else '') if sl.get('baseline_hours') else ''
        if score is not None and score < rules.get('sleep_7d_min_score', 0):
            sig.append(dict(key='Sleep 7-day', value=val, **status('warning', 'Poor sleep score', f"< {rules['sleep_7d_min_score']}: {ctx}")))
        elif short is not None and short > rules.get('sleep_7d_max_shortfall_h', 99):
            sig.append(dict(key='Sleep 7-day', value=val, **status('warning', f'{short} h short of need', ctx)))
        else:
            sig.append(dict(key='Sleep 7-day', value=val, **status('good', 'Adequate', ctx)))
    judged = any(s['level'] != 'neutral' for s in sig)
    tsb = m['now']['tsb']
    zname, zdesc = tsb_zone(tsb)
    tsb_level = 'serious' if tsb < rules.get('tsb_min', -999) else 'neutral'
    sig.append(dict(key='Form (TSB)', value=f'{tsb:+.0f}', **status(tsb_level, zname, zdesc)))
    worst = 'serious' if any(s['level'] == 'serious' for s in sig) else 'warning' if any(s['level'] == 'warning' for s in sig) \
        else 'good' if judged else 'neutral'
    verdict = VERDICTS[worst]
    return sig, worst, verdict[0], verdict[1], zname
