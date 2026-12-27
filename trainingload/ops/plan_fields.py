"""What each plan operation takes, once, for every front-end (ADR 0108). Data only; the operations themselves are in ops/plan.py.

  OPTIONS      the options of tl plan, in the order its help lists them
  OPERATIONS   per operation: the fields of its request (ops/commands.py reads them, the dashboard and assistants send them), each
               with its type and limits, and the options of tl plan that give it

cli/tl.py makes its options and which action takes which from this, and assist/catalogue.py the input of its tools. To add a field: put it
in its operation here (and its option, if tl plan has one), then read it in ops/commands.py and cli/change.py. A test checks that
what commands.py reads is what is listed here, and that the choices typed out in the page's scripts are these.
"""
from dataclasses import dataclass, field

from trainingload.ops.plan import APPROACHES, SPORTS, STAGES
from trainingload.plan import periodise, strength

DAYS = tuple(periodise.DAYS)
EQUIPMENT = strength.EQUIPMENT
PLAN_SPORTS = ('bike', 'run', 'swim')         # what a generated plan is made of; a session can be other too (SPORTS)
STRENGTH = ('auto', 'off', '1', '2')          # strength sessions a week
MAX_KEY = 4                                   # hard sessions a week, at most


@dataclass(frozen=True)
class Option:
    """An option of tl plan. more: what argparse needs besides the help."""
    flag: str
    help: str
    more: dict = field(default_factory=dict)

    @property
    def dest(self):
        return self.more.get('dest') or self.flag[2:].replace('-', '_')


@dataclass(frozen=True)
class Field:
    """One field of an operation's request. schema: its JSON Schema, as assistants are told it. options: the options of tl plan that
    give it (none: its words on the command line do, or tl plan has no way to). offered: False for one only the dashboard sends."""
    name: str
    schema: dict = field(default_factory=dict)
    options: tuple = ()
    offered: bool = True


@dataclass(frozen=True)
class Operation:
    fields: tuple = ()
    required: tuple = ()
    options: tuple = ()     # options of tl plan that are no field of the request, e.g. another plan's folder

    def params(self):
        """{field: JSON Schema} for an assistant's tool."""
        return {f.name: f.schema for f in self.fields if f.offered}

    def takes(self):
        """The options of tl plan this operation takes."""
        return set(self.options).union(*(f.options for f in self.fields))


def _one_of(values, description=None):
    return {'type': 'string', 'enum': list(values), **({'description': description} if description else {})}


def _list_of(values):
    return {'type': 'array', 'items': _one_of(values)}


# ---------------------------------------------------------------- tl plan's options
_FLAG = dict(action='store_true')
OPTIONS = (
    Option('--slot', 'move/skip/edit: which session of the day (when it has two)', dict(type=int)),
    Option('--note', 'move/skip/add/edit: why, kept with the change'),
    Option('--plan', 'move/skip/add/edit/undo/tests: a plan folder other than the one in force', dict(metavar='FOLDER')),
    Option('--to', 'undo: put back the plan as it was before that revision (tl plan undo --list), not just the last change',
           dict(metavar='REVISION')),
    Option('--list', 'undo: list the kept versions of the plan', _FLAG),
    Option('--on', "end: the plan's last day (default: the day before the next plan starts)", dict(metavar='DATE')),
    Option('--hours', 'new: hours a week, min-max (6-10) or a max (8; default: the hours of --weekday-hours and --weekend-hours). '
                      "add/edit: the session's hours (0.75)"),
    Option('--sport', "add/edit: the session's sport (strength: other)", dict(choices=SPORTS)),
    Option('--session', 'add/edit: what it is, e.g. "Easy run 40 min"'),
    Option('--tss', "add/edit: its planned TSS (add's default: an easy session's for its sport and hours)"),
    Option('--key', 'add/edit: a key (hard) session', dict(action='store_true', default=None)),
    Option('--not-key', 'edit: no longer a key session', dict(dest='key', action='store_false', default=None)),
    Option('--workout', 'add/edit: its steps, e.g. "15m z2, 4x(8m 95-100%% / 4m z1), 10m z1": a time, then a zone, %% of threshold, '
                        'watts or pace; its time and TSS come from them', dict(metavar='STEPS')),
    Option('--exercises', 'add/edit: a strength session of these exercises (tl strength lists them), e.g. back_squat,single_leg_rdl',
           dict(metavar='IDS')),
    Option('--stage', 'add/edit with --exercises: adapt, max (default), power or maintain', dict(choices=STAGES)),
    Option('--event', 'new: the race or test it is for (default: your next A race)', dict(metavar='ID')),
    Option('--goal', 'new, without a race: ftp=320 (watts), pace=4:05 (threshold pace per km) or fitness, reached by --end (it adds a '
                     'test that day to your events)', dict(metavar='GOAL')),
    Option('--end', 'new with --goal: the day the goal is for', dict(metavar='DATE')),
    Option('--name', 'new: the plan\'s name (its folder is "<start> <name>")'),
    Option('--replace', 'new: archive a plan that starts on a day of the new one', _FLAG),
    Option('--keep-mine', 'new: build around your own sessions and set weeks in the plan it takes over from', _FLAG),
    Option('--weekday-hours', 'new: hours you have on a weekday (Mon-Fri)', dict(metavar='H')),
    Option('--weekend-hours', 'new: hours you have on Saturday and Sunday', dict(metavar='H')),
    Option('--rest-days', 'new: days with no training, e.g. mon,fri', dict(metavar='DAYS')),
    Option('--start', 'new: a Monday (default: the next one)', dict(metavar='DATE')),
    Option('--approach', 'new/settings: how fast load may rise (default balanced)', dict(choices=APPROACHES)),
    Option('--sports', "new/settings: e.g. bike or bike,run (default: the race's sport; settings: none for just it)"),
    Option('--long-day', 'new/settings: default Sat', dict(choices=DAYS)),
    Option('--no-run-minimum', 'new/settings: no minimum of easy running when the race is not a run (ADR 0031)', _FLAG),
    Option('--run-minimum', 'settings: a minimum of easy running again', _FLAG),
    Option('--max-key', f'new/settings: hard sessions a week at most (0-{MAX_KEY})', dict(type=int, metavar='N')),
    Option('--strength', 'new/settings: strength sessions a week (default auto: 2 in Base and Build, 1 later; ADR 0035)',
           dict(choices=STRENGTH)),
    Option('--equipment', 'new/settings: what you have for strength sessions (default dumbbells)', dict(choices=EQUIPMENT)),
    Option('--working', 'new: a threshold the sessions are written for, e.g. ftp_w=245 (default: your current ones)',
           dict(action='append', metavar='FIELD=VALUE')),
)

# ---------------------------------------------------------------- fields several operations share
DATE = {'type': 'string', 'description': 'YYYY-MM-DD, or today, tomorrow, yesterday, or a weekday (mon..sun: the next one, today included)'}
STRENGTH_SESSION = {
    'exercises': {'type': 'array', 'items': {'type': 'string'}, 'description': 'A strength session of these exercise ids '
                  '(e.g. back_squat, single_leg_rdl, bulgarian_split_squat, calf_raise, side_plank), prescribed for the day'},
    'stage': _one_of(STAGES, 'With exercises: the prescription (default max: heavy, 4-6 reps)'),
}
_WHICH = {'type': 'integer', 'minimum': 1, 'description': 'Which session of the day, when it has two'}
_NOTE = Field('note', {'type': 'string', 'description': 'Why, kept with the change'}, ('note',))
_STRENGTH = tuple(Field(k, v, (k,)) for k, v in STRENGTH_SESSION.items())
_WORKOUT = Field('workout', {'type': 'string', 'description': 'Its steps, e.g. "15m z2, 4x(8m 95-100% / 4m z1), 10m z1": a time, then '
                             'a zone, % of threshold, watts (ride) or pace (run). In place of hours'}, ('workout',))
_SPORT = Field('sport', _one_of(SPORTS), ('sport',))
_TSS = Field('planned_tss', {'type': 'number', 'minimum': 0}, ('tss',))
_APPROACH = Field('approach', _one_of(APPROACHES), ('approach',))
_LONG_DAY = Field('long_day', _one_of(DAYS), ('long_day',))
_SPORTS = Field('sports', _list_of(PLAN_SPORTS), ('sports',))
_HARD = {'type': 'integer', 'minimum': 0, 'maximum': MAX_KEY}
_PLAN = Field('plan', {'type': 'string', 'description': "The plan's name or folder"})

# ---------------------------------------------------------------- the operations
OPERATIONS = {
    'plan.adapt': Operation(),
    'plan.move': Operation((Field('date', DATE), Field('to_date', DATE), Field('slot', _WHICH, ('slot',)), _NOTE), ('date', 'to_date'), ('plan',)),
    'plan.skip': Operation((Field('date', DATE), Field('slot', {'type': 'integer', 'minimum': 1}, ('slot',)),
                            Field('note', {'type': 'string'}, ('note',))), ('date',), ('plan',)),
    'plan.add': Operation((
        Field('date', DATE), _SPORT,
        Field('session', {'type': 'string', 'description': 'What it is, e.g. "Easy run 40 min"'}, ('session',)), *_STRENGTH, _WORKOUT,
        Field('hours', {'type': 'number', 'minimum': 0.1, 'description': 'Up to 12'}, ('hours',)), _TSS,
        Field('key', {'type': 'boolean', 'description': 'A key (hard) session'}, ('key',)), _NOTE), ('date',), ('plan',)),
    'plan.edit': Operation((
        Field('dates', {'type': 'array', 'items': {'type': 'string'}, 'description': 'The sessions\' days: '
                        'YYYY-MM-DD, today, tomorrow or a weekday'}),
        Field('date', offered=False),   # one day, in place of dates
        Field('slot', _WHICH, ('slot',)), Field('session', {'type': 'string'}, ('session',)), _SPORT,
        Field('hours', {'type': 'number', 'minimum': 0.1}, ('hours',)), _TSS, Field('key', {'type': 'boolean'}, ('key',)),
        *_STRENGTH, _WORKOUT, _NOTE), ('dates',), ('plan',)),
    'plan.undo': Operation((Field('revision', {'type': 'string', 'description': 'e.g. 2026-12-14_3; default the last change'}, ('to',)),),
                           options=('list', 'plan')),
    'plan.new': Operation((
        Field('hours_max', {'type': 'number', 'minimum': 1, 'description': 'Most hours a week the plan may ask for '
                            '(default: the sum of the day hours)'}, ('hours',)),
        Field('goal', _one_of(('event', 'ftp', 'pace', 'fitness'), 'event: event_id; ftp: goal_value watts; pace: goal_value m:ss per km; '
                              'fitness: general'), ('goal',)),   # and race, from the dashboard, with the fields of one to add
        Field('goal_value', {'type': 'string'}, ('goal',)), Field('end', DATE, ('end',)),
        Field('name', {'type': 'string', 'description': "The plan's name"}, ('name',)),
        Field('weekday_h', {'type': 'number', 'minimum': 0, 'description': 'Hours on a weekday (Mon-Fri)'}, ('weekday_hours',)),
        Field('weekend_h', {'type': 'number', 'minimum': 0, 'description': 'Hours on Saturday and on Sunday'}, ('weekend_hours',)),
        Field('rest_days', _list_of(DAYS), ('rest_days',)),
        Field('max_key', {**_HARD, 'description': 'Hard sessions a week at most'}, ('max_key',)),
        Field('hours_min', {'type': 'number', 'minimum': 0}, ('hours',)), Field('event_id', {'type': 'string'}, ('event',)),
        Field('start', DATE, ('start',)), _APPROACH, _SPORTS, _LONG_DAY,
        Field('run_minimum', {'type': 'boolean', 'description': 'Keep a minimum of short easy runs for bone '
                              'health when the race is not a run (default true)'}, ('no_run_minimum',)),
        Field('strength', _one_of(STRENGTH, 'Strength sessions a week (default auto: 2 in Base and Build, 1 later)'), ('strength',)),
        Field('equipment', _one_of(EQUIPMENT, 'What the athlete has for strength (default dumbbells)'), ('equipment',)),
        Field('replace', {'type': 'boolean', 'description': 'Archive a plan that starts on a day of the new one '
                          '(else it is refused). Only when the athlete wants it replaced'}, ('replace',)),
        Field('keep_mine', {'type': 'boolean', 'description': 'Build around the sessions the athlete added, moved or '
                            'edited, and the weeks they set, in the plan it takes over from'}, ('keep_mine',)),
        Field('weeks', {'type': 'object', 'description': 'Single weeks set by hand, as propose_plan_week takes them'}),
        Field('working', options=('working',), offered=False),   # an assistant records a threshold instead
        Field('race', offered=False), Field('days', offered=False), Field('dates', offered=False), Field('full', offered=False))),
    'plan.settings': Operation((
        Field('weekly_hours', {'type': 'object', 'description': '{"min": 6, "max": 10}'}, ('hours',)), _APPROACH, _LONG_DAY, _SPORTS,
        Field('run_minimum', {'type': 'boolean'}, ('run_minimum', 'no_run_minimum')), Field('max_key_sessions', _HARD, ('max_key',)),
        Field('strength', {'description': '{"sessions": "auto", "equipment": "gym"} or false'}, ('strength', 'equipment'))), options=('plan',)),
    'plan.availability': Operation((Field('days', {'type': 'object'}),), ('days',), ('plan',)),
    'plan.week': Operation((Field('weeks', {'type': 'object', 'description': '{"2027-01-04": {"hours": 7, "easy": true}, "2027-01-11": null}, '
                                            'by any day of the week'}),), ('weeks',), ('plan',)),
    'plan.tests': Operation(options=('plan',)),
    'plan.rebuild': Operation(options=('plan',)),
    'plan.end': Operation((Field('on', {'type': 'string', 'description': 'its last day, YYYY-MM-DD (default: the day before the next plan)'},
                                 ('on',)),), options=('plan',)),
    'plan.archive': Operation((_PLAN,), ('plan',)),
    'plan.restore': Operation((_PLAN,), ('plan',)),
    'plan.delete': Operation((_PLAN,), ('plan',)),
}


def takes():
    """{action of tl plan: the options it takes}; build and list have no operation."""
    return {'build': set(), 'list': set(), **{name.removeprefix('plan.'): op.takes() for name, op in OPERATIONS.items()}}
