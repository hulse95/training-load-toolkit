"""Thresholds a break, or a month of little training, puts in doubt (domain/threshold_breaks.py, ADR 0099). Every figure is made up."""
import unittest
from datetime import date, timedelta
from unittest import mock

from tests import test_dashboard_in_chrome as chrome
from tests.helpers import CONFIG, TempRoot, activity, bundle
from tests.test_threshold_hints import effort, series
from trainingload.analysis import compute, runs
from trainingload.athlete import config, data_reviews
from trainingload.cli import analyse
from trainingload.domain import actions, threshold_breaks as B
from trainingload.ingestion import service
from trainingload.ops import checks, commands, thresholds
from trainingload.store import master

BACK = date(2027, 3, 1)
OFF = (date(2027, 2, 8), date(2027, 2, 28))   # three weeks


def day(n):
    return BACK + timedelta(days=n)


def riding(first=-120, off=OFF, last=6, tss=60):
    """{date: load}: every other day, but for the break."""
    return {day(n): tss for n in range(first, last + 1, 2) if not off or not off[0] <= day(n) <= off[1]}


def points(tss, drop=0.0, swing=0.0):
    """200 W at 135 bpm; `drop` less from BACK on; swinging by `swing` from one ride to the next before."""
    return [dict(date=d, v=200 * (1 - drop if d >= BACK else 1 + swing * (-1) ** i), hr=135, indoor=False) for i, d in enumerate(sorted(tss))]


def find(tss=None, pts=None, gaps=(OFF,), measured=None, efforts=(), temporary=None, given=None, as_of=None, **values):
    tss = riding() if tss is None else tss
    x = dict(tss=tss, scored=list(tss), gaps=list(gaps), efforts=list(efforts), points=points(tss) if pts is None else pts)
    return B.find(series(start=day(-40), **values), dict(bike=x), dict(ftp_w=measured or day(-40)), temporary or {}, given or {}, 50, as_of or day(6))


class Find(unittest.TestCase):
    def test_a_break_puts_it_in_doubt_until_it_is_measured_again(self):
        got = find()
        self.assertEqual([(x['field'], x['kind'], x['since'], len(x['dates']), x['value_then']) for x in got], [('ftp_w', 'off', '2027-03-01', 4, None)])
        self.assertEqual(find(measured=BACK), [])
        self.assertEqual(len(find(measured=day(-10))), 1)              # a value written down while away is no test since
        self.assertEqual(find(riding(off=(day(-10), day(-1))), gaps=[(day(-10), day(-1))]), [])         # ten days
        self.assertEqual(find(gaps=[(day(-20), day(6))]), [])          # still away
        self.assertEqual(find(riding(first=-40, tss=5)), [])           # hardly rode before: nothing to lose
        self.assertEqual(find(as_of=day(100), tss=riding(last=100)), [])

    def test_a_hard_ride_near_it_confirms_it(self):
        self.assertEqual(find(efforts=[effort('power', 246, 166, day=day(3))]), [])        # held at it, the heart rate under threshold
        self.assertEqual(len(find(efforts=[effort('power', 246, 166, day=day(-30))])), 1)  # before the break
        self.assertEqual(len(find(efforts=[effort('power', 225, 172, day=day(3))])), 1)    # not near it

    def test_a_clear_drop_gives_half_of_it_as_a_temporary_value(self):
        x = find(pts=points(riding(), drop=0.12))[0]
        self.assertEqual((x['check']['pct'], x['check']['clear'], x['value_then']), (-12.0, True, 235))   # 6% under 250
        self.assertEqual(find(pts=points(riding(), drop=0.4))[0]['value_then'], 225)       # never more than 10%
        self.assertIsNone(find(pts=points(riding(), drop=0.04))[0]['value_then'])
        self.assertIsNone(find(pts=points(riding(), drop=0.12), temporary=dict(ftp_w=BACK))[0]['value_then'])   # one is in use
        self.assertIsNone(find(pts=points(riding(), drop=0.12), given=dict(ftp_w=day(4)))[0]['value_then'])     # a hard ride says it better

    def test_a_drop_within_the_athletes_own_swings_is_none(self):
        tss = {day(n): 60 for n in range(-160, 7) if not OFF[0] <= day(n) <= OFF[1]}
        pts = points(tss, drop=0.12)
        for i, p in enumerate(pts):
            if p['date'] < BACK:
                p['v'] *= 1 + 0.18 * (-1) ** (i // 4)   # weeks well above and below
        c = find(tss, pts)[0]['check']
        self.assertGreater(c['swing_pct'], 12)
        self.assertFalse(c['clear'])

    def test_swings_of_long_ago_dont_count(self):
        pts = points(riding(first=-1100), drop=0.12)
        for i, p in enumerate(pts):
            if p['date'] < day(-800):
                p['v'] *= 1 + 0.3 * (-1) ** (i // 4)
        self.assertEqual(find(pts=pts)[0]['check']['swing_pct'], 5)

    def test_other_heart_rates_and_indoors_arent_compared(self):
        for change in (dict(hr=150), dict(indoor=True)):
            pts = [dict(p, **change) if p['date'] >= BACK else p for p in points(riding(), drop=0.12)]
            self.assertIsNone(find(pts=pts)[0]['check'])

    def test_a_month_at_half_the_load(self):
        less = {d: v if d < day(-28) else 20 for d, v in riding(off=None).items()}
        got = find(less, gaps=())
        self.assertEqual([(x['kind'], x['value_then']) for x in got], [('less', None)])
        self.assertEqual(got[0]['id'], find(less, gaps=(), as_of=day(5))[0]['id'])   # the same note from day to day
        drop = [dict(p, v=170) if p['date'] >= day(-6) else p for p in points(less)]   # weaker by the end of it, not at its start
        x = find(less, drop, gaps=())[0]
        self.assertEqual((x['value_then'], x['value_from']), (231, '2027-03-03'))
        self.assertEqual(find(riding(off=None), gaps=()), [])
        self.assertEqual(find(less, gaps=(), measured=day(-5)), [])

    def test_what_it_says(self):
        a = actions.doubt_actions(find(pts=points(riding(), drop=0.12)))[0]
        self.assertEqual((a['kind'], a['label'], a['values']), ('threshold', 'Temporary FTP: 235 W?', dict(ftp_w='235')))
        self.assertIn('21 days without cycling, up to 28 Feb. 4 rides since then are scored with it.', a['why'])
        self.assertEqual(a['record'], 'tl thresholds set --ftp-w 235 --from 2027-03-01 --temporary')
        b = actions.doubt_actions(find())[0]
        self.assertEqual((b['kind'], b['label'], b['status']), ('in_doubt', 'FTP 250 W: not confirmed', 'soon'))
        self.assertEqual(actions.doubt_actions(find(), {b['id']}), [])
        self.assertEqual(len(actions.doubt_actions(find(pts=points(riding(), drop=0.12)), {b['id']})), 1)   # a value is a new question


class Recording(unittest.TestCase):
    """The rides back, a temporary value and the test after it, through the real analysis."""
    def setUp(self):
        cfg = dict(CONFIG, thresholds={**CONFIG['thresholds'], 'history': [{'from': '2027-01-20', 'ftp_w': 250}]})
        self.t = TempRoot(cfg).__enter__()
        self.addCleanup(self.t.__exit__, None, None, None)
        self.p = self.t.paths
        acts = [activity(f'garmin:{i}', f'{d} 08:00:00', sport='ride', hours=1.2, np_w=180, avg_hr=135) for i, d in enumerate(sorted(riding()))]
        service.ingest(self.p, self.t.write('a.json', bundle(acts)))
        clock = mock.patch('trainingload.platform.clock.today', lambda *a, **k: day(6))
        clock.start()
        self.addCleanup(clock.stop)

    def doubt(self):
        analyse.run_analysis(self.p, day(6))
        return runs.latest(self.p).metrics['thresholds']['in_doubt']

    def set(self, start, w, apply=False, **more):
        return commands.call(self.p, 'thresholds.set', {'from': str(start), 'ftp_w': w, 'apply': apply, **more}, today=day(6))

    def test_a_test_is_offered_from_the_first_day_back(self):
        self.assertNotIn('date_back', self.set(day(6), 240))   # no analysis yet
        self.assertEqual([x['since'] for x in self.doubt()], ['2027-03-01'])
        r = self.set(day(6), 240)
        self.assertEqual(r['date_back'], {'from': '2027-03-01', 'sessions': 3, 'sport': 'bike'})
        self.assertIn('--from 2027-03-01', thresholds.date_back_text(r))
        self.assertNotIn('date_back', self.set(day(6), 260))   # fitter than before it: that wasn't so on the first day back
        self.assertNotIn('date_back', self.set(BACK, 240))
        r = self.set(BACK, 240, apply=True)
        self.assertEqual(self.doubt(), [])
        rows = {x['start'][:10]: float(x['tss']) for x in runs.latest(self.p).rows('activities')}
        self.assertGreater(rows['2027-03-01'], rows['2027-01-30'])   # rides before the break keep the old value

    def test_a_temporary_value_is_used_but_is_no_test(self):
        self.doubt()
        self.assertIn('Temporary, until a test.', self.set(BACK, 238, temporary=True, apply=True)['summary'])
        self.assertEqual(config.raw(self.p)['thresholds']['history'][-1], {'from': '2027-03-01', 'ftp_w': 238, 'temporary': ['ftp_w']})
        x = self.doubt()[0]
        self.assertEqual((x['value'], x['temporary']), (238, True))
        self.assertEqual(runs.latest(self.p).metrics['measured']['ftp_w']['date'], '2027-01-20')   # so the test stays due
        self.assertEqual(self.set(day(6), 245)['date_back']['from'], '2027-03-01')   # it was a guess: either way
        self.set(BACK, 245, apply=True)
        self.assertEqual(config.raw(self.p)['thresholds']['history'][-1], {'from': '2027-03-01', 'ftp_w': 245})
        self.assertEqual(self.doubt(), [])

    def test_a_bad_mark_in_the_config_is_said(self):
        for bad in ('ftp_w', ['lthr'], [1]):
            _, _, _, problems = config.prepare_threshold(self.p, '2027-03-01', {'ftp_w': 240})
            self.assertEqual(problems, [])
            cfg = dict(CONFIG, thresholds={**CONFIG['thresholds'], 'history': [{'from': '2027-03-01', 'ftp_w': 240, 'temporary': bad}]})
            self.assertTrue(any('temporary' in p for p in config.problems_of(cfg)), bad)

    def test_the_note_can_be_put_away(self):
        self.doubt()
        checks.review(self.p, ['threshold:bike:back:2027-03-01'], apply=True)
        self.assertIn('threshold:bike:back:2027-03-01', data_reviews.read(self.p))

    def test_an_easy_ride_in_the_heat_or_a_hard_one_isnt_compared(self):
        m, _ = master.merge(master.Master(), bundle([activity('garmin:1', '2027-03-01 08:00:00', np_w=180, avg_hr=135),
                                                     activity('garmin:2', '2027-03-02 08:00:00', np_w=180, avg_hr=135, avg_temp_c=30),
                                                     activity('garmin:3', '2027-03-03 08:00:00', np_w=240, avg_hr=168)]), 'e1', '2027-03-04T08:00:00Z')
        rows = compute.analyse(m, config.load(self.p), day(6)).rows
        self.assertEqual([p['date'] for _, p in compute.heart_points(rows, {}, dict(bike=170, run=170))], [BACK])


class Page(chrome.Page):
    def test_the_card_the_mark_and_dating_a_test_back(self):
        rows = find(pts=points(riding(), drop=0.12))

        def change(d):
            d['actions'] = actions.doubt_actions(rows)
            a = d['recent'][0]
            d['thresholds']['in_doubt'] = [dict(rows[0], sport=a['group'], since=a['start'][:10], dates=[a['start'][:10]])]
        got = self.run_js("""const sent=[], dlg=$('#tl-dlg'), wait=ms=>new Promise(r=>setTimeout(r,ms));
            window.fetch=async(u,o)=>{const q=JSON.parse(o.body); sent.push(q); return {json:async()=>({ok:true,result:{op:'thresholds.set',summary:'s',changes:[],warnings:[],written:[],follow_up:[],applied:false,preview:'p',
              ...(q.from>'2027-03-01'?{date_back:{from:'2027-03-01',sessions:3,sport:'bike'}}:{})}})}};
            const b=(t,e)=>[...e.querySelectorAll('button')].find(x=>x.textContent.startsWith(t)); const text=$('#acts').textContent;
            b('Preview the change',$('#acts')).click(); await wait(80); dlg.close();
            menu('Record a threshold'); dlg.querySelector('[name=ftp_w]').value='240'; dlg.querySelector('[name=from]').value='2027-03-07'; b('Preview',dlg).click(); await wait(80);
            const said=dlg.textContent; b('Use it from',dlg).click(); await wait(80);
            return [text+said,sent,$$('#sec-activities td').filter(x=>x.textContent.includes('not confirmed')).length]""", change=change, live=True)
        self.assertIsInstance(got, list, got)
        text, sent, marked = got
        self.assertIn('Temporary FTP: 235 W?', text)
        self.assertIn('Your FTP of 250 W has not been tested', text)
        self.assertIn('3 rides since your break are still scored with the value before it.', text)
        self.assertEqual([(q['from'], q.get('temporary')) for q in sent], [('2027-03-01', True), ('2027-03-07', None), ('2027-03-01', None)])
        self.assertEqual(marked, 1)


for _name in [n for n in dir(chrome.Page) if n.startswith('test_')]:   # its own tests run in its own module
    setattr(Page, _name, None)

if __name__ == '__main__':
    unittest.main()
