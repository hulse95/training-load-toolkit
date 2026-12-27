"""How the zones are set: methods, own limits, and what changing them does (ADR 0095)."""
import os, unittest
from datetime import date
from unittest import mock

from tests import test_dashboard_in_chrome as chrome
from tests.helpers import CONFIG, TempRoot
from tests.test_zones import pull, ride
from trainingload.analysis import runs
from trainingload.athlete import config, config_checks
from trainingload.cli import analyse
from trainingload.dashboard import plan_files
from trainingload.domain import intervals, zone_methods as zm, zones
from trainingload.ingestion import service
from trainingload.ops import commands, planned_targets, zones as op_zones
from trainingload.plan import library, revise, workout
from trainingload.platform import files
from trainingload.platform.errors import DataError

TODAY = date(2026, 2, 1)
TH = {'ftp_w': 250, 'lthr': 165, 'run_lthr': 170, 'resting_hr': 50, 'run_threshold_pace': 250}


class Methods(unittest.TestCase):
    def table(self, sport, channel, **choice):
        return next(z for z in zm.tables({sport: {channel: choice}} if choice else {}, TH) if (z['sport'], z['channel']) == (sport, channel))

    def test_nothing_chosen_is_the_standard(self):
        self.assertEqual(zm.limits({}, TH), {})
        self.assertEqual(self.table('bike', 'power')['tops'], [138, 188, 225, 262, 300])
        for ch in zones.BOUNDS:
            self.assertEqual(zones.with_tops(zm.standard(ch)), zones.BOUNDS[ch])

    def test_the_methods_in_the_athletes_units(self):
        self.assertEqual(self.table('run', 'hr', method='friel_run')['tops'], [144, 153, 162, 170, 180])
        self.assertEqual(self.table('run', 'hr', method='max_hr', max_hr=190)['tops'], [114, 133, 152, 171, None])
        self.assertEqual(self.table('bike', 'hr', method='hr_reserve', max_hr=190)['tops'], [134, 148, 162, 176, None])
        self.assertEqual(self.table('run', 'speed', method='friel')['tops'], [321, 284, 263, 248, 225])

    def test_own_limits_are_kept_as_shares_and_checked(self):
        self.assertEqual(zm.own('power', 250, [150, 200, 230, 260, 300]), [0.6, 0.8, 0.92, 1.04, 1.2])
        self.assertIsNone(zm.own('hr', 165, [120, 140, 155, 168])[4])
        self.assertGreater(zm.own('power', 250, [150, 200, 230, 260])[4], 1.04)   # power always has a zone 6
        for ch, anchor, bad in (('power', 250, [150, 140, 230, 260, 300]), ('speed', 250, [280, 300, 260, 250, 230]), ('power', 250, [150]), ('hr', 165, [20, 30, 40, 50])):
            with self.assertRaises(ValueError):
                zm.own(ch, anchor, bad)

    def test_five_zones_leave_the_sixth_empty(self):
        tops = zm.tops({'run': {'hr': {'method': 'max_hr', 'max_hr': 190}}}, 'run', 'hr', 170, 50)
        got = zones.minutes_done({'188': 600, '140': 600}, 170, 'hr', tops)
        self.assertEqual((got['z5'], got['z6'], got['z3']), (10, 0, 10))
        limits = zm.limits({'bike': {'hr': {'method': 'coggan'}}}, TH)
        sprints = [('repeat', 5, [(1, 'z6', ''), (3, 'z1', '')]), ('repeat', 3, [(5, 'z4', ''), (3, 'z1', '')])]
        got = intervals.efforts('bike', sprints, 'hr', limits)
        self.assertTrue(got and all(e['lo'] < 2 for e in got))   # never a zone the method doesn't have

    def test_planned_steps_are_read_and_written_by_them(self):
        th = dict(TH, zone_limits=zm.limits({'bike': {'power': {'method': 'own', 'tops': [0.6, 0.8, 0.98, 1.1, 1.3]}}}, TH))
        steps = [(20, (0.9, 0.96), '')]
        self.assertEqual(library.finish('bike', dict(steps=steps), TH)['zones'], {'z4': 20})
        self.assertEqual(library.finish('bike', dict(steps=steps), th)['zones'], {'z3': 20})
        self.assertIn('150-200 W', library.render('bike', [(20, 'z2', '')], th))
        self.assertEqual(library.planned_tss('bike', steps), library.finish('bike', dict(steps=steps), th)['planned_tss'])

    def test_the_config_is_checked(self):
        self.assertEqual(config_checks.ZONE_CHANNELS, zm.CHANNELS)
        self.assertEqual(config_checks.ZONE_METHODS, {ch: {k: 'of' in v for k, v in m.items()} for ch, m in zm.METHODS.items()})
        found = lambda z: [p for p in config_checks.validate({**config.DEFAULTS, **CONFIG, 'zones': z}) if p.startswith('zones')]
        self.assertEqual(found({'run': {'hr': {'method': 'max_hr', 'max_hr': 190}}, 'bike': {'power': {'method': 'own', 'tops': [.5, .7, .9, 1, 1.2]}}}), [])
        for bad in ({'row': {}}, {'bike': {'speed': {}}}, {'run': {'hr': {'method': 'max_hr'}}}, {'run': {'hr': {'method': ['x']}}}, [1],
                    {'bike': {'power': {'method': 'own', 'tops': [1, .7, .9, 1, 1.2]}}}, {'bike': {'power': {'method': 'own', 'tops': [None] * 5}}}, {'bike': 3}):
            self.assertEqual(len(found(bad)), 1, bad)


class Setting(unittest.TestCase):
    def setUp(self):
        cfg = dict(CONFIG, thresholds={**CONFIG['thresholds'], 'history': [{'from': '2026-01-01', 'ftp_w': 250}]})
        self.t = TempRoot(cfg).__enter__()
        self.addCleanup(self.t.__exit__, None, None, None)
        self.p = self.t.paths
        service.ingest(self.p, self.t.write('a.json', pull({1: ride()})))
        clock = mock.patch('trainingload.platform.clock.today', lambda *a, **k: TODAY)
        clock.start()
        self.addCleanup(clock.stop)
        self.first = self.analysed()

    def analysed(self):
        return runs.Run(analyse.run_analysis(self.p, TODAY)[0])

    def set(self, apply=False, **q):
        return commands.call(self.p, 'zones.set', dict(q, apply=apply), today=TODAY)

    OWN = dict(sport='bike', by='power', method='own', tops=['140', '190', '246', '265', '305'])   # the 244 W work becomes zone 3

    def test_the_preview_is_what_the_analysis_then_does_and_no_tss_changes(self):
        before = files.read_text(self.p.config_file)
        r = self.set(**self.OWN)
        self.assertEqual((files.read_text(self.p.config_file), r['applied'], r['written']), (before, False, []))
        self.assertEqual(r['time']['sessions'], 1)
        self.assertAlmostEqual(r['time']['before']['z4'], 40, delta=1)
        self.set(apply=True, **self.OWN)
        after = self.analysed()
        row = after.rows('zones')[0]
        for z in zones.ZONES:
            self.assertAlmostEqual(float(row[f'{z}_min']), r['time']['after'][z], delta=1)
        self.assertGreater(r['time']['after']['z3'], 38)
        self.assertEqual([x['tss'] for x in after.rows('activities')], [x['tss'] for x in self.first.rows('activities')])
        self.assertEqual(after.metrics['thresholds']['zone_limits']['bike']['power'][2], 0.984)

    def test_back_to_the_standard_leaves_nothing_behind(self):
        before = config.raw(self.p)
        self.set(apply=True, **self.OWN)
        self.assertEqual(self.set(apply=True, sport='bike', by='power', method='standard')['zones']['rows'][2]['after'], [188, 225])
        self.assertEqual(config.raw(self.p), before)
        self.assertIn('Nothing to change', self.set(sport='bike', by='power', method='standard')['summary'])

    def test_what_cannot_be_right_is_refused(self):
        for q in (dict(sport='bike', by='pace', method='standard'), dict(sport='bike', by='power', method='friel'), dict(sport='run', by='hr', method='max_hr'),
                  dict(sport='run', by='hr', method='max_hr', max_hr=120), dict(self.OWN, tops=['140', 'x', '1', '2', '3']), dict(self.OWN, tops=[]),
                  dict(sport='run', by='pace', method='friel')):   # no threshold pace yet
            with self.assertRaises(DataError, msg=q):
                self.set(**q)

    def planned(self, *texts, **meta):
        """A plan with an easy hour a day from 30 January (TODAY is 1 February) and these texts; the path of its sessions."""
        folder = os.path.join(self.p.plans, '2026_01_26 mine')
        os.makedirs(folder)
        files.write_json(os.path.join(folder, 'plan.json'), dict(start='2026-01-26', sport='bike', **meta))
        files.write_text(os.path.join(folder, 'plan_schedule.csv'), 'date\n')
        path = os.path.join(folder, 'sessions.csv')
        files.write_csv(path, ['week', 'day', 'date', 'sport', 'session', 'hours', 'planned_tss', 'structure', 'steps'],
                        [['1', day[-2:], day, 'bike', 'Easy', '1', '50', text, workout.encode([(60, 'z2', '')])]
                         for day, text in zip(('2026-01-30', '2026-02-03', '2026-02-04', '2026-02-05'), texts)])
        return path

    @staticmethod
    def easy(ftp_w):
        return library.render('bike', [(60, 'z2', '')], dict(ftp_w=ftp_w))

    def texts(self, path):
        return [x['structure'] for x in files.read_csv(path)]

    def test_planned_targets_follow_and_undo_brings_them_back(self):
        old = self.easy(250)
        path = self.planned(old, old, 'As I feel')
        was = files.read_text(path)
        q = dict(self.OWN, tops=['150', '200', '230', '265', '305'])
        r = self.set(**q)
        self.assertEqual((r['planned'], files.read_text(path)), (1, was))
        self.set(apply=True, **q)
        self.assertEqual(self.texts(path), [old, '1h 150-200 W', 'As I feel'])   # not the past, not their own words
        commands.call(self.p, 'changes.undo', {'apply': True}, today=TODAY)
        self.assertEqual(files.read_text(path), was)
        self.assertNotIn('zones', config.raw(self.p))

    def ftp(self, start, w, apply=False):
        return commands.call(self.p, 'thresholds.set', {'from': start, 'ftp_w': w, 'apply': apply}, today=TODAY)

    def test_planned_targets_follow_a_threshold_too(self):
        old = self.easy(250)
        path = self.planned(old, old, 'As I feel')
        was = files.read_text(path)
        r = self.ftp('2026-01-31', 200)
        self.assertEqual((r['planned'], files.read_text(path)), (1, was))
        self.assertIn('1 planned session from today has new targets.', r['warnings'])
        self.assertIn(path, self.ftp('2026-01-31', 200, apply=True)['written'])
        self.assertEqual(self.texts(path), [old, self.easy(200), 'As I feel'])
        self.assertNotEqual(self.easy(200), old)
        commands.call(self.p, 'changes.undo', {'apply': True}, today=TODAY)
        self.assertEqual(files.read_text(path), was)

    def test_if_the_setting_cant_be_saved_the_targets_stay_too(self):
        path = self.planned(self.easy(250), self.easy(250))
        was, cfg = files.read_text(path), files.read_text(self.p.config_file)
        for change in (lambda: self.ftp('2026-01-31', 200, apply=True), lambda: self.set(apply=True, **dict(self.OWN, tops=['150', '200', '230', '265', '305']))):
            with mock.patch.object(config, 'write_raw', side_effect=OSError('disk full')), self.assertRaises(OSError):
                change()
            self.assertEqual((files.read_text(path), files.read_text(self.p.config_file)), (was, cfg))

    def test_a_threshold_not_in_force_today_changes_no_target(self):
        self.planned(self.easy(250), self.easy(250))
        self.assertEqual([self.ftp(d, 200)['planned'] for d in ('2026-02-03', '2025-11-01')], [0, 0])   # dated ahead; before the one that counts

    def test_a_plans_own_working_threshold_counts_first(self):
        path = self.planned(self.easy(230), self.easy(230), working=dict(ftp_w=230))
        self.assertEqual(self.ftp('2026-01-31', 200, apply=True)['planned'], 0)
        self.assertEqual(self.texts(path), [self.easy(230)] * 2)

    def test_a_text_from_an_earlier_threshold_is_brought_up_to_date(self):
        path = self.planned(self.easy(250), self.easy(250))
        cfg = config.raw(self.p)
        cfg['thresholds']['history'].append({'from': '2026-01-20', 'ftp_w': 240})   # recorded before texts followed
        config.write_raw(self.p, cfg)
        self.analysed()
        self.assertEqual(self.ftp('2026-01-31', 200, apply=True)['planned'], 1)
        self.assertEqual(self.texts(path)[1], self.easy(200))

    def test_a_run_written_slow_to_fast_reads_fast_first_and_still_follows(self):
        old = '1h 5:33-4:55/km (easy) · 3x(5m 4:20-4:10/km / 2m slower than 5:33/km)'
        self.assertEqual(zones.fast_first(old), '1h 4:55-5:33/km (easy) · 3x(5m 4:10-4:20/km / 2m slower than 5:33/km)')
        self.assertEqual(zones.fast_first(zones.fast_first(old)), zones.fast_first(old))
        self.assertEqual(zones.fast_first('9:50–10:20 /km at 18:30-17:00, 140-190 W'), '9:50–10:20 /km at 18:30-17:00, 140-190 W')
        steps = [(60, 'z2', '')]
        before, after = (library.render('run', steps, dict(run_threshold_pace=p)) for p in (270, 250))
        fast, slow = before.removeprefix('1h ').removesuffix('/km').split('-')
        self.assertLess(fast, slow)
        path = self.planned(before, f'1h {slow}-{fast}/km')   # as a plan made earlier holds it
        rows = files.read_csv(path)
        files.write_csv(path, list(rows[0]), [[{**r, 'sport': 'run'}[c] for c in rows[0]] for r in rows])
        got = planned_targets.renew(self.p, [dict(run_threshold_pace=270)], dict(run_threshold_pace=250), date.fromisoformat('2026-02-02'))
        self.assertEqual((got['texts'], [r[-2] for r in got['files'][path][1]][1]), (1, after))
        same = planned_targets.renew(self.p, [dict(run_threshold_pace=270)], dict(run_threshold_pace=270), date.fromisoformat('2026-02-02'))
        self.assertEqual(same['texts'], 0)
        shown = plan_files.plan_sessions(os.path.dirname(path), {}, '2026-01-30')
        self.assertEqual([s['structure'] for d in ('2026-01-30', '2026-02-03') for s in shown[d]], [before, before])   # the calendar
        row = dict(rows[1], week='1', slot='1')
        self.assertEqual(revise.normalise(row, date(2026, 1, 26), {}, None)['structure'], before)   # and tl plan

    def test_the_list_has_the_zones_and_the_methods(self):
        got = op_zones.listing(self.p)
        bike = next(z for z in got['zones'] if z['channel'] == 'power')
        self.assertEqual(op_zones.shown('power', bike['rows'][1]['limits']), '138-188 W')
        self.assertEqual(op_zones.shown('speed', [330, 280]), '4:40-5:30/km')
        self.assertEqual(op_zones.shown('hr', None), 'not used')
        self.assertIn('own', [m['id'] for m in got['methods']['hr']])


class Page(chrome.Page):
    SETUP = """const sent=[]; window.fetch=async(u,o)=>{const b=JSON.parse(o.body); if(u.includes('zones.set')) sent.push(b);
          return {json:async()=>({ok:true,result:{op:'zones.set',summary:'Set the zones',changes:[{}],warnings:[],applied:false,written:[],follow_up:[],preview:'x',
            zones:{channel:'hr',rows:[{zone:'z1',before:[null,140],after:[null,114]},{zone:'z6',before:[180,null],after:null}]},time:{days:90,sessions:3,before:{z1:60,z6:5},after:{z1:30,z6:0}}}})}};
        const dlg=$('#tl-dlg'), vis=()=>[...dlg.querySelectorAll('form label')].filter(x=>!x.hidden).map(x=>x.querySelector('input,select').name); """

    @staticmethod
    def zones(d):
        d['zones'] = {a['uid']: ['power', 20, 30, 5, 30, 8, 7] for a in d['recent'] if a['group'] == 'bike'}
        d['zone_tables'] = [dict(sport='run', channel='hr', method='standard', max_hr=None, anchor=170, tops=[138, 151, 158, 168, 180], name='Friel for cycling'),
                            dict(sport='run', channel='speed', method='standard', max_hr=None, anchor=250, tops=[321, 284, 263, 245, 227], name='Standard')]

    def test_the_form_asks_only_what_the_method_needs_and_shows_both(self):
        got = self.run_js(self.SETUP + """const cards=$('#zn-sets').textContent; $('#zn-sets button').click(); const a=vis(), m=dlg.querySelector('select');
            const pick=(v)=>{m.value=v; m.dispatchEvent(new Event('change',{bubbles:true}))}; pick('own'); const b=vis(); pick('max_hr'); const c=vis();
            dlg.querySelector('[name=max_hr]').value='190'; dlg.querySelector('form').requestSubmit(); await wait(60);
            return {cards,a,b,c,sent,out:dlg.querySelector('.tl-out').textContent}""", self.zones, live=True)
        self.assertIn('Running by pace', got['cards'])
        self.assertIn('slower than 5:21/km', got['cards'])
        self.assertEqual((got['a'], got['c']), (['method'], ['method', 'max_hr']))
        self.assertEqual(got['b'], ['method', 'top1', 'top2', 'top3', 'top4', 'top5'])
        self.assertEqual(got['sent'], [{'sport': 'run', 'by': 'hr', 'method': 'max_hr', 'max_hr': '190', 'apply': False}])
        self.assertIn('not used', got['out'])
        self.assertIn('no session’s TSS does', got['out'])

    def test_a_saved_copy_shows_them_without_a_button(self):
        got = self.run_js(self.SETUP + "return [$('#zn-sets').textContent, $$('#zn-sets button').length]", self.zones)
        self.assertIn('under 138 bpm', got[0])
        self.assertEqual(got[1], 0)


for _name in [n for n in dir(chrome.Page) if n.startswith('test_')]:   # its own tests run in its own module
    setattr(Page, _name, None)

if __name__ == '__main__':
    unittest.main()
