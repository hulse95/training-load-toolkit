"""What the dashboard build puts in the page: the plan, the event form, tiles and captions."""
import json, os, re, shutil, tempfile, unittest
from datetime import date, timedelta

from tests import test_golden as golden
from tests.helpers import TempRoot
from trainingload.analysis import compute, report, runs
from trainingload.athlete import events as events_mod
from trainingload.dashboard import build as dashboard, page
from trainingload.ops import commands
from trainingload.plan import build as plan_build, revise
from trainingload.platform import files
from trainingload.platform.paths import Paths
from trainingload.web import server

DATA = re.compile(r'const DATA = (\{.*?\});\n')


class Folder:
    """A temporary root with the golden run and plan."""
    def __enter__(self):
        self.root = tempfile.mkdtemp(prefix='trainingload-test-')
        self.paths, cfg = Paths(self.root), golden.golden_cfg()
        res = compute.analyse(golden.history(), cfg, golden.AS_OF)
        self.run = report.new_run_folder(self.paths.runs, golden.AS_OF, 'analysis')
        report.write_data(res, self.run)
        report.write_provenance(res, cfg, self.run, dict(config_sha256='-', master_activities_sha256='-' * 12,
                                                         extracts_in_master=['e1']))
        files.write_json(os.path.join(self.run, 'config_used.json'), cfg)
        self.plan = golden.write_plan(self.paths)
        plan_build.build(self.paths, self.plan)
        return self

    def page(self):
        return files.read_text(dashboard.build(self.paths, self.run))

    def __exit__(self, *exc):
        shutil.rmtree(self.root, ignore_errors=True)


def payload(page):
    return json.loads(DATA.search(page).group(1))


def did_of(f, day):
    return payload(f.page())['plan_info']['sessions'][str(day)][0]['did']


class Build(unittest.TestCase):
    def test_each_past_session_says_what_became_of_it(self):
        with Folder() as f:
            acts = runs.Run(f.run).done()
            a = next(x for x in reversed(acts) if x['sport'] == 'bike' and x['date'] < golden.AS_OF and x['tss'])
            alone = a['date'] - timedelta(days=900)   # long before any activity
            rows = [[a['date'], 'Ride', a['hours'] / 2, a['tss'] / 2], [alone, 'Nothing done', 1, 50], [golden.AS_OF + timedelta(days=9), 'Ahead', 1, 50]]
            path = os.path.join(f.plan, 'sessions.csv')
            files.write_csv(path, ['week', 'date', 'session', 'hours', 'planned_tss', 'sport'], [['1', str(d), *r, 'bike'] for d, *r in rows])
            did = lambda: [payload(f.page())['plan_info']['sessions'][str(r[0])][0].get('did') for r in rows]
            self.assertEqual(did(), [dict(result='over', score=50, parts=dict(time=50, tss=50), uid=a['uid']), dict(result='missed'), None])
            files.write_csv(os.path.join(f.plan, 'plan_matches.csv'), ['date', 'slot', 'uid', 'note'], [[str(a['date']), '1', '', '']])
            self.assertEqual(did()[0], dict(result='missed'))     # your correction counts here too
            files.write_text(os.path.join(f.plan, 'plan_matches.csv'), 'date,slot,uid\nsoon,1,\n')
            self.assertEqual(did()[0]['result'], 'over')          # a damaged one is left to tl plan adapt to report
            os.remove(path)                                       # a hand-written plan: its schedule has one session a day
            sched = os.path.join(f.plan, 'plan_schedule.csv')
            r = files.read_csv(sched)
            files.write_csv(sched, list(r[0]), [list(dict(r[0], date=str(a['date']), session='Ride', hours=a['hours'], planned_tss=a['tss']).values())])
            self.assertEqual(did_of(f, a['date'])['score'], 100)

    def test_a_week_off_the_plan_is_said_until_the_plan_is_changed(self):
        with Folder() as f:
            a = next(x for x in reversed(runs.Run(f.run).done()) if x['date'] >= golden.AS_OF - timedelta(days=golden.AS_OF.weekday()) and x['tss'])
            files.write_csv(os.path.join(f.plan, 'sessions.csv'), ['week', 'date', 'session', 'hours', 'planned_tss', 'sport'],
                            [['1', str(golden.AS_OF + timedelta(days=9)), 'Ahead', 1, 50, 'bike'], ['1', str(a['date']), 'Swim', 1, 20, 'swim']])
            drift = lambda: payload(f.page())['plan_info']['drift']
            self.assertGreaterEqual(drift()['extra'], 1)
            os.makedirs(os.path.join(f.plan, 'revisions', f'{golden.AS_OF}_1'))
            self.assertIsNone(drift())

    def test_a_folder_with_an_impossible_date_is_not_a_plan(self):
        with Folder() as f:
            shutil.copytree(f.plan, os.path.join(f.paths.plans, '2026_13_01 plan'))
            self.assertEqual(payload(f.page())['plan_info']['folder'], '2026_03_31 plan')
            self.assertEqual(revise.find_plan(f.paths, golden.AS_OF), f.plan)

    def test_a_schedule_without_rows_is_no_plan(self):
        with Folder() as f:
            path = os.path.join(f.plan, 'plan_schedule.csv')
            for text in ('', files.read_text(path).splitlines()[0] + '\n'):
                files.write_text(path, text)
                self.assertIsNone(payload(f.page())['plan_info'])

    def test_a_written_rest_day_is_not_a_session(self):
        with Folder() as f:
            path = os.path.join(f.plan, 'sessions.csv')
            files.write_text(path, files.read_text(path).rstrip() + '\n1,Build,Mon,Rest,0,0,\n1,Build,Wed,Rest or 20 min walk,0.33,5,\n')
            s = payload(f.page())['plan_info']['sessions']
            self.assertNotIn('2026-04-06', s)
            self.assertIn('2026-04-08', s)   # it has hours


class EventForm(unittest.TestCase):
    def test_the_form_reads_limits_and_hours_from_the_file(self):
        with TempRoot() as t:
            e, problems = events_mod.prepare_add(t.paths, dict(name='Trip', start='2026-12-21', end='2027-01-05',
                                                               type='travel', limits='only:run'))
            self.assertEqual(problems, [])
            events_mod.add(t.paths, e)
            code, d = server.App(t.paths, on_change=None, today=date(2026, 12, 1)).run('info/events', {})
            self.assertEqual((code, d['result']['events'][0]['limits']), (200, 'only:run'))
            r = commands.call(t.paths, 'events.edit', dict(id=e['id'], notes='new'))   # what the form now sends
            self.assertEqual(list(r['changes'][0]['fields']), ['notes'])


class DashboardWithoutGoalFtp(unittest.TestCase):
    def test_tile_handles_missing_goal_ftp(self):
        """Minor: goal.ftp_w is optional but the tile printed "goal undefined W"."""
        html = page.template()
        self.assertIn("T.ftp_goal ? ' · goal '", html)
        self.assertNotIn('goal ${T.ftp_goal} W', html)


class RecoverySourceLabels(unittest.TestCase):
    """A recovery card that mixes devices names each one with its months, not just the one with the most days."""

    def caps(self, spans, counts):
        from trainingload.dashboard import build
        m = {'sources': {'hrv': counts, 'rhr': {}, 'sleep': {}, 'spans': {'hrv': spans}}}
        s = {'hrv': [], 'rhr': [], 'sleep': [], 'pc': [], 'ef': []}
        return build.capabilities(m, s)

    def test_mixed_devices_listed_by_date(self):
        c = self.caps({'whoop': ['2019-01-05', '2021-02-04'], 'garmin': ['2024-03-01', '2026-12-11']},
                      {'whoop': 526, 'garmin': 354})
        self.assertEqual(c['hrv_source'], 'WHOOP Jan 2019 – Feb 2021, Garmin Mar 2024 – Dec 2026')

    def test_one_device_or_old_run(self):
        self.assertEqual(self.caps({'garmin': ['2024-03-01', '2026-12-11']}, {'garmin': 354})['hrv_source'], 'Garmin')
        self.assertEqual(self.caps({}, {'whoop': 526, 'garmin': 354})['hrv_source'], 'WHOOP')   # before Analysis 3.18
