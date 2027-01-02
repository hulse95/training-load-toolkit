"""The dashboard page's source: index.html (the markup), styles.css, phone.css and js/, put together into one page that works offline.

The scripts share one scope and run in the order of SCRIPTS: each may use the functions of any other, but at load time
only the constants of those before it. There is no build step and nothing to install.
"""
import functools, os

from trainingload.platform import files

HERE = os.path.dirname(os.path.abspath(__file__))
SCRIPTS = (
    'helpers',       # formatting, units, making elements
    'chart',         # time charts: scales, tooltip, crosshair, legend, the table under a chart
    'data',          # the embedded data, indexed by day
    'fitness_day',   # the fitness chart's pinned day, and the plan projected from today
    'series',        # events, recovery and weekly series; sport names, colours and switches
    'filters',       # the filter bar above a list: search, choices, dates
    'header',        # readiness and the tiles
    'fitness',       # the fitness chart, its zoom and navigator
    'whatif',        # the CTL what-if
    'weekly',        # weekly volume
    'refresh',       # the header's Refresh button (tl serve, ADR 0078)
    'import',        # files you pick, brought in (tl serve, ADR 0105)
    'intervals',     # each interval of a planned session as done (tl serve, ADR 0078)
    'zones',         # time in zones by week, planned work against done (ADR 0072)
    'recovery',      # HRV, resting HR, weight, sleep
    'performance',   # efficiency, the power curve
    'durability',    # long rides: power when tired, and heart-rate drift (ADR 0086)
    'heat',          # time in the heat, and an event's expected temperature (ADR 0090)
    'blocks',        # training blocks, and what your power did next (ADR 0088)
    'meters',        # two power meters on one ride (ADR 0054)
    'race',          # a race's details and its routes with their profiles (ADR 0113)
    'events',        # races, events, benchmarks
    'actions',       # threshold tests and weigh-ins due (ADR 0053)
    'activity_columns',   # what the activities table can show, and the picker (ADR 0057)
    'activities',    # the activities table
    'footer',        # coverage and provenance
    'review',        # Data & tools: findings, corrections, how to change the data
    'tools',         # the Tools page
    'connections',   # the services to fetch from, connected here under tl serve (ADR 0094)
    'controls',      # range and units
    'calendar',      # the plan calendar
    'changes',       # forms that change things, under tl serve (ADR 0028)
    'event_fields',  # an event's limits, its activities, and exercises by name, for those forms (ADR 0110)
    'injuries',      # past and recurring injuries, and reminders (ADR 0087)
    'alcohol',       # the alcohol log (ADR 0116)
    'lab',           # tests done in a laboratory, and VO2max over time (ADR 0096)
    'plan_page',     # the Plan page: your plan, its phases, every plan (ADR 0061)
    'your_time',     # the days you can't train or have less time for, on a calendar (ADR 0064)
    'my_calendar',   # the events of the athlete's own calendar, to choose from, under tl serve (ADR 0076)
    'plan_builder',  # making a plan step by step, under tl serve (ADR 0061)
    'fitcompare',    # devices' recordings of one ride, charted (ADR 0055); also tl fit compare --report
    'fitfile',       # the FIT tools on a file you pick, under tl serve (ADR 0051)
    'phone',         # on a phone: the bottom bar, today's card, the calendar by day (ADR 0075); before app, which uses it
    'layout',        # the canvas: where each tile is and how wide, and moving them (ADR 0085)
    'app',           # draws everything; theme, navigation, printing
)


@functools.cache
def template():
    """The page with /*__DATA__*/null where a run's data goes."""
    read = lambda *parts: files.read_text(os.path.join(HERE, *parts))
    scripts = ''.join(read('js', name + '.js') for name in SCRIPTS)
    return (read('index.html').replace('/*__STYLES__*/\n', read('styles.css') + read('phone.css'))
            .replace('/*__SCRIPTS__*/\n', scripts))
