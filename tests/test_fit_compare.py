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


def device(maker, product, n=1800, start=T, scale=1.0, hr_lag=0, laps=(), power=True, gap=None):
    """A recording by one device: file_id with its maker and product, 1 Hz records of power, heart rate and cadence."""
    b = FitBuilder().define(0, 0, [(0, 1, 0x00), (1, 2, 0x84), (2, 2, 0x84)]).data(0, 4, maker, product)
    b.define(1, 20, [(253, 4, 0x86), (7, 2, 0x84), (3, 1, 0x02), (4, 1, 0x02)])
    for i in range(n):
        if gap and gap[0] <= i < gap[1]:
            continue
        b.data(1, start + i, round(watts(i) * scale) if power else 0xFFFF, 120 + round(watts(i - hr_lag) / 10), 85)
    if laps:
        b.define(2, 19, [(253, 4, 0x86), (2, 4, 0x86), (7, 4, 0x86)])
        for s, e in laps:
            b.data(2, start + e, start + s, (e - s) * 1000)
    return codec.decode(b.build())


ZWIFT, EDGE = (260, 1), (1, 4062)


class Compare(unittest.TestCase):
    def test_a_clock_a_few_seconds_off_is_lined_up_by_the_power(self):
        r = C.compare([(device(*ZWIFT), 'zwift.fit'), (device(*EDGE, start=T + 7, scale=1.03), 'edge.fit')])
        files = {f['device']: f for f in r['files']}
        self.assertEqual(set(files), {'Zwift', 'Edge 840'})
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
                          (device(*EDGE, start=T + 7, scale=1.03), 'edge.fit')])

    def test_the_page_holds_the_result_and_nothing_can_break_out_of_its_script(self):
        r = self.result()
        r['files'][0]['name'] = '</script><b>x.fit'
        page = compare_report.page(r)
        self.assertNotIn('</script><b>', page)
        data = re.search(r'const FC_RESULT = (.*?);</script>', page, re.S).group(1)
        self.assertEqual(json.loads(data.replace('<\\/', '</'))['files'][0]['name'], '</script><b>x.fit')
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


if __name__ == '__main__':
    unittest.main()
