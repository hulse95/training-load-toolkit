"""A plan folder's sessions as the dashboard and the actions read them."""
import json
import os
import re
from datetime import date, timedelta

from trainingload.athlete import config, events as events_mod, plan_matches
from trainingload.domain import matching, readiness, realism, zones
from trainingload.platform import files
from trainingload.platform.errors import DataError
from trainingload.platform.numbers import to_float as num

DAYS = ('Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat', 'Sun')


def _work(r, sport, limits=None):
    """[zone, minutes]: the hard part of a planned session (zones.work), or None: an easy one, or without steps."""
    try:
        w = zones.work(zones.zone_minutes(sport, [zones.step_from(x) for x in json.loads(r.get('steps') or '[]')], limits))
    except (ValueError, TypeError, KeyError, AttributeError):   # tl plan reports a damaged cell
        return None
    return list(w) if w and sport in zones.ANCHOR else None


def _top(r, sport, limits=None):
    """The hardest zone with time in it that a planned session's steps reach, or None without steps."""
    try:
        got = zones.zone_minutes(sport, [zones.step_from(x) for x in json.loads(r.get('steps') or '[]')], limits)
    except (ValueError, TypeError, KeyError, AttributeError):   # tl plan reports a damaged cell
        return None
    return max((z for z in got if got[z]), default=None) if sport in zones.ANCHOR else None


def plan_sessions(plan_dir, pj, first_day, limits=None):
    """{date: [session]} from the plan's sessions.csv, for the fitness chart's day panel: each session's sport, name,
    hours, planned TSS, structure (generated or adapted sessions; a hand-written one has its name only), whether it's a
    key session, and why it's there. A row without a date is dated from plan.json's start, week and day. No file or an
    unreadable row: left out (tl plan reports it). So is a written rest day: there is nothing to do or to tick off."""
    path = os.path.join(plan_dir, 'sessions.csv')
    if not os.path.exists(path):
        return {}
    try:
        start = date.fromisoformat(str(pj.get('start') or first_day))
    except ValueError:
        start = None
    out = {}
    for r in files.read_csv(path):
        try:
            d = r.get('date') or str(start + timedelta(days=(int(r['week']) - 1) * 7 + DAYS.index(r['day'][:3].title())))
        except (KeyError, TypeError, ValueError):
            continue
        if re.match(r'rest\b', (r.get('session') or '').strip(), re.I) and not num(r.get('hours')):
            continue
        kind = 'race' if r.get('template') == 'race' else None
        if matching.is_test(dict(session=r.get('session') or '', key=(r.get('key') or '') in ('1', 'yes', 'true') if 'key' in r
                                 else matching.key_by_load(num(r.get('hours')), num(r.get('planned_tss'))))):
            kind = 'test'
        out.setdefault(d, []).append(dict(
            sport=r.get('sport') or pj.get('sport') or '', session=r.get('session') or '', hours=num(r.get('hours')),
            planned_tss=num(r.get('planned_tss')), structure=zones.fast_first(r.get('structure')), why=r.get('why') or '',
            work=_work(r, r.get('sport') or pj.get('sport') or '', limits), top=_top(r, r.get('sport') or pj.get('sport') or '', limits),
            key=(r.get('key') or '') in ('1', 'yes', 'true'), slot=int(r.get('slot') or 1) if str(r.get('slot') or '1').isdigit() else 1,
            **(dict(kind=kind) if kind else {})))
    for v in out.values():
        v.sort(key=lambda x: x['slot'])
    return out


def from_schedule(rows, sport):
    """plan_sessions for a plan that has only its schedule (hand-written, without sessions.csv): one session a day."""
    return {r['date']: [dict(sport=r.get('sport') or sport or '', session=r['session'], hours=r['hours'], planned_tss=r['planned_tss'],
                             structure='', why='', work=None, key=False, slot=1)]
            for r in rows if r.get('session') and r['hours'] and not re.match(r'rest\b', r['session'], re.I)}


def outlook(paths, folder, rows, info, thresholds, goal, today):
    """How the plan stands to its goal (ADR 0082): dict(check: realism.of_test for its goal, or None; notes: where its fitness peaks
    under the goal CTL, and long stretches without a day off), from today on. rows, info: read_plan's."""
    event_id = (plan_json(folder).get('goal') or {}).get('event_id')
    event = next((e for e in events_mod.read(paths)[0] if event_id and e.get('id') == event_id), None)
    check = realism.of_test(event, {**thresholds, **(info['working'] or {})}, config.threshold_history(paths), today) if event else None
    ahead, notes = [r for r in rows if r['date'] >= str(today)], []
    peak = max((r for r in ahead if r['projected_ctl'] is not None), key=lambda r: r['projected_ctl'], default=None)
    if peak and goal.get('ctl') and peak['projected_ctl'] < goal['ctl'] - 1:
        notes.append(f"The plan's fitness (CTL) peaks at {peak['projected_ctl']:.0f} on {date.fromisoformat(peak['date']):%d %b}, under your "
                     f"goal of {goal['ctl']:g}.")
    streaks = realism.no_rest(date.fromisoformat(d) for d, ss in info['sessions'].items() if ss and d >= str(today))
    return dict(check=check, notes=notes + ([realism.rest_text(streaks)] if streaks else []))


CLASH_DAYS = 14   # as far ahead as tl plan adapt reaches
SOFTER = re.compile(r'tempo|sweet ?spot|marathon', re.I)   # a key session without steps: below threshold, by its name


def mark_clashes(sessions, as_of, level, events):
    """Give each session still to do what it clashes with (ADR 0081), as clash: {about, text}: an event of the next
    CLASH_DAYS that rules it out (about: event), or today's readiness (readiness, or test for a threshold test). It
    names what *Adapt* would change; races are left alone."""
    for d, ss in sessions.items():
        if not str(as_of) <= d < str(as_of + timedelta(days=CLASH_DAYS)):
            continue
        for s in ss:
            if s.get('kind') == 'race' or (s.get('did') or {}).get('uid'):
                continue
            text, about = _event_clash(s, d, events), 'event'
            if not text and d == str(as_of):
                test, top = s.get('kind') == 'test', s.get('top')
                hard = top > 'z3' if top else not SOFTER.search(s['session'])
                text, about = readiness.clash(level, s['key'], hard, top == 'z1', test), 'test' if test else 'readiness'
            if text:
                s['clash'] = dict(about=about, text=text)


def _event_clash(s, day, events):
    """Why an event in events.csv rules out session s on `day`, or None."""
    for e in events:
        if not e.get('start') or not e['start'] <= day <= (e.get('end') or e['start']):
            continue
        if e.get('type') == 'illness':
            return f"{e['name']}: no training while ill."
        lim = e.get('_limits') or events_mod.parse_limits(e.get('limits') if isinstance(e.get('limits'), str) else '')[0]
        only = lim.get('only')
        if s['sport'] in (lim.get('no') or ()) or only and s['sport'] in events_mod.ENDURANCE and s['sport'] not in only:
            return f"{e['name']}: {'only ' + ' or '.join(only) if only else 'no ' + s['sport']}."
        if lim.get('max_h') and (s['hours'] or 0) > lim['max_h'] + 1e-9:
            return f"{e['name']}: at most {lim['max_h']:g} h a day."
        cap = lim.get('cap')
        if cap and s.get('top') and s['top'] > cap and e.get('sport') in (None, '', s['sport']):
            return f"{e['name']}: nothing above {cap.upper()}."
    return None


def mark_done(plan_dir, sessions, today, done, in_zones):
    """Give each session up to today `did`, what became of it, by the matching tl plan adapt uses (ADR 0074): result
    (done, under, over, missed or pending) and, with an activity, its uid, score and parts (matching.judge). done:
    Run.done(); in_zones: Run.zones(). Nothing without activities (a run too old to list them). Returns how far this week has
    drifted from the plan (matching.drift), or None: also when the plan was changed since."""
    if not done:
        return None
    try:
        overrides = plan_matches.read(plan_dir)
    except DataError:   # tl plan adapt says what is wrong with it
        overrides = []
    planned = []
    for d, ss in sessions.items():
        try:
            day = date.fromisoformat(d)
        except ValueError:
            continue
        planned += [dict(s, date=day, hours=s['hours'] or 0.0, key=s.get('kind') == 'test', family=s.get('kind'), of=s) for s in ss]
    matched, extras = matching.match(planned, done, today, overrides)
    for m in matched:
        s, a = m['session'], m['activity']
        if not a:
            s['of']['did'] = dict(result=m['status'])
            continue
        z = in_zones.get(a['uid'])
        # by heart rate, which lags, a short interval done well would look half done: shown, not scored
        work = (s['work'][1], zones.at_least(z['minutes'], s['work'][0])) if s['work'] and z and z['basis'] != 'hr' else None
        s['of']['did'] = dict(matching.judge(s, a, work), uid=a['uid'])
    monday = today - timedelta(days=today.weekday())
    off = matching.drift(matched, extras, sum(s['planned_tss'] or 0 for s in planned if monday <= s['date'] < monday + timedelta(days=7)), today)
    return dict(off, last=str(off['last'])) if off and _last_changed(plan_dir) < str(off['last']) else None


def _last_changed(plan_dir):
    """The day of the plan's newest revision, YYYY-MM-DD, or ''."""
    root = os.path.join(plan_dir, 'revisions')
    return max((n[:10] for n in os.listdir(root) if re.match(r'\d{4}-\d\d-\d\d_', n)), default='') if os.path.isdir(root) else ''


def archived(plans_root):
    """The archived plans' folder names, newest first, for the Plan page to bring back or delete (ADR 0067)."""
    root = os.path.join(plans_root, 'archive')
    return sorted((n for n in os.listdir(root) if re.match(r'\d{4}_\d{2}_\d{2} ', n)), reverse=True) if os.path.isdir(root) else []


def plan_json(folder):
    """plan.json as a dict, or {} when it is missing or can't be read (tl plan says what is wrong with it)."""
    try:
        pj = files.read_json(os.path.join(folder, 'plan.json')) or {}
    except (ValueError, OSError):
        return {}
    return pj if isinstance(pj, dict) else {}


def usual_week(folder):
    """A generated plan's usual week from its availability.csv: {Mon..Sun: most hours} for the days it limits."""
    path = os.path.join(folder, 'availability.csv')
    out = {}
    for r in files.read_csv(path) if os.path.exists(path) else []:
        d = (r.get('day_or_date') or '').strip()[:3].title()
        if d in DAYS and num(r.get('max_h')) is not None:
            out[d] = num(r.get('max_h'))
    return out


def overview(plans_root, as_of, current, events=()):
    """Every plan folder with a schedule, newest first, for the Plan page (ADR 0061): its name, dates, weeks, phases
    (from its schedule), goal (a generated plan's event, found in events), hours planned and, for a generated plan,
    its settings; until: the day before a later plan takes over, when that is before its end. status: current (the plan in force: current, the newest dated on or before as_of), next (dated
    later: it takes over on its date) or past."""
    if not os.path.isdir(plans_root):
        return []
    by_id = {e.get('id'): e for e in events if e.get('id')}
    out = []
    for name in sorted(os.listdir(plans_root), reverse=True):
        folder = os.path.join(plans_root, name)
        m = re.match(r'(\d{4})_(\d{2})_(\d{2}) (.*)', name)
        sched = os.path.join(folder, 'plan_schedule.csv')
        if not m or not os.path.exists(sched):
            continue
        try:
            on = date(*map(int, m.groups()[:3]))
        except ValueError:
            continue
        rows = files.read_csv(sched)
        if not rows:
            continue
        pj = plan_json(folder)
        phases = []
        for r in rows:
            ph = r.get('phase') or ''
            if not phases or phases[-1]['phase'] != ph:
                phases.append(dict(phase=ph, start=r['date'], end=r['date']))
            phases[-1]['end'] = r['date']
        goal = by_id.get((pj.get('goal') or {}).get('event_id')) if isinstance(pj.get('goal'), dict) else None
        gen = pj.get('mode') == 'generate'
        out.append(dict(
            folder=name, name=pj.get('name') or (m.group(4) if m.group(4).strip().lower() != 'plan' else None), start=rows[0]['date'], end=rows[-1]['date'],
            weeks=int(num(rows[-1].get('week')) or 0), generated=gen,
            status='current' if folder == current else 'next' if on > as_of else 'past',
            hours=round(sum(num(r.get('hours')) or 0 for r in rows), 1), phases=phases,
            goal=dict(id=goal['id'], name=goal['name'], start=goal['start'], type=goal.get('type'),
                      target=goal.get('target') or '') if goal else None,
            settings={k: pj[k] for k in ('approach', 'weekly_hours', 'long_day', 'sports', 'strength', 'max_key_sessions', 'weeks')
                      if k in pj} if gen else None, until=None, ended=pj.get('ended'), replaced_by=pj.get('replaced_by'),
            rebuilt_from=pj.get('rebuilt_from'), week=usual_week(folder) if gen else None))
    for newer, p in zip(out, out[1:]):   # a plan holds its days until a later one takes over (ADR 0062)
        if newer['status'] != 'past' and p['status'] != 'past':
            day = date.fromisoformat(newer['folder'][:10].replace('_', '-')) - timedelta(days=1)
            if str(day) < p['end']:
                p['until'] = str(day)
    return out
