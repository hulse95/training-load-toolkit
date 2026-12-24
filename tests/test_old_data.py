"""Old data reviewed on the page (ADR 0077): rides scored on an FTP the source had wrong, what a change does to fitness,
leaving a session out, and the Data review page over the whole history."""
import unittest
from datetime import date, timedelta

from tests import test_dashboard_in_chrome as chrome
from tests.helpers import CONFIG, TempRoot, activity, bundle
from trainingload.analysis import runs
from trainingload.athlete import activity_corrections as fixes, data_reviews
from trainingload.cli import analyse
from trainingload.dashboard import review
from trainingload.domain import checks, load
from trainingload.ingestion import service
from trainingload.ops import commands
from trainingload.platform.errors import DataError
from trainingload.web import server

AS_OF, FIRST = date(2026, 6, 30), date(2026, 1, 1)
# your FTP as the source had it before it went wrong: one you set yourself wins over the source's score sooner (ADR 0052)
TH = dict(ftp_w=250, ftp_date='2025-12-01')


def ride(n, ftp, np=200, hours=1.0, **kw):
    """The nth day's ride, as a source with that FTP scores it."""
    i_f = np / ftp
    return activity(f'garmin:{n}', f'{FIRST + timedelta(days=n)} 07:00:00', hours=hours, np_w=np, avg_hr=140,
                    intensity_factor=round(i_f, 3), vendor_tss=round(hours * i_f ** 2 * 100, 1), **kw)


def rows(*acts, method='power', group='bike'):
    return [dict(date=date.fromisoformat(a['start_local'][:10]), type=a['sport'], group=group, hours=a['duration_s'] / 3600, km=25,
                 tss=a['vendor_tss'], method=method, hr=140, np=a['np_w'], if_=a['intensity_factor'], a=a) for a in acts]


class SourceFtp(unittest.TestCase):
    def find(self, acts, ours=250, known=True, **kw):
        return checks.source_ftp(rows(*acts, **kw), lambda day: {'ftp_w': ours}, lambda day: known)

    def test_a_stretch_on_a_wrong_ftp_is_one_finding(self):
        good = [ride(n, 250) for n in (*range(0, 10), *range(20, 30))]
        got = self.find(good + [ride(n, 200) for n in (11, 13, 15)])
        self.assertEqual([(f['id'], f['uids'], f['date']) for f in got],
                         [('source_ftp:garmin:11:3', ['garmin:11', 'garmin:13', 'garmin:15'], '2026-01-16')])
        self.assertIn('about 200 W, when yours was about 250 W: 300 TSS in all, about 192 on yours', got[0]['message'])
        self.assertEqual(len(self.find(good + [ride(n, 200) for n in (11, 13)] + [ride(n, 200) for n in (60, 61)])), 2)

    def test_only_when_the_rides_around_it_disagree_as_well(self):
        self.assertEqual(self.find([ride(n, 200) for n in range(20)]), [])                      # our estimate may be the wrong one
        self.assertEqual(self.find([ride(n, 250) for n in range(4)] + [ride(5, 200)]), [])       # too few to tell
        self.assertEqual(self.find([ride(n, 250) for n in range(9)] + [ride(9, 230)]), [])       # near enough
        self.assertEqual(self.find([ride(n, 250) for n in range(9)] + [ride(9, 200, hours=0.2)]), [])   # changes nothing much
        good = [ride(n, 250) for n in range(9)] + [ride(9, 200)]
        self.assertEqual(len(self.find(good)), 1)
        self.assertEqual(self.find(good, known=False), [])            # ours only back-filled
        self.assertEqual(self.find(good, method='np'), [])            # set aside already
        self.assertEqual(self.find(good, group='run'), [])

    def test_not_raised_twice_for_the_load_it_leads_to(self):
        long = [ride(n, 250) for n in range(9)] + [ride(9, 195, np=215, hours=3.0)]
        got = checks.find(rows(*long), lambda day: {'ftp_w': 250})
        self.assertEqual([f['check'] for f in got], ['source_ftp'])
        self.assertIn('intensity', [f['check'] for f in checks.find(rows(*long), lambda day: {'ftp_w': 250}, lambda day: False)])


class PartialPower(unittest.TestCase):
    def test_a_load_that_stands_for_part_of_the_ride(self):
        th = lambda day: dict(ftp_w=250, resting_hr=50, lthr=165)
        whole, part = ride(1, 250, hours=6.0), dict(ride(2, 250, hours=6.0), vendor_tss=128.0)
        f, = checks.partial_power(rows(whole, part), th)
        self.assertEqual((f['id'], f['date']), ('partial:garmin:2', '2026-01-03'))
        self.assertIn('128 TSS stands for about 2.0 of its 6.0 h', f['message'])
        self.assertRegex(f['message'], r'heart rate over all of it suggests about \d+')
        self.assertNotIn('heart rate', checks.partial_power(rows(part), lambda day: {})[0]['message'])
        self.assertEqual(checks.partial_power(rows(part, method='hr'), th), [])
        self.assertEqual(checks.partial_power(rows(dict(part, duration_s=3000, moving_s=3000, vendor_tss=20.0)), th), [])   # short
        self.assertIn('partial', [x['check'] for x in checks.find(rows(part), th)])


class Effect(unittest.TestCase):
    def test_the_day_it_changes_most_and_today(self):
        days = {FIRST + timedelta(days=n): 50.0 for n in range(60)}
        e = load.effect(days, {FIRST + timedelta(days=9): 100.0})
        self.assertEqual((e['day'], e['tss']), ('2026-01-10', 100))
        self.assertAlmostEqual(e['after'] - e['before'], 100 * load.K_CTL, delta=0.11)
        self.assertGreater(e['now_after'], e['now_before'])
        self.assertIsNone(load.effect(days, {}))

    def test_the_ftp_in_force(self):
        h = [['2026-01-01', 240, 'config'], ['2026-03-01', 250, 'config']]
        self.assertEqual([load.ftp_on(h, d) for d in ('2025-12-31', '2026-02-28', '2026-03-01')], [None, 240, 250])


class Changes(unittest.TestCase):
    def setUp(self):
        self.t = TempRoot(CONFIG).__enter__()
        self.addCleanup(self.t.__exit__, None, None, None)
        self.p = self.t.paths
        acts = [ride(n, 250) for n in range(0, 40, 2)] + [ride(n, 200, hours=2.0) for n in (41, 43)]
        acts += [activity('garmin:900', '2026-01-02 09:00:00', sport='hike', hours=6.0, avg_hr=None)]
        service.ingest(self.p, self.t.write('garmin.json', bundle(acts, thresholds=TH)))
        twin = dict(ride(43, 200, hours=2.0), uid='strava:9', source='strava', source_id='9')
        service.ingest(self.p, self.t.write('strava.json', bundle([twin], source='strava')))
        analyse.run_analysis(self.p, AS_OF)

    def rows(self):
        return {r['uid']: r for r in runs.latest(self.p).rows('activities')}

    def ctl(self, day):
        return next(float(r['ctl_fitness']) for r in runs.latest(self.p).rows('daily') if r['date'] == day)

    def do(self, op, apply=True, **q):
        return commands.OPS[op](self.p, q, apply, AS_OF)

    def test_rescored_on_your_ftp_as_the_preview_said_and_taken_back(self):
        f = next(r for r in runs.latest(self.p).rows('checks') if r['check'] == 'source_ftp')
        uids = f['uids'].split()
        self.assertEqual(len(uids), 2)
        seen = self.do('activities.rescore', apply=False, activities=uids)
        self.assertEqual(fixes.read(self.p), ([], []))      # a preview writes nothing
        self.assertEqual([(c['before'], c['after']) for c in seen['changes']], [(200, 128), (200, 128)])
        self.do('activities.rescore', activities=uids)
        analyse.run_analysis(self.p, AS_OF)
        for u in uids:
            self.assertEqual((float(self.rows()[u]['tss']), self.rows()[u]['tss_method']), (128.0, 'np'))
        self.assertAlmostEqual(self.ctl(seen['effect']['day']), seen['effect']['after'], delta=0.06)
        self.assertNotIn('source_ftp', [r['check'] for r in runs.latest(self.p).rows('checks')])
        self.assertEqual(self.do('activities.rescore', activities=uids)['changes'], [])   # already
        self.do('activities.uncorrect', activity=uids[0])
        analyse.run_analysis(self.p, AS_OF)
        self.assertEqual(float(self.rows()[uids[0]]['tss']), 200.0)

    def test_a_correction_kept_beside_the_rescoring(self):
        self.do('activities.correct', activity='garmin:41', name='Windy')
        self.do('activities.rescore', activities=['garmin:41'])
        c = fixes.read(self.p)[0][0]
        self.assertEqual((c['name'], fixes.tss_text(c)), ('Windy', 'ftp'))
        r = self.do('activities.correct', activity='garmin:41', tss=90)     # a number replaces it
        self.assertEqual(fixes.tss_text(fixes.read(self.p)[0][0]), '90')
        self.assertEqual(r['effect']['tss'], -110)

    def test_what_cannot_be_rescored_is_refused_whole(self):
        for bad in (['garmin:41', 'garmin:none'], []):
            with self.assertRaises(DataError):
                self.do('activities.rescore', activities=bad)
        self.assertEqual(fixes.read(self.p)[0], [])

    def test_left_out_with_every_recording_and_brought_back(self):
        u = next(u for u, r in self.rows().items() if '2026-02-13' in r['start'])
        seen = self.do('activities.leave_out', apply=False, activity=u)
        self.assertEqual(server.READS['info/left-out'](self.p, AS_OF), dict(left_out=[]))
        self.assertEqual(seen['effect']['tss'], -200)
        self.do('activities.leave_out', activity=u, note='borrowed bike')
        analyse.run_analysis(self.p, AS_OF)
        self.assertEqual([r for r in self.rows().values() if '2026-02-13' in r['start']], [])   # nor the other source's copy
        left = server.READS['info/left-out'](self.p, AS_OF)['left_out']
        self.assertEqual((len(left), sorted(left[0]['uids'])), (1, ['garmin:43', 'strava:9']))
        self.assertIn('borrowed bike', left[0]['reason'])
        self.do('activities.bring_back', activities=left[0]['uids'])
        analyse.run_analysis(self.p, AS_OF)
        self.assertIn(u, self.rows())
        with self.assertRaises(DataError):
            self.do('activities.bring_back', activities=left[0]['uids'])

    def test_the_page_gets_the_whole_history_weighed_and_what_is_fine(self):
        run = runs.latest(self.p)
        as_of = AS_OF + timedelta(days=60)      # so that it is older than 90 days
        got = review.gather(self.p, run.folder, as_of, [])
        self.assertEqual((got['findings'], got['older']), ([], len(got['old'])))
        weights = [f['impact'] for f in got['old']]
        self.assertEqual(weights, sorted(weights, reverse=True))
        self.assertGreater(len(set(weights)), 1)
        f = next(f for f in got['old'] if f['check'] == 'source_ftp')
        self.assertEqual((f['impact'], f['effect']['tss']), (144, -144))
        self.assertTrue(f['names'][0].startswith('2026-02-11'))
        self.do('checks.review', ids=[f['id']], note='ok')
        got = review.gather(self.p, run.folder, as_of, [])
        self.assertEqual([(x['id'], x['note']) for x in got['fine']], [(f['id'], 'ok')])
        self.do('checks.reopen', ids=[f['id']])
        self.assertEqual(data_reviews.read(self.p), {})


class Page(chrome.Page):
    """The page in a browser."""
    @staticmethod
    def old(d):
        a = [x for x in d['recent'] if x['uid']][:4]
        def one(i, check, impact, uids, **kw):
            return dict(id=i, check=check, date='2020-01-01', uids=uids, names=['N'] * len(uids), message=f'about {i}', impact=impact, **kw)
        a[3]['type'] = 'snowshoe'
        guess = [one(f'guess:{n}', 'guess', n, [a[0]['uid']]) for n in range(7)]
        d['review'] = dict(findings=[], corrections=[], manual=[], problems=[], older=9, reviewed=1, more=0, fine=[dict(id='speed:z', message='a ferry', note='')],
                           old=[*guess, one('guess:big', 'guess', 500, [a[3]['uid']]), one('speed:1', 'speed', 5, [a[1]['uid']]),
                                one('source_ftp:1', 'source_ftp', 9, [a[1]['uid'], a[2]['uid']],
                                    effect=dict(day='2020-01-01', before=130.3, after=109.5, now_before=54.9, now_after=54.8, tss=-900))])

    def test_grouped_with_a_group_fine_in_one_go(self):
        got = self.run_js("""$('#tab-data').click(); const g=$$('.rv-group'), b=(x,t)=>[...x.querySelectorAll('button')].find(y=>y.textContent===t);
            const out={heads:g.map(x=>x.querySelector('.act-head').textContent), effect:txt('.rv-effect'), tab:txt('#tab-data'),
              shown:[...g[3].querySelectorAll('.rv-find')].filter(x=>!x.hidden).length};
            b(g[3],'Show all 7').click(); out.all=[...g[3].querySelectorAll('.rv-find')].filter(x=>!x.hidden).length;
            b(g[3],'All 7 are fine').click(); button('Preview').click(); await wait(50); out.ids=__sent.at(-1).ids;
            $('#tl-dlg').close(); b(g[0],'Score all 2 on my FTP').click(); await wait(50); out.rescore=__sent.at(-1);
            $('#tl-dlg').close(); b(g[1],'Leave it out').click(); await wait(50); out.leave=__sent.at(-1).activity;
            const d=g[0].querySelector('details'); d.open=true; await wait(100); out.own=d.querySelectorAll('.rv-own').length; return out""", self.old, live=True)
        self.assertEqual(got['heads'][0][:23], '!Scored on a wrong FTP1'.replace('!', got['heads'][0][0]))
        self.assertIn('Scored by a guess: snowshoe', got['heads'][2])     # by sport, the one that counts most first
        self.assertIn('Scored by a guess', got['heads'][3])
        self.assertIn('130 → 110', got['effect'])
        self.assertEqual((got['shown'], got['all'], got['tab']), (5, 7, 'Data & tools'))     # old ones aren't counted on the tab
        self.assertEqual(sorted(got['ids']), [f'guess:{n}' for n in range(7)])
        self.assertEqual((len(got['rescore']['activities']), got['rescore']['apply'], got['own']), (2, False, 2))
        self.assertIsInstance(got['leave'], str)

    def test_a_group_shown_whole_stays_so_after_a_change(self):
        got = self.run_js("""const shown=()=>[...$$('.rv-group')[3].querySelectorAll('.rv-find')].filter(x=>!x.hidden).length, again=sessionStorage.getItem('was'); if(again) return [$('#tabs [aria-selected=true]').dataset.tab, shown()];
            sessionStorage.setItem('was','1'); $('#tab-data').click(); const b=[...$$('.rv-group')[3].querySelectorAll('button')]; b.find(x=>x.textContent==='Show all 7').click();
            window.fetch=async(u,o)=>({json:async()=>({ok:true,result:{op:'x',summary:'S',warnings:[],changes:[{}],applied:!!JSON.parse(o.body).apply,preview:'k'}})});
            $$('.rv-group')[3].querySelectorAll('.rv-find button')[2].click(); await wait(30); button('Preview').click(); await wait(50); button('Apply').click(); await wait(100000)""", self.old, live=True)
        self.assertEqual(got, ['data', 7])

    def test_read_only_in_the_file_and_no_wider_than_a_phone(self):
        got = self.run_js("""$('#tab-data').click(); $$('.rv-find details').forEach(d=>d.open=true); await wait(100);
            return [$$('#review-findings .review-acts button').length, txt('#review-findings').includes('tl activities rescore'), document.documentElement.scrollWidth<=innerWidth]""",
                          self.old, width=390)
        self.assertEqual(got, [0, True, True])


# the browser page's own tests run in their own module
for _name in [n for n in dir(chrome.Page) if n.startswith('test_')]:
    setattr(Page, _name, None)


if __name__ == '__main__':
    unittest.main()
