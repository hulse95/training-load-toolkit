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


class Written(unittest.TestCase):
    """A workout as the athlete writes it (ADR 0068)."""
    def test_read_and_written_back(self):
        for text, steps in (
                ('15m z2, 4x(8m 95-100% / 4m z1), 10m z1', [(15, 'z2', ''), ('repeat', 4, [(8, (0.95, 1.0), ''), (4, 'z1', '')]), (10, 'z1', '')]),
                ('10 min easy; 3 x 90s threshold / 1m30s recovery\n1h30 z2 (eat, drink)',
                 [(10, 'z2', ''), ('repeat', 3, [(1.5, 'z4', ''), (1.5, 'z1', '')]), (90, 'z2', 'eat, drink')]),
                ('2x(5x(30s 130% / 15s z1) / 5m z1)', [('repeat', 2, [('repeat', 5, [(0.5, (1.3, 1.3), ''), (0.25, 'z1', '')]), (5, 'z1', '')])]),
                ('1h 5m 200–225 W · 1.5h Z2', [(65, (0.8, 0.9), ''), (90, 'z2', '')])):
            got = workout.parse(text, 'bike', 250)
            self.assertEqual(got, steps, text)
            self.assertEqual(workout.parse(workout.text(got)), got, text)
            self.assertEqual(workout.decode(workout.encode(got)), got, text)
        self.assertEqual(workout.parse('5m 4:30-4:00/km', 'run', pace_s=270), [(5, (1.0, 1.125), '')])   # either way round

    def test_what_cannot_be_read_says_which_part(self):
        for text, why in (('', 'write its steps'), ('z4', "'z4' needs a time"), ('8m', 'how hard'), ('8m hard', "not 'hard'"),
                          ('4x(8m z4', 'brackets'), ('8m z4)', 'brackets'), ('0m z2', 'no time'), ('99x1m z4', '1 to 60'), ('13h z2', 'more than a day'),
                          ('8m 900%', '30 to 300%'), ('5m 250W', 'watts are for a ride'), ('5m 4:00/km', 'pace'), ('8m z9', 'how hard')):
            with self.assertRaisesRegex(DataError, why, msg=text):
                workout.parse(text, 'swim')

    def test_every_library_session_can_be_edited_as_text(self):
        for tid, t in library.KEYS.items():
            steps = library.key_session(tid, t['work_min'], 5)['steps']
            again = workout.parse(workout.text(steps), t['sport'])
            self.assertEqual(library.zone_minutes(t['sport'], again), library.zone_minutes(t['sport'], steps), tid)
        self.assertEqual(workout.text([('exercise', {'e': 'back_squat'})]), '')


if __name__ == '__main__':
    unittest.main()
