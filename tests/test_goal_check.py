"""How likely a goal is by its day (plan/realism.py, ADR 0069)."""
import unittest

from trainingload.plan import realism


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


if __name__ == '__main__':
    unittest.main()
