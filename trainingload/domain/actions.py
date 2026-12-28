"""What the athlete needs to measure, and when (ADR 0053): threshold tests and weigh-ins, as actions.

A threshold goes stale: fitness moves, and every score, zone and plan rests on it. Each threshold the goal or the
sports in play rely on is due again an interval after it was last measured: a test event, a value the athlete set, an
all-out effort an estimate rests on, or a new value from a source. So an estimate kept fresh by hard rides needs no
test. Coaching practice, not a consensus (sources in the ADR):
  FTP                   every 8 weeks in Base, 6 in Build and Specific, when fitness moves fastest; 8 without a plan
  run threshold         8 weeks (pace or power)
  LTHR, run LTHR        12 weeks: heart rate at threshold moves only a few beats
  swim CSS              12 weeks
A break of BREAK_DAYS or more without the sport (a trip, an illness) makes it due a week after the return, if that is
sooner. A test is suggested at the end of a recovery week near the due day (rested, not mid-block), never in a taper,
in the RACE_CLEAR_DAYS before an A race, or on a day an event rules the sport out. A test already planned (a plan
session or a test event) covers it.

A weight goal (goal.weight_kg) adds a weigh-in: a few mornings a week, read as the weekly average, due when the last
WEIGH_DAYS have none. Only with a goal that needs it: frequent weighing without a reason is no help.
Pure: no I/O.
"""
import re
from datetime import date, timedelta

TEST = re.compile(r'\btests?\b', re.IGNORECASE)
NEAR_TEST = re.compile(r'\b(after|before|for|from|until|since|following|ahead of|pre|post)\b[^:;,(]*$', re.IGNORECASE)


def names_test(name):
    """Whether a session or activity of this name is a test: 'FTP test: 20 min all-out after warm-up', not one that only
    mentions it ('Z2 45 min straight after the FTP test')."""
    return any(not NEAR_TEST.search(name[:m.start()]) for m in TEST.finditer(name or ''))


SPORT = {'ftp_w': 'bike', 'lthr': 'bike', 'run_ftp_w': 'run', 'run_threshold_pace': 'run', 'run_lthr': 'run',
         'swim_css': 'swim'}
LABEL = {'ftp_w': 'FTP', 'lthr': 'LTHR', 'run_ftp_w': 'run FTP', 'run_threshold_pace': 'run threshold pace',
         'run_lthr': 'run LTHR', 'swim_css': 'swim CSS'}
INTERVAL_DAYS = {'ftp_w': {'Base': 56, 'Build': 42, 'Specific': 42}, 'run_ftp_w': 56, 'run_threshold_pace': 56,
                 'lthr': 84, 'run_lthr': 84, 'swim_css': 84}
NO_PLAN_DAYS = {'ftp_w': 56}
BREAK_DAYS, BACK_DAYS = 14, 7          # this long without the sport, then due this long after the return
SOON_DAYS, OVERDUE_DAYS = 14, 14       # due within this: soon; this far past: overdue
SNAP_BEFORE, SNAP_AFTER = 14, 7        # a recovery week's end this close to the due day is taken instead
RACE_CLEAR_DAYS = 10                   # no test in the days before an A race (other than the test itself)
TEST_GAP_DAYS = 28                     # two tests of a sport closer than this: one is too many
LATE_DAYS = 21                         # a test already due: one planned in the next three weeks covers it
WEIGH_DAYS = 7
PROTOCOLS = ('ramp', '20min')

HOW = {
    ('ftp_w', 'ramp'): ('A ramp test (Zwift, TrainerRoad and others have one): steps of a minute that get harder until '
                        'you can\'t hold the power. FTP is 75% of your best minute.'),
    ('ftp_w', '20min'): ('After a warm-up with a few hard minutes, 20 minutes as hard as you can hold, evenly paced. FTP '
                         'is 95% of the average power; the 20 minutes\' average heart rate is a good LTHR.'),
    'lthr': ('The average heart rate of a 20-minute all-out effort (a 20-minute FTP test gives it), or a lactate '
             'threshold test on a watch that has one, with a chest strap.'),
    'run_ftp_w': ('30 minutes as hard as you can hold, alone, on flat ground (or a 5 or 10 km race): run FTP is the '
                  'average power of the last 20 minutes, and their average heart rate your run LTHR.'),
    'run_threshold_pace': ('30 minutes as hard as you can hold, alone, on flat ground (or a 5 or 10 km race): your '
                           'threshold pace is the average pace of the last 20 minutes.'),
    'run_lthr': 'The average heart rate of the last 20 minutes of a 30-minute all-out run.',
    'swim_css': '400 m then 200 m all-out, with a full rest between: CSS is 200 m over the difference of the two times.',
}
SAME_WAY = 'Rested (the end of a recovery week), fed and drunk, the same protocol and setup each time.'
RECORD = {
    'ftp_w': 'tl thresholds set --ftp-w <W> --from <date>', 'lthr': 'tl thresholds set --lthr <bpm> --from <date>',
    'run_ftp_w': 'tl thresholds set --run-ftp-w <W> --from <date>',
    'run_threshold_pace': 'tl thresholds set --run-threshold-pace <m:ss> --from <date>',
    'run_lthr': 'tl thresholds set --run-lthr <bpm> --from <date>',
    'swim_css': 'tl thresholds set --swim-css <m:ss> --from <date>',
}
ORDER = ('overdue', 'due', 'soon', 'planned', 'ok')
HR_FIELDS = ('lthr', 'run_lthr')


def _d(v):
    return v if isinstance(v, date) else date.fromisoformat(str(v)[:10])


class Calendar:
    """The plan and events as actions read them.
    weeks: [{start, phase, recovery}] (generated plans; a hand-written one has phases and no recovery weeks);
    sessions: {date: [{sport, session, key}]}; spans: [(start, end, sports ruled out (a set; '*' all), name)];
    races: [(date, priority, name)]; tests: [(date, sport, name)] planned tests, sessions and test events alike."""

    def __init__(self, weeks=(), sessions=None, spans=(), races=(), tests=()):
        self.weeks = sorted(({**w, 'start': _d(w['start'])} for w in weeks), key=lambda w: w['start'])
        self.sessions = {_d(k): v for k, v in (sessions or {}).items()}
        self.spans = [(_d(a), _d(b), s, n) for a, b, s, n in spans]
        self.races = [(_d(x), p, n) for x, p, n in races]
        self.tests = sorted((_d(x), s, n) for x, s, n in tests)

    def week(self, day):
        return next((w for w in reversed(self.weeks) if w['start'] <= day < w['start'] + timedelta(days=7)), None)

    def phase(self, day):
        w = self.week(day)
        return w['phase'] if w else None

    def ruled_out(self, day, sport):
        return any(a <= day <= b and (s == '*' or sport in s) for a, b, s, _ in self.spans)

    def blocked(self, day, sport):
        """No test this day: a taper, the days before an A race, or the sport ruled out."""
        if self.phase(day) == 'Taper' or self.ruled_out(day, sport):
            return True
        return any(p == 'A' and day < x <= day + timedelta(days=RACE_CLEAR_DAYS) for x, p, _ in self.races)

    def has(self, day, sport, key=None):
        return any(s['sport'] == sport and (key is None or bool(s.get('key')) == key) for s in self.sessions.get(day, ()))

    def breaks(self, sport, after, until):
        """(first day back) after each stretch of BREAK_DAYS or more ruling the sport out, from `after` to `until`."""
        out = []
        for a, b, s, _ in self.spans:
            if (s == '*' or sport in s) and (b - a).days + 1 >= BREAK_DAYS and after < b + timedelta(days=1) <= until:
                out.append(b + timedelta(days=1))
        return out


def interval(field, cal, day):
    """Days until field is due again, measured on `day`: by the plan's phase six weeks on (Taper: Specific's)."""
    i = INTERVAL_DAYS[field]
    if not isinstance(i, dict):
        return i
    phase = cal.phase(day + timedelta(days=42)) or cal.phase(day)
    if phase == 'Taper':
        phase = 'Specific'
    return i.get(phase) or NO_PLAN_DAYS[field]


def due_after(field, last, cal, gaps=()):
    """The day field is due, last measured on `last`: the interval on, or a week after a break, if sooner. gaps: past
    stretches without the sport [(start, end)] (metrics sport_gaps), besides the calendar's."""
    due = last + timedelta(days=interval(field, cal, last))
    if field in HR_FIELDS:   # heart rate at threshold hardly moves over a break: the interval stands
        return due
    backs = cal.breaks(SPORT[field], last, due) + [_d(b) + timedelta(days=1) for a, b in gaps
                                                    if (_d(b) - _d(a)).days + 1 >= BREAK_DAYS and _d(b) >= last]
    for back in backs:
        due = min(due, max(back + timedelta(days=BACK_DAYS), last + timedelta(days=1)))
    return due


def suggest(sport, due, cal, today):
    """The day to test, due on `due`: the end of the nearest recovery week (its last three days) from SNAP_BEFORE days
    before to SNAP_AFTER after, a day with an easy session of the sport first (a test in its place adds little), then
    the nearest; else the first open day from the
    due day (or today) with one, within a week; else that day. None if no open day comes in 4 weeks."""
    cands = []
    for w in cal.weeks:
        if not w.get('recovery'):
            continue
        for k in (6, 5, 4):
            x = w['start'] + timedelta(days=k)
            if due - timedelta(days=SNAP_BEFORE) <= x <= due + timedelta(days=SNAP_AFTER) and x >= today \
                    and not cal.blocked(x, sport):
                cands.append((not cal.has(x, sport, key=False), abs((x - due).days), -k, x))
    if cands:
        return min(cands)[3]
    start = max(due, today)
    days = [start + timedelta(days=i) for i in range(28)]
    open_ = [x for x in days if not cal.blocked(x, sport)]
    easy = [x for x in open_[:7] if cal.has(x, sport, key=False)]
    return (easy or open_ or [None])[0]


def covers(due, today):
    """The days a planned test covers a test due on `due`: near it, or soon, if it is due already."""
    return due - timedelta(days=SNAP_BEFORE), (due + timedelta(days=SNAP_AFTER) if due > today
                                               else today + timedelta(days=LATE_DAYS))


def chain(field, last, cal, today, until, gaps=(), goal_test=None, first=None):
    """The test days for field from `last` up to `until`, each from the one before: [(due, day, planned)]. A planned
    test counts as done on its day. None before `first` (default today: a plan that starts later). Stops where the
    goal test (a date) is less than TEST_GAP_DAYS away."""
    out: list[tuple[date, date, bool]] = []
    sport, first = SPORT[field], max(first or today, today)
    while True:
        due = due_after(field, last, cal, gaps) if last else today
        lo, hi = covers(due, first)
        planned = next((x for x, s, _ in cal.tests if s == sport and x > (last or date.min) and x >= first
                        and lo <= x <= hi), None)
        day = planned or suggest(sport, due, cal, first)
        if day is None or day > until or (goal_test and day != goal_test and (goal_test - day).days < TEST_GAP_DAYS
                                           and day < goal_test):
            return out
        out.append((due, day, bool(planned)))
        last, gaps = day, ()


def surplus(sport, days, cal, today, goal_test=None):
    """The planned tests of the sport from today that `days` (the test days, chain) don't take, nor the goal test:
    [(date, name)]. One so close to another is a hard session that measures nothing new."""
    keep = set(days) | ({goal_test} if goal_test else set())
    return [(x, n) for x, s, n in cal.tests if s == sport and x >= today and x not in keep]


def status(due, today, planned):
    if planned:
        return 'planned'
    if due < today - timedelta(days=OVERDUE_DAYS):
        return 'overdue'
    if due <= today:
        return 'due'
    return 'soon' if due <= today + timedelta(days=SOON_DAYS) else 'ok'


def fields_for(sports, values, goal):
    """The thresholds in play: FTP and LTHR for riding, the run threshold you use (pace, or power if you have it) for
    running, CSS for swimming; FTP whenever the goal names one."""
    out = []
    if 'bike' in sports or (goal or {}).get('ftp_w'):
        out.append('ftp_w')
    if sports:
        out.append('lthr')
    if 'run' in sports:
        out += ['run_ftp_w'] if values.get('run_ftp_w') and not values.get('run_threshold_pace') else ['run_threshold_pace']
        if values.get('run_lthr'):
            out.append('run_lthr')
    if 'swim' in sports:
        out.append('swim_css')
    return out


def how_text(field, protocol):
    return HOW.get((field, protocol)) or HOW.get(field) or HOW[(field, '20min')]


def tests(today, measured, values, sports, cal, goal=None, gaps=None, protocol=None, goal_test=None):
    """The threshold actions: one per field in play (fields_for), most urgent first.
    measured: {field: {date, how, value}} (metrics measured); gaps: {sport: [(start, end)]} (metrics sport_gaps);
    protocol: {sport: 'ramp' | '20min'}; goal_test: (date, sport, name) of the plan's goal, a test event."""
    out = []
    for f in fields_for(sports, values, goal):
        m = (measured or {}).get(f)
        last = _d(m['date']) if m and m.get('date') else None
        sport = SPORT[f]
        due = due_after(f, last, cal, (gaps or {}).get(sport, ())) if last else today
        lo, hi = covers(due, today)
        planned = next(((x, n) for x, s, n in cal.tests if s == sport and x >= today and (not last or x > last)
                        and lo <= x <= hi), None) if f not in HR_FIELDS else None
        day = planned[0] if planned else suggest(sport, due, cal, today)
        st = status(due, today, bool(planned))
        why = (f"last measured {last} ({(m or {}).get('how')})" if last else 'never measured: no test or value on record')
        if last and due < last + timedelta(days=interval(f, cal, last)):
            why += f'; a break from {sport} before then, so a week after you are back'
        proto = (protocol or {}).get(sport, '20min')
        out.append(dict(
            id=f'test:{f}', kind='test', field=f, sport=sport, label=f'{LABEL[f]} test' if f not in ('lthr', 'run_lthr')
            else f'{LABEL[f]} check', status=st, due=str(due), day=str(day) if day else None,
            planned=planned[1] if planned else None, last=m if last else None,
            goal=bool(f == 'ftp_w' and (goal or {}).get('ftp_w')), why=why,
            how=how_text(f, proto) + ' ' + SAME_WAY, record=RECORD[f],
            every_days=interval(f, cal, last or today)))
    if goal_test:
        x, sport, name = goal_test
        x = _d(x)
        if x >= today:
            out.append(dict(id='goal_test', kind='goal_test', field=None, sport=sport, label=name, status='planned',
                            due=str(x), day=str(x), planned=name, last=None, goal=True,
                            why='the test your plan builds to', how=SAME_WAY, record=None, every_days=None))
    return sort(out)


def weigh_in(today, goal, weight):
    """The weigh-in action for a weight goal (goal.weight_kg), or None without one. weight: metrics weight."""
    target = (goal or {}).get('weight_kg')
    if not target:
        return None
    w = weight or {}
    last = _d(w['latest'][0]) if w.get('latest') else None
    due = last + timedelta(days=WEIGH_DAYS) if last else today
    avg = w.get('last_7d_avg') or w.get('last_28d_avg')
    to_go = round(avg - target, 1) if avg else None
    st = 'due' if due <= today else 'soon' if due <= today + timedelta(days=2) else 'ok'
    if last and due < today - timedelta(days=OVERDUE_DAYS):
        st = 'overdue'
    trend = ''
    if w.get('last_28d_avg') and w.get('prev_28d_avg'):
        trend = f", {w['last_28d_avg'] - w['prev_28d_avg']:+.1f} kg on the 4 weeks before"
    why = (f"goal {target:g} kg; {w.get('weigh_ins_7d', 0)} weigh-in(s) in the last 7 days"
           + (f", average {avg:g} kg, {abs(to_go):g} kg {'above' if to_go > 0 else 'below'} it{trend}" if avg and to_go
              else f', average {avg:g} kg: at it{trend}' if avg else ''))
    return dict(id='weigh_in', kind='weigh_in', field='weight_kg', sport=None, label='Weigh in', status=st,
                due=str(due), day=None, planned=None, last=dict(date=str(last), how='weigh-in') if last else None,
                goal=True, why=why,
                how=('2 or 3 mornings a week: after waking and the toilet, before eating or drinking, on the same scale. '
                     'Day to day it moves a kilo or two with water; the weekly average is what to watch.'),
                record='A connected scale, or enter it in the app your weigh-ins come from; the next refresh or export brings it in.', every_days=WEIGH_DAYS)


HINT = {'ftp_w': 'FTP', 'lthr': 'threshold heart rate', 'run_threshold_pace': 'threshold pace', 'run_lthr': 'running threshold heart rate'}
HINT_HOW = ('Preview it to see which sessions and zones change; nothing does until you apply it. Say not now if the {session} was '
            'measured wrongly (GPS{belt}, a heart rate that jumped) or wasn\'t a fair one.')


def _shown(field, v):
    if field == 'run_threshold_pace':
        return f'{int(round(v)) // 60}:{int(round(v)) % 60:02d} /km'
    return f"{v:.0f} {'W' if field == 'ftp_w' else 'bpm'}"


def hint_actions(suggested, done=()):
    """An action for each session that says a threshold has moved (threshold_hints.find, ADR 0098), unless its id is in done."""
    out = []
    for s in suggested or []:
        if s['id'] in done:
            continue
        run, day, why, values = s['sport'] == 'run', _d(s['date']), [], {}
        for h in s['hints']:
            f, new, was = h['field'], _shown(h['field'], h['value']), _shown(h['field'], h['was'])
            values[f] = _shown(f, h['value']).split(' ')[0]
            did = _shown('run_threshold_pace', 1000 / h['held']) if run else f"{h['held']:.0f} W"
            if f in ('lthr', 'run_lthr'):
                why.append(f"Your heart rate averaged {h['hr']} bpm over the last 20 minutes of a hard half hour, above your {HINT[f]} of {was}.")
            elif h['higher']:
                why.append(f"You held {did} for {h['s'] // 60} minutes at {h['hr']} bpm, which points to a {HINT[f]} of about {new}; yours is {was}.")
            else:
                why.append(f"You held {did} for {h['s'] // 60} minutes at {h['hr']} bpm, at or above your threshold heart rate, so your {HINT[f]} may be nearer {new} than {was}.")
            if h['basis'] == 'source':
                why.append(f'Your {HINT[f]} comes from your device now; recording one keeps yours from then on.')
        first = s['hints'][0]
        label = HINT[first['field']]
        out.append(dict(id=s['id'], kind='threshold', field=first['field'], sport=s['sport'], label=f"New {label}: {_shown(first['field'], first['value'])}?",
                        status='due', due=s['date'], day=None, planned=None, goal=False, why=' '.join(why),
                        how=HINT_HOW.format(session='run' if run else 'ride', belt='' if run else ', a power meter not zeroed'),
                        record='tl thresholds set ' + ' '.join(f"--{f.replace('_', '-')} {v}" for f, v in values.items()) + f" --from {day}",
                        values=values, name=s['name']))
    return out


def doubt_id(x):
    """Its id among the actions: a temporary value is another question than the doubt alone, turned down by itself."""
    return x['id'] + (':value' if x['value_then'] else '')


def doubt_actions(rows, done=()):
    """An action for each threshold a break has put in doubt (threshold_breaks.find, ADR 0099): a temporary value to preview (kind
    threshold), or where there is none only that it is in doubt (kind in_doubt). Not those whose doubt_id is in done."""
    out = []
    for x in rows or []:
        if doubt_id(x) in done:
            continue
        run, f, n, c = x['sport'] == 'run', x['field'], len(x['dates']), x['check']
        what, sport, name = 'run' if run else 'ride', 'running' if run else 'cycling', HINT[x['field']]
        days = (_d(x['end']) - _d(x['start'])).days + 1
        why = [f"Your {name} of {_shown(f, x['value'])} {'is a temporary value: it ' if x['temporary'] else ''}has not been tested since "
               + (f'{days} days without {sport}, up to {_d(x["end"]).day} {_d(x["end"]):%b}.' if x['kind'] == 'off' else f'your {sport} fell to half its usual load or less.')
               + f" {n} {what}{'s' if n > 1 else ''} since then {'are' if n > 1 else 'is'} scored with it."]
        newest = f"{'first' if x['kind'] == 'off' else 'latest'} {c['sessions']} {what}s{' back' if x['kind'] == 'off' else ''}" if c else ''
        if c and c['clear']:
            why.append(f"Your {newest} took a higher heart rate: {-c['pct']:.0f}% less {'speed' if run else 'power'} for the same effort, "
                       f"more than your usual swings of {c['swing_pct']:.0f}%.")
        elif c:
            why.append(f"Your heart rate on your {newest} was within its usual swings, so there is no sign of a big change.")
        then = x['value_then']
        value = _shown(f, then).split(' ')[0] if then else None
        if then:
            why.append('The value suggested takes half of that, as part of it passes within a week or two of training.')
        out.append(dict(id=doubt_id(x), kind='threshold' if then else 'in_doubt', field=f, sport=x['sport'], status='due' if then else 'soon', due=x['value_from'] if then else x['since'],
                        label=f'Temporary {name}: {_shown(f, then)}?' if then else f"{name[0].upper() + name[1:]} {_shown(f, x['value'])}: not confirmed",
                        day=None, planned=None, goal=False, why=' '.join(why), temporary=bool(then), values={f: value} if then else {}, name='',
                        how=f'A test settles it, and so does a hard {what} held near it.' + (f' Record the result from the first day back to score the {what}s since then with it.' if x['kind'] == 'off' else ''),
                        record=f"tl thresholds set --{f.replace('_', '-')} {value or '<value>'} --from {x['value_from'] if then else x['since'] if x['kind'] == 'off' else '<date>'}" + (' --temporary' if then else '')))
    return out


def sort(actions):
    return sorted(actions, key=lambda a: (ORDER.index(a['status']), a['due'] or '', a['id']))
