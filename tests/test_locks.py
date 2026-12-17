"""Two processes or threads take turns on the data folder and on your files."""
import os, subprocess, sys, threading, time, unittest
from unittest import mock

from tests.helpers import TempRoot
from trainingload.platform import lock
from trainingload.platform.errors import DataError
from trainingload.ops import events as op_events


class LockBetweenThreads(unittest.TestCase):
    def test_a_second_thread_waits_its_turn(self):
        with TempRoot() as t:
            path, log, inside = os.path.join(t.dir, 'x.lock'), [], threading.Event()

            def first():
                with lock.held(path), lock.held(path):   # still re-entrant in one thread
                    inside.set(); time.sleep(0.2); log.append('first out')

            def second():
                inside.wait()
                with lock.held(path):
                    log.append('second in')
            threads = [threading.Thread(target=f) for f in (first, second)]
            for x in threads:
                x.start()
            for x in threads:
                x.join()
            self.assertEqual(log, ['first out', 'second in'])

    def test_a_second_thread_gives_up_as_busy(self):
        with TempRoot() as t:
            path, got = os.path.join(t.dir, 'x.lock'), []

            def other():
                try:
                    with lock.held(path, wait=0.1):
                        got.append('in')
                except DataError as e:
                    got.append(e.code)
            with lock.held(path):
                x = threading.Thread(target=other); x.start(); x.join()
            self.assertEqual(got, ['busy'])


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
