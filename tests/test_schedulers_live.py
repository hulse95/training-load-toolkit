"""This system's own scheduler, really: a job set up, run and removed. Only where TRAININGLOAD_LIVE says so (CI's machines, which are
thrown away): it would replace the daily refresh of whoever runs the tests."""
import os, time, unittest

from tests.helpers import CONFIG, TempRoot
from trainingload.cli import schedule, schedulers


@unittest.skipUnless(os.environ.get('TRAININGLOAD_LIVE') == 'on', "sets up a real job: for CI's machines")
class Live(unittest.TestCase):
    def test_a_job_is_set_up_run_and_removed(self):
        cfg = dict(CONFIG, connectors=dict(refresh=['inbox']))
        with TempRoot(cfg) as t:
            sched = schedulers.this()
            self.assertIsNone(sched.installed())
            schedule.turn_on(t.paths, '03:00')
            try:
                self.assertEqual(sched.installed(), dict(root=os.path.abspath(t.dir), at='03:00'))
                schedule.turn_on(t.paths, '04:15')   # another time takes its place
                self.assertEqual(schedule.current(t.paths)['at'], '04:15')
                last = schedule.test(t.paths)   # ran, and wrote its outcome in the data folder it was given
                self.assertIn('ok', last)
                until = time.monotonic() + 30
                while sched.running() and time.monotonic() < until:
                    time.sleep(0.5)
                sched.notify('A test')   # nobody is there to see it: it only must not fail
            finally:
                sched.turn_off()
            self.assertIsNone(sched.installed())


if __name__ == '__main__':
    unittest.main()
