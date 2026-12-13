"""Connector state between pulls, the run log, and the pipeline health report in `tl status` (ADR 0010)."""
import contextlib, io, os, types, unittest
from unittest import mock

from tests.helpers import TempRoot, activity, bundle
from tests.test_tl import CFG, FakeHost
from trainingload import connectors
from trainingload.analysis import charts
from trainingload.cli import tl
from trainingload.cli import status as status_cli
from trainingload.connectors.base import Pulled
from trainingload.platform.errors import DataError, ToolkitError
from trainingload.store import connector_state


def fake_connector(root, files, cursor_to='c2', fail_after_pull=False):
    """A connector that writes `files` (name -> bundle) and moves its cursor, as an API connector would."""
    def pull(ctx):
        ctx.host.say(f"cursor was {ctx.state.get('cursor')}")
        out = []
        for name, b in files.items():
            p = root.write(name, b)
            out.append(Pulled(p, remove_after_ingest=True))
        ctx.state['cursor'] = cursor_to
        if fail_after_pull:
            raise DataError('the service returned 503')
        return out
    return types.SimpleNamespace(KEY='fake', NAME='Fake API', KIND='api', SUMMARY='test', pull=pull)


class State(unittest.TestCase):
    def run_pull(self, r, con, host=None):
        with mock.patch.dict(connectors.CONNECTORS, {'fake': con}), \
                mock.patch.dict(os.environ, {'TRAININGLOAD_ROOT': r.dir}):
            tl.main(['pull', 'fake'], host=host or FakeHost())

    def test_state_is_kept_between_pulls_and_every_run_is_logged(self):
        with TempRoot(CFG) as r:
            self.run_pull(r, fake_connector(r, {'a.json': bundle([activity('fake:1')], source='fake')}, 'c1'))
            host = FakeHost()
            self.run_pull(r, fake_connector(r, {'b.json': bundle([activity('fake:2', '2026-01-06 07:00:00')], source='fake')}, 'c2'), host)
            self.assertIn('cursor was c1', host.text())
            self.assertEqual(connector_state.load(r.paths, 'fake'), {'cursor': 'c2'})
            log = connector_state.runs(r.paths, 'fake')
            self.assertEqual([(x['ok'], x['files']) for x in log], [(True, ['a.json']), (True, ['b.json'])])

    def test_a_failed_ingest_never_moves_the_cursor(self):
        with TempRoot(CFG) as r:
            self.run_pull(r, fake_connector(r, {'a.json': bundle([activity('fake:1')], source='fake')}, 'c1'))
            with self.assertRaises(ToolkitError):
                self.run_pull(r, fake_connector(r, {'bad.json': {'hello': 'world'}}, 'c2'))
            self.assertEqual(connector_state.load(r.paths, 'fake'), {'cursor': 'c1'})
            last = connector_state.runs(r.paths, 'fake')[-1]
            self.assertFalse(last['ok'])
            self.assertTrue(last['error'])   # the reason is recorded

    def test_a_failing_connector_is_logged_and_its_state_not_saved(self):
        with TempRoot(CFG) as r:
            with self.assertRaisesRegex(DataError, '503'):
                self.run_pull(r, fake_connector(r, {}, 'c9', fail_after_pull=True))
            self.assertEqual(connector_state.load(r.paths, 'fake'), {})
            self.assertIn('503', connector_state.runs(r.paths, 'fake')[-1]['error'])

    def test_credentials_are_refused(self):
        with TempRoot(CFG) as r:
            for bad in ({'access_token': 'x'}, {'auth': {'refresh_token': 'y'}}, {'items': [{'password': 'z'}]}):
                with self.assertRaisesRegex(DataError, 'credential'):
                    connector_state.record(r.paths, 'fake', {'at': 'now', 'ok': True}, state=bad)
            self.assertFalse(os.path.exists(os.path.join(r.paths.raw, 'connectors', 'fake.json')))

    def test_the_log_is_bounded(self):
        with TempRoot(CFG) as r:
            for i in range(connector_state.MAX_RUNS + 5):
                connector_state.record(r.paths, 'fake', {'at': str(i), 'ok': True})
            log = connector_state.runs(r.paths, 'fake')
            self.assertEqual((len(log), log[-1]['at']), (connector_state.MAX_RUNS, str(connector_state.MAX_RUNS + 4)))


class Health(unittest.TestCase):
    def status(self, r):
        with mock.patch.dict(os.environ, {'TRAININGLOAD_ROOT': r.dir}):
            return status_cli.status_data(r.paths, FakeHost())

    def about(self, d):
        return {(h['about'], h['level']): h for h in d['health']}

    def test_failed_and_partial_pulls_and_a_stale_analysis_are_flagged_with_fixes(self):
        with TempRoot(CFG) as r:
            b = bundle([activity()])
            b['meta'] = dict(b['meta'], partial=True, failed_windows=[{'path': '/x', 'error': '429'}])
            with mock.patch.dict(os.environ, {'TRAININGLOAD_ROOT': r.dir}), contextlib.redirect_stdout(io.StringIO()):
                tl.main(['ingest', r.write('a.json', b), '--analyse', '--no-open'], host=FakeHost())
            connector_state.record(r.paths, 'garmin', {'at': '2026-12-07T09:00:00', 'ok': False, 'error': 'No Garmin bundle arrived'})
            d = self.status(r)
            [failed] = [x for x in d['health'] if 'No Garmin bundle arrived' in x['message']]
            self.assertEqual((failed['level'], failed['fix']), ('warn', 'tl pull garmin'))
            [incomplete] = [x for x in d['health'] if 'incomplete' in x['message']]
            self.assertIn('1 date windows failed', incomplete['message'])
            self.assertNotIn(('analysis', 'warn'), self.about(d))
            # new data after the analysis
            with mock.patch.dict(os.environ, {'TRAININGLOAD_ROOT': r.dir}), contextlib.redirect_stdout(io.StringIO()):
                tl.main(['ingest', r.write('b.json', bundle([activity('garmin:2', '2026-01-06 07:00:00')])), '--no-open'],
                        host=FakeHost())
            self.assertIn('1 extract(s) ingested since', self.about(self.status(r))[('analysis', 'warn')]['message'])

    def test_estimates_and_backfill_are_noted_as_info(self):
        with TempRoot(dict(CFG, thresholds={'lthr': None, 'resting_hr': None, 'ftp_override_w': None})) as r:
            snap = bundle([activity(hours=1.0), activity('garmin:2', '2026-01-06 07:00:00', avg_hr=150)],
                          thresholds={'ftp_w': 250, 'lthr': 170, 'resting_hr': 45})
            with mock.patch.dict(os.environ, {'TRAININGLOAD_ROOT': r.dir}), contextlib.redirect_stdout(io.StringIO()):
                tl.main(['ingest', r.write('a.json', snap), '--analyse', '--no-open'], host=FakeHost())
            msgs = ' | '.join(h['message'] for h in self.status(r)['health'] if h['level'] == 'info')
            self.assertIn('flat rate', msgs)
            self.assertIn('back-filled value', msgs)

    def test_a_healthy_store_says_nothing_and_status_text_shows_health(self):
        with TempRoot(CFG) as r, mock.patch.object(charts, 'available', return_value=True):
            self.assertEqual(self.status(r)['health'], [])
            connector_state.record(r.paths, 'inbox', {'at': '2026-12-07T09:00:00', 'ok': True, 'skipped': ['bad.json']})
            host = FakeHost()
            with mock.patch.dict(os.environ, {'TRAININGLOAD_ROOT': r.dir}):
                tl.main(['status'], host=host)
            self.assertIn('\nHealth\n', host.text())
            self.assertIn('skipped 1 file', host.text())


if __name__ == '__main__':
    unittest.main()
