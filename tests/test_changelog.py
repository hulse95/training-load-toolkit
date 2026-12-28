"""The change log (platform/changelog.py, ADR 0032): every change written is recorded once, with its front-end; a
preview records nothing."""
import contextlib, io, json, os, unittest
from datetime import date
from unittest import mock

from tests.helpers import CONFIG, TempRoot, activity, bundle
from tests.test_tl import FakeHost
from trainingload.assist import catalogue
from trainingload.cli import tl
from trainingload.ingestion import lifecycle, service
from trainingload.ops import commands, events as op_events, thresholds as op_thresholds
from trainingload.platform import changelog


class Log(unittest.TestCase):
    def setUp(self):
        self.t = TempRoot(CONFIG).__enter__()

    def tearDown(self):
        self.t.__exit__(None, None, None)

    def ops(self):
        return [(e['op'], e['via']) for e in changelog.read(self.t.paths)]

    def test_a_preview_records_nothing_and_a_change_records_one_line(self):
        fields = dict(name='Fondo', start='2027-04-17', type='race', priority='A')
        op_events.add(self.t.paths, fields)
        self.assertEqual(self.ops(), [])
        r = op_events.add(self.t.paths, fields, apply=True)
        op_thresholds.set_(self.t.paths, date(2026, 12, 19), {'ftp_w': 280}, apply=True)
        self.assertEqual(self.ops(), [('events.add', 'cli'), ('thresholds.set', 'cli')])
        first = changelog.read(self.t.paths)[0]
        self.assertEqual(first['summary'], r['summary'])
        self.assertTrue(first['written'] and not first['written'][0].startswith('/'))   # relative to the project
        self.assertEqual(changelog.read(self.t.paths, last=1)[0]['op'], 'thresholds.set')

    def test_the_front_end_is_recorded(self):
        ai = catalogue.Assistant(self.t.paths, lambda r: None, may_apply=True)
        r, _ = ai.call('propose_add_event', {'name': 'Fondo', 'start': '2027-04-17', 'type': 'race'})
        ai.call('apply_change', {'change_id': r['change_id']})
        with changelog.via('web'):
            commands.call(self.t.paths, 'events.add', dict(name='Camp', start='2027-03-01', end='2027-03-07',
                                                            type='camp', apply=True), date(2026, 12, 13))
        self.assertEqual(self.ops(), [('events.add', 'assistant'), ('events.add', 'web')])

    def test_data_commands_are_recorded(self):
        service.ingest(self.t.paths, self.t.write('a.json', bundle([activity('garmin:1'), activity('garmin:2', '2026-01-06 07:00:00')])))
        lifecycle.forget(self.t.paths, ['garmin:2'], reason='a bad recording')
        lifecycle.unforget(self.t.paths, ['garmin:2'])
        self.assertEqual([op for op, _ in self.ops()], ['data.forget', 'data.unforget'])
        self.assertIn('a bad recording', changelog.read(self.t.paths)[0]['summary'])

    def test_tl_changes_shows_them(self):
        op_events.add(self.t.paths, dict(name='Fondo', start='2027-04-17', type='race'), apply=True)
        out = io.StringIO()
        with contextlib.redirect_stdout(out), mock.patch.dict(os.environ, {'TRAININGLOAD_ROOT': self.t.dir}):
            tl.main(['changes', '--json'], host=FakeHost())
        self.assertEqual([e['op'] for e in json.loads(out.getvalue())['changes']], ['events.add'])

    def test_a_damaged_line_is_skipped(self):
        changelog.record(self.t.paths, 'events.add', 'one')
        with open(self.t.paths.change_log, 'a', encoding='utf-8') as f:
            f.write('{not json\n')
        changelog.record(self.t.paths, 'events.edit', 'two')
        self.assertEqual([e['summary'] for e in changelog.read(self.t.paths)], ['one', 'two'])


if __name__ == '__main__':
    unittest.main()
