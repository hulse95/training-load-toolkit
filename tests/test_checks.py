"""Data that imports cleanly but looks wrong, and backups that are overdue (ADR 0044)."""
import contextlib, io, json, os, shutil, unittest
from datetime import date, datetime, timedelta
from unittest import mock

from tests.helpers import CONFIG, TempRoot, activity, bundle
from tests.test_tl import FakeHost
from trainingload.analysis import runs
from trainingload.cli import analyse, ingest as ingest_cli, tl
from trainingload.domain import checks
from trainingload.ingestion import backup, service
from trainingload.ops import checks as ops
from trainingload.athlete import data_reviews
from trainingload.platform import clock, files
from trainingload.platform.errors import DataError

TH = {'lthr': 170, 'resting_hr': 50}
AS_OF = date(2026, 3, 1)


def row(uid='garmin:1', start='2026-01-05 07:00:00', hours=1.0, sport='ride', km=25.0, tss=50.0, method='hr', hr=130, np=None, **kw):
    a = activity(uid, start, hours=hours, sport=sport, **kw)
    group = {'ride': 'bike', 'run': 'run', 'hike': 'low'}.get(sport, 'other')
    return dict(date=date.fromisoformat(start[:10]), type=sport, group=group, hours=hours, km=km, tss=tss, method=method, hr=hr, np=np, a=a)


def ids(found):
    return [f['id'] for f in found]


class Find(unittest.TestCase):
    def find(self, *rows):
        return ids(checks.find(list(rows), lambda day: TH))

    def test_ordinary_sessions_raise_nothing(self):
        self.assertEqual(self.find(row(), row('garmin:2', '2026-01-06 07:00:00', sport='run', km=12, tss=70, hr=150)), [])

    def test_an_impossible_speed(self):
        self.assertEqual(self.find(row(km=60)), ['speed:garmin:1'])
        self.assertEqual(self.find(row(km=2, hours=0.02, tss=1)), [])                       # too short to judge
        self.assertEqual(self.find(row(km=30, hours=2, moving_s=1800.0)), ['speed:garmin:1'])   # over the moving time

    def test_load_that_cannot_be_held(self):
        self.assertEqual(self.find(row(tss=140, method='power', hr=None)), ['intensity:garmin:1'])
        self.assertEqual(self.find(row(tss=140, method='rpe', hr=None)), [])   # the athlete's own word

    def test_load_that_heart_rate_contradicts(self):
        self.assertEqual(self.find(row(tss=3, method='power')), ['fit:garmin:1'])
        self.assertEqual(self.find(row(tss=1.2, hours=0.475, hr=112, km=9, moving_s=172.0, signal_gap_s=1300.0)), ['fit:garmin:1'])

    def test_two_sessions_at_once(self):
        a, b = row(), row('garmin:2', '2026-01-05 07:30:00')
        self.assertEqual(self.find(a, b), ['overlap:garmin:1+garmin:2'])
        self.assertEqual(self.find(a, row('garmin:2', '2026-01-05 07:55:00')), [])          # five minutes
        self.assertEqual(self.find(a, row('manual:2', '2026-01-05 07:30:00')), [])          # its time is rough

    def test_a_guess_is_raised_when_it_matters(self):
        day = lambda i: f'{date(2026, 1, 1) + timedelta(days=i)} 07:00:00'
        est = dict(method='est', hr=None)
        usual = [row(f'garmin:{i}', day(i)) for i in range(10)]
        self.assertEqual(self.find(*usual, row('garmin:x', day(10), **est)), ['guess:garmin:x'])
        self.assertEqual(self.find(*usual[:5], row('garmin:x', day(10), **est)), [])        # nothing is usual yet
        self.assertEqual(self.find(row('garmin:x', hours=4, km=80, **est)), ['guess:garmin:x'])   # long: always
        many = [row(f'garmin:n{i}', day(10 + i), **est) for i in range(8)]
        self.assertEqual(len(self.find(*usual, *many)), 2)                                  # then it is what is usual


class History(unittest.TestCase):
    def snap(self, run, tss, ctl=50.0, late=50.0):
        return dict(run=run, as_of='2026-01-31', tss={u: (d, t) for u, (d, t) in tss.items()}, ctl={'2026-01-25': ctl, '2026-01-31': late})

    def test_what_changed_in_the_past(self):
        before = self.snap('old', {'a:1': ('2026-01-05', 10), 'a:2': ('2026-01-06', 50), 'a:3': ('2026-01-07', 40)})
        self.assertIsNone(checks.history(before, before))
        after = self.snap('new', {'a:1': ('2026-01-05', 40), 'a:2': ('2026-01-06', 52), 'a:4': ('2026-01-08', 30),
                                  'a:5': ('2026-01-31', 99)}, ctl=51.4)
        f = checks.history(before, after)
        self.assertEqual(f['uids'], ['a:1', 'a:3', 'a:4'])   # not a:2 (2 TSS), nor a:5 (its day wasn't over)
        self.assertIn('+1.4', f['message'])
        self.assertRegex(checks.history(dict(before, run='2026_01_31 analysis (3)'), after)['id'], r'^[\w.:+-]+$')   # no quoting needed
        self.assertEqual(checks.history(before, after, mine={'a:1'})['uids'], ['a:3', 'a:4'])   # corrected by the athlete

    def test_fitness_alone_counts_too(self):
        tss = {'a:1': ('2026-01-05', 10)}
        self.assertIsNone(checks.history(self.snap('old', tss), self.snap('new', tss, ctl=50.5)))
        self.assertEqual(checks.history(self.snap('old', tss), self.snap('new', tss, ctl=51.5))['uids'], [])

    def test_the_day_that_was_not_over_and_what_you_added_yourself_are_no_surprise(self):
        old = self.snap('old', {'a:1': ('2026-01-05', 10)})
        run = self.snap('new', {'a:1': ('2026-01-05', 10), 'a:2': ('2026-01-31', 79)}, late=51.9)      # that afternoon's run
        self.assertIsNone(checks.history(old, run))
        added = self.snap('new', {'a:1': ('2026-01-05', 10), 'manual:1': ('2026-01-10', 150)}, ctl=52.0)
        self.assertIsNone(checks.history(old, added, mine={'manual:1'}))
        self.assertIsNotNone(checks.history(old, added))


class EndToEnd(unittest.TestCase):
    def setUp(self):
        self.t = TempRoot(CONFIG).__enter__()
        self.addCleanup(self.t.__exit__, None, None, None)
        acts = [activity(f'garmin:{i}', f'2026-02-{i:02d} 07:00:00', hours=1, avg_hr=130, distance_m=25000.0) for i in range(1, 20)]
        acts.append(activity('garmin:fast', '2026-02-21 07:00:00', hours=1, avg_hr=130, distance_m=90000.0))
        acts.append(activity('garmin:ancient', '2025-02-21 07:00:00', hours=1, avg_hr=130, distance_m=90000.0))
        self.acts = acts
        self.ingest('a.json', acts)
        for target, value in (('today', lambda paths=None: AS_OF), ('now', lambda: datetime(2026, 3, 1, 9))):
            patch = mock.patch.object(clock, target, value)
            patch.start()
            self.addCleanup(patch.stop)

    def ingest(self, name, acts):
        service.ingest(self.t.paths, self.t.write(name, bundle(acts)))

    def tl(self, *args):
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf), mock.patch.dict(os.environ, {'TRAININGLOAD_ROOT': self.t.dir}):
            tl.main([*args, '--no-open', '--json'], host=FakeHost())
        return json.loads(buf.getvalue())

    def test_listed_marked_as_fine_and_reopened(self):
        analyse.run_analysis(self.t.paths, AS_OF)
        r = self.tl('check')
        self.assertEqual((ids(r['findings']), r['older']), (['speed:garmin:fast'], 1))
        self.assertEqual(ids(self.tl('check', '--all')['findings']), ['speed:garmin:fast', 'speed:garmin:ancient'])
        self.assertFalse(self.tl('check', 'ok', 'speed:garmin:fast')['applied'])
        self.assertFalse(os.path.exists(self.t.paths.data_reviews_file))   # a preview writes nothing
        self.tl('check', 'ok', 'speed:garmin:fast', '--note', 'a tailwind, é', '--apply')
        self.assertEqual(data_reviews.read(self.t.paths)['speed:garmin:fast']['note'], 'a tailwind, é')
        analyse.run_analysis(self.t.paths, AS_OF)                          # and it stays marked
        r = self.tl('check')
        self.assertEqual((r['findings'], r['reviewed']), ([], 1))
        self.assertIn(self.t.paths.data_reviews_file, [p for p, _ in backup.members(self.t.paths)])
        self.tl('check', 'reopen', 'speed:garmin:fast', '--apply')
        self.assertEqual(ids(self.tl('check')['findings']), ['speed:garmin:fast'])
        with self.assertRaises(DataError):
            ops.review(self.t.paths, ['speed:garmin:nope'], apply=True, today=AS_OF)

    def test_a_refresh_shows_what_looks_wrong(self):
        self.assertEqual(ids(self.tl('refresh', '--source', 'inbox')['data_checks']), ['speed:garmin:fast'])

    def made(self, run, day):
        f = os.path.join(run, 'run_meta.json')
        files.write_json(f, dict(files.read_json(f), run_at=f'{day}T08:00:00'))

    def test_a_changed_past_is_raised_against_an_earlier_day(self):
        first, _ = analyse.run_analysis(self.t.paths, AS_OF)
        self.made(first, '2026-02-28')
        self.ingest('b.json', [dict(a, avg_hr=160.0) if a['uid'] == 'garmin:5' else a for a in self.acts])
        for i in range(2):   # analysed twice the same day: still raised
            run, _ = analyse.run_analysis(self.t.paths, AS_OF)
            f = ops.past_changes(self.t.paths, runs.Run(run))
            self.assertEqual((len(f), f[0]['uids']), (1, ['garmin:5']), i)
            self.assertIn('source data did', f[0]['message'])
        self.assertIn('data', [h['about'] for h in self.tl('status')['health'] if h['level'] == 'warn'])

    def test_an_overdue_backup_is_raised_until_one_is_made(self):
        about = lambda: [h['message'] for h in self.tl('status')['health'] if h['about'] == 'backup']
        self.assertIn('no backup on record', about()[0])
        out = os.path.join(os.path.dirname(self.t.dir), os.path.basename(self.t.dir) + '-backup')
        os.makedirs(out)
        self.addCleanup(shutil.rmtree, out)
        with contextlib.redirect_stdout(io.StringIO()), mock.patch.dict(os.environ, {'TRAININGLOAD_ROOT': self.t.dir}):
            ingest_cli.main(['backup', out])
        self.assertEqual(about(), [])
        self.assertEqual(ops.last_backup(self.t.paths), AS_OF)
        self.assertIsNone(ops.backup_due(self.t.paths, AS_OF + timedelta(days=29), 30))
        self.assertIn('30 days ago', ops.backup_due(self.t.paths, AS_OF + timedelta(days=30), 30))
        self.assertIsNone(ops.backup_due(self.t.paths, AS_OF + timedelta(days=300), 0))   # turned off


if __name__ == '__main__':
    unittest.main()
