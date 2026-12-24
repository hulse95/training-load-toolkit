"""Any change to the athlete's own files can be undone (ADR 0071)."""
import json, os, shutil, tempfile, unittest
from datetime import date, datetime, timedelta
from unittest import mock

from tests.helpers import CONFIG, TempRoot, activity, bundle
from tests.test_ops import write_text
from trainingload.athlete import config
from trainingload.cli import analyse
from trainingload.ingestion import lifecycle, service
from trainingload.ops import activities, commands, health, history, undo
from trainingload.platform import changelog, files
from trainingload.platform.errors import DataError
from trainingload.platform.paths import Paths
from trainingload.plan import build, revise

TODAY = date(2026, 12, 10)


class Undo(unittest.TestCase):
    @classmethod
    def setUpClass(cls):   # one analysed folder with a generated plan, copied for each test
        cls.made = TempRoot(CONFIG).__enter__()
        p = cls.made.paths
        acts = [activity(f'garmin:{i}', f'2026-11-{2 + 2 * i:02d} 08:00:00', hours=1.5, np_w=190, avg_hr=140) for i in range(13)]
        service.ingest(p, cls.made.write('a.json', bundle(acts)))
        analyse.run_analysis(p, date(2026, 11, 27))
        write_text(p.events_file, 'name,start,end,type,priority,sport\nFondo,2027-04-17,,race,A,bike\n')
        folder = os.path.join(p.plans, '2026_11_30 plan')
        os.makedirs(folder)
        files.write_json(os.path.join(folder, 'plan.json'), {
            'start': '2026-11-30', 'mode': 'generate', 'weekly_hours': {'min': 6, 'max': 10}, 'working': {'ftp_w': 250}})
        build.build(p, folder)

    @classmethod
    def tearDownClass(cls):
        cls.made.__exit__(None, None, None)

    def setUp(self):
        self.dir = tempfile.mkdtemp()
        self.p = Paths(os.path.join(os.path.realpath(self.dir), 'data'))
        shutil.copytree(self.made.paths.root, self.p.root)
        self.plan = os.path.join(self.p.plans, '2026_11_30 plan')
        rows = [r['date'] for r in files.read_csv(os.path.join(self.plan, 'sessions.csv'))]
        self.day = next(d for d in rows if d > '2026-12-10' and rows.count(d) == 1)
        self.to = next(str(d) for d in (date(2026, 12, 11) + timedelta(days=n) for n in range(14)) if str(d) not in rows)
        self.start = history.snapshot(self.p)

    def tearDown(self):
        shutil.rmtree(self.dir)

    def call(self, op, **q):
        return commands.call(self.p, op, q, today=TODAY)

    def event(self, name='Race'):
        return self.call('events.add', name=name, start='2027-03-01', type='race', apply=True)

    def test_every_kind_of_change_goes_back_byte_for_byte(self):
        states = [self.start]
        for op, q in (('events.add', dict(name='Race', start='2027-03-01', type='race')),
                      ('thresholds.set', {'from': '2026-12-09', 'ftp_w': 260}),
                      ('availability.set', dict(days={'2026-12-15': dict(max_h=0)})),
                      ('strength.set', dict(maxes={'back_squat': 100}, **{'from': '2026-12-09'})),
                      ('plan.move', dict(date=self.day, to_date=self.to)),
                      ('plan.skip', dict(date=self.to)),
                      ('plan.archive', dict(plan='2026_11_30 plan'))):
            self.assertTrue(self.call(op, apply=True, **q)['applied'], op)
            states.append(history.snapshot(self.p))
        self.assertEqual(len({json.dumps({k: history.sha(v) for k, v in s.items()}) for s in states}), 8)
        for want in reversed(states[:-1]):
            preview = self.call('changes.undo')
            self.assertFalse(preview['applied'])
            self.assertTrue(self.call('changes.undo', apply=True)['applied'])
            self.assertEqual(history.snapshot(self.p), want, preview['summary'])
        self.assertFalse(os.path.exists(os.path.join(self.plan, 'revisions')))   # no empty folders left
        with self.assertRaisesRegex(DataError, 'Nothing to undo'):
            self.call('changes.undo')

    def test_a_preview_writes_nothing_and_shows_the_lines(self):
        self.event()
        now = history.snapshot(self.p)
        r = self.call('changes.undo')
        self.assertEqual((history.snapshot(self.p), len(history.entries(self.p))), (now, 1))
        self.assertEqual(r['changes'][0]['file'], 'events.csv')
        self.assertTrue(any('Race' in x for x in r['changes'][0]['before']))
        self.assertIn('Race', r['summary'])

    def test_an_undo_can_be_undone(self):
        self.event()
        after = history.snapshot(self.p)
        self.call('changes.undo', apply=True)
        self.assertEqual(history.snapshot(self.p), self.start)
        r = self.call('changes.undo', change=history.entries(self.p)[-1]['id'], apply=True)
        self.assertTrue(r['summary'].startswith('Redone'))
        self.assertEqual(history.snapshot(self.p), after)
        self.assertEqual([e['undone'] for e in history.entries(self.p)], [False, True, False])
        self.call('changes.undo', apply=True)   # and the change itself once more
        self.assertEqual(history.snapshot(self.p), self.start)

    def test_undoing_the_redo_leaves_the_change_undone(self):
        self.event('E1')
        for _ in range(3):   # undone, redone, undone
            last = history.entries(self.p)[-1]
            self.call('changes.undo', change=last['id'], apply=True)
        self.assertEqual([e['undone'] for e in history.entries(self.p)], [True, False, True, False])
        with self.assertRaisesRegex(DataError, 'Nothing to undo'):
            self.call('changes.undo')

    def test_the_last_change_is_the_last_made_whatever_the_clock_says(self):
        for name, at in (('E1', datetime(2026, 12, 10, 14)), ('E2', datetime(2026, 12, 10, 13)), ('E3', datetime(2026, 12, 10, 13, 5))):
            with mock.patch('trainingload.platform.clock.now', lambda at=at: at):
                self.event(name)
        self.assertEqual([e['summary'].split("'")[1] for e in history.entries(self.p)], ['E1', 'E2', 'E3'])
        self.assertIn("'E3'", self.call('changes.undo')['summary'])

    def test_an_older_change_to_other_files_is_undone_alone(self):
        self.event()
        first = history.entries(self.p)[0]['id']
        self.call('thresholds.set', ftp_w=260, apply=True, **{'from': '2026-12-09'})
        self.call('changes.undo', change=first, apply=True)
        self.assertEqual(history.snapshot(self.p)['events.csv'], self.start['events.csv'])
        self.assertEqual(config.raw(self.p)['thresholds']['history'][-1]['ftp_w'], 260)

    def test_what_was_written_since_is_never_lost(self):
        self.event('One')
        self.event('Two')
        first, second = [e['id'] for e in history.entries(self.p)]
        with self.assertRaisesRegex(DataError, 'Undo them first') as e:
            self.call('changes.undo', change=first, apply=True)
        self.assertIn(second, str(e.exception.details))
        write_text(self.p.events_file, files.read_text(self.p.events_file) + 'By hand,2027-05-01,,race\n')
        now = history.snapshot(self.p)
        with self.assertRaisesRegex(DataError, 'by hand'):
            self.call('changes.undo', apply=True)
        self.assertEqual(history.snapshot(self.p), now)

    def test_a_plan_does_not_come_back_onto_days_another_has_taken(self):
        self.call('plan.archive', plan='2026_11_30 plan', apply=True)
        first = history.entries(self.p)[0]['id']
        self.call('plan.new', goal='event', hours_max=8, start='2026-12-14', name='New', apply=True)   # files of its own only
        with self.assertRaisesRegex(DataError, 'Undo them first'):
            self.call('changes.undo', change=first, apply=True)
        self.call('changes.undo', apply=True)
        self.call('changes.undo', change=first, apply=True)
        self.assertEqual(history.snapshot(self.p), self.start)

    def test_a_write_that_fails_part_way_leaves_everything_as_it_was(self):
        self.call('plan.move', date=self.day, to_date=self.to, apply=True)
        now, real, n = history.snapshot(self.p), undo._place, []

        def place(paths, p, data):
            n.append(p)
            if len(n) == 2:
                raise OSError('disk full')
            real(paths, p, data)
        with mock.patch.object(undo, '_place', place), self.assertRaises(OSError):
            self.call('changes.undo', apply=True)
        self.assertGreater(len(n), 2)
        self.assertEqual(history.snapshot(self.p), now)

    def test_a_damaged_copy_is_not_put_back(self):
        self.event()
        e = history.entries(self.p)[0]
        write_text(os.path.join(self.p.history, e['id'], 'files', 'events.csv'), 'x')
        now = history.snapshot(self.p)
        with self.assertRaisesRegex(DataError, 'damaged'):
            self.call('changes.undo', apply=True)
        self.assertEqual(history.snapshot(self.p), now)

    def test_names_never_lead_out_of_the_data_folder(self):
        self.event()
        e = history.entries(self.p)[0]
        f = os.path.join(self.p.history, e['id'], 'change.json')
        write_text(os.path.join(self.p.history, e['id'], 'out.csv'), 'x')
        files.write_json(f, dict(e, files={'../out.csv': dict(before=history.sha(b'x'), after=None)}))
        with self.assertRaisesRegex(DataError, 'not a file in the data folder'):
            self.call('changes.undo', apply=True)

    # ---- which activities count (ADR 0083)
    def counted(self):
        return set(service.activities(self.p)[0])

    def test_what_counts_is_undone_and_redone_like_any_other_change(self):
        was, uid = self.counted(), 'garmin:3'
        for op, q, now in (('activities.leave_out', dict(activity=uid), was - {uid}),
                           ('activities.add', dict(date='2026-12-08', sport='strength', minutes=40, rpe=6, time='18:00'), was | {'manual:2026-12-08-1800'})):
            self.call(op, apply=True, **q)
            self.assertEqual(self.counted(), now)
            seen = self.call('changes.undo')
            self.assertEqual((self.counted(), len(seen['changes']), seen['follow_up']), (now, 1, []))
            r = self.call('changes.undo', apply=True)
            self.assertEqual((self.counted(), r['follow_up'], r['change']), (was, ['analyse'], history.entries(self.p)[-2]['id']))
            self.call('changes.undo', change=history.entries(self.p)[-1]['id'], apply=True)   # redone
            self.assertEqual(self.counted(), now)
            self.call('changes.undo', apply=True)
            self.assertEqual(self.counted(), was)
        self.assertEqual(history.snapshot(self.p), self.start)

    def test_bringing_back_and_removing_are_undone_with_their_reasons(self):
        self.call('activities.leave_out', activity='garmin:3', note='a test file', apply=True)
        why = lifecycle.forgotten(self.p)[0]['reason']
        self.call('activities.bring_back', activities=['garmin:3'], apply=True)
        self.call('changes.undo', apply=True)
        self.assertEqual([(f['uid'], f['reason']) for f in lifecycle.forgotten(self.p)], [('garmin:3', why)])
        uid = self.call('activities.add', date='2026-12-08', sport='strength', minutes=40, rpe=6, apply=True)['uid']
        self.call('activities.remove', activity=uid, apply=True)
        self.assertNotIn(uid, self.counted())
        self.call('changes.undo', apply=True)
        self.assertIn(uid, self.counted())

    def test_the_command_that_forgets_can_be_undone_too(self):
        activities.forget(self.p, ['garmin:3', 'garmin:4'], 'a duplicate', apply=True)
        self.assertEqual(changelog.read(self.p)[-1]['op'], 'data.forget')
        self.call('changes.undo', apply=True)
        self.assertLessEqual({'garmin:3', 'garmin:4'}, self.counted())

    def test_what_is_as_it_was_already_is_passed_over(self):
        self.event()
        self.call('activities.leave_out', activity='garmin:3', apply=True)
        lifecycle.unforget(self.p, ['garmin:3'])   # brought back some other way
        self.assertIn("'Race'", self.call('changes.undo')['summary'])
        with self.assertRaisesRegex(DataError, 'nothing left to undo'):
            self.call('changes.undo', change=history.entries(self.p)[-1]['id'])

    # ---- cut short
    def test_an_undo_cut_short_can_be_run_again(self):
        self.event()
        self.call('plan.move', date=self.day, to_date=self.to, apply=True)
        e = history.entries(self.p)[-1]
        names = [n for n, x in e['files'].items() if x['before'] != x['after']]
        for n in names[:2]:   # what was put back before the computer went off
            undo._place(self.p, os.path.join(self.p.root, *n.split('/')), history.before(self.p, e, n))
        self.assertGreater(len(names), 2)
        r = self.call('changes.undo', apply=True)
        self.assertEqual(r['change'], e['id'])
        now = history.snapshot(self.p)
        self.assertEqual({k: v for k, v in now.items() if k != 'events.csv'}, {k: v for k, v in self.start.items() if k != 'events.csv'})

    def test_the_list_holds_the_changes_in_force_however_many_were_undone(self):
        self.event('Kept')
        for i in range(4):
            self.event(f'E{i}')
            self.call('changes.undo', apply=True)
        self.assertIn("'Kept'", undo.recent(self.p, 1)[-1]['summary'])
        self.assertEqual(len(undo.recent(self.p, None)), 9)

    def test_a_version_cut_short_is_never_offered(self):
        with mock.patch.object(revise.os, 'rename', side_effect=KeyboardInterrupt), self.assertRaises(KeyboardInterrupt):
            self.call('plan.move', date=self.day, to_date=self.to, apply=True)
        self.assertEqual(revise.revisions(self.plan), [])
        self.call('plan.move', date=self.day, to_date=self.to, apply=True)
        self.assertEqual(len(os.listdir(os.path.join(self.plan, 'revisions'))), 1)   # the cut one is cleared away

    def test_a_plan_whose_files_are_damaged_is_said_and_put_back(self):
        good = {n: files.read_bytes(os.path.join(self.plan, n)) for n in ('plan.json', 'sessions.csv')}
        self.call('plan.move', date=self.day, to_date=self.to, apply=True)
        for name, data in (('plan.json', good['plan.json'][:40]), ('sessions.csv', good['sessions.csv'][:200] + 'é'.encode('latin-1')), ('sessions.csv', b'')):
            now = files.read_bytes(os.path.join(self.plan, name))
            with files.atomic_write(os.path.join(self.plan, name), 'wb') as f:
                f.write(data)
            with mock.patch('trainingload.platform.clock.today', lambda *a: TODAY):
                said = [i for i in health.report(self.p, True, None) if i['about'] == 'plan']
            self.assertIn('tl plan undo', said[0]['fix'], name)
            if data:
                self.assertIn("can't be read", ' '.join(self.call('plan.undo')['warnings']))
            with files.atomic_write(os.path.join(self.plan, name), 'wb') as f:
                f.write(now)
        with files.atomic_write(os.path.join(self.plan, 'plan.json'), 'wb') as f:
            f.write(good['plan.json'][:40])
        self.call('plan.undo', apply=True)
        self.assertEqual({n: files.read_bytes(os.path.join(self.plan, n)) for n in good}, good)

    def test_newer_changes_it_leaves_alone_are_named(self):
        self.event()
        changelog.record(self.p, 'activities.add', 'Added strength 45 min')
        self.assertIn('Added strength 45 min', ' '.join(self.call('changes.undo')['warnings']))

    def test_a_deleted_plan_is_not_kept_and_old_versions_are_dropped(self):
        self.call('plan.archive', plan='2026_11_30 plan', apply=True)
        self.call('plan.delete', plan='2026_11_30 plan', apply=True)
        self.assertEqual([e['op'] for e in history.entries(self.p)], ['plan.archive'])
        with mock.patch.object(history, 'KEEP', 3):
            for i in range(4):
                self.event(f'E{i}')
        self.assertEqual([e['summary'].split("'")[1] for e in history.entries(self.p)], ['E1', 'E2', 'E3'])

    def test_a_change_is_not_failed_by_a_version_that_cannot_be_kept(self):
        with mock.patch.object(history, 'keep', side_effect=OSError('disk full')):
            r = self.event()
        self.assertTrue(r['applied'])
        self.assertIn("tl undo can't undo it", ' '.join(r['warnings']))

    def test_kept_files_are_private(self):
        self.event()
        for d, _dirs, fs in os.walk(self.p.history):
            for f in fs:
                self.assertEqual(os.stat(os.path.join(d, f)).st_mode & 0o077, 0)
        shutil.rmtree(self.p.history)
        self.assertEqual(history.entries(self.p), [])


if __name__ == '__main__':
    unittest.main()
