"""A lab's report read on this computer into a lab test's fields (ADR 0097). Every report here is made up."""
import base64, contextlib, io, json, os, pathlib, shutil, subprocess, sys, tempfile, unittest
from unittest import mock

from tests import test_dashboard_in_chrome as chrome
from tests.helpers import has_mode
from tests.test_lab_tests import Page as LabPage
from tests.test_web import Served
from trainingload.athlete import lab_tests
from trainingload.cli import tl
from trainingload.domain import lab_report
from trainingload.ops import lab_report as op_report
from trainingload.platform import ocr
from trainingload.platform.errors import DataError, ToolkitError

ROWS = """Hill Street Performance Lab
Date of birth: 02/05/1988
Test date: 14/03/2026   Cycling ergometer
            Power (W)   Heart rate (bpm)   Lactate (mmol/l)
Aerobic threshold (LT1)   190   146   1.9
Anaerobic threshold (LT2)   240   169   4.0
V̇O₂max: 3.75 l/min   52,5 ml/min/kg
Weight 71,4 kg   Body fat 14.2 %
Maximum heart rate 191 bpm
Zone   % FTP   Power   Heart rate
Zone 1 Recovery   < 55 %   < 150 W   < 130 bpm
Zone 2 Endurance   55 - 75 %   150 – 200 W   130 – 148 bpm
Zone 3 Tempo   76 - 90 %   201 – 235 W   149 – 160 bpm
Zone 4 Threshold   91 - 105 %   236 – 270 W   161 – 172 bpm
Zone 5 VO2max   > 105 %   > 270 W   > 172 bpm"""
RUN = """Treadmill running test, March 5, 2026
Variable   VT1   VT2   Max
Speed (km/h)   11.0   13.5   16.5
Heart rate (bpm)   148   172   188
VO2 (ml/kg/min)   38.0   46.0   54.2
Z1   slower than 5:50 /km
Z2   5:50 - 5:15 /km
Z3   5:15 - 4:45 /km
Z4   4:45 - 4:20 /km
Z5   faster than 4:20 /km"""


def parse(text, sport='bike'):
    return lab_report.parse(text.splitlines(), sport)


class Parse(unittest.TestCase):
    def test_a_row_for_each_threshold(self):
        got = parse(ROWS)
        self.assertEqual(got['values'], dict(date='2026-03-14', vo2max='52.5', weight_kg='71.4', max_hr='191', lt1='190', lt1_hr='146', lt2='240', lt2_hr='169',
                                             zones='150 201 236 270', zones_hr='130 149 161 172'))
        self.assertEqual((got['notes'], lab_report.sport_of(ROWS.splitlines())), ([], 'bike'))
        self.assertIn('Anaerobic', got['lines']['lt2'])
        self.assertFalse(any('birth' in x for x in got['lines'].values()))

    def test_a_column_for_each_threshold_and_speeds_as_paces(self):
        got = parse(RUN, 'run')
        self.assertEqual(got['values'], dict(date='2026-03-05', lt1='5:27', lt2='4:27', lt1_hr='148', lt2_hr='172', max_hr='188', vo2max='54.2', zones='5:50 5:15 4:45 4:20'))
        self.assertEqual(lab_report.sport_of(RUN.splitlines()), 'run')

    def test_a_heading_with_lines_under_it(self):
        got = parse('First ventilatory threshold\nPower: 185 W (2.6 W/kg)\nHeart rate: 141 bpm (74 %)\nSecond ventilatory threshold\nPower: 255 W\nHeart rate: 168 bpm\nFTP: 248 W')['values']
        self.assertEqual(got, dict(lt1='185', lt1_hr='141', lt2='255', lt2_hr='168', threshold='248'))

    def test_thresholds_with_their_number_after_them(self):
        got = parse('Lactate threshold 1: 170 W at 134 bpm\nLactate threshold 2: 235 W at 162 bpm')['values']
        self.assertEqual(got, dict(lt1='170', lt1_hr='134', lt2='235', lt2_hr='162'))
        self.assertEqual(parse('Lactate threshold: 235 W\nVentilatory threshold 1   180 W')['values'], dict(lt2='235', lt1='180'))

    def test_a_unit_column_and_a_row_of_shares(self):
        got = parse('Parameter  Unit  VT1  VT2  Peak\nPower  W  210  285  360\nPower  W/kg  3.0  4.1  5.2\nHR  bpm  139  166  184\nVO2  ml/kg/min  35  47  58\n%VO2max  %  60  81  100')['values']
        self.assertEqual(got, dict(lt1='210', lt2='285', lt1_hr='139', lt2_hr='166', max_hr='184', vo2max='58'))

    def test_stages_of_the_test_are_no_results(self):
        self.assertEqual(parse('Stage Power Heart rate Lactate\n1 100 110 1.0\n2 140 122 1.1\n3 180 138 1.6\n4 220 156 2.9')['values'], {})

    def test_six_zones_and_zones_in_columns_of_their_own(self):
        got = parse('Zone 1: 0-140 W, 0-128 bpm\nZone 2: 141-190 W, 129-145 bpm\nZone 3: 191-230 W, 146-158 bpm\nZone 4: 231-265 W, 159-170 bpm\n'
                    'Zone 5: 266-310 W, 171-180 bpm\nZone 6: 311+ W')
        self.assertEqual((got['values'], got['notes']), (dict(zones='141 191 231 266 311', zones_hr='129 146 159 171'), []))
        got = parse('Lower HR  Upper HR  Lower Power  Upper Power\nZone 1  100  125  90  140\nZone 2  126  140  141  190\nZone 3  141  152  191  230\nZone 4  153  165  231  265\nZone 5  166  180  266  310')
        self.assertEqual(got['values'], dict(zones='141 191 231 266', zones_hr='126 141 153 166'))

    def test_a_value_in_a_sentence_or_on_the_next_line(self):
        got = parse('Your power at LT2 was 240 W at a heart rate of 169 bpm.\nVO2 max\n52.5 ml/kg/min\nHeart rate max\n191')['values']
        self.assertEqual(got, dict(lt2='240', lt2_hr='169', vo2max='52.5', max_hr='191'))
        self.assertEqual(parse('Power at LT2: 240')['values'], dict(lt2='240'))
        self.assertEqual(parse("Threshold pace 4'35 /km\nLT2 4:30 min/km", 'run')['values'], dict(threshold='4:35', lt2='4:30'))

    def test_what_isnt_sure_is_left_out(self):
        for text in ('LT2   240   169', 'VO2max 3.75 l/min', 'LT2 at 85 % of VO2max', 'Max heart rate predicted 185', 'VO2max percentile 95 %', 'Lean weight 60 kg', 'LT2 4.0 mmol/l',
                     'LT1 and LT2 are explained on page 4', 'Zone 2 training improves LT1 in 12 weeks', 'Call 020 7946 0123 about VO2max'):
            self.assertEqual(parse(text)['values'], {}, text)
        self.assertEqual(parse('LT2   240 W   169 bpm', 'run')['values'], dict(lt2_hr='169'))   # watts are no pace

    def test_zones_that_dont_fit_are_said(self):
        zones = lambda *r: '\n'.join(f'Zone {n}  {x} W' for n, x in enumerate(r, 1))
        three = parse(zones('< 180', '180 - 240', '> 240'))
        self.assertNotIn('zones', three['values'])
        self.assertIn('It has 3 zones', three['notes'][0])
        seven = parse(zones('< 130', '130 - 180', '180 - 215', '215 - 250', '250 - 290', '290 - 360', '> 360'))
        self.assertEqual((seven['values']['zones'], len(seven['notes'])), ('130 180 215 250 290', 1))
        gap = parse(zones('< 130', '130 - 180', 'see text', '215 - 250', '> 250'))
        self.assertNotIn('zones', gap['values'])
        self.assertIn("couldn't all be read", gap['notes'][0])

    def test_a_z_read_as_a_seven(self):
        self.assertEqual(parse(RUN.replace('Z4', '74').replace('Z3', '23'), 'run')['values']['zones'], '5:50 5:15 4:45 4:20')

    def test_dates(self):
        for text, want, unsure in (('Date: 2026-03-14', '2026-03-14', 0), ('14th of March 2026', '2026-03-14', 0), ('03/14/2026', '2026-03-14', 0), ('04.03.2026', '2026-03-04', 1),
                                   ('Printed 1 April 2026\nTest: 14 March 2026', '2026-03-14', 0), ('Tested on 14 March\n2026', '2026-03-14', 0), ('Tested in March\n5, 2026', '2026-03-05', 0), ('DOB 14 March 2001', None, 0), ('Next test: 9 June 2026\n14 March 2026', '2026-03-14', 0), ('Follow-up session 9 June 2026', None, 0), ('31/02/2026', None, 0)):
            got = parse(text)
            self.assertEqual((got['values'].get('date'), len(got['notes'])), (want, unsure), text)

    def test_any_text_is_survived(self):
        for text in ('', '\x00\x01', '0 km/h 0:00 /km', 'LT2 0 km/h', 'Zone 1 < 0 km/h', 'Zone 9', 'LT1 ' + '9' * 400, 'LT1 LT2\nPower 1 2 3', '٣٤ LT2 ² W', 'zone 1 0:00 - 0:00'):
            for sport in ('bike', 'run'):
                parse(text, sport)


class Read(unittest.TestCase):
    PDF = b'%PDF-1.7 made up'

    def read(self, *ways):
        with mock.patch.object(ocr, 'read', lambda data, name: [w.splitlines() for w in ways]):
            return op_report.read([(self.PDF, 'r.pdf')])

    def test_a_zones_5_read_as_an_s(self):
        self.assertEqual(parse(RUN.replace('Z5', 'Zs'), 'run')['values'], parse(RUN, 'run')['values'])

    def test_zones_without_their_names_only_where_the_ranges_leave_no_doubt(self):
        bare = [ln.split('   ')[1] if ln.startswith('Z') else ln for ln in RUN.splitlines()]
        read = lambda rows: lab_report.parse(rows, 'run')['values'].get('zones')
        self.assertEqual(read(bare), '5:50 5:15 4:45 4:20')
        gap = [ln.replace('5:15 - 4:45', '5:10 - 4:45') for ln in bare]
        for rows in (bare[:-1], [ln for ln in bare if 'slower' not in ln], gap, bare[:7] + bare[8:]):   # no end, no start, a gap, a zone missing
            self.assertIsNone(read(rows), rows)

    def test_the_picture_fills_in_what_a_pdfs_text_lacks(self):
        got = self.read('Cycling\nVO2max 52.5 ml/kg/min', 'Cycling\nVO2max 32.5 ml/kg/min\nLT2 240 W 169 bpm')
        self.assertEqual((got['sport'], got['bike']['values']), ('bike', dict(vo2max='52.5', lt2='240', lt2_hr='169')))
        self.assertIsNone(self.read('VO2max 52.5')['sport'])
        with self.assertRaises(DataError):
            self.read()

    def test_a_misread_that_contradicts_the_rest_is_left_out_and_said(self):
        got = self.read('LT1 190 W 146 bpm\nLT2 40 W 169 bpm')['bike']
        self.assertNotIn('lt2', got['values'])
        self.assertIn('lt2 40', ' '.join(got['notes']))
        self.assertEqual(lab_tests.check(lab_tests.tidy(dict(got['values'], sport='bike', date='2026-03-14'))), [])

    def test_only_a_pdf_or_a_picture_is_opened_and_nothing_stays(self):
        for data in (b'', b'<html>', b'MZ\x90\x00', b'PK\x03\x04'):
            with self.assertRaises(DataError):
                ocr.read(data, 'report.pdf')
        self.assertEqual([ocr.kind(b'\x89PNG\r\n\x1a\n..'), ocr.kind(b'\0\0\0\x18ftypheic..')], ['.png', '.heic'])
        seen = []

        def run(args, **kw):
            seen.append(next(a for a in args if 'report' in a))
            self.assertTrue(has_mode(os.path.dirname(seen[0]), 0o700))
            return subprocess.CompletedProcess(args, 0, '{"pages":[{"text":"LT2","words":[["240",0.5,0.8,0.02],["LT2",0.1,0.801,0.02],["x",0.1,0.7,0.02]]}]}', '')
        with mock.patch.object(ocr.sys, 'platform', 'darwin'), mock.patch.object(ocr.subprocess, 'run', run):
            self.assertEqual(ocr.read(self.PDF, '../../x.sh'), [['LT2'], ['LT2  240', 'x']])   # the name given is never a path
        self.assertFalse(os.path.exists(os.path.dirname(seen[0])))

    def test_a_report_too_long_to_read_whole_is_refused(self):
        mac = '{"pages":[{"text":"LT2","words":[]}],"more":3}'
        for platform, long, fits in (('darwin', mac, mac.replace('3', '0')), ('linux', 'LT2\f' * 21, 'LT2\f' * 20)):
            for out, refused in ((long, True), (fits, False)):
                run = lambda args, out=out, **kw: subprocess.CompletedProcess(args, 0, out, '')
                with mock.patch.object(ocr.sys, 'platform', platform), mock.patch.object(ocr.shutil, 'which', lambda x: '/bin/' + x), mock.patch.object(ocr.subprocess, 'run', run):
                    if refused:
                        with self.assertRaisesRegex(DataError, 'more than 20 pages'):
                            ocr.read(self.PDF)
                    else:
                        self.assertIn('LT2', ocr.read(self.PDF)[0])

    def test_without_the_commands_it_says_what_is_missing(self):
        with mock.patch.object(ocr.sys, 'platform', 'linux'), mock.patch.object(ocr.shutil, 'which', lambda x: None), self.assertRaises(ToolkitError) as e:
            ocr.read(self.PDF)
        self.assertIn('pdftotext', str(e.exception))

    def test_on_linux_a_scan_is_read_from_its_pages(self):
        def run(args, **kw):
            if args[0] == 'pdftoppm':
                for n in ('1', '2'):
                    with open(f'{args[-1]}-{n}.png', 'wb') as f:
                        f.write(b'x')
            said = dict(pdftotext='\f\f', pdftoppm='').get(args[0], 'LT2 240 W\nLT1 190 W' if args[1].endswith('-1.png') else 'VO2max 52')
            return subprocess.CompletedProcess(args, 0, said, '')
        with mock.patch.object(ocr.sys, 'platform', 'linux'), mock.patch.object(ocr.shutil, 'which', lambda x: x), mock.patch.object(ocr.subprocess, 'run', run):
            self.assertIn(['LT2 240 W', 'LT1 190 W', 'VO2max 52'], ocr.read(self.PDF))

    def test_on_windows_its_own_recognition_is_asked(self):
        words = '{"words":[{"t":"240 W","x":0.5,"y":0.8,"h":0.02},{"t":"LT2","x":0.1,"y":0.8,"h":0.02}]}'
        for said, error, want in (('{"pages":[%s],"more":0}' % words, None, None), ('{"error":"locked"}', DataError, 'password'),
                                  ('{"error":"language"}', ToolkitError, 'Settings'), ('{"pages":[%s],"more":2}' % words, DataError, 'more than 20'),
                                  ('', ToolkitError, "didn't answer")):
            with self.subTest(said=said), mock.patch.object(ocr.sys, 'platform', 'win32'), mock.patch.object(ocr, '_pypdf', lambda path: []), \
                    mock.patch.object(ocr.windows, 'powershell', return_value=subprocess.CompletedProcess([], 0, said, '')) as ps:
                if error:
                    with self.assertRaisesRegex(error, want):
                        ocr.read(self.PDF)
                else:
                    self.assertIn(['LT2  240 W'], ocr.read(self.PDF))
                self.assertTrue(ps.call_args.kwargs['TL_FILE'].endswith('.pdf'))

    def test_the_command_shows_what_it_read_and_saves_nothing(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, 'r.pdf')
            with open(path, 'wb') as f:
                f.write(self.PDF)
            out = io.StringIO()
            with mock.patch.object(ocr, 'read', lambda data, name: [ROWS.splitlines()]), contextlib.redirect_stdout(out), mock.patch.dict(os.environ, TRAININGLOAD_ROOT=tmp):
                tl.main(['lab', 'read', path, '--no-open'])
            self.assertIn("tl lab add --sport bike --date 2026-03-14", out.getvalue())
            self.assertIn('Anaerobic threshold', out.getvalue())
            self.assertEqual([n for n in os.listdir(tmp) if n.startswith('lab')], [])

    @unittest.skipUnless(chrome.CHROME and (sys.platform in ('darwin', 'win32') or shutil.which('tesseract') and shutil.which('pdftoppm')),
                         "needs this system's text recognition, and Chrome to draw the report")
    def test_a_real_picture_and_a_real_pdf(self):
        with tempfile.TemporaryDirectory(prefix='trainingload-test-') as tmp:
            page = os.path.join(tmp, 'r.html')
            with open(page, 'w', encoding='utf-8') as f:
                f.write('<meta charset=utf-8><body style="font:20px Helvetica;background:#fff;color:#000">' + ''.join(
                    '<div style="display:flex">' + ''.join(f'<span style="width:280px">{c.replace("<", "&lt;")}</span>' for c in ln.split('   ')) + '</div>' for ln in RUN.splitlines()))
            for name, arg in (('r.png', '--screenshot'), ('r.pdf', '--print-to-pdf')):
                subprocess.run([chrome.CHROME, '--headless=new', '--disable-gpu', '--no-sandbox', f'--user-data-dir={tmp}/profile', '--window-size=1200,700', f'{arg}={tmp}/{name}', pathlib.Path(page).as_uri()],
                               capture_output=True, timeout=60, check=False)
                with open(os.path.join(tmp, name), 'rb') as f:
                    data = f.read()
                got = op_report.read([(data, name)])
                self.assertEqual((got['sport'], got['run']['values']), ('run', parse(RUN, 'run')['values']), f'{name}: {ocr.read(data, name)}')


class Upload(Served):
    def test_the_page_sends_it_and_gets_the_results_only(self):
        ask = lambda **q: json.loads(self.req('POST', '/api/lab/read', q)[1])
        with mock.patch.object(ocr, 'read', lambda data, name: [(ROWS + '\nPatient: Sam Example').splitlines()]):
            r = ask(files=[dict(name='r.pdf', data=base64.b64encode(b'%PDF' + b'x' * 200_000).decode())])   # bigger than other requests may be
        self.assertEqual((r['ok'], r['result']['sport'], r['result']['bike']['values']['lt2']), (True, 'bike', '240'))
        self.assertNotIn('Sam Example', json.dumps(r))
        self.assertEqual([ask(files=[])['ok'], ask(files=[dict(name='x', data='%')])['ok'], ask(files=[dict(name='x', data='aGk=')])['ok']], [False] * 3)
        self.assertFalse(os.path.exists(self.t.paths.lab_tests_file))
        self.assertEqual(self.changes, [])
        self.assertEqual(self.req('POST', '/api/lab/read', {}, token=False)[0], 403)


class Page(chrome.Page):
    SETUP = LabPage.SETUP.replace("return {json:async()=>({ok:true,result:{op,", """if(op==='lab/read'){sent[sent.length-1][1]=b.files.length; return {json:async()=>({ok:true,result:{sport:SPORT,
        bike:{values:{date:'2026-03-14',lt2:'240',zones:'150 200 235 270'},lines:{lt2:'Anaerobic threshold 240 W'},notes:['Check the date.']},run:{values:{vo2max:'52'},lines:{},notes:[]}}})}}
        return {json:async()=>({ok:true,result:{op,""") + """
        Blob.prototype.arrayBuffer=async()=>new Uint8Array([120]).buffer;   // at once: the browser's clock here is simulated, a real read isn't
        const give=async()=>{b('+ From a report').click(); const dt=new DataTransfer(); dt.items.add(new File(['x'],'a.jpg')); dt.items.add(new File(['y'],'b.jpg'));
          const f=dlg.querySelector('[type=file]'); f.files=dt.files; f.dispatchEvent(new Event('change',{bubbles:true})); await wait(80)}; """

    def test_what_was_read_fills_in_the_form_to_check_before_anything_is_saved(self):
        got = self.run_js("const SPORT='bike';" + self.SETUP + """await give(); const f=dlg.querySelector('form').elements, out=[f.lt2.value,f.zones.value,f.vo2max.value,dlg.textContent,sent.length];
            dlg.querySelector('form').requestSubmit(); await wait(50); return [...out,sent]""", live=True)
        self.assertEqual(got[:3], ['240', '150 200 235 270', ''])
        self.assertIn('Anaerobic threshold 240 W', got[3])
        self.assertIn('Check the date.', got[3])
        self.assertEqual((got[4], got[5][0]), (1, ['lab/read', 2]))
        self.assertEqual((got[5][1][0], got[5][1][1]['sport'], got[5][1][1]['apply']), ('lab.add', 'bike', False))

    def test_it_asks_which_sport_when_the_report_doesnt_say(self):
        got = self.run_js("const SPORT=null;" + self.SETUP + "await give(); b('Running',dlg).click(); return [dlg.querySelector('[name=vo2max]').value, $('#tl-dlg-title').textContent]", live=True)
        self.assertEqual(got, ['52', 'Add a running lab test'])


for _name in [n for n in dir(chrome.Page) if n.startswith('test_')]:   # its own tests run in its own module
    setattr(Page, _name, None)
del LabPage

if __name__ == '__main__':
    unittest.main()
