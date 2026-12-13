"""A session's steps as stored data (plan/workout.py, ADR 0034)."""
import unittest

from trainingload.plan import library, workout
from trainingload.platform.errors import DataError

TH = {'ftp_w': 250, 'run_threshold_pace': 270}


class Steps(unittest.TestCase):
    def test_every_library_session_survives_the_round_trip(self):
        sessions = [library.key_session(tid, 40, 3) for tid in library.KEYS]
        sessions += [library.easy('bike', 1.5), library.easy('run', 0.5), library.long_session('bike', 3.5)]
        for s in sessions:
            steps = s['steps']
            back = workout.decode(workout.encode(steps))
            self.assertEqual(back, [tuple(x) if x[0] != 'repeat' else x for x in back])
            self.assertEqual(library.minutes(back), library.minutes(steps))
            self.assertEqual(library.planned_tss(s.get('sport', 'bike'), back), library.planned_tss(s.get('sport', 'bike'), steps))
            self.assertEqual(library.render('bike', back, TH), library.render('bike', steps, TH))

    def test_the_stored_form_is_readable(self):
        steps = [(15, 'z2', ''), ('repeat', 4, [(8, (0.95, 1.0), 'work'), (4, 'z1', '')]), (10, 'z1', '')]
        self.assertEqual(workout.encode(steps), '[{"m":15,"t":"z2"},{"x":4,"s":[{"m":8,"t":[0.95,1],"l":"work"},'
                                                '{"m":4,"t":"z1"}]},{"m":10,"t":"z1"}]')
        self.assertEqual(workout.encode(workout.decode(workout.encode(steps))), workout.encode(steps))   # stable
        self.assertEqual(workout.decode(workout.encode(steps)), [(15.0, 'z2', ''), ('repeat', 4, [(8.0, (0.95, 1.0), 'work'),
                                                                 (4.0, 'z1', '')]), (10.0, 'z1', '')])

    def test_blank_is_no_steps_and_a_bad_cell_says_where(self):
        self.assertEqual((workout.encode([]), workout.decode(''), workout.decode(None)), ('', [], []))
        with self.assertRaisesRegex(DataError, 'line 7: the steps column'):
            workout.decode('{"m": 1}', 'line 7')


if __name__ == '__main__':
    unittest.main()
