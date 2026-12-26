"""No platform is special: names, and readings judged only against their own device's (domain/platforms.py, ADR 0102)."""
import unittest
from datetime import date, timedelta

from tests.helpers import CONFIG, TempRoot, activity, bundle
from trainingload.analysis import compute
from trainingload.athlete import config
from trainingload.domain import metrics, platforms, readiness
from trainingload.ingestion import service
from trainingload.store import master

DAY = date(2026, 5, 20)
ago = lambda n: DAY - timedelta(days=n)


class Names(unittest.TestCase):
    def test_a_name_for_every_source(self):
        self.assertEqual([platforms.label(s) for s in ('whoop', 'apple_health', 'polar_flow', None)],
                         ['WHOOP', 'Apple Health', 'Polar Flow', ''])

    def test_the_device_of_the_week(self):
        week = lambda **days: platforms.of_the_week({ago(int(n[1:])): s for n, s in days.items()}, DAY)
        self.assertEqual(week(d0='oura', d1='garmin', d2='garmin', d9='oura', d10='oura'), 'garmin')
        self.assertEqual(week(d0='oura', d1='garmin'), 'oura')       # equal: the newest
        self.assertEqual(week(d20='oura', d30='garmin'), 'oura')     # none this week: the newest there is
        self.assertIsNone(platforms.of_the_week({}, DAY))


class OwnDevice(unittest.TestCase):
    """A new device that reads 20 ms or 8 bpm apart from the old one is not a change in the athlete."""

    def test_hrv(self):
        def filled(switched):   # nights on the new device, after 90 on the old, which reads 20 ms higher
            rows = [(ago(n), (45 if n < switched else 65) + n % 3, None, None, None) for n in range(90 + switched, -1, -1)]
            return metrics.hrv_fill(rows, {r[0]: 'new' if (DAY - r[0]).days < switched else 'old' for r in rows})[0][-1]
        self.assertIsNone(filled(3)[2])                       # three nights: no average, where one with the old's would mislead
        self.assertEqual((round(filled(10)[2]), filled(10)[3]), (46, None))   # an average, and no band yet
        _, _, week, low, high = filled(40)
        self.assertTrue(low <= week <= high and high < 50)    # its own band

        rows = [dict(date=str(ago(n)), source='new' if n < 3 else 'old', last_night_avg=45 if n < 3 else 65, weekly_avg='',
                     baseline_low='', baseline_high='') for n in range(40, -1, -1)]
        series = compute.hrv_series(rows, DAY)[0]
        self.assertEqual((series[-4][2], series[-1][2]), (65, None))   # the analysis says whose each night is

    def test_resting_hr(self):
        def got(switched, window=(200, 120)):
            rhr = [(ago(n), 58 if n < switched else 50) for n in range(200, -1, -1)]
            src = {day: 'new' if (DAY - day).days < switched else 'old' for day, _ in rhr}
            return compute.rhr_metrics(rhr, DAY, ago(window[0]), ago(window[1]), src)
        r = got(10)
        self.assertEqual((r['last_7d_avg'], r['recent_avg'], r['baseline_avg'], r['baseline_from']), (58, None, 50, 'old'))
        r = got(40)
        self.assertEqual((r['recent_avg'], r['baseline_from']), (58, 'old'))
        self.assertNotIn('baseline_from', got(40, window=(30, 20)))

    def test_the_verdict_says_whose_baseline_it_is(self):
        m = {'as_of': str(DAY), 'now': {'tsb': 0}, 'rhr': dict(last_7d_avg=58, recent_avg=None, baseline_avg=50)}
        cfg = {'baseline_window': {'name': 'Spring'}}
        rhr = [[str(DAY), 58]]
        self.assertEqual(readiness.assess(m, cfg, rhr)[0][0]['label'], 'Elevated vs baseline')
        m['rhr']['baseline_from'] = 'whoop'
        s = readiness.assess(m, cfg, rhr)[0][0]
        self.assertEqual((s['level'], s['detail']), ('good', 'Nothing to compare with yet: Spring (50.0) was measured by WHOOP'))
        m['rhr']['recent_avg'] = 57
        self.assertEqual(readiness.assess(m, cfg, rhr)[0][0]['detail'],
                         '+1.0 bpm vs your last 60 days (57.0); Spring (50.0) was measured by WHOOP')

    def test_sleep_score(self):
        night = lambda n, score: dict(date=str(ago(n)), total_min=450, sleep_score=score)
        spring = dict(name='Spring', start=str(ago(40)), end=str(ago(20)))
        with TempRoot(dict(CONFIG, baseline_window=spring)) as t:
            for src, nights in (('oura', [night(n, 60) for n in (4, 5, *range(20, 40))]), ('garmin', [night(n, 80) for n in range(4)])):
                b = bundle([activity(f'{src}:1', f'{ago(3)} 07:00:00')], sleep=nights)
                b['meta']['source'] = src
                service.ingest(t.paths, t.write(f'{src}.json', b))
            s = compute.analyse(master.load(t.paths), config.load(t.paths), DAY).metrics['sleep']
        self.assertEqual((s['last_7d_score'], s['baseline_score'], s['baseline_hours']), (80, None, 7.5))


if __name__ == '__main__':
    unittest.main()
