"""Running paces in the unit chosen: text written per km, and the pace fields of forms (what is saved stays per km)."""
import os, unittest

from tests import test_dashboard_in_chrome as chrome
from tests.test_threshold_hints import DAY, H, actions, effort, series
from trainingload.dashboard import build
from trainingload.platform import files

FAKE = """const sent=[], dlg=$('#tl-dlg'), wait=ms=>new Promise(r=>setTimeout(r,ms));
    window.fetch=async(u,o)=>{sent.push([u.split('/api/')[1],JSON.parse(o.body)]); return {json:async()=>({ok:true,result:{op:'x',summary:'pace 4:00/km.',changes:[],warnings:['from 5:00-4:30/km'],written:[],follow_up:[],applied:false,preview:'p'}})}};
    const b=(t,e)=>[...e.querySelectorAll('button')].find(x=>x.textContent.trim().startsWith(t));
    b('All imperial',$('#units')).click();
    """


class Page(chrome.Page):
    def test_text_written_per_km_and_per_100_m(self):
        src = files.read_text(os.path.join(os.path.dirname(build.__file__), 'page', 'js', 'helpers.js'))
        src = src[src.index('const fmtN'):src.index('const el = ')]   # the page keeps these to itself
        js = src + """const T=['1h 5:10-4:45/km (easy)','4x(8m 4:00-3:50/km / 2m slower than 5:33/km)','held 4:02 /km, 240 W, at 18:30','1:40/100m'], P=['4:02','6:29/mi','4:20/km','5:50 5:15 4:45','',undefined];
            units={...METRIC}; const km=[T.map(U.text),P.map(U.paceIn)]; units={...IMPERIAL};
            const back=[]; for(let s=120;s<=1200;s++) if(U.paceIn(U.paceOut(mmss(s)))!==mmss(s)) back.push(s);
            return [km,T.map(U.text),P.map(U.paceIn),back]"""
        got = self.run_js(js)
        self.assertIsInstance(got, list, got)
        km, text, typed, lost = got
        self.assertEqual(km[0], ['1h 5:10-4:45/km (easy)', '4x(8m 4:00-3:50/km / 2m slower than 5:33/km)', 'held 4:02 /km, 240 W, at 18:30', '1:40/100m'])
        self.assertEqual(km[1][:4], ['4:02', '4:02', '4:20', '5:50 5:15 4:45'])
        self.assertEqual(text, ['1h 8:19-7:39/mi (easy)', '4x(8m 6:26-6:10/mi / 2m slower than 8:56/mi)', 'held 6:29 /mi, 240 W, at 18:30', '1:31/100yd'])
        self.assertEqual((typed[1:3], typed[4:]), (['4:02', '4:20'], ['', '']))
        self.assertEqual(lost, [])   # every pace comes back as it was

    def test_a_suggested_pace_and_the_form_for_it(self):
        one = actions.hint_actions(H.find(series(), [effort(held=4.35)], DAY))
        text, form, value, sent, said = self.run_js(FAKE + """const text=$('#acts').textContent;
            b('Preview the change',$('#acts')).click(); await wait(80); const i=dlg.querySelector('[name=run_threshold_pace]');
            return [text,dlg.textContent,i.value,sent,dlg.querySelector('.tl-out').textContent]""", change=lambda d: d.update(actions=one), live=True)
        self.assertIn('New threshold pace: 6:29 /mi?', text)
        self.assertNotIn('/km', text)
        self.assertIn('--run-threshold-pace 4:02', text)
        self.assertIn('(this command takes min:sec per km)', text)
        self.assertEqual((value, 'Run threshold pace, min:sec /mi' in form, '/km' in form), ('6:29', True, False))
        self.assertEqual([q['run_threshold_pace'] for op, q in sent if op == 'thresholds.set'], ['4:02'], sent)
        self.assertIn('pace 6:26/mi.', said)
        self.assertIn('from 8:03-7:15/mi', said)

    def test_the_lab_and_zones_forms_save_per_km(self):
        def change(d):
            d['zones'] = {a['uid']: ['power', 20, 30, 5, 30, 8, 7] for a in d['recent'] if a['group'] == 'bike'}
            d['zone_tables'] = [dict(sport='run', channel='speed', method='own', name='Own limits', anchor=260, max_hr=None, tops=[350, 315, 285, 260, 240])]
            d['zone_methods'] = dict(d.get('zone_methods') or {}, speed=[['own', 'My own limits', '']])
        got = self.run_js(FAKE + """b('+ Running test',$('#lab-acts')).click(); const put=(n,v)=>{dlg.querySelector(`[name=${n}]`).value=v};
            put('date','2026-03-14'); put('lt2','7:00'); put('zones','9:23 8:27 7:39 6:58'); b('Preview',dlg).click(); await wait(80); dlg.close();
            b('Change',$('#zn-sets')).click(); const shown=[1,2,3,4,5].map(i=>dlg.querySelector(`[name=top${i}]`).value), form=dlg.textContent; b('Preview',dlg).click(); await wait(80);
            return [sent.filter(x=>x[0]==='lab.add'||x[0]==='zones.set').map(x=>x[1]),shown,form]""", change=change, live=True)
        self.assertIsInstance(got, list, got)
        (lab, zones), shown, form = got
        self.assertEqual((lab['lt2'], lab['zones']), ('4:21', '5:50 5:15 4:45 4:20'))
        self.assertEqual((shown, zones['tops']), (['9:23', '8:27', '7:39', '6:58', '6:26'], ['5:50', '5:15', '4:45', '4:20', '4:00']))
        self.assertIn('your threshold (6:58/mi)', form)

    def test_a_planned_runs_targets(self):
        def change(d):
            sessions = d['plan_info']['sessions']
            one = dict(next(ss[0] for ss in sessions.values() if ss), sport='run', structure='40m 5:10-4:45/km')
            sessions[d['as_of']] = [one]
        got = self.run_js("[...$$('#units button')].find(x=>x.textContent==='All imperial').click(); return [...$$('#sec-cal .cal-it')].map(x=>x.title+x.textContent).join('|')", change=change)
        self.assertIn('8:19-7:39/mi', got)
        self.assertNotIn('4:45/km', got)


for _name in [n for n in dir(chrome.Page) if n.startswith('test_')]:   # its own tests run in its own module
    setattr(Page, _name, None)

if __name__ == '__main__':
    unittest.main()
