"""A hard run or ride that says a threshold has moved (domain/threshold_hints.py, ADR 0098). Every figure is made up."""
import unittest
from datetime import date, timedelta

from tests import test_dashboard_in_chrome as chrome
from tests.helpers import CONFIG, TempRoot, activity, bundle
from trainingload.analysis import compute
from trainingload.athlete import data_reviews
from trainingload.domain import actions, threshold_hints as H, thresholds as thr
from trainingload.ops import checks
from trainingload.platform.errors import DataError
from trainingload.store import master

DAY = date(2027, 2, 10)
SET = dict(ftp_w=250, lthr=168, run_lthr=172, run_threshold_pace=250.0)   # 4:10 /km: 4 m/s


def channels(n=2400, **values):
    return dict(time_s=list(range(n)), **{k: v if isinstance(v, list) else [v] * n for k, v in values.items()})


def series(basis='config', start=date(2027, 1, 1), **values):
    vals = dict(SET, **values)
    return {f: thr.Series(f, **{'config_hist' if basis == 'config' else basis: [thr.Entry(start, vals[f], basis)] if vals.get(f) else []}) for f in thr.FIELDS}


def effort(kind='pace', held=4.0, hr=172, s=1200, even=1.0, day=DAY, **a):
    sport = 'run' if kind == 'pace' else 'bike'
    return dict(date=day, sport=sport, a=dict(dict(uid='garmin:1', sport='run' if sport == 'run' else 'ride', distance_m=10000, elev_gain_m=20), **a),
                found={kind: {str(s): [held, hr, even]}})


def hints(*efforts, s=None, as_of=DAY + timedelta(days=1)):
    return [(h['field'], h['value'], h['higher']) for r in H.find(s or series(), list(efforts), as_of) for h in r['hints']]


class Measure(unittest.TestCase):
    def test_the_best_stretch_and_its_heart_rate(self):
        got = H.measure(channels(3000, speed_mps=[3.0] * 900 + [4.0] * 1200 + [3.0] * 900, hr_bpm=[140] * 900 + [170] * 1200 + [150] * 900))
        self.assertEqual(got['pace']['1200'], [4.0, 170.0, 1.0])
        self.assertEqual((got['pace']['1800'][0], '3600' in got['pace'], 'power' in got), (3.667, False, False))

    def test_a_stretch_doesnt_reach_across_a_pause(self):
        ch = channels(1200, power_w=300, hr_bpm=165)
        ch['time_s'] = [t if t < 600 else t + 300 for t in ch['time_s']]   # two tens of minutes with a stop between
        self.assertLess(H.measure(ch)['power']['1200'][0], 240)

    def test_repeats_arent_even_and_a_missing_heart_rate_is_none(self):
        got = H.measure(channels(2400, speed_mps=([4.5] * 180 + [2.5] * 120) * 8))
        self.assertLess(got['pace']['1200'][2], H.EVEN)
        self.assertIsNone(got['pace']['1200'][1])

    def test_downhill_is_slower_than_it_looks_and_a_ride_has_no_pace(self):
        down = H.measure(channels(speed_mps=4.0, altitude_m=[300 - 0.08 * i for i in range(2400)]))   # 2% down
        self.assertLess(down['pace']['1200'][0], 3.8)
        self.assertEqual(list(H.measure(channels(speed_mps=9.0, power_w=200))), ['power'])
        for ch in ({}, channels(600, speed_mps=4.0), channels(hr_bpm=150), channels(speed_mps=0)):
            self.assertIsNone(H.measure(ch))


class Find(unittest.TestCase):
    def test_a_faster_run_and_a_stronger_ride(self):
        self.assertEqual(hints(effort(held=4.35)), [('run_threshold_pace', 242, True)])         # 95% of 20 minutes
        self.assertEqual(hints(effort(held=4.2, s=3600)), [('run_threshold_pace', 238, True)])  # all of an hour
        self.assertEqual(hints(effort('power', 280, 165)), [('ftp_w', 266, True)])
        self.assertEqual(hints(effort('power', 280, 165, _calibrated=0.9)), [])                 # on the trusted meter's scale: 252 W

    def test_training_as_usual_says_nothing(self):
        for e in (effort(held=4.0, hr=172), effort(held=3.95, hr=174), effort(held=3.3, hr=140), effort(held=4.23, hr=172), effort(held=3.6, hr=165), effort('power', 250, 168)):
            self.assertEqual(hints(e), [])

    def test_what_was_measured_wrongly_says_nothing(self):
        for e in (effort(held=4.5, hr=130), effort(held=4.5, hr=None), effort(held=5.2, hr=172), effort(held=4.35, hr=200),
                  effort(held=4.35, sport='treadmill_run'), effort(held=4.35, elev_gain_m=400), effort(held=4.35, sport='trail_run')):
            self.assertEqual(hints(e), [])

    def test_slower_only_at_threshold_heart_rate_and_when_nothing_shows_more(self):
        slow = effort(held=3.7, hr=174)
        self.assertEqual(hints(slow), [('run_threshold_pace', 270, False)])
        for other in (effort(held=3.7, hr=170), effort(held=3.7, hr=174, even=0.5), effort(held=3.7, hr=174, avg_temp_c=30)):
            self.assertEqual(hints(other), [])
        self.assertEqual(hints(slow, effort(held=4.0, hr=171, day=DAY - timedelta(days=3))), [])

    def test_a_higher_threshold_heart_rate_never_a_lower_one(self):
        self.assertEqual(hints(effort(held=4.0, hr=177, s=1800)), [('run_lthr', 177, True)])
        self.assertEqual(hints(effort('power', 250, 173, 1800)), [('lthr', 173, True)])
        for e in (effort(held=4.0, hr=177), effort(held=4.0, hr=173, s=1800), effort(held=3.9, hr=165, s=1800), effort(held=4.0, hr=177, s=1800, avg_temp_c=30)):
            self.assertEqual(hints(e), [])
        self.assertNotIn('run_lthr', [h[0] for h in hints(effort(held=3.2, hr=180, s=1800))])   # an easy pace: the sensor, or a fever

    def test_only_what_came_after_the_value_in_force_and_lately(self):
        fast = effort(held=4.35)
        self.assertEqual(hints(fast, s=series(start=DAY)), [])                     # recorded from that very run
        self.assertEqual(len(hints(fast, s=series(start=DAY - timedelta(days=1)))), 1)
        self.assertEqual(hints(fast, as_of=DAY + timedelta(days=43)), [])
        self.assertEqual(hints(fast, s=series('estimate')), [])                    # an estimate follows hard efforts by itself
        self.assertEqual(hints(fast, s=series(run_threshold_pace=None)), [])

    def test_one_session_is_one_suggestion(self):
        e = effort(held=4.3, hr=176, s=1800)
        got = H.find(series(), [e], DAY)
        self.assertEqual([(r['id'], [h['field'] for h in r['hints']]) for r in got], [('threshold:run:2027-02-10', ['run_threshold_pace', 'run_lthr'])])
        a = actions.hint_actions(got)[0]
        self.assertEqual((a['values'], a['label']), (dict(run_threshold_pace='4:00', run_lthr='176'), 'New threshold pace: 4:00 /km?'))
        self.assertIn('You held 3:53 /km for 30 minutes at 176 bpm', a['why'])
        self.assertEqual(a['record'], 'tl thresholds set --run-threshold-pace 4:00 --run-lthr 176 --from 2027-02-10')
        self.assertEqual(actions.hint_actions(got, {a['id']}), [])
        self.assertIn('comes from your device', actions.hint_actions(H.find(series('source'), [e], DAY))[0]['why'])


class Analysis(unittest.TestCase):
    def setUp(self):
        root = TempRoot(CONFIG).__enter__()
        self.addCleanup(root.__exit__, None, None, None)
        self.paths = root.paths

    CFG = dict(CONFIG, thresholds={'lthr': 168, 'resting_hr': 50, 'ftp_override_w': None, 'history': [{'from': '2027-01-01', 'run_lthr': 172, 'run_threshold_pace': '4:10'}]})

    def test_it_is_in_the_metrics_and_changes_no_score(self):
        a = activity('garmin:1', '2027-02-10 08:00:00', sport='run', hours=0.7, distance_m=10000)
        m, _ = master.merge(master.Master(), bundle([a]), 'e1', '2027-02-11T08:00:00Z')
        found = {'garmin:1': dict(hard=dict(v=1, pace={'1200': [4.35, 172, 1.0]}))}
        with_, without = (compute.analyse(m, self.CFG, DAY, s) for s in (found, None))
        self.assertEqual([s['id'] for s in with_.metrics['thresholds']['suggested']], ['threshold:run:2027-02-10'])
        self.assertEqual(without.metrics['thresholds']['suggested'], [])
        self.assertEqual([r['tss'] for r in with_.rows], [r['tss'] for r in without.rows])

    def test_not_now_is_remembered_and_only_for_a_suggestion_there_is(self):
        from unittest import mock
        run = mock.Mock(metrics=dict(thresholds=dict(suggested=[dict(id='threshold:run:2027-02-10')])))
        with mock.patch.object(checks.runs, 'latest', lambda p: run), mock.patch.object(checks, 'open_findings', lambda *a, **k: dict(findings=[])):
            r = checks.review(self.paths, ['threshold:run:2027-02-10'], apply=True)
            self.assertIn('the threshold note as seen', r['summary'])
            self.assertIn('threshold:run:2027-02-10', data_reviews.read(self.paths))
            with self.assertRaises(DataError):   # turned down already
                checks.review(self.paths, ['threshold:run:2027-02-10'])


class Page(chrome.Page):
    def test_the_suggestion_is_previewed_or_turned_down(self):
        one = actions.hint_actions(H.find(series(), [effort(held=4.35)], DAY))
        js = """const sent=[], dlg=$('#tl-dlg'), wait=ms=>new Promise(r=>setTimeout(r,ms));
            window.fetch=async(u,o)=>{sent.push([u.split('/api/')[1],JSON.parse(o.body)]); return {json:async()=>({ok:true,result:{op:'x',summary:'s',changes:[],warnings:[],written:[],follow_up:[],applied:false,preview:'p'}})}};
            const b=t=>$$('#acts button').find(x=>x.textContent===t); const text=$('#acts').textContent;
            b('Preview the change').click(); await wait(80); dlg.close(); b('Not now').click(); await wait(80); return [text,sent]"""
        text, sent = self.run_js(js, change=lambda d: d.update(actions=one), live=True)
        self.assertIn('Suggested', text)
        self.assertIn('New threshold pace: 4:02 /km?', text)
        self.assertEqual([s[0] for s in sent], ['thresholds.set', 'checks.review'])
        self.assertEqual((sent[0][1]['run_threshold_pace'], sent[0][1]['from'], sent[0][1].get('apply')), ('4:02', '2027-02-10', False))
        self.assertEqual(sent[1][1]['ids'], ['threshold:run:2027-02-10'])
        self.assertEqual(self.run_js("return $$('#acts button').length", change=lambda d: d.update(actions=one)), 0)   # a saved page can't write


for _name in [n for n in dir(chrome.Page) if n.startswith('test_')]:   # its own tests run in its own module
    setattr(Page, _name, None)

if __name__ == '__main__':
    unittest.main()
