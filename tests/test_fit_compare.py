"""Comparing one session's recordings from several devices (ADR 0055): lined up by their power, compared second by
second, per lap, and shown without a position or a serial number."""
import html, json, math, os, re, shutil, subprocess, tempfile, unittest
from unittest import mock

from tests.helpers import T0, FitBuilder
from trainingload.dashboard import compare_report
from trainingload.fittools import codec, compare as C
from trainingload.platform import fit
from trainingload.platform.errors import DataError

T = int((T0 - fit.FIT_EPOCH).total_seconds())


def watts(i):
    """A workout: 3-minute blocks of 150 and 280 W, with a wobble, so the trace has a shape to line up on."""
    return (280 if (i // 180) % 2 else 150) + 15 * math.sin(i / 7)


def device(maker, product, n=1800, start=T, scale=1.0, hr_lag=0, laps=(), power=True, gap=None, hr_add=0, hr_flat=False, power_lag=0):
    """A recording by one device: file_id with its maker and product, 1 Hz records of power, heart rate and cadence.
    The same heart rate on two devices is one strap read by both; hr_add: another sensor, reading higher."""
    b = FitBuilder().define(0, 0, [(0, 1, 0x00), (1, 2, 0x84), (2, 2, 0x84)]).data(0, 4, maker, product)
    b.define(1, 20, [(253, 4, 0x86), (7, 2, 0x84), (3, 1, 0x02), (4, 1, 0x02)])
    for i in range(n):
        if gap and gap[0] <= i < gap[1]:
            continue
        hr = 130 if hr_flat else 120 + round(watts(i - hr_lag) / 10) + hr_add
        b.data(1, start + i, round(watts(i - power_lag) * scale) if power else 0xFFFF, hr, 85)
    if laps:
        b.define(2, 19, [(253, 4, 0x86), (2, 4, 0x86), (7, 4, 0x86)])
        for s, e in laps:
            b.data(2, start + e, start + s, (e - s) * 1000)
    return codec.decode(b.build())


ZWIFT, EDGE = (260, 1), (1, 4062)


class Compare(unittest.TestCase):
    def test_a_clock_a_few_seconds_off_is_lined_up_by_the_power(self):
        r = C.compare([(device(*ZWIFT), 'zwift.fit'), (device(*EDGE, start=T + 7, scale=1.03, hr_add=1), 'edge.fit')])
        files = {f['device']: f for f in r['files']}
        self.assertEqual(set(files), {'Zwift', 'Edge 840'})
        self.assertIsNone(files['Edge 840']['shared'])
        self.assertIn("Heart rate isn't the same second by second", r['notes'][0])
        self.assertEqual((files['Edge 840']['offset_s'], files['Edge 840']['aligned_by']), (-7, 'power'))
        self.assertGreater(files['Edge 840']['correlation'], 0.99)
        power = next(c for c in r['channels'] if c['channel'] == 'power')
        edge = power['devices'][1]
        self.assertEqual((power['reference'], edge['device']), ('Zwift', 'Edge 840'))
        self.assertAlmostEqual(edge['against']['diff_pct'], 3.0, delta=0.15)
        self.assertGreater(edge['against']['correlation'], 0.99)
        self.assertEqual(r['range']['seconds'], 1800)   # the same 30 minutes, once lined up
        self.assertIn('best_20min', edge)
        self.assertIn('Edge 840 power reads +3.0% against Zwift', C.headline(r)[0])

    def test_one_strap_on_both_lines_them_up_to_the_second_and_shows_a_lag(self):
        """The Edge and Zwift both read one chest strap; Zwift's power comes 2 seconds late."""
        r = C.compare([(device(*EDGE), 'edge.fit'), (device(*ZWIFT, start=T + 7, scale=0.98, power_lag=2), 'zwift.fit')])
        z = r['files'][1]
        self.assertEqual((z['offset_s'], z['aligned_by']), (-7, 'heart_rate'))
        self.assertEqual(z['shared']['channel'], 'heart_rate')
        self.assertGreater(z['shared']['identical_pct'], 99)
        self.assertEqual(z['lags']['power']['lag_s'], 2)
        self.assertEqual(z['lags']['cadence']['lag_s'] if 'cadence' in z['lags'] else 0, 0)
        self.assertIn('Lined up to the second by the same heart rate sensor on Edge 840 and Zwift', r['notes'][0])
        self.assertIn("Zwift's power trails Edge 840's by 2 s", r['notes'][1])

    def test_a_steady_value_is_not_taken_for_one_sensor(self):
        r = C.compare([(device(*EDGE, hr_flat=True), 'edge.fit'), (device(*ZWIFT, start=T + 7, hr_flat=True, scale=0.97), 'zwift.fit')])
        self.assertIsNone(r['files'][1]['shared'])
        self.assertEqual((r['files'][1]['offset_s'], r['files'][1]['aligned_by']), (-7, 'power'))

    def test_the_strap_checks_an_offset_given(self):
        r = C.compare([(device(*EDGE), 'a.fit'), (device(*ZWIFT, start=T + 7), 'b.fit')], offsets={'b.fit': -4})
        self.assertEqual((r['files'][1]['offset_s'], r['files'][1]['aligned_by']), (-4, 'given'))
        self.assertIn('lines Zwift up at -7 s, not the -4 s given', r['notes'][0])

    def test_each_lap_is_compared_on_its_middle(self):
        r = C.compare([(device(*EDGE, laps=((0, 600), (600, 1200), (1200, 1250))), 'edge.fit'),
                       (device(*ZWIFT, scale=0.98), 'zwift.fit')])
        self.assertEqual([(l['start_s'], l['seconds'], l['trimmed_s']) for l in r['laps']], [(0, 600, 30), (600, 600, 30), (1200, 50, 5)])
        middle = [round(watts(i)) for i in range(630, 1170)]
        self.assertEqual(r['laps'][1]['power']['Edge 840'], round(sum(middle) / len(middle)))
        self.assertEqual(r['laps_from'], 'Edge 840')

    def test_laps_pressed_by_hand_are_checked_against_the_others_and_can_come_from_them(self):
        """The Edge's laps were pressed 8 s late; Zwift's are its workout's steps."""
        edge = lambda: device(*EDGE, laps=((0, 608), (608, 1208), (1208, 1800)), hr_add=1)
        zwift = lambda: device(*ZWIFT, start=T + 7, scale=0.98, laps=((0, 600), (600, 1200), (1200, 1800)))
        r = C.compare([(edge(), 'edge.fit'), (zwift(), 'zwift.fit')])
        self.assertIn("Zwift's laps start up to 8 s from Edge 840's (lap 2)", r['notes'][-1])
        self.assertIn('--laps-from zwift.fit', r['notes'][-1])
        r = C.compare([(edge(), 'edge.fit'), (zwift(), 'zwift.fit')], laps_from='zwift.fit')
        self.assertEqual((r['laps_from'], [l['start_s'] for l in r['laps']]), ('Zwift', [0, 600, 1200]))
        with self.assertRaises(DataError):
            C.compare([(edge(), 'edge.fit'), (zwift(), 'zwift.fit')], laps_from='other.fit')

    def test_a_different_number_of_laps_is_said(self):
        r = C.compare([(device(*EDGE, laps=((0, 900), (900, 1800)), hr_add=1), 'edge.fit'),
                       (device(*ZWIFT, laps=((0, 600), (600, 1200), (1200, 1800))), 'zwift.fit')])
        self.assertIn("Zwift has 3 laps and Edge 840 2: compared on Edge 840's.", r['notes'])

    def test_an_offset_given_is_used_as_it_is(self):
        r = C.compare([(device(*ZWIFT), 'a.fit'), (device(*EDGE, start=T + 7), 'b.fit')], offsets={'b.fit': -4})
        self.assertEqual((r['files'][1]['offset_s'], r['files'][1]['aligned_by']), (-4, 'given'))
        with self.assertRaises(DataError):
            C.compare([(device(*ZWIFT), 'a.fit'), (device(*EDGE), 'b.fit')], offsets={'c.fit': 1})

    def test_without_power_it_lines_up_on_another_channel_and_counts_gaps(self):
        r = C.compare([(device(*EDGE), 'a.fit'), (device(*ZWIFT, start=T - 3, power=False, gap=(600, 660)), 'b.fit')])
        self.assertEqual((r['files'][1]['offset_s'], r['files'][1]['aligned_by']), (3, 'heart_rate'))
        hr = next(c for c in r['channels'] if c['channel'] == 'heart_rate')
        self.assertEqual(hr['devices'][1]['gaps_s'], 60)
        self.assertEqual([d['device'] for d in next(c for c in r['channels'] if c['channel'] == 'power')['devices']],
                         ['Edge 840'])

    def test_a_range_and_the_reference_laps(self):
        laps = ((0, 600), (600, 1200), (1200, 1799))
        r = C.compare([(device(*ZWIFT, laps=laps), 'a.fit'), (device(*EDGE, scale=0.9), 'b.fit')], begin=300, end=1500)
        self.assertEqual((r['range']['start_s'], r['range']['seconds']), (300, 1201))
        self.assertEqual([(x['lap'], x['start_s'], x['seconds']) for x in r['laps']], [(1, 300, 300), (2, 600, 600), (3, 1200, 300)])
        lap = r['laps'][1]['power']
        self.assertAlmostEqual(lap['Edge 840'] / lap['Zwift'], 0.9, delta=0.01)

    def test_the_chart_is_thinned_for_a_long_ride(self):
        r = C.compare([(device(*ZWIFT, n=1800), 'a.fit'), (device(*EDGE, n=1800), 'b.fit')])
        self.assertEqual(r['chart']['step_s'], 1)
        self.assertEqual(len(r['chart']['series']['power']['Zwift']), r['range']['seconds'])
        with mock.patch.object(C, 'MAX_POINTS', 500):
            r = C.compare([(device(*ZWIFT, n=1800), 'a.fit'), (device(*EDGE, n=1800), 'b.fit')])
        self.assertEqual(r['chart']['step_s'], 4)

    def test_files_of_different_sessions_are_refused(self):
        for files, why in (([(device(*ZWIFT), 'a.fit')], '2 to 4'),
                           ([(device(*ZWIFT), 'a.fit'), (device(*EDGE, start=T + 4000), 'b.fit')], "can't be lined up")):
            with self.subTest(why=why), self.assertRaises(DataError) as e:
                C.compare(files)
            self.assertIn(why, str(e.exception))

    def test_two_of_one_model_are_told_apart(self):
        r = C.compare([(device(*EDGE), 'a.fit'), (device(*EDGE), 'b.fit')])
        self.assertEqual([f['device'] for f in r['files']], ['Edge 840', 'Edge 840 (2)'])


class Report(unittest.TestCase):
    def result(self):
        return C.compare([(device(*ZWIFT, laps=((0, 900), (900, 1799))), 'zwift.fit'),
                          (device(*EDGE, start=T + 7, scale=1.03, hr_add=1), 'edge.fit')])

    def test_the_page_holds_the_result_and_nothing_can_break_out_of_its_script(self):
        r = self.result()
        r['files'][0]['name'] = '</script><b>x.fit'
        page = compare_report.page(r)
        self.assertNotIn('</script><b>', page)
        data = re.search(r'const FC_RESULT = (.*?);</script>', page, re.S).group(1)
        self.assertEqual(json.loads(data)['files'][0]['name'], '</script><b>x.fit')
        r['files'][0]['name'] = '<!--<script>x.fit'   # the parser's escaped-script state: the next </script> wouldn't end it
        self.assertNotIn('<!--', compare_report.page(r).split('const FC_RESULT', 1)[1].split('</script>', 1)[0])
        self.assertIn('<title>Devices compared: Zwift, Edge 840</title>', page)

    @unittest.skipUnless(shutil.which('google-chrome') or os.path.exists('/Applications/Google Chrome.app'), 'needs Chrome')
    def test_chrome_draws_the_charts_and_tables(self):
        from tests.test_dashboard_in_chrome import CHROME
        tmp = tempfile.mkdtemp(prefix='trainingload-test-')
        try:
            path = os.path.join(tmp, 'r.html')
            probe = ("<script>window.__err=[];addEventListener('error',e=>__err.push(e.message));</script>")
            tail = ("<script>const o=document.createElement('pre');o.id='OUT';o.textContent=JSON.stringify({err:__err,"
                    "charts:document.querySelectorAll('.fc-svg').length,lines:document.querySelectorAll('.fc-line').length,"
                    "rows:document.querySelectorAll('tbody tr').length,text:document.body.textContent});document.body.append(o)</script></body>")
            with open(path, 'w', encoding='utf-8') as fh:
                fh.write(compare_report.page(self.result()).replace('<head>', '<head>' + probe, 1).replace('</body>', tail))
            out = subprocess.run([CHROME, '--headless=new', '--disable-gpu', '--no-first-run', '--no-sandbox',
                                  f'--user-data-dir={tmp}/profile', '--dump-dom', 'file://' + path],
                                 capture_output=True, text=True, timeout=120, check=False).stdout
        finally:
            shutil.rmtree(tmp, ignore_errors=True)
        m = re.search(r'<pre id="OUT">(.*?)</pre>', out, re.S)
        self.assertIsNotNone(m, 'the page gave no answer')
        got = json.loads(html.unescape(m.group(1)))
        self.assertEqual(got['err'], [])
        self.assertEqual((got['charts'], got['lines']), (3, 6))   # power, heart rate, cadence; a line per device
        self.assertEqual(got['rows'], 6 + 6 + 2)   # in view, the whole stretch, the laps
        self.assertIn('lined up by power', got['text'])
        self.assertIn('+3.0%', got['text'])
        self.assertIn("Heart rate isn’t the same second by second".replace('’', "'"), got['text'].replace('’', "'"))


if __name__ == '__main__':
    unittest.main()
