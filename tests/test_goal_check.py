"""How likely a goal is by its day (domain/realism.py, ADR 0069)."""
import unittest
from datetime import date, timedelta

from trainingload.domain import realism


class Check(unittest.TestCase):
    def level(self, *a, **kw):
        return realism.check(*a, **kw)['level']

    def test_levels(self):
        self.assertEqual([self.level('ftp', 250, g, 12) for g in (240, 262, 280, 300)], ['likely', 'likely', 'ambitious', 'very ambitious'])
        self.assertEqual([self.level('pace', 270, g, 12) for g in (280, 263, 256, 245)], ['likely', 'likely', 'ambitious', 'very ambitious'])

    def test_gains_level_off(self):
        a, b = realism.check('ftp', 250, 330, 20), realism.check('ftp', 250, 330, 60)
        self.assertEqual((a['likely'], b['likely'], a['stretch'], b['stretch']), (270, 270, 290, 290))

    def test_a_level_held_before_is_judged_kinder(self):
        self.assertEqual(self.level('ftp', 250, 300, 12, best=305), 'ambitious')
        self.assertEqual(self.level('ftp', 250, 300, 12, best=290), 'very ambitious')
        self.assertEqual(self.level('pace', 270, 245, 12, best=240), 'ambitious')
        self.assertEqual(self.level('ftp', 250, 262, 12, best=305), 'likely')

    def test_the_text_and_nothing_to_judge(self):
        text = realism.check('ftp', 250, 300, 12)['text']
        self.assertIn('300 W from 250 W is 20% more in 12 weeks: very ambitious. About 265 W', text)
        self.assertIn('4:05/km from 4:30/km', realism.check('pace', 270, 245, 12)['text'])
        self.assertIn('already', realism.check('ftp', 250, 250, 12)['text'])
        for a in ((None, 300, 12), (250, None, 12), (250, 300, 0)):
            self.assertIsNone(realism.check('ftp', *a))


class InThePlan(unittest.TestCase):
    TODAY = date(2027, 1, 4)

    def test_a_tests_target_or_the_one_in_its_name(self):
        def of(**e):
            return realism.of_test(dict(dict(type='test', sport='bike', start='2027-04-05', name='FTP test'), **e), dict(ftp_w=250), hist, self.TODAY)
        hist = [{'from': '2025-06-01', 'ftp_w': 310}, {'from': '2020-06-01', 'ftp_w': 400}, 'not one']
        self.assertEqual((of(target='300 W')['weeks'], of(target='300 W')['level'], of(target='300 W')['best']), (13, 'ambitious', 310))
        self.assertEqual(of(name='FTP test (300 W)')['goal'], 300)
        for e in (dict(), dict(target='300 W', type='race'), dict(target='4:05/km'), dict(target='300 W', start='2027-01-05')):
            self.assertIsNone(of(**e), e)

    def test_long_stretches_without_a_day_off(self):
        days = [self.TODAY + timedelta(days=n) for n in range(60) if n not in (14, 45)]
        got = realism.no_rest(days + days[:3])
        self.assertEqual(got, [(self.TODAY + timedelta(days=15), self.TODAY + timedelta(days=44))])   # 14 days raises nothing
        self.assertIn('30 days in a row have a session, 19 Jan to 17 Feb.', realism.rest_text(got))
        self.assertIn('and 1 other stretch over', realism.rest_text(got * 2))
        self.assertEqual(realism.no_rest([]), [])


if __name__ == '__main__':
    unittest.main()
