"""Lab tests (ADR 0096): kept, previewed and undone like any change, private, and used only when the athlete says so."""
import json, tempfile, unittest, zipfile
from datetime import date

from tests import test_dashboard_in_chrome as chrome
from tests.helpers import CONFIG, TempRoot
from trainingload.analysis import compute
from trainingload.assist import catalogue
from trainingload.athlete import lab_tests
from trainingload.cli import tl
from trainingload.ingestion import backup
from trainingload.ops import commands, export, lab_tests as op_lab, undo
from trainingload.platform import changelog
from trainingload.platform.errors import DataError

RIDE = dict(date='2026-03-14', sport='bike', lab='Hill Street Lab', vo2max='52.5', max_hr=191, lt1=190, lt1_hr=146, lt2='240', lt2_hr=169, zones='150, 200,235 270')
RUN = dict(date='2026-03-15', sport='run', lt1='5:20', lt2='4:35', lt2_hr=174, zones=['6:00', '5:20', '4:50', '4:30', '4:00'])


class LabTests(unittest.TestCase):
    def setUp(self):
        self.t = TempRoot(CONFIG).__enter__()
        self.addCleanup(self.t.__exit__, None, None, None)
        self.p = self.t.paths

    def call(self, op, apply=True, **q):
        r = commands.call(self.p, 'lab.' + op, dict(q, apply=apply), today=date(2026, 4, 1))
        return r['changes'][0]['after'] if r['changes'] else None

    def test_a_test_is_previewed_added_changed_and_removed(self):
        shown = self.call('add', apply=False, **RIDE)
        self.assertEqual(lab_tests.read(self.p), ([], []))
        self.assertEqual(self.call('add', **RIDE), shown)
        self.assertEqual((shown['zones'], shown['lt1'], shown['notes']), ('150 200 235 270', '190', ''))
        run = self.call('add', **RUN)
        self.assertEqual([e['id'] for e in lab_tests.read(self.p)[0]], [run['id'], shown['id']])   # newest first
        after = self.call('edit', id=shown['id'], vo2max='54', lab='')
        self.assertEqual((after['id'], after['vo2max'], after['lab'], after['lt2']), (shown['id'], '54', '', '240'))
        self.assertIsNone(self.call('edit', id=shown['id'], vo2max='54'))
        self.call('remove', id=run['id'])
        self.assertEqual(lab_tests.read(self.p), ([after], []))

    def test_what_is_wrong_is_said_and_nothing_written(self):
        for q in (dict(RIDE, date='2026-02-31'), dict(RIDE, date='2126-01-01'), dict(RIDE, sport='swim'), dict(date='2026-03-14', sport='bike', lab='X'), dict(RIDE, vo2max='nan'),
                  dict(RIDE, vo2max='520'), dict(RIDE, lt1='4:30'), dict(RIDE, lt1=250), dict(RIDE, lt2_hr=140), dict(RIDE, max_hr=160), dict(RIDE, zones='150 200 190 270'),
                  dict(RIDE, zones='150 200'), dict(RIDE, zones='150 200 x 235 270'), dict(RUN, lt2='5:30'), dict(RUN, lt2='275'), dict(RUN, zones=['4:00', '4:30', '4:50', '5:20'])):
            with self.assertRaises(DataError, msg=q):
                self.call('add', **q)
        self.assertEqual(lab_tests.read(self.p), ([], []))

    def test_a_file_edited_by_hand_loses_nothing(self):
        with open(self.p.lab_tests_file, 'w', encoding='utf-8') as f:
            f.write('id,date,sport,vo2max\n,2026-03-14,bike,52\n,,,\n,someday,bike,50\n')
        got, problems = lab_tests.read(self.p)
        self.assertEqual(([e['vo2max'] for e in got], len(problems)), (['52'], 1))
        with self.assertRaises(DataError):
            self.call('add', **RIDE)

    def test_its_values_are_accepted_as_thresholds_and_zones(self):
        self.assertEqual(op_lab.uses(self.call('add', **RIDE)), ['tl thresholds set --from 2026-03-14 --ftp-w 240 --lthr 169', 'tl zones set bike power --tops 150,200,235,270'])
        uses = op_lab.uses(self.call('add', **dict(RUN, threshold='4:40', zones_hr='140 155 165 176')))
        self.assertEqual(uses, ['tl thresholds set --from 2026-03-15 --run-threshold-pace 4:40 --run-lthr 174', 'tl zones set run pace --tops 6:00,5:20,4:50,4:30,4:00',
                                'tl zones set run hr --tops 140,155,165,176'])
        for line in uses:
            tl.parser().parse_args(line.split()[1:])   # a command tl knows

    def test_undo_the_log_and_assistants_never_say_a_result(self):
        self.call('add', **RIDE)
        self.call('remove', id=lab_tests.read(self.p)[0][0]['id'])
        self.assertNotRegex(json.dumps(undo.undo(self.p)), 'Hill Street|52.5')
        self.assertTrue(undo.undo(self.p, apply=True)['applied'])
        self.assertEqual(lab_tests.read(self.p)[0][0]['vo2max'], '52.5')
        self.assertNotRegex(json.dumps(changelog.read(self.p)), 'Hill Street|52.5')
        self.assertEqual([t.name for t in catalogue.TOOLS if 'lab' in t.name.split('_')], [])

    def test_it_is_in_a_backup_and_a_full_export_but_not_in_one_to_share(self):
        self.call('add', **RIDE)
        self.assertIn(self.p.lab_tests_file, [f for f, _ in backup.own_files(self.p)])
        for tables_only in (False, True):
            out = tempfile.TemporaryDirectory(prefix='trainingload-test-')
            self.addCleanup(out.cleanup)
            with zipfile.ZipFile(export.export(self.p, out.name, tables_only=tables_only)['path']) as z:
                self.assertEqual(any(b'Hill Street' in z.read(n) for n in z.namelist()), not tables_only)

    def test_the_watchs_vo2max_is_a_point_each_time_it_changes(self):
        snap = lambda day, **v: dict(observed_at=f'{day}T12:00:00Z', pulled_at=f'{day}T12:00:00Z', vendor=v)
        got = compute.vo2max_series([snap('2026-03-09', vo2max_cycling=51), snap('2026-03-01', vo2max_cycling=50, vo2max_running=48), snap('2026-03-05', vo2max_cycling=50),
                                     dict(observed_at='2026-03-06T00:00:00Z', vendor=None), snap('2026-04-09', vo2max_cycling=60)], date(2026, 3, 31))
        self.assertEqual(got, {'bike': [['2026-03-01', 50], ['2026-03-09', 51]], 'run': [['2026-03-01', 48]]})


class Page(chrome.Page):
    SETUP = """const sent=[]; window.fetch=async(u,o)=>{const op=u.slice(5), b=JSON.parse(o.body); if(/^(lab|zones|thresholds)/.test(op)) sent.push([op,b]);
          return {json:async()=>({ok:true,result:{op,summary:'S',changes:op.startsWith('lab')?[{before:null,after:b}]:[],warnings:[],applied:false,written:[],follow_up:[],preview:'x'}})}};
        const dlg=$('#tl-dlg'), b=(t,x=$('#sec-lab'))=>[...x.querySelectorAll('button')].find(y=>y.textContent===t); $('#tab-progress').click(); """

    @staticmethod
    def filled(d):
        blank = dict.fromkeys(lab_tests.COLUMNS, '')
        d['lab_tests'] = dict(problems=0, list=[
            dict(blank, id='lab-2', date='2026-03-20', sport='run', vo2max='50', lt2='4:35', lt2_hr='174', zones='6:00 5:20 4:50 4:30'),
            dict(blank, id='lab-1', date='2026-01-20', sport='run', vo2max='48', threshold='4:50', lt2='4:45')])
        d['vo2max'] = {'bike': [['2026-02-01', 51], ['2026-03-01', 52]]}

    def test_a_test_is_shown_and_put_to_use_through_the_usual_previews(self):
        got = self.run_js(self.SETUP + """const text=$('#lab-list').textContent, marks=[$$('#lab-chart circle').length, $('#lab-legend').textContent];
            b('Use as thresholds').click(); const th=[...dlg.querySelectorAll('form input')].map(x=>x.value); dlg.querySelector('form').requestSubmit(); await wait(50); dlg.close();
            b('Use its pace zones').click(); await wait(50); return {text,marks,th,sent}""", self.filled, live=True)
        self.assertIn('4:35/km', got['text'])
        self.assertGreaterEqual(got['marks'][0], 2)
        self.assertIn('your watch’s estimate', got['marks'][1])
        self.assertEqual(got['th'], ['2026-03-20', '4:35', '174'])
        self.assertEqual(got['sent'], [['thresholds.set', {'from': '2026-03-20', 'run_threshold_pace': '4:35', 'run_lthr': '174', 'apply': False}],
                                       ['zones.set', {'sport': 'run', 'by': 'pace', 'method': 'own', 'tops': ['6:00', '5:20', '4:50', '4:30'], 'apply': False}]])

    def test_the_form_sends_the_sport_and_shows_what_it_would_keep(self):
        got = self.run_js(self.SETUP + """b('+ Cycling test').click(); const f=dlg.querySelector('form').elements; f.date.value='2026-03-14'; f.vo2max.value='52'; f.zones.value='150 200 235 270';
            dlg.querySelector('form').requestSubmit(); await wait(50); return [sent[0][0], sent[0][1].sport, dlg.querySelector('.tl-out').textContent]""", live=True)
        self.assertEqual(got[:2], ['lab.add', 'bike'])
        self.assertIn('Its zones end at: 150 W, 200 W, 235 W, 270 W', got[2])

    def test_a_saved_copy_has_no_buttons_and_nothing_means_no_tile(self):
        self.assertEqual(self.run_js("$('#tab-progress').click(); return [$('#sec-lab').hidden, $$('#sec-lab button').length]", self.filled), [False, 0])
        self.assertTrue(self.run_js("$('#tab-progress').click(); return $('#sec-lab').hidden", lambda d: d.update(vo2max={})))


for _name in [n for n in dir(chrome.Page) if n.startswith('test_')]:   # its own tests run in its own module
    setattr(Page, _name, None)

if __name__ == '__main__':
    unittest.main()
