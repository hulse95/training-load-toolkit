"""Fixes from the standard review of 2026-12-13 (reports/: security, reliability, functional suitability)."""
import email.message, os, subprocess, sys, time, unittest, urllib.request
from datetime import date
from unittest import mock

from tests.helpers import CONFIG, TempRoot
from trainingload.connectors import net
from trainingload.domain import thresholds as th_mod
from trainingload.ops import commands, events as op_events, plan as op_plan
from trainingload.athlete import config, config_checks
from trainingload.platform import files, lock
from trainingload.platform.errors import DataError
from trainingload.sources import garmin as garmin_src


def redirected(url, to, code=302):
    req = urllib.request.Request(url, headers={'Authorization': 'Bearer tok', 'Accept': '*/*'})
    new = net._KeepCredentials().redirect_request(req, None, code, 'Found', email.message.Message(), to)
    return {k.lower(): v for k, v in new.header_items()}


class Redirects(unittest.TestCase):
    def test_credentials_go_only_where_they_were_meant_for(self):
        same = redirected('https://api.example.com/a', 'https://api.example.com/b')
        self.assertEqual(same.get('authorization'), 'Bearer tok')                 # the same host: kept
        for to in ('https://cdn.example.net/file', 'http://api.example.com/b', 'https://api.example.com:8443/b'):
            h = redirected('https://api.example.com/a', to)
            self.assertNotIn('authorization', h, to)                               # elsewhere: dropped
            self.assertEqual(h.get('accept'), '*/*', to)                           # the rest still goes


class ConfigDates(unittest.TestCase):
    def test_a_date_that_doesnt_exist_is_a_problem_not_a_crash_later(self):
        cfg = dict(CONFIG, baseline_window=dict(CONFIG['baseline_window'], start='2026-02-31'),
                   thresholds=dict(CONFIG.get('thresholds') or {}, history=[{'from': '2026-13-01', 'ftp_w': 250}]))
        problems = config_checks.validate({**config.DEFAULTS, **cfg})
        self.assertTrue(any('baseline_window.start' in x for x in problems), problems)
        self.assertTrue(any('history[0].from' in x for x in problems), problems)
        self.assertEqual(config_checks.validate({**config.DEFAULTS, **CONFIG}), [])


class Inputs(unittest.TestCase):
    def test_bad_values_are_messages_not_crashes(self):
        with TempRoot() as t:
            for name, q in (('plan.skip', {'date': 'tomorrow', 'slot': 'abc'}), ('plan.skip', {'date': 'tomorrow', 'slot': 0}),
                            ('thresholds.set', {'ftp_w': 'nan'}), ('thresholds.set', {'ftp_w': float('inf')}),
                            ('thresholds.set', {'ftp_w': True}), ('plan.new', {'hours_max': 8, 'working': [1, 2]}),
                            ('plan.new', {'hours_max': 'x'})):
                with self.assertRaises(DataError, msg=(name, q)):
                    commands.call(t.paths, name, q)
            self.assertFalse(os.path.exists(t.paths.events_file))

    def test_a_long_day_is_a_day(self):
        with TempRoot() as t:
            with self.assertRaisesRegex(DataError, 'long day'):
                op_plan.new(t.paths, 8, long_day='Funday', today=date(2027, 1, 4))


class Writes(unittest.TestCase):
    def test_csv_is_replaced_whole(self):
        with TempRoot() as t:
            path = os.path.join(t.dir, 'sessions.csv')
            files.write_csv(path, ['a'], [[1]])
            with mock.patch('csv.writer', side_effect=OSError('disk full')), self.assertRaises(OSError):
                files.write_csv(path, ['a'], [[2]])
            self.assertEqual(files.read_csv(path), [{'a': '1'}])   # the old file, whole


HOLD = """import sys, time
from trainingload.platform import lock
with lock.held(sys.argv[1]):
    open(sys.argv[1] + '.ready', 'w').close()
    time.sleep(20)
"""


class ChangeLock(unittest.TestCase):
    def test_a_change_waits_its_turn_and_a_preview_never_does(self):
        with TempRoot() as t:
            p = subprocess.Popen([sys.executable, '-c', HOLD, t.paths.changes_lock],
                                 cwd=os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
            try:
                for _ in range(100):
                    if os.path.exists(t.paths.changes_lock + '.ready'):
                        break
                    time.sleep(0.1)
                ev = dict(name='Spring race', start='2027-04-17', type='race', priority='A')
                r = op_events.add(t.paths, ev)                                  # a preview: no lock needed
                self.assertFalse(r['applied'])
                with mock.patch.object(lock, 'WAIT_S', 0.5), self.assertRaisesRegex(DataError, 'Another change'):
                    op_events.add(t.paths, ev, apply=True)
                with mock.patch.object(lock, 'WAIT_S', 0.5), self.assertRaisesRegex(DataError, 'Another change'):
                    op_events.add(t.paths, ev, True)                            # apply passed by position too
                self.assertFalse(os.path.exists(t.paths.events_file))
            finally:
                p.kill()
                p.wait()
            self.assertTrue(op_events.add(t.paths, ev, apply=True)['applied'])  # free again


class PaceRanges(unittest.TestCase):
    def test_one_table(self):
        self.assertEqual(garmin_src.THRESHOLD_PACE_S_KM, config_checks.RANGES['run_threshold_pace'])
        self.assertEqual(set(th_mod.PACES), set(config_checks.PACE_FIELDS))
        self.assertTrue(set(th_mod.PACES) <= set(config_checks.RANGES))


class StaticChecks(unittest.TestCase):
    """Findings of the security scanner (bandit) that were changed rather than accepted."""

    def test_xml_declaring_entities_is_refused_before_parsing(self):
        from trainingload.sources import activity_files
        bomb = (b'<?xml version="1.0"?><!DOCTYPE g [<!ENTITY a "aaaaaaaaaa"><!ENTITY b "&a;&a;&a;&a;&a;&a;">]>'
                b'<gpx><trk><name>&b;</name></trk></gpx>')
        for name in ('x.gpx', 'x.tcx'):
            with self.assertRaisesRegex(ValueError, 'entities'):
                activity_files.parse(name, bomb, {})

    def test_event_ids_are_unchanged(self):
        import hashlib
        from trainingload.athlete import events
        self.assertEqual(events.derived_id('2027-05-01', ' Spring Race '),
                         'ev-' + hashlib.sha1(b'2027-05-01|spring race').hexdigest()[:8])


class ExtractModes(unittest.TestCase):
    """CodeQL: extracts hold health data, so only their owner may read them."""

    def test_a_stored_and_a_trimmed_extract_are_owner_read_only(self):
        import stat
        from tests.helpers import TempRoot, activity, bundle
        from tests.test_garmin_trim import raw, untrimmed
        from trainingload.ingestion import lifecycle, service
        from trainingload.store import extracts
        mode = lambda t, e: stat.S_IMODE(os.stat(extracts.path_of(t.paths, e)).st_mode)
        with TempRoot() as t:
            eid = service.ingest(t.paths, t.write('b.json', bundle([activity('garmin:1')])))['extract_id']
            self.assertEqual(mode(t, extracts.find(extracts.load_manifest(t.paths), eid)), 0o400)
            eid = untrimmed(t, 'garmin_bundle.json', raw())
            lifecycle.trim(t.paths, eid)
            self.assertEqual(mode(t, extracts.find(extracts.load_manifest(t.paths), eid)), 0o400)
