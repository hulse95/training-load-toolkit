"""Backups (one verified zip of everything that can't be regenerated, restorable) and pruning old analysis runs
(ADR 0012). Also: the plan builder checks the run format."""
import contextlib, io, os, shutil, stat, tempfile, unittest, zipfile
from datetime import date, datetime
from unittest import mock

from tests.helpers import CONFIG, TempRoot, activity, bundle
from trainingload.analysis import runs
from trainingload.cli import analyse, tl
from trainingload.ingestion import backup, service
from trainingload.plan import build as plan_build
from trainingload.platform import files, paths as paths_mod
from trainingload.platform.errors import DataError
from trainingload.store import connector_state, extracts, master

CFG = dict(CONFIG, thresholds={'lthr': 170, 'resting_hr': 45, 'ftp_override_w': 250})


class Backup(unittest.TestCase):
    def setUp(self):
        self.dest = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.dest)

    def populated(self, t):
        service.ingest(t.paths, t.write('a.json', bundle([activity('garmin:1')])))
        service.ingest(t.paths, t.write('b.json', bundle([activity('garmin:2', '2026-01-06 07:00:00')])))
        connector_state.record(t.paths, 'garmin', {'at': '2026-12-07T09:00:00', 'ok': True}, state={'cursor': 'c1'})
        os.makedirs(t.paths.inbox)
        with open(os.path.join(t.paths.inbox, 'waiting.fit'), 'wb') as f:
            f.write(b'not yet ingested')
        os.makedirs(os.path.join(t.paths.plans, '2026_01_05 plan'))
        files.write_json(os.path.join(t.paths.plans, '2026_01_05 plan', 'plan.json'), {'start': '2026-01-05'})
        with open(os.path.join(t.dir, 'LOCAL_NOTES.md'), 'w') as f:
            f.write('notes')
        with open(os.path.join(t.dir, 'events.csv'), 'w') as f:
            f.write('name,start,type\nSpring race,2026-01-20,race\n')
        analyse.run_analysis(t.paths, date(2026, 2, 1))

    def test_holds_what_cannot_be_regenerated_and_nothing_derived(self):
        with TempRoot(CFG) as t:
            self.populated(t)
            r = backup.backup(t.paths, self.dest, now=datetime(2026, 12, 7, 10, 0, 0))
            self.assertTrue(r['path'].endswith('training-load-backup_2026-12-07_100000.zip'))
            names = set(zipfile.ZipFile(r['path']).namelist())
            raw = '01_Raw fitness files/'
            for must in ('BACKUP.txt', raw + 'manifest.json', raw + 'connectors/garmin.json', raw + 'inbox/waiting.fit',
                         'scripts/config.json', 'events.csv', 'LOCAL_NOTES.md', '03_Training plan/2026_01_05 plan/plan.json'):
                self.assertIn(must, names)
            self.assertEqual(sum(1 for n in names if n.startswith(raw + 'extracts/')), 2)
            self.assertFalse([n for n in names if '/master/' in n or '/cache/' in n or n.startswith('02_')
                              or n.endswith('.lock') or 'Dashboard' in n])
            self.assertEqual(stat.S_IMODE(os.stat(r['path']).st_mode), 0o600)   # health data: owner only
            with_runs = backup.backup(t.paths, self.dest, with_runs=True, now=datetime(2026, 12, 7, 10, 0, 1))
            self.assertTrue(any(n.startswith('02_Fitness analysis/') for n in zipfile.ZipFile(with_runs['path']).namelist()))

    def test_restoring_gives_back_the_same_data(self):
        with TempRoot(CFG) as t:
            self.populated(t)
            before = master.load(t.paths)
            r = backup.backup(t.paths, self.dest)
            new_root = os.path.join(self.dest, 'restored')
            zipfile.ZipFile(r['path']).extractall(new_root)
            p2 = paths_mod.Paths(new_root)
            self.assertTrue(all(ok for _, ok in extracts.verify(p2)))
            service.rebuild(p2)
            self.assertEqual(master.load(p2).activities.keys(), before.activities.keys())
            self.assertEqual(connector_state.load(p2, 'garmin'), {'cursor': 'c1'})

    def test_a_tampered_extract_is_refused_and_nothing_is_left_behind(self):
        with TempRoot(CFG) as t:
            self.populated(t)
            e = extracts.load_manifest(t.paths)['extracts'][0]
            p = extracts.path_of(t.paths, e)
            os.chmod(p, 0o644)
            with open(p, 'a') as f:
                f.write(' ')
            with self.assertRaisesRegex(DataError, 'manifest hash'):
                backup.backup(t.paths, self.dest)
            self.assertEqual(os.listdir(self.dest), [])

    def test_refuses_a_folder_inside_the_toolkit_or_missing(self):
        with TempRoot(CFG) as t:
            self.populated(t)
            with self.assertRaisesRegex(DataError, 'outside the toolkit folder'):
                backup.backup(t.paths, t.dir)
            with self.assertRaisesRegex(DataError, 'not found'):
                backup.backup(t.paths, os.path.join(self.dest, 'nope'))
        with TempRoot(CFG) as empty:
            os.remove(empty.paths.config_file)
            with self.assertRaisesRegex(DataError, 'Nothing to back up'):
                backup.backup(empty.paths, self.dest)

    def test_the_command(self):
        with TempRoot(CFG) as t:
            self.populated(t)
            out = io.StringIO()
            with mock.patch.dict(os.environ, {'TRAININGLOAD_ROOT': t.dir}), contextlib.redirect_stdout(out):
                tl.main(['data', 'backup', self.dest])
            self.assertIn('2 extracts verified', out.getvalue())


class Prune(unittest.TestCase):
    def make_runs(self, t, specs):
        """specs: [(folder name, as_of, run_at)] -> minimal run folders."""
        for name, as_of, run_at in specs:
            os.makedirs(os.path.join(t.paths.runs, name, 'charts'))
            files.write_json(os.path.join(t.paths.runs, name, 'run_meta.json'), {'as_of': as_of, 'run_at': run_at})
            files.write_json(os.path.join(t.paths.runs, name, 'metrics.json'), {})

    def test_keeps_newest_monthly_pinned_and_annotated_runs(self):
        with TempRoot(CFG) as t:
            specs = [(f'2026_{m:02d}_{d:02d} analysis', f'2026-{m:02d}-{d:02d}', f'2026-{m:02d}-{d:02d}T08:00:00')
                     for m in (1, 2, 3) for d in (5, 12, 19, 26)]
            self.make_runs(t, specs)
            os.makedirs(os.path.join(t.paths.plans, 'p'))
            files.write_json(os.path.join(t.paths.plans, 'p', 'plan.json'), {'analysis_run': '2026_01_05 analysis'})
            with open(os.path.join(t.paths.runs, '2026_01_12 analysis', 'my notes.md'), 'w') as f:
                f.write('why this week went badly')
            for name, *_ in specs:   # every run writes events.csv (Analysis 3.10+): the toolkit's file, not the user's
                with open(os.path.join(t.paths.runs, name, 'events.csv'), 'w') as f:
                    f.write('name,start\n')
            keep, drop = runs.prune_plan(t.paths, keep_last=3)
            kept = dict(keep)
            self.assertEqual([k for k, w in keep if w == 'one of the newest'],
                             ['2026_03_26 analysis', '2026_03_19 analysis', '2026_03_12 analysis'])
            self.assertEqual(kept['2026_01_05 analysis'], 'a plan starts from it')
            self.assertIn('my notes.md', kept['2026_01_12 analysis'])
            self.assertEqual(kept['2026_02_26 analysis'], 'newest run of 2026-02')
            self.assertEqual(kept['2026_01_26 analysis'], 'newest run of 2026-01')
            self.assertEqual(sorted(n for n, _ in drop), ['2026_01_19 analysis', '2026_02_05 analysis', '2026_02_12 analysis',
                                                         '2026_02_19 analysis', '2026_03_05 analysis'])

    def test_lists_by_default_and_deletes_only_when_asked(self):
        with TempRoot(CFG) as t:
            self.make_runs(t, [(f'2026_01_{d:02d} analysis', f'2026-01-{d:02d}', f'2026-01-{d:02d}T08:00:00')
                               for d in range(1, 6)])
            host = tl_host()
            with mock.patch.dict(os.environ, {'TRAININGLOAD_ROOT': t.dir}):
                tl.main(['prune', '--keep', '2'], host=host)
                self.assertEqual(len(os.listdir(t.paths.runs)), 5)
                self.assertIn('Nothing deleted', host.text())
                tl.main(['prune', '--keep', '2', '--delete'], host=host)
            self.assertEqual(sorted(os.listdir(t.paths.runs)), ['2026_01_04 analysis', '2026_01_05 analysis'])

    def test_never_the_newest_and_never_a_non_run_folder(self):
        with TempRoot(CFG) as t:
            self.make_runs(t, [('2026_01_01 analysis', '2026-01-01', '2026-01-01T08:00:00')])
            keep, drop = runs.prune_plan(t.paths, keep_last=0)
            self.assertEqual((keep[0][0], drop), ('2026_01_01 analysis', []))
            os.makedirs(os.path.join(t.paths.runs, 'my folder'))
            for bad in ('my folder', '../01_Raw fitness files', '2026_01_01 analysis/../..'):
                with self.assertRaisesRegex(DataError, 'not an analysis run'):
                    runs.delete(t.paths, [bad])


class PlanReadsACheckedRun(unittest.TestCase):
    def test_a_broken_run_is_a_clear_error(self):
        with TempRoot(CFG) as t:
            service.ingest(t.paths, t.write('a.json', bundle([activity()])))
            out, _ = analyse.run_analysis(t.paths, date(2026, 2, 1))
            files.write_csv(os.path.join(out, 'daily_load.csv'), ['date'], [])
            folder = os.path.join(t.paths.plans, 'p')
            os.makedirs(folder)
            files.write_json(os.path.join(folder, 'plan.json'), {'start': '2026-02-02', 'analysis_run': os.path.basename(out)})
            with self.assertRaisesRegex(DataError, 'daily_load.csv lacks'):
                plan_build.build(t.paths, folder)


def tl_host():
    from tests.test_tl import FakeHost
    return FakeHost()


if __name__ == '__main__':
    unittest.main()
