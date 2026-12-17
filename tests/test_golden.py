"""Golden output: a fixed synthetic history run through compute -> report -> dashboard, compared file by file
with tests/golden/. Guards the formats the dashboard and plan builder read, and every number in them.

A change here is either a bug or an intended output change. For an intended one, regenerate and review the diff:
  UPDATE_GOLDEN=1 python3 -m unittest tests.test_golden
then bump ANALYSIS_VERSION / DASHBOARD_VERSION and add a CHANGELOG entry (RUNBOOK -> Change management).
Charts are not compared: PNG bytes vary with the matplotlib version.
"""
import json, os, re, shutil, tempfile, unittest
from datetime import date, timedelta
from unittest import mock

from tests.helpers import CONFIG, activity, bundle
from trainingload.analysis import charts, compute, report
from trainingload.dashboard import build as dashboard
from trainingload.plan import build as plan_build
from trainingload.athlete import config, events
from trainingload.platform import files
from trainingload.platform.paths import Paths
from trainingload.store import master

GOLDEN = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'golden')
AS_OF = date(2026, 3, 31)
VOLATILE = ('generated', 'code_sha', 'analysis_version', 'dashboard_version')   # change with every release


def history():
    """90 days: rides with power and HR, runs with HR only, yoga, one ride in two sources; HRV, RHR, sleep; a weigh-in
    every ten days or so (ADR 0037)."""
    d0, acts = date(2026, 1, 1), []
    for i in range(90):
        day = d0 + timedelta(days=i)
        if i % 3 == 0:
            acts.append(activity(f'garmin:{i}', f'{day} 07:00:00', hours=1.5 + (i % 7) / 10, np_w=180 + i % 40,
                                 avg_hr=135 + i % 15, avg_power_w=170 + i % 30, distance_m=40000 + i * 100,
                                 mean_max_power={'5': 700 + i, '60': 400 + i % 50, '300': 300 + i % 30,
                                                 '1200': 250 + i % 20, '3600': 230 + i % 15}))
        elif i % 3 == 1:   # day 70 (12 Mar) is tagged as a race at the source but isn't in the events: a suggestion
            acts.append(activity(f'garmin:{i}', f'{day} 18:00:00', sport='run', hours=0.75, avg_hr=150, distance_m=9000,
                                 **({'race': True} if i == 70 else {})))
        elif i % 9 == 2:
            acts.append(activity(f'garmin:{i}', f'{day} 20:00:00', sport='yoga', hours=1.0))
    daily = lambda f: [dict(date=str(d0 + timedelta(days=i)), **f(i)) for i in range(90)]
    b = bundle(acts, thresholds={'ftp_w': 250, 'lthr': 170, 'resting_hr': 45, 'ftp_date': '2026-02-01'},
               hrv=daily(lambda i: {'last_night_avg': 50 + i % 9}),
               rhr=daily(lambda i: {'resting_hr': 44 + i % 4}),
               sleep=daily(lambda i: {'sleep_score': 70 + i % 20, 'total_min': 400 + i % 60, 'deep_min': 80,
                                      'light_min': 220, 'rem_min': 90, 'awake_min': 20, 'need_min': 480,
                                      'quality': 'GOOD', 'bedtime': '23:00', 'wake_time': '07:00'}),
               weight=[dict(date=str(d0 + timedelta(days=i)), weight_kg=round(74.0 - i * 0.03, 1), entries=1)
                       for i in range(3, 90, 10)])
    m, _ = master.merge(master.Master(), b, 'e1', '2026-02-01T08:00:00Z')
    strava = bundle([activity('strava:1', '2026-01-01 07:02:00', hours=1.6, np_w=185, avg_hr=136)], source='strava')
    m, _ = master.merge(m, strava, 'e2', '2026-02-02T08:00:00Z')
    return m


def golden_cfg():
    cfg = {**config.DEFAULTS, **CONFIG, 'source_priority': ['garmin', 'strava'],
           'markers': [{'name': 'Start', 'date': '2026-01-01'}],
           'readiness_rules': {'hrv_7d_min_ms': 40, 'rhr_7d_max_bpm': 55, 'rhr_single_day_max_bpm': 60,
                               'sleep_7d_min_score': 60, 'sleep_7d_max_shortfall_h': 1.5, 'tsb_min': -30}}
    cfg['baseline_window'] = {'name': 'Base', 'start': '2026-01-15', 'end': '2026-02-15'}
    return config.with_calendar(cfg, events.merged(EVENTS, events.from_config(cfg)))


# events.csv rows: a past race with a session (21 Feb, a ride), a past race with none (25 Feb), an illness span,
# a test, and a future A race over two days
EVENTS, _problems = events.check([
    dict(name='Spring sportive', start='2026-02-21', type='race', priority='B', sport='bike', distance_km='100',
         result='3:05:00', status='finished'),
    dict(name='Cancelled 10k', start='2026-02-25', type='race', priority='C', sport='run', status='dns'),
    dict(name='Flu', start='2026-02-02', end='2026-02-06', type='illness'),
    dict(name='FTP test', start='2026-03-01', type='test', sport='bike'),
    dict(name='Mountain 100', start='2026-04-25', end='2026-04-26', type='race', priority='A', sport='run',
         distance_km='161', elevation_m='6000', target='sub 30 h')])
assert not _problems, _problems


def write_plan(paths):
    """A 3-week block to the A race, starting the Monday after the run (6 Apr; 31 Mar is a Tuesday, so 5 rest days
    between), with a run session in a bike plan and a test day."""
    folder = os.path.join(paths.plans, '2026_03_31 plan')
    os.makedirs(folder)
    files.write_json(os.path.join(folder, 'plan.json'), {'start': '2026-04-06', 'analysis_run': '2026_03_31 analysis',
                                                         'sport': 'bike', 'working': {'ftp_w': 255}})
    rows = [['1', 'Build', 'Tue', 'Sweet spot 3x12', '1.5', '95', ''], ['1', 'Build', 'Thu', 'Easy run 45 min', '0.75', '40', 'run'],
            ['1', 'Build', 'Sat', 'Long ride 4 h', '4', '200', ''], ['2', 'Build', 'Tue', 'Threshold 3x10', '1.5', '100', ''],
            ['2', 'Build', 'Sun', 'FTP test', '1.25', '85', ''], ['3', 'Taper', 'Wed', 'Openers', '1', '50', '']]
    files.write_csv(os.path.join(folder, 'sessions.csv'), ['week', 'phase', 'day', 'session', 'hours', 'planned_tss', 'sport'], rows)
    return folder


class Golden(unittest.TestCase):
    maxDiff = None

    @unittest.skipUnless(charts.available(), 'matplotlib is optional (CI runs a job without it)')
    def test_charts_draw(self):
        """Every chart renders with the installed matplotlib (CI runs the oldest supported and the newest).
        The images aren't compared; this catches API changes between matplotlib versions."""
        cfg = dict(golden_cfg(), events=[{'name': 'Block', 'kind': 'block', 'start': '2026-02-01', 'end': '2026-02-14'}])
        res = compute.analyse(history(), cfg, AS_OF)
        out = tempfile.mkdtemp()
        try:
            charts.draw(res, cfg, out)
            pngs = sorted(f for f in os.listdir(out) if f.endswith('.png'))
            self.assertGreaterEqual(len(pngs), 5, pngs)
            for f in pngs:
                self.assertTrue(files.read_bytes(os.path.join(out, f)).startswith(b'\x89PNG'), f)
        finally:
            shutil.rmtree(out)

    def test_outputs_match_golden(self):
        cfg = golden_cfg()
        root = tempfile.mkdtemp()
        try:
            paths = Paths(root)
            res = compute.analyse(history(), cfg, AS_OF)
            out = report.new_run_folder(paths.runs, AS_OF, 'analysis')
            report.write_data(res, out)
            with mock.patch.object(charts, 'available', return_value=True):   # the same text with or without it
                report.write_summary(res, cfg, out)
            report.write_provenance(res, cfg, out, dict(config_sha256='-', master_activities_sha256='-' * 12,
                                                         extracts_in_master=['e1', 'e2']))
            files.write_json(os.path.join(out, 'config_used.json'), cfg)
            plan = write_plan(paths)
            plan_build.build(paths, plan)
            page = dashboard.build(paths, out)
            payload = json.loads(re.search(r'const DATA = (\{.*?\});\n', files.read_text(page)).group(1))
            for k in VOLATILE:
                payload.pop(k, None)
            produced = {f: files.read_text(os.path.join(out, f)) for f in sorted(os.listdir(out))
                        if f.endswith(('.csv', '.json', '.md')) and f not in ('run_meta.json', 'config_used.json')}
            for f in ('plan_schedule.csv', 'plan_meta.json'):   # the plan built from this run
                produced[f] = files.read_text(os.path.join(plan, f)).replace(f'"{plan_build.PLAN_VERSION}"', '"<version>"')
            produced['summary.md'] = produced['summary.md'].replace(f'v{report.ANALYSIS_VERSION}', 'v<version>')
            produced['dashboard_data.json'] = json.dumps(payload, indent=1, sort_keys=True) + '\n'
            if os.environ.get('UPDATE_GOLDEN'):
                shutil.rmtree(GOLDEN, ignore_errors=True)
                os.makedirs(GOLDEN)
                for f, text in produced.items():
                    with open(os.path.join(GOLDEN, f), 'w') as fh:
                        fh.write(text)
            expected = {f: files.read_text(os.path.join(GOLDEN, f)) for f in sorted(os.listdir(GOLDEN))}
            self.assertEqual(sorted(produced), sorted(expected), 'a file was added or removed')
            for f in expected:
                self.assertEqual(produced[f], expected[f], f'{f} differs from tests/golden/{f}')
        finally:
            shutil.rmtree(root)
