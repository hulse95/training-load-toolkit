"""The actions due (ADR 0053), gathered from an analysis run, the plans and the events: for the dashboard, tl status,
tl actions and an assistant alike. The rules are domain/actions."""
import os
from collections import Counter
from datetime import date, timedelta

from trainingload.athlete import data_reviews, events as events_mod
from trainingload.domain import actions as rules
from trainingload.platform import files
from trainingload.dashboard.plan_files import plan_json, plan_sessions
from trainingload.platform.plan_folders import ahead

IN_PLAY_DAYS, AFTER_DAYS, IN_PLAY_SESSIONS = 56, 15, 2   # 2 sessions of a sport 15 to 56 days ahead: in play
RECENT_SHARE = 0.1       # without a plan: a sport with this share of the last 90 days' hours


def is_test(name):
    return rules.names_test(name) and 'durability' not in name.lower()


def _plan(folder, until):
    """(weeks, sessions {date: [..]}, goal event id) of one plan folder, for days before `until` (None: all)."""
    pj = plan_json(folder)   # one cut short by a crash or an edit: the dashboard still builds
    sched = files.read_csv(os.path.join(folder, 'plan_schedule.csv'))
    if not sched:
        return [], {}, None
    recovery = {r['week']: r.get('recovery') in ('1', 'True', 'true') for r in
                files.read_csv(os.path.join(folder, 'plan_targets.csv'))} if os.path.exists(
        os.path.join(folder, 'plan_targets.csv')) else {}
    weeks, seen = [], set()
    for r in sched:
        if r['week'] in seen:
            continue
        seen.add(r['week'])
        start = date.fromisoformat(r['date']) - timedelta(days=date.fromisoformat(r['date']).weekday())
        if until is None or start < until:
            weeks.append(dict(start=start, phase=r.get('phase') or '', recovery=recovery.get(r['week'], False)))
    sessions = {k: v for k, v in plan_sessions(folder, pj, sched[0]['date']).items()
                if until is None or date.fromisoformat(k) < until}
    return weeks, sessions, (pj.get('goal') or {}).get('event_id')


def with_limits(paths, cal):
    """The run's events (cal) with their limits, which a run doesn't keep: from events.csv as it is now, by id."""
    now = {e.get('id'): e.get('_limits') for e in events_mod.read(paths)[0]}
    return [dict(e, _limits=now.get(e.get('id')) or e.get('_limits')) for e in cal]


def calendar(paths, cal, as_of):
    """(rules.Calendar, goal test, plan sports from as_of) from the plans ahead and the events."""
    folders = ahead(paths, as_of)
    starts = [date.fromisoformat(os.path.basename(f)[:10].replace('_', '-')) for f in folders]
    weeks, sessions, goal_id = [], {}, None
    for i, f in enumerate(folders):
        w, s, g = _plan(f, starts[i + 1] if i + 1 < len(starts) else None)
        weeks, goal_id = weeks + w, g or goal_id
        sessions.update(s)
    spans, races, tests = [], [], []
    for e in cal:
        start, end = e.get('start'), e.get('end') or e.get('start')
        if not start:
            continue
        lim = e.get('_limits') or events_mod.parse_limits(e.get('limits') if isinstance(e.get('limits'), str) else '')[0]
        out = set(lim.get('no') or ())
        if lim.get('only'):
            out |= set(events_mod.ENDURANCE) - set(lim['only'])
        if e.get('type') in events_mod.MEDICAL_TYPES:
            spans.append((start, end, '*', e.get('name') or e['type']))
        elif out:
            spans.append((start, end, out, e.get('name') or e['type']))
        if e.get('type') == 'race':
            races.append((start, e.get('priority') or 'C', e.get('name') or ''))
        if e.get('type') == 'test' and start >= str(as_of):
            tests.append((start, e.get('sport') or 'bike', e.get('name') or 'test'))
    for day, ss in sessions.items():
        tests += [(day, s['sport'], s['session']) for s in ss if is_test(s['session']) and s['sport'] in rules.SPORT.values()]
    goal = next((e for e in cal if goal_id and e.get('id') == goal_id and e.get('type') == 'test'), None)
    # a sport only a short trip swaps in (two weeks of running) isn't in play: from two weeks on, unless that's empty
    def sports_in(lo):
        n = Counter(s['sport'] for d, ss in sessions.items() if str(as_of + timedelta(days=lo)) <= d
                    <= str(as_of + timedelta(days=IN_PLAY_DAYS)) for s in ss)
        return {k for k, v in n.items() if v >= IN_PLAY_SESSIONS}
    soon = sports_in(AFTER_DAYS) or sports_in(0)
    return (rules.Calendar(weeks, sessions, spans, races, tests),
            (goal['start'], goal.get('sport') or 'bike', goal.get('name') or 'Goal test') if goal else None,
            soon & set(events_mod.ENDURANCE))


def gather(paths, m, cfg, cal, as_of):
    """The actions due on as_of, most urgent first, from a run's metrics and config, and the plans and events as they
    are now (a run's copy of the events has no limits). cal: the run's events, if events.csv can't be read."""
    live, problems = events_mod.read(paths)
    c, goal_test, plan_sports = calendar(paths, cal if problems and not live else live, as_of)
    sports = plan_sports or {s['group'] for s in m.get('sports') or [] if (s.get('share') or 0) >= RECENT_SHARE} \
        & set(events_mod.ENDURANCE)
    th = m.get('thresholds') or {}
    values = {f: th.get(f) for f in rules.SPORT}
    goal = cfg.get('goal') or {}
    gaps = {g: [tuple(x) for x in v] for g, v in (m.get('sport_gaps') or {}).items()}
    out = rules.tests(as_of, m.get('measured') or {}, values, sports, c, goal, gaps, cfg.get('test_protocol'), goal_test)
    w = rules.weigh_in(as_of, goal, m.get('weight'))
    done = data_reviews.read(paths) if th.get('suggested') or th.get('in_doubt') else {}
    hints = rules.hint_actions(th.get('suggested'), done) + rules.doubt_actions(th.get('in_doubt'), done)
    return rules.sort(out + ([w] if w else []) + hints)

