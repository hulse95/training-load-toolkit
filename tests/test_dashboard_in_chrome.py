"""The dashboard page in headless Chrome (skipped where there is no Chrome or Chromium; CI installs it for one of its
jobs)."""
import copy, html, json, os, re, shutil, subprocess, tempfile, unittest
from datetime import date, timedelta

from tests import test_golden as golden
from trainingload.analysis import compute, report
from trainingload.dashboard import build as dashboard
from trainingload.plan import build as plan_build
from trainingload.platform import files
from trainingload.platform.paths import Paths

CHROME = next((p for p in (shutil.which('google-chrome'), shutil.which('chromium'), shutil.which('chromium-browser'),
                           '/Applications/Google Chrome.app/Contents/MacOS/Google Chrome',
                           os.path.join(os.environ.get('PROGRAMFILES', ''), 'Google', 'Chrome', 'Application', 'chrome.exe')) if p and os.path.exists(p)), None)
if os.environ.get('TRAININGLOAD_PAGE_TESTS') == 'off':   # CI runs these on one Python only
    CHROME = None
DATA = re.compile(r'const DATA = (\{.*?\});\n')


class Folder:
    """A temporary root with the golden run and plan."""
    def __enter__(self):
        self.root = tempfile.mkdtemp(prefix='trainingload-test-')
        self.paths, cfg = Paths(self.root), golden.golden_cfg()
        res = compute.analyse(golden.history(), cfg, golden.AS_OF)
        self.run = report.new_run_folder(self.paths.runs, golden.AS_OF, 'analysis')
        report.write_data(res, self.run)
        report.write_provenance(res, cfg, self.run, dict(config_sha256='-', master_activities_sha256='-' * 12,
                                                         extracts_in_master=['e1']))
        files.write_json(os.path.join(self.run, 'config_used.json'), cfg)
        self.plan = golden.write_plan(self.paths)
        plan_build.build(self.paths, self.plan)
        return self

    def page(self):
        return files.read_text(dashboard.build(self.paths, self.run))

    def __exit__(self, *exc):
        shutil.rmtree(self.root, ignore_errors=True)


def payload(page):
    return json.loads(DATA.search(page).group(1))


HEAD = """<script>window.__err=[];addEventListener('error',e=>__err.push(e.message));if(LIVE){window.TL={token:'x'};window.__sent=[];
window.__event={id:'ID',name:'Flu',start:'2026-02-02',end:'2026-02-06',type:'illness',limits:'cap:z2',duration_h:1.5};
window.fetch=async(u,o)=>{const op=u.slice(5);if(op==='pending')return{json:async()=>({ok:true,result:{pending:window.__pending||[],applied:null}})};if(op==='plan.new'){const b=JSON.parse(o.body);__sent.push(b);return{json:async()=>({ok:true,result:{summary:'Make it',preview:'P',applied:false,warnings:['Take care','Take care'],event:{name:'Goal',start:'2027-03-28',added:true},
phases:[{phase:'Base',start:'2027-01-04',weeks:[1,6]},{phase:'Build',start:'2027-02-15',weeks:[7,11]},{phase:'Taper',start:'2027-03-22',weeks:[12,12]}],
weeks:[...Array(12)].map((_,i)=>({week:i+1,start:new Date(Date.UTC(2027,0,4+7*i)).toISOString().slice(0,10),phase:i<6?'Base':i<11?'Build':'Taper',recovery:i===3,hours:5+i/2,tss:300,ctl_end:40+i,set:(b.weeks||{})[new Date(Date.UTC(2027,0,4+7*i)).toISOString().slice(0,10)]||null,before:i<2?{hours:4,tss:200}:null})),
goal_check:{level:'very ambitious',text:'300 W is far.'},before:{plans:['2026_12_07 Winter'],hours:8,tss:400,ctl_at_event:null},own:{sessions:2,kept:b.keep_mine},
sessions:[{date:'2027-01-05',sport:'bike',session:'Endurance ride',hours:1,planned_tss:50,key:false,structure:'1h 140-190 W',yours:true}],start_ctl:40,ctl_at_event:51,goal_ctl:60}})}}if(op==='info/calendar'){await new Promise(f=>setTimeout(f,30));return{json:async()=>({ok:true,result:window.__calendar||{fetched:null,items:[],calendars:[],counts:{}}})}}if(op==='info/intervals'){__sent.push(JSON.parse(o.body));return{json:async()=>({ok:true,result:window.__intervals})}}if(op==='import/file'){(window.__files??=[]).push([decodeURIComponent(o.headers['X-TL-File']),o.body.size]);return{json:async()=>o.body.name.endsWith('bad.zip')?{ok:false,error:'Not a file tl reads'}:{ok:true,result:{id:'f'+__files.length}}}}if(op==='import'){__sent.push(JSON.parse(o.body));return{json:async()=>({ok:true,result:window.__refresh.shift()})}}if(op==='info/exports')return{json:async()=>({ok:true,result:{platforms:[{name:'TrainingPeaks',steps:'Press Export',gives:'Workouts'}],files:'Any FIT'}})};if(op.startsWith('refresh'))return{json:async()=>({ok:true,result:window.__refresh.shift()})};if(op==='info/left-out')return{json:async()=>({ok:true,result:{left_out:window.__left||[]}})};if(op==='layout'){(window.__laid??=[]).push(JSON.parse(o.body));return{json:async()=>window.__refuse?{ok:false,error:'the disk is full'}:{ok:true,result:{}}}}if(op==='info/workouts')return{json:async()=>({ok:true,result:{workouts:window.__workouts||{}}})};if(op==='info/exercises')return{json:async()=>({ok:true,result:{exercises:window.__exercises||[]}})};if(op==='info/events')return{json:async()=>({ok:true,result:{events:[__event],problems:[]}})};
__sent.push(JSON.parse(o.body));return{json:async()=>({ok:true,result:{op:'x',summary:'S',warnings:[],changes:[{}],applied:false}})}}}</script>"""
TAIL = """<script>(async()=>{const $=s=>document.querySelector(s),$$=s=>[...document.querySelectorAll(s)],txt=s=>$(s).textContent,
wait=ms=>new Promise(f=>setTimeout(f,ms)),button=t=>$$('#tl-dlg button').find(x=>x.textContent===t),
menu=t=>$$('#tool-list button').find(x=>x.textContent.startsWith(t)).click();let r;try{r=await(async()=>{PROBE})()}catch(e){r='probe: '+e.stack}
const o=document.createElement('pre');o.id='OUT';o.textContent=JSON.stringify({r,err:__err});document.body.append(o);if(parent!==window)parent.postMessage(o.textContent,'*')})()</script></body>"""


@unittest.skipUnless(CHROME, 'needs Chrome')
class Page(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        with Folder() as f:
            cls.page = f.page()
            shutil.rmtree(f.paths.plans)
            cls.no_plan = f.page()
        cls.data = payload(cls.page)

    def run_js(self, js, change=None, live=False, page=None, width=None):
        """What `js` returns on the page, after change(data) on its data. width: in a frame that wide (a window can't be a
        phone's width)."""
        page = page or self.page
        d = copy.deepcopy(payload(page))
        if change:
            change(d)
        text = json.dumps(d).replace('<', '\\u003c')
        page = DATA.sub(lambda m: f'const DATA = {text};\n', page, count=1)
        page = page.replace('<head>', '<head>' + HEAD.replace('LIVE', str(live).lower()).replace('ID', self.flu()), 1)
        page = page.replace('</body>', TAIL.replace('PROBE', js))
        tmp = tempfile.mkdtemp(prefix='trainingload-test-')
        try:
            path = os.path.join(tmp, 'p.html')
            files.write_text(path, page)
            if width:
                path = os.path.join(tmp, 'frame.html')
                files.write_text(path, f'<iframe src="p.html" style="width:{width}px;height:844px;border:0"></iframe><script>onmessage=e=>'
                                 "{const o=document.createElement('pre');o.id='OUT';o.textContent=e.data;document.body.append(o)}</script>")
            out = subprocess.run([CHROME, '--headless=new', '--disable-gpu', '--no-first-run', '--no-sandbox', '--disable-dev-shm-usage',
                                  f'--user-data-dir={tmp}/profile', '--window-size=1300,900', '--virtual-time-budget=6000',
                                  '--dump-dom', 'file://' + path], capture_output=True, encoding='utf-8', timeout=120, check=False).stdout
        finally:
            shutil.rmtree(tmp, ignore_errors=True)
        m = re.search(r'<pre id="OUT">(.*?)</pre>', out, re.S)
        self.assertIsNotNone(m, 'the page gave no answer')
        got = json.loads(html.unescape(m.group(1)))
        self.assertEqual(got['err'], [])
        return got['r']

    def flu(self):
        return next(e['id'] for e in self.data['calendar'] if e['name'] == 'Flu')

    # ---- on a phone (ADR 0075)
    def test_every_page_fits_a_phone(self):
        got = self.run_js("""const out={}, seen=e=>{const r=e.getBoundingClientRect();return r.width>0&&r.height>0};
            for(const b of $$('#tabs button')){b.click(); await wait(60);
              out[b.id.slice(4)]=[document.documentElement.scrollWidth<=innerWidth, $$('.main *').filter(e=>seen(e)&&!e.closest('.scroll,svg')&&e.getBoundingClientRect().right>innerWidth+1).map(e=>e.id||e.className),
                $$('.main input, .main select').filter(e=>seen(e)&&!['range','checkbox','radio'].includes(e.type)&&parseFloat(getComputedStyle(e).fontSize)<16).length, $('#phone-bar [aria-current]').dataset.page, $('#page-name').textContent]}
            return out""", live=True, page=self.with_tools(), width=390)
        want = dict(today=['today', 'Today'], plan=['plan', 'Plan'], progress=['progress', 'Progress'], health=['health', 'Health'],
                    log=['log', 'Activity log'], data=['data', 'Data & tools'])
        self.assertEqual(got, {k: [True, [], 0, *v] for k, v in want.items()})

    def test_a_phone_calendar_shows_the_day_picked(self):
        got = self.run_js("""$('#phone-bar [data-page=plan]').click(); const day=()=>$$('#cal .cal-grid.week > .day'), on=()=>$$('#cal .ws button').findIndex(b=>b.getAttribute('aria-pressed')==='true');
            const swipe=(dx,x=200)=>{for(const [n,at] of [['touchstart',x],['touchend',x+dx]]){const p=new Touch({identifier:1,target:$('#cal'),clientX:at,clientY:300}); $('#cal').dispatchEvent(new TouchEvent(n,{bubbles:true,touches:n==='touchstart'?[p]:[],changedTouches:[p]}))}};
            const out={days:$$('#cal .ws button').length,shown:day().length}; $$('#cal .ws button')[2].click(); out.third=[on(),day()[0].textContent.trim().length>0];
            swipe(-100); out.on=on(); swipe(100); out.back=on(); swipe(30); out.short=on(); swipe(100,10); out.edge=on();
            $$('#cal-view button')[1].click(); out.month=[$$('#cal .ws').length, $$('#cal .cal-grid.month > .day').length>27]; return out""", width=390)
        self.assertEqual(got, dict(days=7, shown=1, third=[2, True], on=3, back=2, short=2, edge=2, month=[0, True]))

    def one_today(self, d):
        d['plan_info']['sessions'] = {d['as_of']: [dict(sport='bike', session='Tempo', hours=1, planned_tss=60, structure='', why='', key=True, slot=1, work=None)]}
        d['plan_info']['start'] = d['as_of']

    def test_a_phone_has_its_bar_menus_and_cards_for_rows(self):
        # the page's own idea of today is the browser's clock: make it the data's
        page = self.page.replace('const todayMs = () => {', 'const todayMs = () => { return AS_OF;', 1)
        got = self.run_js("""const shown=e=>e.getBoundingClientRect().height>0, bar=k=>$(`#phone-bar [data-page=${k}]`), out={next:txt('#today-card .today-next').startsWith('Tomorrow')};
            out.pages=$$('#phone-bar button').map(b=>b.dataset.page); out.fit=$$('#phone-bar button span').every(x=>x.scrollWidth<=x.parentElement.clientWidth);
            const m=$('#today-card .sess-more'); m.click(); const q=$('.sess-menu').getBoundingClientRect(); out.sheet=[Math.round(q.left),Math.round(q.width)===document.documentElement.clientWidth,Math.round(q.bottom)===innerHeight]; m.click(); out.closed=$$('.sess-menu').length;
            bar('progress').click(); const d=$('#disp-btn'); d.click(); out.disp=[shown($('#range')),d.getAttribute('aria-expanded')]; $$('#range button')[0].click(); await wait(50); out.picked=[shown($('#range')),d.textContent===$$('#range button')[0].textContent+' ▾'];
            bar('log').click(); await wait(50); const tr=$('#recent tbody tr'); out.title=tr.querySelector('.ttl').dataset.label; out.head=shown($('#recent thead'));
            out.labels=[...tr.children].filter(shown).every(c=>c.dataset.label!=null); return out""", self.one_today, live=True, page=page, width=390)
        self.assertEqual(got, dict(next=True, pages=['today', 'plan', 'progress', 'health', 'log', 'data'], fit=True, sheet=[0, True, True], closed=0,
                                   disp=[True, 'true'], picked=[False, True], title='Activity', head=False, labels=True))

    def test_today_shows_the_days_sessions_at_any_width(self):
        page = self.page.replace('const todayMs = () => {', 'const todayMs = () => { return AS_OF;', 1)
        for width in (None, 390):
            text, beside, under = self.run_js("""const c=$('#today-card').getBoundingClientRect(), v=$('#verdict').getBoundingClientRect();
                return [txt('#today-card'), c.height>0 && c.top===v.top && c.left>v.right, c.height>0 && c.top>=v.bottom && c.left===v.left]""", self.one_today, page=page, width=width)
            self.assertIn('Tempo', text)
            self.assertEqual((beside, under), (width is None, width is not None))

    def test_today_says_when_a_session_clashes_with_readiness(self):
        def setup(d):
            self.one_today(d)
            d['plan_info']['sessions'][d['as_of']][0]['clash'] = dict(about='readiness', text='Stay below threshold.')
        page = self.page.replace('const todayMs = () => {', 'const todayMs = () => { return AS_OF;', 1)
        js = "const c=$('#today-card .clash'); const b=c&&c.querySelector('button'); return [c&&c.querySelector('span').textContent, b&&b.textContent]"
        self.assertEqual(self.run_js(js, setup, live=True, page=page), ['! Stay below threshold.', 'Adapt'])
        self.assertEqual(self.run_js(js, setup, page=page), ['! Stay below threshold.', None])   # the file: nothing to press
        late = self.page.replace('const todayMs = () => {', 'const todayMs = () => { return AS_OF + 864e5;', 1)
        self.assertEqual(self.run_js("return $$('.clash').length", setup, page=late), 0)   # the readiness is another day's

    def test_a_page_left_open_overnight_offers_the_new_day(self):
        page = self.page.replace('const todayMs = () => {', 'const todayMs = () => { return AS_OF + (window.__days || 0) * 864e5;', 1)
        js = "const n=()=>$$('#new-day').map(b=>b.textContent), out=[n()]; dispatchEvent(new Event('focus')); out.push(n()); __days=1; dispatchEvent(new Event('focus')); dispatchEvent(new Event('focus')); out.push(n()); return out"
        self.assertEqual(self.run_js(js, live=True, page=page), [[], [], ['It’s a new day: show today']])
        self.assertEqual(self.run_js(js, page=page), [[], [], []])   # the file has no server to ask

    def test_the_plan_page_says_how_likely_the_goal_is(self):
        def setup(d):
            d['plan_info']['outlook'] = dict(check=dict(level='very ambitious', text='300 W is far.'), notes=['20 days in a row.'])
        js = "$('#tab-plan').click(); await wait(60); const g=$('#pl-note .pb-goal'); return g?[...g.children].map(x=>x.textContent):null"
        self.assertEqual(self.run_js(js, setup), ['Very ambitious goal', '300 W is far.', '20 days in a row.'])
        self.assertIsNone(self.run_js(js, lambda d: d['plan_info'].update(outlook=dict(check=None, notes=[]))))

    def test_a_tap_on_a_chart_keeps_its_values_until_the_next_elsewhere(self):
        got = self.run_js("""const hit=$('#pc .chart-hit'), r=hit.getBoundingClientRect(), tip=()=>$('.tip').style.display;
            const ev=(t,n,type)=>t.dispatchEvent(new PointerEvent(n,{bubbles:true,pointerType:type,clientX:r.left+r.width/2,clientY:r.top+50}));
            ev(hit,'pointerdown','touch'); ev(hit,'pointerup','touch'); ev(hit,'pointerleave','touch'); const kept=tip(); ev(document.body,'pointerdown','touch'); const gone=tip();
            ev(hit,'pointermove','mouse'); const over=tip(); ev(hit,'pointerleave','mouse'); return [kept,gone,over,tip()]""")
        self.assertEqual(got, ['block', 'none', 'block', 'none'])

    def test_a_wide_window_has_none_of_the_phones_parts(self):
        got = self.run_js("""const shown=e=>e.getBoundingClientRect().height>0; $('#tab-plan').click(); await wait(50); const strip=$$('.ws').length, days=$$('#cal .cal-grid.week > .day').length;
            $('#tab-progress').click(); return [['#phone-bar','#page-name','#disp-btn'].filter(s=>shown($(s))),strip,days,shown($('#range')),shown($('#tabs'))]""", width=701)
        self.assertEqual(got, [[], 0, 7, True, True])

    # ---- forms (tl serve)
    def test_editing_an_event_sends_only_what_changed(self):
        shown, sent = self.run_js("""$$('#events .tl-ed').find(x=>x.title==='Edit Flu').click(); await wait(100);
            const f=n=>$(`#tl-dlg [name=${n}]`), shown=[f('limits').value,f('duration_h').value]; f('notes').value='better';
            button('Preview').click(); await wait(100); f('end').value=''; f('start').value='2026-02-03'; button('Preview').click();
            await wait(100); return [shown,__sent]""", live=True)
        self.assertEqual(shown, ['cap:z2', '1.5'])
        self.assertEqual(sent[0], dict(id=self.flu(), notes='better', apply=False))
        self.assertEqual(sent[1], dict(id=self.flu(), notes='better', start='2026-02-03', end='', apply=False))

    def test_a_trips_limits_are_picked_and_a_code_without_a_control_is_kept(self):
        got = self.run_js("""menu('Add an event'); await wait(50); const f=n=>$(`#tl-dlg [name=${n}]`), out={}, set=(e,v)=>{e.value=v;e.dispatchEvent(new Event('input',{bubbles:true}))};
            const box=$('.tl-limits'), of=(k,v)=>box.querySelector(`[data-limit=${k}]${v?`[value=${v}]`:''}`);
            out.race=[box.hidden,f('timezone').closest('label').hidden]; set(f('type'),'holiday'); out.trip=[box.hidden,f('timezone').closest('label').hidden];
            out.zones=[...$('#tl-dlg datalist').options].some(o=>o.value==='Europe/Paris'); f('name').value='Lakes'; f('start').value='2027-05-03';
            of('only','run').click(); set(of('max_h'),'1.5'); set(of('equipment'),'dumbbells'); set(f('timezone'),'Europe/Paris'); button('Preview').click(); await wait(50);
            out.sent=[__sent.at(-1).limits,__sent.at(-1).timezone]; set(f('type'),'race'); button('Preview').click(); await wait(50); out.back=[__sent.at(-1).limits,__sent.at(-1).timezone]; $('#tl-dlg').close();
            __event.limits='no:low; cap:z2 no:bike'; $$('#events .tl-ed').find(x=>x.title==='Edit Flu').click(); await wait(100); out.was=f('limits').value;
            $('.tl-limits [data-limit=no][value=run]').click(); button('Preview').click(); await wait(50); out.edited=__sent.at(-1); return out""", live=True)
        self.assertEqual(got, dict(race=[True, False], trip=[False, False], zones=True, sent=['only:run max_h:1.5 equipment:dumbbells', 'Europe/Paris'],
                                   back=['', 'Europe/Paris'], was='no:low; cap:z2 no:bike', edited=dict(id=self.flu(), limits='no:bike no:run cap:z2 no:low', apply=False)))

    def test_strength_exercises_are_picked_by_name_in_order(self):
        got = self.run_js("""window.__exercises=[['back_squat','Back squat'],['side_plank','Side plank'],['calf_raise','Calf raise']].map(([id,name])=>({id,name,equipment:'gym'}));
            $$('#cal-acts button').find(b=>b.dataset.act==='+ Add session').click(); await wait(50); const s=$('.tl-pick select'), add=v=>{s.value=v;s.dispatchEvent(new Event('input',{bubbles:true}))};
            add('side_plank'); add('back_squat'); add('calf_raise'); const out={list:$$('.tl-exercises li').map(x=>x.firstChild.textContent.trim())};
            button('Preview').click(); await wait(50); $('.tl-exercises button').click(); out.cleared=txt('#tl-dlg .tl-out');
            button('Preview').click(); await wait(50); out.sent=__sent.at(-1).exercises; out.sport='sport' in __sent.at(-1); return out""", live=True)
        self.assertEqual(got, dict(list=['Side plank', 'Back squat', 'Calf raise'], cleared='', sent='back_squat,calf_raise', sport=False))

    def test_a_past_races_activities_are_ticked_and_a_tagged_session_becomes_a_race(self):
        def setup(d):
            race = next(e for e in d['calendar'] if e['type'] == 'race' and e['start'] <= d['as_of'])
            a = d['recent'][0]
            race.update(name='Hill race', start=a['start'][:10], end=a['start'][:10], sessions=[dict(uid=a['source_ids'].split(' ')[0], matched_by='longest')])
            d['race_suggestions'] = [dict(date='2026-03-07', name='Park race', sport='run', hours=0.4, km=5, tss=40, uid='garmin:5')]
        got = self.run_js("""const press=(s,x)=>$$(s).find(b=>b.title.startsWith(x)).click(), out={}; press('#events .tl-ed','Which activities Hill race'); await wait(50);
            const all=$$('#tl-dlg [name=uids]'); out.ticked=all.filter(x=>x.checked).length; all.find(x=>x.checked).click(); button('Preview').click(); await wait(50);
            out.none=[__sent.at(-1).uids,__sent.at(-1).id.length>0]; $('#tl-dlg').close();
            press('#ev-sugg button','Add Park race'); await wait(50); button('Preview').click(); await wait(50); const s=__sent.at(-1);
            out.race=[s.name,s.start,s.type,s.sport,s.distance_km,s.status]; $('#tl-dlg').close();
            press('#ev-sugg button','Park race was not'); await wait(50); out.not=__sent.at(-1); return out""", setup, live=True)
        self.assertEqual(got, {'ticked': 1, 'none': [[], True], 'race': ['Park race', '2026-03-07', 'race', 'run', '5', 'finished'],
                               'not': dict(activity='garmin:5', race=False, apply=False)})
        self.assertEqual(self.run_js("return $$('#ev-sugg button,#events .tl-ed').length", setup), 0)   # the file can't change anything

    def test_a_races_details_and_routes_open_under_it(self):
        def setup(d):
            race = next(e for e in d['calendar'] if e['type'] == 'race' and e['start'] > d['as_of'])
            race.update(name='Hill ultra', website='https://hills.example.org/', start_time='07:30', place='Upper <b>', notes='Start easy',
                        routes=[dict(name='Day one', km=110.2, up_m=2500, down_m=2400,
                        lowest_m=90, highest_m=1400, profile=[[0, 90], [55, 1400], [110.2, 190]])])
        js = """const out={}, more=()=>$$('#events .tl-ed').find(x=>x.title==='Details of Hill ultra'); more().click(); await wait(50); const box=$('#events .ev-detail');
            out.facts=[...box.querySelectorAll('dd')].map(x=>x.textContent); out.link=[box.querySelector('a').href,box.querySelector('a').rel]; out.b=box.querySelectorAll('dd b').length;
            out.route=box.querySelector('.race-route div').textContent; out.chart=box.querySelector('svg').getAttribute('aria-label'); out.open=more().getAttribute('aria-expanded');
            out.buttons=[...box.querySelectorAll('button')].map(x=>x.textContent); const edge=$('#events').getBoundingClientRect().right+1; out.fits=[...box.querySelectorAll('dd,svg,button')].every(x=>x.getBoundingClientRect().right<=edge); more().click(); await wait(50);
            out.closed=$$('#events .ev-detail').length; return out"""
        got = self.run_js(js, setup, live=True)
        self.assertEqual(got.pop('facts'), ['hills.example.org', '07:30, Upper <b>', 'Start easy'])
        self.assertEqual(got.pop('route')[:7], 'Day one')
        self.assertIn('Profile of Day one', got.pop('chart'))
        self.assertEqual(got, dict(link=['https://hills.example.org/', 'noopener noreferrer'], b=0, open='true', buttons=['Remove', 'Add a route (GPX)'], fits=True, closed=0))
        self.assertEqual(self.run_js(js, setup)['buttons'], [])   # the file shows them and can't change them
        self.assertTrue(self.run_js(js, setup, width=390)['fits'])

    def test_only_a_race_has_a_races_fields(self):
        got = self.run_js("""menu('Add an event'); await wait(50); const f=n=>$(`#tl-dlg [name=${n}]`), out={}, set=(e,v)=>{e.value=v;e.dispatchEvent(new Event('input',{bubbles:true}))};
            const own=['website','start_time','place'], shown=()=>own.every(n=>!f(n).closest('label').hidden); out.race=shown(); set(f('name'),'Hill ultra'); set(f('start'),'2027-05-10'); set(f('website'),'hills.example.org');
            button('Preview').click(); await wait(50); out.sent=__sent.at(-1).website; set(f('type'),'camp'); out.camp=own.some(n=>!f(n).closest('label').hidden);
            button('Preview').click(); await wait(50); out.none='website' in __sent.at(-1); return out""", live=True)
        self.assertEqual(got, dict(race=True, sent='hills.example.org', camp=False, none=False))

    def test_an_edit_during_a_preview_needs_a_new_preview(self):
        hidden, after = self.run_js("""let res; const real=fetch; window.fetch=(u,o)=>new Promise(r=>{res=()=>r(real(u,o))});
            menu('Record a threshold'); const i=$('#tl-dlg [name=ftp_w]'); i.value='250'; button('Preview').click();
            i.value='300'; i.dispatchEvent(new Event('input',{bubbles:true})); res(); await wait(100);
            const hidden=button('Apply').hidden; button('Preview').click(); res(); await wait(100);
            return [hidden,[button('Apply').hidden,__sent.at(-1).ftp_w]]""", live=True)
        self.assertTrue(hidden)
        self.assertEqual(after, [False, '300'])

    def test_a_fit_edit_an_assistant_proposed_says_what_it_reads_and_writes(self):
        got = self.run_js("""const c={id:'ch-1',op:'fit.edit',summary:'Write ride.sport.fit (sport of ride.fit).',warnings:[],via:'assistant',
            proposed:'2026-12-19T10:00',until:'2026-12-20T22:00',changes:[{read:[{file:'ride.fit',sha256:'x'}],wrote:'ride.sport.fit',tool:'sport',
            edits:['sport: ride -> virtual_ride (2,58) in 1 session(s)']}]};
            window.fetch=async()=>({json:async()=>({ok:true,result:{pending:[c],applied:null}})});
            menu('Waiting for your yes'); await wait(200); return $('#tl-dlg').textContent""", live=True)
        self.assertIn('sport: ride -> virtual_ride', got)
        self.assertIn('writes ride.sport.fit beside it', got)
        self.assertIn('an AI assistant', got)

    def test_a_sessions_actions_are_one_menu(self):
        got = self.run_js("""const S={session:'Easy run',sport:'run',hours:.5,planned_tss:30,slot:2}, host=document.createElement('div');
            const day=new Date(Date.now()+864e5).toISOString().slice(0,10); window.__add(host,S,Date.parse(day)); document.body.prepend(host);
            const b=$('.sess-more'), key=k=>document.activeElement.dispatchEvent(new KeyboardEvent('keydown',{key:k,bubbles:true,cancelable:true}));
            const items=()=>$$('.sess-menu [role=menuitem]').map(x=>x.textContent), out={idle:items().length,inline:$$('.cal-it .tl-tools').length};
            b.click(); out.items=items(); out.first=document.activeElement.textContent; key('ArrowUp'); out.last=document.activeElement.textContent;
            const m=$('.sess-menu').getBoundingClientRect(); out.inside=m.left>=0&&m.right<=innerWidth&&m.top>=0&&m.bottom<=innerHeight;
            key('Escape'); out.closed=items().length; out.back=document.activeElement===b;
            b.click(); b.click(); out.toggled=items().length;
            b.click(); document.body.dispatchEvent(new PointerEvent('pointerdown',{bubbles:true})); out.outside=items().length;
            b.click(); $$('.sess-menu button')[2].click(); await wait(100);
            out.dialog=$('#tl-dlg h2').textContent; out.sent=[__sent.at(-1).date===day,__sent.at(-1).slot,__sent.at(-1).apply]; return out""", live=True, page=self.with_tools())
        self.assertEqual(got, dict(idle=0, inline=0, items=['Edit', 'Move to another day', 'Skip session'], first='Edit', last='Skip session',
                                   inside=True, closed=0, back=True, toggled=0, outside=0, dialog='Skip a session', sent=[True, 2, False]))

    def test_a_workout_is_written_from_its_steps(self):
        got = self.run_js("""const day=new Date(Date.now()+864e5).toISOString().slice(0,10), S={session:'Easy run',sport:'run',hours:.5,planned_tss:30,slot:1};
            window.__workouts={[day]:{1:'30m z2'}}; const host=document.createElement('div'); window.__add(host,S,Date.parse(day)); document.body.prepend(host);
            const open=async()=>{$('.sess-more').click(); $$('.sess-menu button')[0].click(); await wait(100)}, f=n=>$(`#tl-dlg [name=${n}]`), out={};
            await open(); out.was=f('workout').value; f('note').value='x'; button('Preview').click(); await wait(50); out.same='workout' in __sent.at(-1);
            f('workout').value='10m z2'; f('workout').setSelectionRange(6,6); button('+ Threshold').click(); out.text=f('workout').value;
            button('Preview').click(); await wait(50); out.sent=__sent.at(-1).workout; out.extra='workout_was' in __sent.at(-1); return out""", live=True, page=self.with_tools())
        self.assertEqual(got, dict(was='30m z2', same=False, text='10m z2, 4x(8m 95-100% / 4m z1)', sent='10m z2, 4x(8m 95-100% / 4m z1)', extra=False))

    def test_plans_are_archived_and_brought_back_from_their_list(self):
        def kept(d):
            d['plans_archived'] = ['2026_01_05 Old']
        got = self.run_js("""$('#tab-plan').click(); const b=t=>$$('#sec-plans button, #plans-list button, #plans-archived button').find(x=>x.textContent===t), out=[];
            for(const x of ['Archive','Bring back','Delete']){b(x).click(); await wait(50); out.push(__sent.at(-1).plan); $('#tl-dlg').close()} return out""", kept, live=True)
        self.assertEqual(got, [self.data['plans'][0]['folder'], '2026_01_05 Old', '2026_01_05 Old'])
        self.assertEqual(self.run_js("return $$('#plans-list button, #plans-archived button').length", kept), 0)

    def test_any_change_can_be_undone_from_tools(self):
        got = self.run_js("""const f=window.fetch; window.fetch=(u,o)=>String(u).endsWith('info/undo')?Promise.resolve({json:async()=>({ok:true,result:{changes:[
                {id:'c2',at:'2026-12-22T10:00:00',summary:'Added race Y',undone:true,undo_of:null},{id:'c1',at:'2026-12-22T09:00:00',summary:'Added race X',undone:false,undo_of:null}]}})}):f(u,o);
            $('#tab-data').click(); $$('button').find(b=>b.textContent.includes('Undo a change')).click(); await wait(150);
            const sel=$('#tl-dlg [name=change]'), out={opts:[...sel.options].map(o=>o.value), auto:__sent.at(-1)};
            sel.value='c1'; sel.dispatchEvent(new Event('input',{bubbles:true})); await wait(50); out.sent=__sent.at(-1); return out""", live=True)
        self.assertEqual(got['opts'], ['', 'c1'])
        self.assertFalse(got['auto'].get('apply'))
        self.assertEqual(got['sent']['change'], 'c1')

    PLACE = "[$('#tabs [aria-selected=true]').dataset.tab, Math.round(scrollY), txt('#cal-title')]"

    def test_a_change_reloads_the_page_where_you_were(self):
        # the probe runs again on the page reloaded by Apply: the first time it leaves what it saw, the second it answers
        got = self.run_js("""const at=()=>PLACE, was=sessionStorage.getItem('was'); await wait(120); if(was) return [JSON.parse(was), at(), sessionStorage.length];
            const start=txt('#cal-title'); $('#tab-plan').click(); $('#cal-next').click(); await wait(30); scrollTo(0,200); await wait(30);
            sessionStorage.setItem('was',JSON.stringify([start, at()]));
            window.fetch=async(u,o)=>{const b=JSON.parse(o.body); return{json:async()=>({ok:true,result:{op:'x',summary:'S',warnings:[],changes:[{}],applied:!!b.apply,preview:'k'}})}};
            menu('Undo'); await wait(50); button('Apply').click(); await wait(100000)""".replace('PLACE', self.PLACE), live=True)
        (start, was), now, kept = got
        self.assertEqual((was[0], now[0], now[2]), ('plan', 'plan', was[2]))
        self.assertGreater(was[1], 100)
        self.assertAlmostEqual(now[1], was[1], delta=20)   # the header is a little lower once the page has scrolled
        self.assertNotEqual(was[2], start)
        self.assertEqual(kept, 1)   # used once

    def test_an_old_place_is_no_use(self):
        put = lambda age: self.page.replace('<head>', "<head><script>sessionStorage.setItem('training-dashboard-place',JSON.stringify("
                                            f"{{at:Date.now()-{age},tab:'plan',y:300,cal:null,all:[]}}))</script>", 1)
        self.assertEqual([self.run_js('await wait(120); return ' + self.PLACE, page=put(age))[:2] for age in (0, 120000)], [['plan', 300], ['today', 0]])

    def test_no_page_says_null(self):
        got = self.run_js("""const bad=[]; for(const b of $$('#tabs button')){b.click(); await wait(40); const m=$('.main').innerText.match(/.{0,40}(null|undefined|NaN).{0,20}/); if(m) bad.push([b.dataset.tab,m[0]])} return bad""", live=True)
        self.assertEqual(got, [])

    def test_a_form_shows_on_every_page_it_opens_from(self):
        got = self.run_js("""const out=[]; for(const b of $$('#tabs button')){b.click(); menu('Add an event'); await wait(50);
            const d=$('#tl-dlg'), r=d.getBoundingClientRect(); out.push([b.dataset.tab,d.open&&r.width>200&&r.height>100]); d.close()} return out""", live=True)
        self.assertGreater(len(got), 4)
        self.assertEqual([tab for tab, shown in got if not shown], [])

    def test_a_week_of_a_generated_plan_can_be_set_from_the_calendar(self):
        on = date.fromisoformat(self.data['as_of'])   # the page's week; a past one has no button, so go on to today's
        go = f"for(let i=0;i<{(date.today() - on + timedelta(days=on.weekday())).days // 7};i++) $('#cal-next').click(); "

        def generated(d, weeks=True):
            mon = str(date.today() - timedelta(days=date.today().weekday()))
            d['plan'] = [dict(d['plan'][0], date=mon, week=1, hours=9.0, planned_tss=400)]
            d['plan_info'].update(folder='x plan')
            d['plan_next'] = []
            d['plans'] = [dict(d['plans'][0], folder='x plan', status='current', generated=True, ended=None, until=None,
                               settings={'weeks': {mon: {'hours': 7, 'easy': True}}} if weeks else {})]
        got = self.run_js(go + """const out=[txt('#cal-sub').includes('set by you: 7 h, easy week')]; $('#cal-setweek').click(); await wait(50);
            const f=$('#tl-dlg form'); out.push(f.elements.hours.value,f.elements.kind.value); f.elements.hours.value='5.5'; f.elements.kind.value='';
            button('Preview').click(); await wait(100); out.push(Object.values(__sent.at(-1).weeks)[0],__sent.at(-1).apply);
            f.elements.hours.value=''; f.dispatchEvent(new Event('input',{bubbles:true})); button('Preview').click(); await wait(100);
            out.push(Object.values(__sent.at(-1).weeks)[0]); return out""", generated, live=True, page=self.with_tools())
        self.assertEqual(got, [True, '7', 'easy', {'hours': 5.5, 'easy': None}, False, None])
        button = go + "return $('#cal-setweek')===null"
        self.assertTrue(self.run_js(button, generated))   # a saved copy can't change it
        self.assertTrue(self.run_js(button, lambda d: (generated(d, weeks=False), d['plans'][0].update(generated=False)), live=True, page=self.with_tools()))

    def test_weekly_volume_in_hours_or_tss(self):
        got = self.run_js("""const head=()=>$$('#wk-table th').map(x=>x.textContent), rows=()=>$$('#wk-table tbody tr').map(r=>[...r.children].map(x=>x.textContent)),
            state=()=>({on:$$('#wk-by button').map(b=>b.getAttribute('aria-pressed')),head:head(),rows:rows(),bars:$$('#weekly rect').length,desc:txt('#wk-desc')});
            const hours=state(); $('#wk-by [data-by=tss]').click(); return [hours,state(),localStorage.getItem('trainingload-week-by')]""")
        hours, tss, kept = got
        self.assertEqual((hours['on'], tss['on'], kept), (['true', 'false'], ['false', 'true'], 'tss'))
        self.assertTrue(hours['desc'].startswith('Hours per') and tss['desc'].startswith('Training load (TSS) per'))
        self.assertGreater(tss['bars'], 3)
        sports = [i for i, h in enumerate(tss['head']) if h.endswith(' TSS')]
        self.assertEqual([h.replace(' TSS', ' h') for h in tss['head']], hours['head'])
        self.assertGreater(len(sports), 1)
        total, n = tss['head'].index('TSS'), lambda x: 0 if x == '–' else float(x.replace(',', ''))
        for h, r in zip(hours['rows'], tss['rows']):
            self.assertAlmostEqual(sum(n(r[i]) for i in sports), n(r[total]), delta=2.5)   # the sports add up to the week
            self.assertEqual([h[i] == '–' for i in sports], [r[i] == '–' for i in sports])

    def test_the_current_weeks_bar_stays_inside_its_chart(self):
        def early_in_the_week(d):      # a Tuesday, a ride that day and no plan ahead
            self.assertEqual(date.fromisoformat(d['as_of']).weekday(), 1)
            a = next(a for a in d['recent'] if a['group'] == 'bike')
            a['start'] = d['as_of'] + ' 07:00'
            d['zones'][a['uid']] = ['power', 20, 30, 5, 30, 8, 0]
            d['plan'], d['plan_next'] = [], []
        # the last bar's right edge and the plot's (its baseline's end)
        for chart, last, plot in self.run_js("""return ['#zones','#weekly'].map(c=>[c,
            Math.max(...$$(c+' g[data-k] rect').map(r=>+r.getAttribute('x')+ +r.getAttribute('width'))),
            +$(c+' svg > line').getAttribute('x2')])""", early_in_the_week):
            with self.subTest(chart):
                self.assertGreater(last, plot * 0.9)   # this week's bar is there
                self.assertLessEqual(last, plot)

    def test_the_injury_list_reminds_before_the_sessions_it_names(self):
        entry = dict(id='inj-1', area='ankle', side='left', what='sprain', when='2012', status='recurring', sets_off='long_run', helps='balance board', notes='')
        def with_list(d, listed=True):
            self.one_today(d)
            day = next(k for k, v in d['plan_info']['sessions'].items() if v)
            d['plan_info']['sessions'][day][0].update(sport='run', session='Long run', hours=1.5)
            d['injuries'] = dict(list=[entry] if listed else [], problems=0)
        page = self.page.replace('const todayMs = () => {', 'const todayMs = () => { return AS_OF;', 1)
        look = """const t0=txt('#today-card'); $('#tab-health').click(); const seen=!$('#sec-injuries').hidden, out={today:t0.includes('Keep in mind · Left ankle: balance board helps'),seen,list:txt('#inj-list'),soon:$$('#inj-soon li').length,add:$$('#inj-acts button').length};
            if(out.add){$$('#inj-list button').find(b=>b.textContent==='Edit').click(); out.form=[$('#tl-dlg [name=area]').value,$$('#tl-dlg [name=sets_off]:checked').map(b=>b.value)]} return out"""
        got = self.run_js(look, with_list, live=True, page=page)
        self.assertEqual((got['today'], got['seen'], got['soon'], got['add'], got['form']), (True, True, 1, 1, ['ankle', ['long_run']]))
        self.assertIn('Comes back at times', got['list'])
        got = self.run_js(look, with_list, page=page)                      # the file: to read only
        self.assertEqual((got['today'], got['add']), (True, 0))
        got = self.run_js(look, lambda d: with_list(d, False), page=page)
        self.assertEqual((got['today'], got['seen']), (False, False))

    def test_training_blocks_claim_only_a_link_that_holds(self):
        def history(gain):   # 130 weeks, three rides each, in runs of big and small weeks; gain(week): the best 20 minutes that week
            def change(d):
                end = date.fromisoformat(d['as_of'])
                a0 = next(a for a in d['recent'] if a['group'] == 'bike')
                d['older'], d['zones'], d['plan_next'] = dict(cols=[], rows=[]), {}, []
                d['recent'] = [dict(a0, uid=f'x{w}-{i}', start=str(end - timedelta(days=7 * w + i)) + ' 07:00', hours=hours(w) / 3, best_1200s_w=str(gain(w)), best_300s_w='300')
                               for w in range(130) for i in range(3)]
            return change
        def hours(w):
            return 6 + 9 * ((w // 11 * 7) % 5) / 4
        def follows(w):      # better in the weeks after big ones, by the sum of the 12 before
            return round(200 + 5 * sum(hours(w + j) for j in range(4, 12)) / 8)
        look = """$('#tab-progress').click(); if($('#sec-blocks').hidden) return null; $('#blk-len [data-w="6"]').click(); const out={says:txt('#blk-says'),rows:$$('#blk-table tbody tr').length,first:txt('#blk-table tbody tr'),bars:$$('#blk svg rect').length>10};
            $('#blk-by [data-k="300"]').click(); out.flat=txt('#blk-says'); return out"""
        got = self.run_js(look, history(follows))
        self.assertIn('Blocks with more riding hours', got['says'])
        self.assertIn('were followed by a better best 20 min', got['says'])
        self.assertNotIn('were followed', got['flat'])                         # the same 5 minutes throughout
        self.assertTrue(got['bars'] and got['rows'] >= 20)
        self.assertIn('under way', got['first'])
        noise = self.run_js(look, history(lambda w: 220 + (w * 7919) % 41))
        self.assertIn('No clear link between riding hours', noise['says'])
        def short(d):
            history(follows)(d)
            d['recent'] = d['recent'][:60]
        self.assertIn('Too few blocks', self.run_js(look, short)['says'])

    def test_time_in_the_heat_and_what_a_hot_event_costs(self):
        def hot(d):
            end, day = date.fromisoformat(d['as_of']), lambda n: str(date.fromisoformat(d['as_of']) + timedelta(days=n))
            d['heat'] = [[str(end - timedelta(days=i)), 1.5, 0.6 - i / 20] for i in range(6)][::-1]
            d['heat_now'] = dict(warm_c=25, days_14=6, hours_14=9.0, adapted=0.6, adapted_week_ago=0.1, last=d['as_of'], unknown_14=2)
            d['ef_info']['bike'].update(heat=dict(pct_per_c=0.6, error=0.1, from_c=18, sessions=90, hot=40, baseline_median=1.62))
            blank = dict(d['calendar'][0], sessions=[], result='', status='', notes='', type='race', sport='bike')
            d['calendar'] = [dict(blank, id='a', name='Far', start=day(60), end=day(60), expected_temp_c=30), dict(blank, id='b', name='Near', start=day(5), end=day(5), expected_temp_c=28),
                             dict(blank, id='c', name='Cool', start=day(9), end=day(9), expected_temp_c=12), dict(blank, id='d', name='Blank', start=day(8), end=day(8), expected_temp_c=None)]
        got = self.run_js("""$('#tab-health').click(); const out={seen:!$('#sec-heat').hidden,text:txt('#heat-desc'),bars:$$('#heat svg rect').length>5}; out.ev=$$('.ev-heat').map(x=>x.textContent); return out""", hot)
        self.assertTrue(got['seen'] and got['bars'])
        self.assertIn('Last 14 days: 6 heat days, 9.0 h. That would leave most people partly adapted, building. 2 outdoor sessions', got['text'])
        near, cool, far = sorted(got['ev'], key=lambda x: ('28' not in x, '12' not in x))
        self.assertEqual(near, '28 °C expected · about 6% less power for the same heart rate, so start easier · you are partly adapted now, going by your training')
        self.assertEqual(cool, '12 °C expected')
        self.assertRegex(far, r'^30 °C expected · about 7% less power .* · to adapt, train in the heat most days from \d+ \w+$')
        self.assertFalse(self.run_js("return !$('#sec-heat').hidden", lambda d: d.update(heat=[], heat_now=None)))

    def test_efficiency_with_what_heat_costs_taken_out(self):
        def with_heat(d):
            d['ef'] = [[d['as_of'], 1.5, 'bike', 'outdoor', 28.0, 1.59]]
            d['ef_info']['bike'].update(heat=dict(pct_per_c=0.6, error=0.1, from_c=18, sessions=90, hot=40, baseline_median=1.62))
        look = """$('#tab-progress').click(); const out={off:$('#ef-heat').hidden}; if(out.off) return out; const y=()=>$('#ef svg circle').getAttribute('cy'); out.text=txt('#ef-desc'); const a=y();
            out.before=txt('#ef-legend'); $('#ef-heat [data-cool="1"]').click(); out.after=txt('#ef-legend'); out.on=$('#ef-heat [data-cool="1"]').getAttribute('aria-pressed'); return out"""
        got = self.run_js(look, with_heat)
        self.assertIn('each degree costs you about 0.6% (give or take 0.2), so at 28 °C about 6%', got['text'])
        self.assertNotIn('1.62', got['before'])
        self.assertIn('1.62', got['after'])
        self.assertEqual(got['on'], 'true')
        self.assertTrue(self.run_js(look)['off'])                              # nothing measurable: nothing offered

    def test_durability_and_drift_of_long_rides(self):
        day = lambda d, back: str(date.fromisoformat(d['as_of']) - timedelta(days=back))
        def rides(n):
            def change(d):   # uid, date, setting, kJ, 5 min fresh and tired, 20 min fresh and tired, drift, halves
                rows = [['a', day(d, 40), 'outdoor', 2000, 320, 280, 260, 230, 3.0, 200, 198, 140, 143], ['b', day(d, 30), 'outdoor', 1900, 310, 290, 270, 240, 8.0, 200, 190, 140, 146],
                        ['c', day(d, 5), 'indoor', 1800, 300, 270, 250, 243, 4.0, 210, 205, 141, 144], ['e', day(d, 3), 'outdoor', 900, 330, None, 280, None, None, None, None, None, None]]
                d['durability'] = rows[4 - n:] if n else []
                for a in d['recent']:
                    a.update(best_300s_w='', best_1200s_w='')
                if n == 4:
                    next(a for a in d['recent'] if a['group'] == 'bike').update(start=day(d, 2) + ' 07:00', best_1200s_w='290')   # a short, hard ride
            return change
        look = """$('#tab-progress').click(); const on=['durability','drift'].map(k=>!$('#sec-'+k).hidden); if(!on[0]) return on; const line=()=>$$('#dur svg path').length, out={dur:txt('#dur-desc'),drift:txt('#drift-desc'),dots:$$('#drift svg circle').length,
            rows:$$('#dur-table tbody tr').length,on}; $('#dur-by [data-s="300"]').click(); out.five=txt('#dur-desc'); return out"""
        got = self.run_js(look, rides(4))
        self.assertIn('Now: 290 W fresh and 243 W tired (84%).', got['dur'])
        self.assertIn('Now: 330 W fresh and 290 W tired (88%).', got['five'])
        self.assertIn('Middle of the last 90 days: 4.0%.', got['drift'])
        self.assertEqual((got['dots'], got['rows'], got['on']), (3, 3, [True, True]))
        few = self.run_js(look, rides(3))                       # two rides went far enough: no comparison is made of them
        self.assertIn('Too few long rides', few['dur'])
        self.assertIn('Too few steady rides', few['drift'])
        self.assertEqual(self.run_js(look, rides(0)), [False, False])

    def test_time_in_zones_in_hours_or_as_a_share_of_the_week(self):
        def with_zones(d):
            d['zones'] = {a['uid']: ['power', 20, 30, 5, 30, 8, 7] for a in d['recent'] if a['group'] == 'bike'}
        hours, share, kept = self.run_js("""const state=()=>{const by={}; $$('#zones g[data-k] rect').forEach(r=>{const x=r.getAttribute('x');by[x]=(by[x]||0)+ +r.getAttribute('height')});
            return {on:$$('#zn-by button').map(b=>b.getAttribute('aria-pressed')),tall:Object.values(by),desc:txt('#zn-desc'),
                axis:$$('#zones text').map(x=>x.textContent),row:[...$('#zn-table tbody tr').children].slice(1,7).map(x=>x.textContent)}};
            const a=state(); $('#zn-by [data-by=share]').click(); return [a,state(),localStorage.getItem('trainingload-zones-by')]""", with_zones)
        self.assertEqual((hours['on'], share['on'], kept), (['true', 'false'], ['false', 'true'], 'share'))
        self.assertGreater(len(share['tall']), 3)
        for tall in share['tall']:
            self.assertAlmostEqual(tall, 220, delta=0.5)      # every week fills the chart
        self.assertTrue(all(tall < 215 for tall in hours['tall']))
        self.assertEqual(share['row'], ['20%', '30%', '5%', '30%', '8%', '7%'])
        self.assertIn('100%', share['axis'])
        self.assertTrue(hours['desc'].startswith('Hours per') and share['desc'].startswith('Share of each'))

    def test_time_in_zones_of_all_activities_together(self):
        def with_zones(sports):
            def change(d):
                acts = [a for a in d['recent'] if a['group'] == 'bike'][:4]
                for a, group in zip(acts, ('bike', 'run', 'low', 'swim')):
                    a.update(start=d['as_of'] + ' 07:00', group=group)
                d['zones'] = {a['uid']: z for a, z in zip(acts, (['power', 20, 30, 5, 30, 8, 7], ['speed', 40, 20, 0, 0, 0, 0],
                                                                 ['hr', 25, 0, 0, 0, 0, 0], ['hr', 5, 10, 0, 0, 0, 0])) if a['group'] in sports}
            return change
        rows = self.run_js("""const out={first:$('#zn-sports [aria-pressed=true]').textContent}; for(const b of [...$$('#zn-sports button')].map(x=>x.textContent)){$$('#zn-sports button').find(x=>x.textContent===b).click();
            out[b]=[...$('#zn-table tbody tr').children].slice(1).map(x=>x.textContent)} out.desc=txt('#zn-desc'); return out""", with_zones(('bike', 'run', 'low', 'swim')))
        self.assertEqual(list(rows), ['first', 'All activities', 'Cycling', 'Running', 'Other', 'desc'])
        self.assertEqual(rows['first'], 'All activities')
        self.assertEqual([rows[k][0] for k in ('All activities', 'Cycling', 'Running', 'Other')], ['1 h 30', '20 min', '40 min', '30 min'])
        self.assertEqual([rows[k][-1] for k in ('All activities', 'Other')], ['4', '2'])   # a walk and a swim are both Other
        self.assertIn('everything but rides and runs, by heart rate', rows['desc'])
        self.assertEqual(self.run_js("return $$('#zn-sports button').length", with_zones(('bike',))), 0)   # one sport: nothing to switch

    def test_time_in_zones_by_week_and_planned_work_against_done(self):
        def with_zones(d):
            day = d['as_of']
            for a in d['recent']:
                if a['group'] == 'bike':
                    d['zones'][a['uid']] = ['power', 20, 30, 5, 30, 8, 0]
            a = next(a for a in d['recent'] if a['group'] == 'bike')
            a['start'] = day + ' 07:00'
            d['plan_info']['sessions'] = {day: [dict(sport='bike', session='Threshold 5x8', hours=1.5, planned_tss=90, structure='', why='',
                                                     key=True, slot=1, work=['z4', 40], did=dict(
                                                         result='over', score=70, uid=a['uid'], parts=dict(time=60, tss=55, work=95)))]}
            d['plan_info']['start'] = day
        bars, keys, work, menu = self.run_js("""$('#cal button.st').click(); return [$$('#zones g[data-k=z4] rect').length, $$('#zn-legend button').length,
            [...$('.did-pop').querySelectorAll('tbody tr:last-child > *')].map(x=>x.textContent), ($('#tab-progress').click(), $('#nav').textContent).includes('Time in zones')]""", with_zones)
        self.assertGreater(bars, 3)
        self.assertTrue(menu)
        self.assertEqual((keys, work), (6, ['Z4 Threshold or harder', '40 min', '38 min', '95%']))
        self.assertTrue(self.run_js("return $('#sec-zones').hidden"))    # no samples: no card
        hard, z4, by = self.run_js("""$('#recent .col-btn').click(); for(const id of ['in_z4','zby']) $(`#col-pick [data-col="${id}"]`).click();
            const at=(name)=>[...$$('#recent th')].findIndex(x=>x.textContent.trim().startsWith(name)), row=[...$$('#recent tbody tr')].find(r=>r.children[at('Zones by')].textContent==='power');
            return [$('#cal-hard').textContent, row.children[at('Z4')].textContent, row.children[at('Zones by')].textContent]""", with_zones)
        self.assertEqual((hard, z4, by), ('Hard minutes 38 of 40', '0:30', 'power'))

    def test_what_was_done_of_a_session_is_a_pop_up_on_its_mark(self):
        def done(d):
            tue = d['as_of']
            mon = str(date.fromisoformat(tue) - timedelta(days=1))
            a, b, c = [x for x in d['recent'] if x['group'] == 'bike'][:3]
            for x in d['recent']:
                if x['start'][:10] in (mon, tue):
                    x['start'] = '2026-01-05 08:00'
            a.update(start=tue + ' 07:00', name='Long way round', hours='0.88', tss='79')
            b.update(start=tue + ' 18:00', name='To the shops')
            c.update(start=mon + ' 12:00', name='Opening up')
            row = dict(sport='bike', hours=0.5, planned_tss=34, structure='', why='', work=None, key=False, slot=1)
            d['plan_info']['sessions'] = {
                tue: [dict(row, session='Easy ride', did=dict(result='over', score=50, uid=a['uid'], parts=dict(time=57, tss=43)))],
                mon: [dict(row, session='Openers', did=dict(result='done', score=98, uid=c['uid'], parts=dict(time=98, tss=98))),
                      dict(row, session='Second ride', slot=2, did=dict(result='missed'))]}
            d['plan_info'].update(start=mon, drift=dict(missed=1, extra=2, tss=140, last=mon))
        got = self.run_js("""const names=()=>$$('#cal .cal-it .nm > span:first-child').map(x=>x.textContent), marks=$$('#cal .st'), over=marks.find(x=>x.textContent.startsWith('↑'));
            const hover=(type)=>over.dispatchEvent(new PointerEvent(type,{pointerType:'mouse'})), open=()=>!!$('.did-pop');
            const out={names:names(),marks:marks.map(x=>[x.tagName,x.textContent]),drift:txt('#cal-drift')};
            hover('pointerenter'); out.text=txt('.did-pop'); hover('pointerleave'); await wait(300); out.left=open();
            hover('pointerenter'); over.click(); hover('pointerleave'); await wait(300); out.kept=open();
            dispatchEvent(new KeyboardEvent('keydown',{key:'Escape'})); out.esc=open();
            $$('#cal-view button').find(x=>x.textContent==='Month').click(); $$('#cal button.st')[1].click();
            out.month=[open(),$$('#cal-view button').find(x=>x.textContent==='Month').getAttribute('aria-pressed')]; return out""", done)
        self.assertEqual(got['marks'], [['BUTTON', '✓ 98%'], ['SPAN', '✗'], ['BUTTON', '↑ 50%']])
        self.assertNotIn('Long way round', got['names'])      # it is the session: not listed beside it
        self.assertEqual([n for n in got['names'] if n in ('Easy ride', '+ To the shops', 'Opening up', '+ Opening up')],
                         ['Easy ride', '+ To the shops'])
        self.assertIn('1 session missed and 2 unplanned activities (140 TSS)', got['drift'])
        for part in ('Long way round', '232% of the planned TSS', '53 min', '30 min', 'Kept to the session50%'):
            self.assertIn(part, got['text'])
        self.assertEqual((got['left'], got['kept'], got['esc'], got['month']), (False, True, False, [True, 'true']))

    def test_a_sessions_intervals_are_in_its_pop_up(self):
        def done(d):
            day = d['as_of']
            a = next(a for a in d['recent'] if a['group'] == 'bike')
            a['start'] = day + ' 07:00'
            d['plan_info']['sessions'] = {day: [dict(sport='bike', session='Tempo', hours=1, planned_tss=60, structure='', why='', key=True, slot=2,
                                                     work=['z3', 30], did=dict(result='done', score=95, uid=a['uid'], parts=dict(time=99)))]}
            d['plan_info']['start'] = day
        e = dict(at=900, seconds=600, lo=200, hi=225, avg=212, hr=150, in_s=590, result='on')
        got = dict(why=None, intervals=dict(basis='power', anchor=250, clear=True, extra=1, efforts=[
            e, dict(e, avg=240, result='over'), dict(e, at=None, avg=None, hr=None, in_s=0, result='missed')]))
        js = f"""window.__intervals={json.dumps(got)}; $('#cal button.st').click(); await wait(50); const box=$('.did-pop .iv');
            if(!box) return null; const r=$('.did-pop').getBoundingClientRect();
            return [box.children[0].textContent, box.children[1].textContent, [...box.querySelectorAll('tbody tr')].map(r=>[...r.children].map(x=>x.textContent)),
              __sent.at(-1).slot, r.bottom<=innerHeight && r.right<=innerWidth]"""
        summary, target, rows, slot, fits = self.run_js(js, done, live=True)
        self.assertEqual(summary, 'Intervals: 1 on target, 1 harder, 1 not done; 1 more than planned')
        self.assertEqual(target, 'Target 200–225 W')
        self.assertEqual(rows, [['1', '10 min', '212 W', '150', '9.8 min', '✓'], ['2', '10 min', '240 W', '150', '9.8 min', '↑'],
                                ['3', '10 min', '–', '–', '–', '✗']])
        self.assertEqual((slot, fits), (2, True))
        self.assertTrue(self.run_js(js, done, live=True, width=390)[-1])
        self.assertIsNone(self.run_js(js, done))      # a saved copy can't read the recording

    def test_refresh_shows_what_came_in(self):
        run = dict(running=True, lines=['Garmin Connect', 'Pulling'], seconds=1, result=None, error=None)
        end = dict(running=False, lines=[], seconds=None, error=None, result=dict(
            sources=[dict(name='Garmin Connect', ok=True, skipped=None, error=None, came=['1 new activity'], notes=[]),
                     dict(name='Strava', ok=False, skipped=None, error='No answer', came=[], notes=[])],
            analysed=True, readiness='Train', advice='As planned.', ctl=50.2, tsb=-3.1, findings=2))
        first, last, button, again = self.run_js(f"""window.__refresh={json.dumps([run, end, run, dict(end, result=None, error=dict(error='Broken')), run])};
            $('#tl-refresh').click(); await wait(100); const first=txt('#tl-dlg'); button('Hide').click(); await wait(1200); const b=txt('#tl-refresh');
            $('#tl-refresh').click(); await wait(50); const last=txt('#tl-dlg'); button('Close').click();
            $('#tl-refresh').click(); await wait(1300); return [first, last, b, [txt('#tl-dlg'), txt('#tl-refresh')]]""", live=True)
        self.assertIn('Pulling', first)
        for part in ('New data came in', 'Garmin Connect: 1 new activity', 'Strava: failed. No answer', 'Readiness: Train', '2 to look at', 'Show the new numbers'):
            self.assertIn(part, last)
        self.assertIn('see what came in', button)     # it finished while hidden
        self.assertIn('Broken', again[0])
        self.assertEqual(again[1], '↻ Refresh')
        self.assertTrue(self.run_js("return $('#tl-refresh').hidden"))

    def test_import_sends_the_files_then_shows_what_came_in(self):
        run = dict(running=True, lines=['Reading a.zip'], seconds=1, result=None, error=None, kind='import')
        end = dict(running=False, lines=[], seconds=None, error=None, kind='import', result=dict(
            sources=[dict(name='a.zip', ok=True, skipped=None, error=None, came=['3 new activities'], notes=[])],
            analysed=True, readiness='Train', advice='As planned.', ctl=50.2, tsb=-3.1, findings=0))
        how, refused, during, last, files, sent = self.run_js(f"""window.__refresh={json.dumps([run, end])};
            const pick=(...names)=>{{const d=new DataTransfer(); names.forEach(n=>d.items.add(new File(['<'+n+'>'],n))); const i=$('#tl-dlg input[type=file]'); i.files=d.files; i.dispatchEvent(new Event('change'))}};
            menu('Import files'); await wait(50); const how=txt('#tl-dlg'); pick('bad.zip'); button('Import').click(); const till=async(f)=>{{for(let n=0;n<80&&!f();n++)await wait(50)}}; await till(()=>$('#tl-dlg .err')); const refused=txt('#tl-dlg .err');
            window.__files=[]; pick('a.zip','b c.fit'); button('Import').click(); await till(()=>txt('#tl-dlg').includes('Reading')); const during=[txt('#tl-dlg'), txt('#tl-refresh')]; await till(()=>txt('#tl-dlg').includes('came in'));
            return [how, refused, during, txt('#tl-dlg'), __files, __sent.at(-1)]""", live=True)
        self.assertIn('Press Export', how)
        self.assertEqual(refused, 'Not a file tl reads')
        self.assertIn('Reading a.zip', during[0])
        self.assertIn('Importing', during[1])
        self.assertIn('a.zip: 3 new activities', last)
        self.assertEqual((files, sent), ([['a.zip', 7], ['b c.fit', 9]], dict(files=['f1', 'f2'])))

    def test_a_sessions_note_is_one_line_until_clicked(self):
        page = self.page.replace('function calItem(', 'window.__item = (o) => calItem(o, true);\nfunction calItem(', 1)
        got = self.run_js("""const host=document.createElement('div'); host.style.width='180px'; document.body.prepend(host);
            host.append(__item({s:{session:'Run',sport:'run',hours:1,planned_tss:9,why:'Adapted for the trip. '.repeat(8)},st:null}));
            const b=host.querySelector('.why'), one=b.offsetHeight, out=[b.getAttribute('aria-expanded'),b.scrollWidth>b.clientWidth];
            b.click(); out.push(b.getAttribute('aria-expanded'),b.offsetHeight>3*one); b.click(); out.push(b.offsetHeight===one); return out""", page=page)
        self.assertEqual(got, ['false', True, 'true', True, True])

    def test_a_workouts_steps_are_lines_with_repeats_grouped(self):
        page = self.page.replace('function stepItems(', 'window.__steps = (t) => stepList(t);\nfunction stepItems(', 1)
        got = self.run_js("""const read=ul=>[...ul.children].map(li=>li.className==='rep'?[li.firstChild.textContent,read(li.lastChild)]:li.textContent.replace(/\\u00a0/g,' '));
            return ['15m 140-190 W (warm up) · 5x(6m 269-292 W / 30s <140 W (easy)) · 1h20 <140 W', '1x(15m 4:55-4:34/km / 3m slower than 5:33/km (easy))',
              '2x(3x(1m 300 W / 1m <140 W) / 5m <140 W)', 'Goblet squat 3x10 (3 RIR) · Side plank 3x30 s/side', 'as you feel (hills', '30 min easy']
              .map(t=>read(__steps(t)))""", page=page)
        self.assertEqual(got, [['15m 140-190 W (warm up)', ['5 ×', ['6m 269-292 W', '30s <140 W (easy)']], '1h20 <140 W'],
                               ['15m 4:55-4:34/km', '3m slower than 5:33/km (easy)'],
                               [['2 ×', [['3 ×', ['1m 300 W', '1m <140 W']], '5m <140 W']]],
                               ['Goblet squat 3x10 (3 RIR)', 'Side plank 3x30 s/side'], ['as you feel (hills'], ['30 min easy']])

    def with_tools(self):
        """The page with sessTools reachable: its scripts are inside one function."""
        return self.page.replace('function sessTools(', 'window.__add = (el, s, ms) => el.append(sessTools(s, ms));\nfunction sessTools(', 1)

    def test_the_page_opens_on_today_and_every_section_has_an_icon(self):
        got = self.run_js("""const first=$('#tabs [aria-selected=true]').dataset.tab, bare=[];
            for(const b of $$('#tabs button')){b.click(); bare.push(...$$('#nav-list a').filter(a=>a.querySelector('path').getAttribute('d')==='M4 12h16').map(a=>a.title))}
            return [first,bare,location.hash]""")
        self.assertEqual(got[:2], ['today', []])

    def test_the_theme_is_dark_light_or_the_systems(self):
        got = self.run_js("""const root=document.documentElement, on=()=>[root.getAttribute('data-theme'),$('#theme [aria-pressed=true]').dataset.theme], out=[on()];
            for(const x of ['light','system','dark']){$(`#theme [data-theme=${x}]`).click(); out.push([...on(),localStorage.getItem('training-dashboard-theme')])} return out""")
        self.assertEqual(got, [['dark', 'dark'], ['light', 'light', 'light'], [None, 'system', 'system'], ['dark', 'dark', 'dark']])

    def test_the_charts_mark_the_plan(self):
        got = self.run_js("""return {posts:$$('#pmc [data-k=post] text').map(x=>x.textContent), goal:$('#pmc-legend').textContent.includes('Goal'),
              wi:$$('#wi-legend span').map(x=>x.textContent), dots:$$('#wi-chart path[stroke-dasharray="0.1 4.5"]').length}""")
        self.assertEqual(len(got['posts']), 2)      # where the plan starts, and its goal or end
        self.assertFalse(got['goal'])
        self.assertIn('Plan CTL', got['wi'])
        self.assertIn('Plan ATL', got['wi'])
        self.assertEqual(got['dots'], 2)
        none = self.run_js("return [$('#today-card').hidden, $$('#pmc [data-k=post] line').length, $$('#wi-chart path[stroke-dasharray=\"0.1 4.5\"]').length]", page=self.no_plan)
        self.assertEqual(none, [True, 0, 0])

    def test_enter_previews_instead_of_closing(self):
        got = self.run_js("""menu('Record a threshold'); $('#tl-dlg form').requestSubmit(); await wait(100);
            return [$('#tl-dlg').open,__sent.length]""", live=True)
        self.assertEqual(got, [True, 1])

    def test_the_plan_page_shows_the_plan_its_phases_and_every_plan(self):
        got = self.run_js("""$('#tab-plan').click(); return {on:$$('section[data-tab=plan]:not([hidden])').map(x=>x.id),
            segs:$$('#pl-timeline .pb-seg').length, key:$$('#pl-timeline .pb-key span').length, plans:$$('#plans-list tbody tr').length,
            title:txt('#pl-title'), btn:$$('.pb-create, .sec-btn').length}""")
        self.assertEqual(got['on'], ['sec-plan', 'sec-cal', 'sec-events', 'sec-time', 'sec-whatif', 'sec-plans'])
        self.assertTrue(got['segs'] >= 1 and got['key'] >= 1 and got['plans'] >= 1)
        self.assertNotEqual(got['title'], 'No plan yet')
        self.assertEqual(got['btn'], 0)     # a saved copy changes nothing
        empty = self.run_js("return [txt('#pl-title'), $$('.pb-create').length, $$('#sec-cal:not([hidden])').length]", page=self.no_plan)
        self.assertEqual(empty, ['No plan yet', 0, 0])
        self.assertEqual(self.run_js("return $$('.pb-create').length", live=True, page=self.no_plan), 1)

    def test_a_phase_opens_its_weeks_and_a_week_opens_the_calendar(self):
        got = self.run_js("""$('#tab-plan').click(); const seg=$('#pl-timeline .pb-seg'), panel=$('#pl-timeline .pb-panel');
            const closed=panel.hidden; seg.click(); const open=[panel.hidden, seg.getAttribute('aria-pressed'), $$('.pb-wbar').length,
            txt('.pb-ph-head').length > 0]; $$('.pb-wbar').at(-1).click(); await wait(20); const cal=txt('#cal-sub');
            seg.click(); return [closed, open, cal, panel.hidden]""")
        self.assertTrue(got[0])
        self.assertEqual(got[1][:2], [False, 'true'])
        self.assertTrue(got[1][2] >= 1 and got[1][3])
        self.assertIn('Plan week', got[2])        # the week chosen, in the calendar
        self.assertTrue(got[3])                   # clicked again: closed

    def test_a_plan_off_track_offers_a_rebuild_and_one_running_on_offers_an_end(self):
        def off(d, cur=None):
            d['plans'][0].update(status='current', generated=True, ended=None, until=cur)
            d['plan'].insert(0, dict(d['plan'][0], date=d['as_of'], projected_ctl=999.0))   # far above where the athlete is
        got = self.run_js("""$('#tab-plan').click(); const note=txt('#pl-note'); const b=$$('#pl-note button')[0];
            const acts=$$('#plan-acts button').map(x=>x.textContent); b.click(); await wait(50);
            return [note, b.textContent, acts.some(x=>x.startsWith('Rebuild')), __sent.at(-1)]""", off, live=True)
        self.assertIn('below where the plan expected it today', got[0])
        self.assertEqual((got[1], got[2]), ('Rebuild from this week', True))
        self.assertEqual(got[3], {'apply': False})    # previewed at once: plan.rebuild takes nothing else
        got = self.run_js("$('#tab-plan').click(); return [txt('#pl-note'), $$('#pl-note button').map(x=>x.textContent)]",
                          lambda d: off(d, d['as_of']), live=True)
        self.assertIn('One plan holds each day', got[0])
        self.assertEqual(got[1], ['End it'])
        self.assertIn('tl plan rebuild', self.run_js("$('#tab-plan').click(); return txt('#pl-note')", off))   # a saved copy says how

    def test_the_calendar_shows_a_later_plan_from_the_day_it_takes_over(self):
        def later(d):
            mon = date.fromisoformat(d['as_of']) + timedelta(days=7 - date.fromisoformat(d['as_of']).weekday())
            x = str(mon + timedelta(days=1))
            row = dict(date=x, week=1, phase='Base', day='Tue', session='Next ride', hours=1.0, planned_tss=50, projected_ctl=40.0,
                       projected_tsb=0.0, sport='bike')
            d['plan_next'] = [dict(folder=mon.strftime('%Y_%m_%d') + ' plan', name='Next', start=x, end=x, weeks=1, sport='bike',
                                   **{'from': str(mon)}, sessions={x: [dict(session='Next ride', sport='bike', hours=1.0, planned_tss=50)]},
                                   rows=[row])]
            d['plan'] = [p for p in d['plan'] if p['date'] < str(mon)] + [dict(row, date=str(mon + timedelta(days=2)), session='Old ride')]
        got = self.run_js("""$('#cal-today').click(); $('#cal-next').click(); await wait(20);
            return [txt('#cal-sub'), txt('#cal').includes('Next ride'), txt('#cal').includes('Old ride')]""", later)
        self.assertEqual(got, ['Next · Plan week 1 of 1 · Base', True, False])

    def test_the_fitness_chart_follows_a_later_plan_to_its_end(self):
        def later(d):
            mon = date.fromisoformat(d['as_of']) + timedelta(days=7 - date.fromisoformat(d['as_of']).weekday())
            days = [mon + timedelta(days=i) for i in range(0, 120, 2)]
            rows = [dict(date=str(x), week=1 + i // 4, phase='Base', day='', session='Next ride', hours=2.0, planned_tss=240,
                         projected_ctl=40.0, projected_tsb=0.0, sport='bike') for i, x in enumerate(days)]
            d['plan_next'] = [dict(folder=mon.strftime('%Y_%m_%d') + ' plan', name='Next', start=rows[0]['date'], end=rows[-1]['date'],
                                   weeks=rows[-1]['week'], sport='bike', **{'from': str(mon)}, sessions={}, rows=rows)]
            return days[-1]
        end = {}
        got = self.run_js("return txt('#pmc-zoom-label')", lambda d: end.setdefault('day', later(d)))
        self.assertIn(f"{end['day'].day} {end['day']:%b %Y}", got)   # the chart runs to the later plan's end
        hit = self.run_js("return $$('.tile')[0].textContent", later)
        self.assertIn('plan hits it', hit)   # 240 TSS every other day reaches the goal: in the later plan

    def test_the_plan_builder_asks_step_by_step_then_makes_the_plan_it_showed(self):
        got = self.run_js("""localStorage.clear(); $('.pb-create').click(); await wait(50);
            const D=$('#pb-dlg'), next=()=>$$('#pb-dlg .tl-acts button').at(-1), steps=[], odd=new Set();
            new MutationObserver(()=>{const m=D.textContent.match(/.{0,40}(null|undefined|NaN)/); if(m) odd.add(m[0])}).observe(D,{childList:true,subtree:true});
            const step=()=>$('#pb-dlg [aria-current=step]').textContent;
            D.querySelector('input[value=ftp]').click(); await wait(20);
            next().click(); await wait(20); steps.push([step(), txt('#pb-dlg .status')]);     // no FTP yet: stays
            const ftp=D.querySelector('.pb-body .tl-form input'); ftp.value='300'; ftp.dispatchEvent(new Event('input'));
            next().click(); await wait(20); steps.push([step(), txt('#pb-dlg .status')]);
            next().click(); await wait(20); steps.push([step(), txt('#pb-dlg .status')]);     // no goal date: stays
            const end=D.querySelectorAll('.pb-body .tl-form input')[1]; end.value='2027-03-28'; end.dispatchEvent(new Event('input'));
            const info=txt('#pb-dlg .pb-info');
            next().click(); await wait(20); next().click(); await wait(20); steps.push(step());     // Sports, then Schedule
            const sat=()=>$$('#pb-dlg .pb-day').find(x=>x.textContent.startsWith('Sat')).querySelector('input[type=checkbox]');
            sat().click(); await wait(20); next().click(); await wait(20); steps.push([step(), txt('#pb-dlg .status')]);   // long day off
            sat().click(); await wait(20); $$('#pb-dlg .pb-day').find(x=>x.textContent.startsWith('Wed')).querySelector('input[type=number]').value='2';
            $$('#pb-dlg .pb-day').find(x=>x.textContent.startsWith('Wed')).querySelector('input[type=number]').dispatchEvent(new Event('input'));
            const total=txt('#pb-dlg .pb-info b');
            next().click(); await wait(20); steps.push(step());     // Key dates: mark the first day shown
            const day=$('#pb-dlg [data-day]'); day.dispatchEvent(new PointerEvent('pointerdown',{bubbles:true})); dispatchEvent(new PointerEvent('pointerup'));
            await wait(20); const marked=day.dataset.day; $$('#pb-dlg .yt-panel .tl-acts button').at(-1).click(); await wait(20);
            next().click(); await wait(20); D.querySelector('input[value=gym]').click(); await wait(20);
            next().click(); await wait(20); D.querySelector('input[value=moderate]').click(); await wait(20);
            next().click(); await wait(200); steps.push(step());
            const review={bars:$$('#pb-dlg .pb-wkrow').length, recov:$$('#pb-dlg .pb-wkrow .bar .recov').length, segs:$$('#pb-dlg .pb-seg').length,
              warns:$$('#pb-dlg .pb-review li').length, sum:txt('#pb-dlg .pb-review .sum')};
            const row=()=>$$('#pb-dlg .pb-wkrow')[1], seen={goal:txt('.pb-goal'), cmp:txt('.pb-cmp'), first:$$('#pb-dlg .pb-wkrow')[0].textContent};
            row().open=true; row().querySelector('input').value='3'; row().querySelector('select').value='easy'; row().querySelector('.pb-set button').click(); await wait(100);
            seen.set=[row().open, row().querySelector('.ph').textContent, __sent.at(-1).weeks];
            $$('.pb-set button').find(x=>x.textContent==='As the plan has it').click(); await wait(100); seen.cleared=__sent.at(-1).weeks;
            $('.pb-keep input').click(); await wait(100); seen.keep=[__sent[0].keep_mine, __sent.at(-1).keep_mine]; __sent.splice(0,__sent.length-1);
            next().click(); await wait(100);
            const kept=JSON.parse(localStorage.getItem('training-dashboard-plan-builder'));
            return {steps, info, total, review, sent:__sent, kept:kept && kept.equipment, marked, seen, odd:[...odd]}""", live=True, page=self.no_plan)
        self.assertIsInstance(got, dict, got)
        self.assertEqual(got['odd'], [])   # nothing drawn at any step says null
        self.assertEqual(got['steps'][0], ['Goal', 'The FTP to reach, in watts.'])
        self.assertEqual(got['steps'][1][0], 'Dates')
        self.assertEqual(got['steps'][2], ['Dates', 'When is the goal? Give it a date.'])
        self.assertIn('weeks', got['info'])
        self.assertEqual(got['steps'][3], 'Schedule')
        self.assertEqual(got['steps'][4], ['Schedule', 'The long session is on Sat, a rest day.'])
        self.assertEqual(got['total'], '11.0 h a week at most')     # Tue-Fri 1 h, but Wed 2, the weekend 3 each, Monday off
        self.assertEqual(got['steps'][5], 'Key dates')
        self.assertEqual(got['steps'][6], 'Review')
        self.assertEqual(got['review'], dict(bars=12, recov=1, segs=3, warns=1, sum='Make it'))   # a warning once
        seen = got['seen']
        self.assertIn('Very ambitious goal300 W is far.', seen['goal'])
        self.assertIn('Against Winter', seen['cmp'])
        self.assertTrue(all(x in seen['first'] for x in ('was 4.0 h', 'Endurance ride', 'yours', '1h 140-190 W')), seen['first'])
        self.assertEqual(seen['set'], [True, 'Base · set by you', {'2027-01-11': {'hours': 3, 'easy': True}}])
        self.assertEqual((seen['cleared'], seen['keep']), ({'2027-01-11': None}, [True, False]))
        preview, made, again = got['sent']     # not made (the server said no): previewed again
        self.assertEqual(again, preview)
        self.assertEqual({k: preview[k] for k in ('goal', 'goal_value', 'end', 'approach', 'equipment', 'apply')},
                         dict(goal='ftp', goal_value='300', end='2027-03-28', approach='moderate', equipment='gym', apply=False))
        self.assertEqual(preview['days'], dict(Mon=0, Tue=1, Wed=2, Thu=1, Fri=1, Sat=3, Sun=3))
        self.assertEqual(preview['dates'], {got['marked']: dict(max_h=0, sport='any', slots=2, notes='')})   # can't train
        self.assertEqual(made, dict(preview, apply=True, expect='P'))     # it makes the plan it showed
        self.assertEqual(got['kept'], 'gym')     # not made (the server said no): the answers stay for next time

    def test_your_time_marks_days_then_previews_them_and_shows_events(self):
        def marks(d):
            d['your_time'] = {'2099-01-01': dict(max_h=0, sport='any', slots=2, notes='far away')}
        got = self.run_js("""$('#tab-plan').click(); const days=$$('#yt-cal [data-day]'), a=days[0], b=days[1];
            const db=b.dataset.day; a.dispatchEvent(new PointerEvent('pointerdown',{bubbles:true}));
            $(`#yt-cal [data-day="${db}"]`).dispatchEvent(new PointerEvent('pointerover',{bubbles:true}));   // drawn again: look it up
            dispatchEvent(new PointerEvent('pointerup')); await wait(20);
            const sel=$$('#yt-cal .yt-day.sel').length, panel=!$('#yt-cal .yt-panel').hidden;
            $('#yt-cal input[value=lim]').click(); const hrs=$$('#yt-cal .yt-panel input[type=number]')[0]; hrs.value='1.5';
            $$('#yt-cal .yt-panel input[type=text]')[0].value='work dinner'; $$('#yt-cal .yt-panel .tl-acts button').at(-1).click(); await wait(20);
            const pend=$$('#yt-cal .yt-day.pending').length, bar=txt('#yt-cal .yt-bar span');
            $$('#yt-cal .yt-bar button').at(-1).click(); await wait(50);
            return {sel, panel, pend, bar, days:[a.dataset.day, b.dataset.day], sent:__sent.at(-1), list:txt('#yt-cal .yt-list')}""", marks, live=True)
        self.assertEqual((got['sel'], got['panel'], got['pend']), (2, True, 2))
        self.assertEqual(got['bar'], '2 days changed, not saved yet')
        v = dict(max_h=1.5, sport='any', slots=2, notes='work dinner')
        self.assertEqual(got['sent'], dict(days={got['days'][0]: v, got['days'][1]: v}, apply=False))
        self.assertIn("Thu 1 Jan can't train (far away)", got['list'])   # 1 Jan 2099
        cancel = self.run_js("""$('#tab-plan').click(); const a=$$('#yt-cal [data-day]')[0];
            a.dispatchEvent(new PointerEvent('pointerdown',{bubbles:true})); dispatchEvent(new PointerEvent('pointercancel'));
            dispatchEvent(new PointerEvent('pointerup')); await wait(20);
            return [$$('#yt-cal .yt-day.sel').length, !$('#yt-cal .yt-panel').hidden]""", live=True)
        self.assertEqual(cancel, [0, False])   # a cancelled touch: nothing chosen, no panel
        ro = self.run_js("$('#tab-plan').click(); return [$$('#yt-cal [data-day]').length, txt('#yt-desc')]")
        self.assertEqual(ro[0], 0)                       # a saved copy only shows
        self.assertIn('tl availability set', ro[1])
        evs = self.run_js("""$('#tab-plan').click(); return $$('#yt-cal .yt-ev').length""",
                          lambda d: d['calendar'].append(dict(name='Away', type='travel', start=d['as_of'], end='2100-01-01', limits='only:run')))
        self.assertGreater(evs, 20)                      # a trip over every day shown

    CALENDAR = """const day=(k,s,e)=>({key:k,start:s,end:e,first:s.slice(0,10),last:e.slice(0,10)}), it=(key,title,state,dates,kw={})=>({key,title,state,rank:2,series:false,part_of:null,all_day:false,free:false,calendars:['Home'],during:null,dates,...kw});
        window.__calendar={fetched:'2098-12-30T08:00:00',until:'2099-06-30',calendars:[{tag:'t',name:'Home',used:true}],counts:{},items:[
          it('cal-a','Dinner <b>out</b>','new',[day('cal-a','2099-01-14T18:00','2099-01-14T21:00')]), it('cal-b','Bins','new',[day('cal-b','2099-01-15','2099-01-15')],{all_day:true,rank:3}),
          it('cal-c','Yoga','new',[day('cal-c/2099-01-05','2099-01-05T18:00','2099-01-05T19:00'),day('cal-c/2099-01-12','2099-01-12T18:00','2099-01-12T19:00')],{series:true}),
          it('cal-d','Show','changed',[day('cal-d','2099-02-03T19:00','2099-02-03T22:00')],{chosen:{choice:'off',max_h:'',sport:'',slots:''},words:"can't train, 2099-02-02",was:{start:'2099-02-02T19:00',end:'2099-02-02T22:00'},moved:['2099-02-03','2099-02-03']}),
          it('cal-e','Visit','gone',[day('cal-e','2099-03-01','2099-03-01')],{all_day:true,chosen:{choice:'show'},words:'on the plan calendar only'}), it('cal-g','Class','set',[day('cal-g','2099-04-01T19:00','2099-04-01T22:00')],{chosen:{choice:'limit',max_h:'2',sport:'run',slots:'1',dates:[['2099-04-02','2099-04-02']]},words:'up to 2 h'}), it('cal-f','Old','ignored',[day('cal-f','2099-03-02','2099-03-02')],{all_day:true})]};
        const row=n=>$$('#mc-list .mc-row').find(r=>r.querySelector('b').textContent.startsWith(n)), set=(e,v)=>{e.value=v;e.dispatchEvent(new Event('change'))}, tap=(n,b)=>[...row(n).querySelectorAll('button')].find(x=>x.textContent===b).click(),
          bar=t=>$$('#mc-list .yt-bar button').find(b=>b.textContent.startsWith(t)); $('#tab-plan').click(); await wait(100);"""

    def test_my_calendar_chooses_events_and_ignores_the_rest(self):
        got = self.run_js(self.CALENDAR + """const out={order:$$('#mc-list .mc-main b').map(b=>b.textContent), menu:$$('#nav-list .label').some(x=>x.textContent==='My calendar')};
            set(row('Dinner').querySelector('.mc-pick'),'limit'); set(row('Dinner').querySelector('.mc-more input'),'1.5'); row('Dinner').querySelector('.mc-one input').click();
            set(row('Yoga').querySelectorAll('.mc-date .mc-pick')[1],'off'); out.series=[...row('Yoga').querySelector('.mc-pick').options].map(o=>o.value);
            tap('Show','Move with it'); tap('Visit','Take it out'); set(row('Class').querySelector('.mc-pick'),'limit'); set(row('Class').querySelector('.mc-more input'),'3'); out.bar=txt('#mc-list .yt-bar span');
            bar('Save, and ignore').click(); await wait(50); out.sent=__sent.at(-1); return out""", live=True)
        self.assertEqual(got['order'], ['Show', 'Visit', 'Dinner <b>out</b>', 'Yoga', 'Bins', 'Class'])   # changed first, then the likeliest; the ignored aren't shown
        self.assertTrue(got['menu'])
        self.assertNotIn('trip', got['series'])
        self.assertEqual(got['bar'], '5 chosen, not saved yet')
        self.assertEqual(got['sent'], dict(apply=False, ignore=['cal-b'], events={   # not Yoga: one of its dates was chosen
            'cal-a': dict(choice='limit', max_h='1.5', sport='any', slots=1), 'cal-c/2099-01-12': dict(choice='off'),
            'cal-d': dict(choice='off', first='2099-02-03', last='2099-02-03'), 'cal-e': dict(choice='clear'),
            'cal-g': dict(choice='limit', max_h='3', sport='run', slots=1, first='2099-04-02', last='2099-04-02')}))   # what isn't changed stays

    def test_my_calendar_keeps_a_trips_limits_unless_changed(self):
        got = self.run_js(self.CALENDAR.replace("choice:'limit',max_h:'2',sport:'run',slots:'1'", "choice:'trip',max_h:'',sport:'',slots:''") + """set(row('Class').querySelector('.mc-pick'),'trip');
            const sel=()=>[...row('Class').querySelectorAll('.mc-more select')], out={shown:sel().map(e=>e.value)}; set(sel()[1],'only:run'); set(sel()[1],'same');
            bar('Preview').click(); await wait(50); out.sent=__sent.at(-1).events; return out""", live=True)
        self.assertEqual(got['shown'], ['same', 'same'])
        self.assertEqual(got['sent'], {'cal-g': dict(choice='trip', first='2099-04-02', last='2099-04-02')})

    def test_the_file_has_only_the_chosen_events_and_no_list(self):
        def chosen(d):
            d['my_calendar'] = [dict(title='Dinner', words="can't train", days=[[d['as_of'], d['as_of']]])]
        got = self.run_js("""$('#tab-plan').click(); await wait(20); return [$('#sec-mycal').hidden, $$('#nav-list .label').some(x=>x.textContent==='My calendar'), $$('#cal .cal-ev.mine').map(e=>e.textContent)]""", chosen)
        self.assertEqual(got, [True, False, ['Dinner']])
        empty = self.run_js("$('#tab-plan').click(); await wait(100); return txt('#mc-list')", live=True)
        self.assertIn('Connections', empty)

    def test_my_calendar_fits_a_phone(self):
        got = self.run_js(self.CALENDAR + """set(row('Dinner').querySelector('.mc-pick'),'limit'); row('Yoga').querySelector('summary').click(); await wait(30);
            return $$('#sec-mycal *').filter(e=>{const r=e.getBoundingClientRect();return r.width&&r.right>innerWidth+1}).map(e=>e.className)""", live=True, width=390)
        self.assertEqual(got, [])

    def test_a_day_of_the_month_opens_its_week_from_the_keyboard(self):
        got = self.run_js("localStorage.clear(); $('#tab-plan').click(); Array.from($$('button')).find(b => b.textContent === 'Month').click(); await wait(20); const days = $$('#cal [role=button]'), day = days[10]; day.dispatchEvent(new KeyboardEvent('keydown', {key: 'Enter', bubbles: true})); await wait(20); return [days.length > 27, day.tabIndex, Array.from($$('button[aria-pressed=true]')).map(b => b.textContent).includes('Week')]")
        self.assertEqual(got, [True, 0, True])

    def test_a_withdrawn_race_is_not_offered_or_aimed_at(self):
        def dns(d):
            for e in d['calendar']:
                if e['name'] == 'Mountain 100':
                    e.update(start='2126-04-25', end='2126-04-26', status='dns')
        self.assertEqual(self.run_js("localStorage.clear(); menu('Make a new plan'); await wait(50); return $$('#pb-dlg input[name=pb-goal]').map(x=>x.value)", dns, live=True),
                         ['race', 'ftp', 'pace', 'fitness'])   # no race or test of yours to choose

        def dns_soon(d):
            for e in d['calendar']:
                if e['name'] == 'Mountain 100':
                    e.update(start='2026-06-25', end='2026-06-25', status='dns')
        self.assertIn('26 Apr 2026', self.run_js("return txt('#pmc-zoom-label')", dns_soon))   # the plan's end

    # ---- what it says
    def test_a_finished_plan_says_so(self):
        def over(d):
            back = lambda s: str(date.fromisoformat(s) - timedelta(days=60))
            for p in d['plan']:
                p['date'] = back(p['date'])
            d['plan_info'].update(start=d['plan'][0]['date'], end=d['plan'][-1]['date'], started=True, finished=True, current_week=3)
        tile, title = self.run_js("return [$$('.tile').at(-1).textContent,txt('#pl-title')]", over)
        self.assertIn('Finished', tile)
        self.assertIn('finished', title)

    def test_each_change_is_beside_what_it_changes(self):
        got = self.run_js("""await wait(100); const where=id=>$$(id+' .sec-btn').map(x=>x.dataset.act);
            const out={ev:where('#ev-acts'),act:where('#act-acts'),cal:where('#cal-acts'),plan:where('#plan-acts'),tile:where('#tiles'),pending:$('#tl-pending').hidden};
            $('#ev-acts .sec-btn').click(); out.form=$('#tl-dlg').open && $('#tl-dlg').textContent.includes('Name'); return out""", live=True)
        self.assertEqual(got['ev'], ['+ Add event'])
        self.assertEqual(got['act'], ['+ Add a session you did'])
        self.assertEqual(got['cal'], ['+ Add session', 'Adapt', 'Undo'])
        self.assertEqual(got['plan'][-1], '+ New plan')
        self.assertIn('Record a new one', got['tile'])
        self.assertTrue(got['form'])
        self.assertTrue(got['pending'])     # nothing is waiting... until something is:
        n = self.run_js("await wait(100); return [$('#tl-pending').hidden,$('#tl-pending').textContent]", live=True,
                        page=self.page.replace('<head>', "<head><script>window.__pending=[{id:'a'},{id:'b'}]</script>", 1))
        self.assertEqual(n, [False, '2 changes waiting for your yes'])
        self.assertEqual(self.run_js("return $$('.sec-btn').length"), 0)     # a saved copy: none

    def test_no_plan_no_calendar_in_the_menu(self):
        names, current = self.run_js("""const a=$$('#nav-list a'); return [a.map(x=>x.textContent),
            a.filter(x=>x.getAttribute('aria-current')==='true').map(x=>x.textContent)]""", page=self.no_plan)
        self.assertNotIn('Plan calendar', names)
        self.assertNotEqual(current, [])

    # ---- the canvas (ADR 0085)
    LAYOUT = """const ids=()=>$$('#canvas>.mod').filter(m=>m.offsetParent).map(m=>m.id.slice(4)), tab=k=>$('#tab-'+k).click(),
        bar=id=>$('#sec-'+id+'>.mod-bar'), w=id=>+$('#sec-'+id).style.getPropertyValue('--w'), saved=()=>(window.__laid||[]).at(-1)?.layout??null, box=e=>e.getBoundingClientRect(),
        fire=(n,e,x,y)=>e.dispatchEvent(new PointerEvent(n,{bubbles:true,cancelable:true,pointerId:1,pointerType:'mouse',button:0,clientX:x,clientY:y})),
        grab=id=>{const g=bar(id).querySelector('.mod-grip'),r=box(g); fire('pointerdown',g,r.left+5,r.top+5); fire('pointermove',window,r.left+20,r.top+20)},
        over=(x,y)=>fire('pointermove',window,x,y), drop=(x,y)=>{over(x,y); fire('pointerup',window,x,y)};
        """

    def test_the_tiles_fill_the_page_until_they_are_moved(self):
        got = self.run_js(self.LAYOUT + """tab('health'); const ids0=ids(), right=box($('#canvas')).right, rows={};
            for(const id of ids0){const r=box($('#sec-'+id)); (rows[Math.round(r.top)]??=[]).push(r.right)}
            return {ids:ids0, full:Object.values(rows).every(r=>Math.abs(Math.max(...r)-right)<1), bars:$$('.mod-bar').length, bar:$('#lay-bar').hidden, saved:saved()}""", live=True)
        self.assertEqual(got, dict(ids=['hrv', 'rhr', 'sleep', 'sleepscore', 'weight', 'injuries', 'alcohol'], full=True, bars=0, bar=True, saved=None))

    def test_a_tile_moves_by_its_buttons_and_by_the_arrow_keys(self):
        got = self.run_js(self.LAYOUT + """tab('health'); $('#lay-btn').click(); const out={first:bar('hrv').querySelector('[data-step="-1"]').disabled, inert:$('#card-hrv').inert};
            bar('hrv').querySelector('[data-step="1"]').click(); out.later=ids(); out.focus=document.activeElement===bar('hrv').querySelector('[data-step="1"]'); out.said=txt('#lay-say');
            const g=bar('hrv').querySelector('.mod-grip'); g.focus(); g.dispatchEvent(new KeyboardEvent('keydown',{key:'ArrowUp',bubbles:true})); await wait(20); out.keys=[ids()[0],document.activeElement===g,saved()];
            bar('hrv').querySelector('[data-w="12"]').click(); await wait(20); out.wide=[w('hrv'),w('rhr'),saved().w];
            const p=bar('weight').querySelector('select'); p.value='today'; p.dispatchEvent(new Event('change')); out.left=ids(); out.on=document.activeElement.className;
            $('#lay-done').click(); out.done=[$$('.mod-bar').length,$('#card-hrv').inert]; tab('today'); out.today=ids().at(-1); out.range=$('#range').hidden;
            out.menu=$$('#nav-list .label').at(-1).textContent; await wait(20); out.sent=__laid.map(b=>b.done); return out""", live=True)
        self.assertEqual((got['sent'][-1], sum(got['sent'])), (True, 1))   # the file is drawn again once, when they have finished
        self.assertEqual((got['first'], got['inert'], got['later'][:2], got['focus']), (True, True, ['rhr', 'hrv'], True))
        self.assertEqual(got['said'], 'Overnight HRV: Health, 2 of 7')
        self.assertEqual(got['keys'], ['hrv', True, None])      # back where it was made: nothing to remember
        self.assertEqual(got['wide'], [12, 6, {'sec-hrv': 12}])
        self.assertEqual(got['left'], ['hrv', 'rhr', 'sleep', 'sleepscore', 'injuries', 'alcohol'])
        self.assertEqual((got['on'], got['done']), ('mod-grip', [0, False]))
        self.assertEqual((got['today'], got['menu'], got['range']), ('weight', 'Weight', False))   # it brings the date range with it

    def test_a_tile_is_dragged_within_a_page_beside_another_and_to_a_page(self):
        got = self.run_js(self.LAYOUT + """tab('progress'); $('#lay-btn').click(); const out={};
            grab('volume'); let r=box($('#sec-pmc')); over(r.left+r.width/2,r.top+20); out.line=[$('.lay-line').hidden,$('.lay-ghost').textContent]; drop(r.left+r.width/2,r.top+20); out.above=ids().slice(0,2);
            grab('volume'); r=box($('#sec-pmc')); drop(r.right-20,r.top+80); out.beside=[ids().slice(0,2),w('pmc'),w('volume'),box($('#sec-pmc')).top===box($('#sec-volume')).top];
            grab('volume'); over(300,400); window.dispatchEvent(new KeyboardEvent('keydown',{key:'Escape'})); out.escape=[ids().slice(0,2),!!$('.lifted'),$('#lay-bar').hidden];
            grab('volume'); r=box($('#tab-health')); drop(r.left+5,r.top+5); out.sent=[ids().includes('volume'),$('#tabs [aria-selected=true]').dataset.tab];
            $('#lay-undo').click(); out.undone=ids().slice(0,2);
            grab('volume'); r=box($('#tab-health')); over(r.left+5,r.top+5); await wait(800); out.opened=$('#tabs [aria-selected=true]').dataset.tab; r=box($('#sec-hrv')); drop(r.left+4,r.top+60); out.placed=ids().slice(0,3);
            $('#lay-reset').click(); out.reset=ids(); tab('progress'); out.home=ids().slice(0,2); $('#lay-reset-all').click(); await wait(20); out.saved=saved(); $('#lay-undo').click(); out.back=w('pmc'); return out""", live=True)
        self.assertEqual(got['line'], [False, 'Weekly volume'])
        self.assertEqual(got['above'], ['volume', 'pmc'])
        self.assertEqual(got['beside'], [['pmc', 'volume'], 6, 6, True])
        self.assertEqual(got['escape'], [['pmc', 'volume'], False, False])
        self.assertEqual(got['sent'], [False, 'progress'])
        self.assertEqual(got['undone'], ['pmc', 'volume'])
        self.assertEqual((got['opened'], got['placed']), ('health', ['volume', 'hrv', 'rhr']))
        self.assertEqual(got['reset'], ['hrv', 'rhr', 'sleep', 'sleepscore', 'weight', 'injuries', 'alcohol'])
        self.assertEqual((got['home'], got['saved'], got['back']), (['pmc', 'volume'], None, 6))

    def test_a_tiles_edge_snaps_to_the_widths_it_can_have(self):
        got = self.run_js(self.LAYOUT + """tab('progress'); $('#lay-btn').click(); const e=$('#sec-pmc>.mod-size'), c=box($('#canvas')), to=f=>{const y=box(e).top+9;
            fire('pointerdown',e,box(e).left,y); fire('pointermove',e,c.left+c.width*f,y); fire('pointerup',e,c.left+c.width*f,y); return w('pmc')};
            e.setPointerCapture=()=>{}; return [to(.7),to(.1),to(.97)]""", live=True)
        self.assertEqual(got, [8, 6, 12])     # never as narrow as the fitness chart can't be

    def test_a_page_emptied_is_hidden_but_not_while_editing(self):
        got = self.run_js(self.LAYOUT + """tab('health'); $('#lay-btn').click(); for(const id of ids()){const p=bar(id).querySelector('select'); p.value='today'; p.dispatchEvent(new Event('change'))}
            const out={empty:[$('#canvas-empty').hidden,$('#tab-health').hidden]}; $('#lay-done').click(); out.done=[$('#tab-health').hidden,$('#phone-bar [data-page=health]').hidden,$('#canvas-empty').hidden,$('#tabs [aria-selected=true]').dataset.tab,ids().at(-1)]; return out""", live=True)
        self.assertEqual(got, dict(empty=[False, False], done=[True, True, True, 'today', 'alcohol']))

    def test_the_log_and_the_tools_stay_as_they_are(self):
        got = self.run_js(self.LAYOUT + """const out={button:['today','plan','progress','health','log','data'].map(k=>{tab(k); return !$('#lay-btn').hidden})};
            tab('health'); $('#lay-btn').click(); out.pages=[...bar('hrv').querySelectorAll('option')].map(o=>o.value); out.bars=$$('#sec-tools>.mod-bar,#sec-activities>.mod-bar').length;
            grab('hrv'); const r=box($('#tab-data')); over(r.left+5,r.top+5); await wait(800); out.held=$('#tabs [aria-selected=true]').dataset.tab; drop(r.left+5,r.top+5); out.dropped=[ids()[0],saved()];
            tab('data'); out.left=[$('#lay-bar').hidden,$$('.mod-bar').length,$('#sec-tools').children[0].inert,$('#tabs [aria-selected=true]').dataset.tab]; return out""", live=True)
        self.assertEqual(got, dict(button=[True] * 4 + [False] * 2, pages=['today', 'plan', 'progress', 'health'], bars=0, held='health', dropped=['hrv', None],
                                   left=[True, 0, False, 'data']))
        got = self.run_js(self.LAYOUT + "tab('data'); const d=ids(); tab('health'); return [d.slice(0,2), w('tools'), ids().includes('hrv'), ids().includes('tools')]", lambda d: d.update(
            layout=dict(v=1, tabs=dict(data=['sec-tools', 'sec-hrv'], health=['sec-tools']), w={'sec-tools': 6})))   # one saved before
        self.assertEqual(got, [['connections', 'tools'], 12, True, False])

    def test_a_saved_layout_is_used_and_what_it_cannot_say_is_left_out(self):
        seen = lambda saved, js: self.run_js(self.LAYOUT + js, lambda d: d.update(layout=saved))
        got = seen(dict(v=1, tabs=dict(health=['sec-weight', 'gone', 'sec-hrv', 'sec-hrv'], nowhere=['sec-rhr']), w={'sec-hrv': 12, 'sec-rhr': 5, 'gone': 6}),
                   "tab('health'); return [ids(), w('hrv')]")
        self.assertEqual(got, [['weight', 'hrv', 'rhr', 'sleep', 'sleepscore'], 12])   # tiles it doesn't name follow their neighbours
        for bad in ('x', [1], dict(tabs=3, w=[2]), dict(tabs=dict(health='sec-hrv'))):
            self.assertEqual(seen(bad, "tab('health'); return ids()"), ['hrv', 'rhr', 'sleep', 'sleepscore', 'weight'], bad)

    def test_a_layout_that_is_not_saved_says_so(self):
        got = self.run_js(self.LAYOUT + """window.__refuse=true; tab('health'); $('#lay-btn').click(); bar('hrv').querySelector('[data-step="1"]').click(); await wait(20); const out=[txt('#lay-help')];
            window.__refuse=false; bar('hrv').querySelector('[data-step="1"]').click(); await wait(20); return [...out, txt('#lay-help').startsWith('Drag')]""", live=True)
        self.assertEqual(got, ['Not saved: the disk is full', True])

    def test_the_file_shows_the_layout_and_says_where_to_change_it(self):
        got = self.run_js(self.LAYOUT + """tab('health'); $('#lay-btn').click(); const seen=e=>box(e).height>0, out={ids:ids().slice(0,2), bars:$$('.mod-bar').length, says:txt('#lay-help').includes('tl serve'), buttons:$$('#lay-bar .btn').filter(seen).map(b=>b.textContent)};
            $('#lay-done').click(); out.closed=$('#lay-bar').hidden; return out""", lambda d: d.update(layout=dict(v=1, tabs=dict(health=['sec-weight', 'sec-hrv']), w={})))
        self.assertEqual(got, dict(ids=['weight', 'hrv'], bars=0, says=True, buttons=['Done'], closed=True))

    def test_the_layout_is_edited_on_a_phone_with_buttons(self):
        got = self.run_js(self.LAYOUT + """$('#phone-bar [data-page=health]').click(); $('#disp-btn').click(); $('#lay-btn').click(); await wait(50);
            const seen=e=>box(e).height>0, out={widths:$$('.mod-widths').filter(seen).length, fits:document.documentElement.scrollWidth<=innerWidth, small:$$('.mod-bar button').filter(e=>seen(e)&&box(e).height<44).length};
            bar('hrv').querySelector('[data-step="1"]').click(); out.ids=ids().slice(0,2); const b=box($('#lay-bar')); out.bar=b.left>=0&&b.right<=innerWidth&&b.bottom<=box($('#phone-bar')).top; return out""", live=True, width=390)
        self.assertEqual(got, dict(widths=0, fits=True, small=0, ids=['rhr', 'hrv'], bar=True))

    def test_six_pages_each_with_its_own_menu(self):
        def found(d):
            d['review'] = dict(findings=[dict(id='speed:garmin:1', check='speed', date=d['as_of'], uids=['garmin:1'], names=['Ride'],
                                             message='Ride: 90 km in 60 min')], corrections=[], manual=[], problems=[], older=0, reviewed=0, more=0)
        menus, tabs, shown = self.run_js("""const menus={}; for(const b of $$('#tabs button')){b.click(); menus[b.dataset.tab]=$$('#nav-list a').map(x=>x.textContent)}
            return [menus, $$('#tabs button').map(x=>x.textContent), [!!$('#sec-review').offsetParent, !!$('#sec-pmc').offsetParent, txt('#review-findings')]]""", found)
        self.assertEqual(tabs, ['Today', 'Plan', 'Progress', 'Health', 'Activity log', 'Data & tools1'])
        self.assertEqual(menus['progress'][:2], ['Fitness & form', 'Weekly volume'])
        self.assertEqual(menus['log'], ['Activities'])
        self.assertIn('Races & events', menus['plan'])
        self.assertIn('Tools', menus['data'])
        every = [x for m in menus.values() for x in m]
        self.assertEqual(len(every), len(set(every)))      # each section is on one page
        self.assertEqual(shown[:2], [True, False])
        self.assertIn('tl check ok speed:garmin:1', shown[2])

    def test_how_hard_it_felt_is_beside_the_load_once_something_is_rated(self):
        def rated(d):
            day, a = d['as_of'], next(x for x in d['recent'] if x['group'] == 'bike')
            a.update(start=day + ' 07:00', hours='1.0', tss='50', rated_effort='6', rated_feel='2', rated_source='garmin')
            row = dict(sport='bike', hours=1, planned_tss=50, structure='', why='', work=None, key=False, slot=1)
            d['plan_info']['sessions'] = {day: [dict(row, session='Easy ride', did=dict(result='done', score=99, uid=a['uid'], parts=dict(time=99, tss=99)))]}
            d['plan_info']['start'] = day
        js = """$('#tab-log').click(); const heads=$$('#recent th').map(x=>x.textContent.replace(/[▲▼]/,'').trim()), at=(n)=>heads.indexOf(n);
            const out={effort:heads.filter(x=>x==='Effort').length,feel:at('Feel')>=0};
            if(at('Effort')>=0){ const cells=$$('#recent tbody tr').map(r=>[r.children[at('Effort')].textContent,r.children[at('Feel')].textContent]); out.rated=cells.filter(c=>c[0]!=='–'); }
            const b=$('#cal button.st'); if(b){ b.click(); out.pop=txt('.did-felt'); } return out"""
        self.assertEqual(self.run_js(js, rated), dict(effort=1, feel=True, rated=[['6/10', 'Weak']], pop='You rated it in Garmin: Effort 6 out of 10 · felt weak'))
        self.assertEqual(self.run_js(js.split("const b=")[0] + 'return out'), dict(effort=0, feel=False))

    def test_the_activity_columns_are_chosen_in_the_browser(self):
        def some(d):
            d['recent'][0].update(max_hr='181', best_300s_w='300', new_field_s='5400')
            d['activity_fields']['new_field_s'] = ['number', 's', 'A field no column was written for']
            for a in d['recent']:
                a['recorded'], a['rpe'] = '', ''
            d['older']['rows'] = []
        first, ticked, saved, again, off = self.run_js("""$('#tab-log').click();
            const heads=()=>$$('#recent th').map(x=>x.textContent.replace(/[▲▼]/,'')), first=heads(), key='training-dashboard-activity-columns';
            const tick=id=>$(`#col-pick [data-col="${id}"]`).click(); $('#recent .col-btn').click();
            for(const id of ['max_hr','best_300s_w','new_field_s','method']) tick(id);
            const row=heads().map((x,i)=>[x,$$('#recent tbody tr')[0].children[i].textContent]), saved=JSON.parse(localStorage.getItem(key));
            const off=['rec','rpe'].map(id=>$(`#col-pick [data-col="${id}"]`).disabled);
            $$('#col-pick button')[0].click(); return [first,Object.fromEntries(row),saved,heads(),off]""", some)
        self.assertEqual(first[:4], ['Date', 'Activity', 'Type', 'Time'])
        self.assertIn('Method', first)
        self.assertFalse({'Max HR', 'Recorded', 'New field'} & set(first))
        self.assertEqual([ticked[k] for k in ('Max HR', 'Best 5 min', 'New field')], ['181', '300', '1:30'])
        self.assertNotIn('Method', ticked)
        self.assertEqual(saved, dict(on=['max_hr', 'best_300s_w', 'new_field_s'], off=['method']))
        self.assertEqual(again, first)     # back to the defaults
        self.assertEqual(off, [True, True])   # no session has any

    def test_the_activity_log_has_every_session_by_page_and_date(self):
        def many(d):
            row = dict(uid='garmin:7', start='', name='', type='run', group='run', hours='1', km='10', tss='50', source='garmin+strava',
                       source_ids='garmin:7 strava:8 strava:20190101T070000', corrected='tss', max_hr='181')
            d['older'] = dict(cols=list(row), rows=[list(dict(row, start=f'2019-{m:02d}-{day:02d}T07:00', name=f'Old {m}-{day}').values())
                                                    for m in (3, 2, 1) for day in range(28, 0, -1)])
        n = len(self.data['recent'])
        got = self.run_js("""$('#tab-log').click(); const names=()=>$$('#recent tbody tr').map(x=>x.children[1].textContent), bar=()=>txt('#recent .act-bar span');
            const out={first:[names().length,bar()]}, press=t=>$$('#recent .act-pager button').find(x=>x.textContent===t).click();
            const set=(id,v)=>{$(id).value=v; $(id).dispatchEvent(new Event('change'))};
            press('Next'); out.next=[bar(),txt('#recent .act-pager')];
            set('#act-from','2019-02-10'); set('#act-to','2019-02-12'); out.dates=[bar(),names()];
            out.links=[...$$('#recent tbody tr')[0].querySelectorAll('.src-links a')].map(x=>x.href); out.date=$$('#recent tbody td')[0].textContent;
            set('#act-from','0002-02-10'); out.typing=bar(); set('#act-to','2019-02-01'); out.wrong=txt('#recent tbody');
            $('#act-clear').click(); out.all=[bar(),$('#act-from').value,$('#act-clear').hidden];
            $('#tab-progress').click(); await wait(100); const w=$('#weekly svg'), b=w.getBoundingClientRect();
            const before=$('#act-from').value, hit=[...w.querySelectorAll('rect')].find(x=>x.style.cursor==='pointer');
            for(let x=b.right-20; x>b.left && !$('#wk-pick a'); x-=15) hit.dispatchEvent(new MouseEvent('click',{bubbles:true,clientX:x,clientY:b.top+60}));
            const said=txt('#wk-pick'), still=$('#act-from').value===before; $('#wk-pick a').click();
            out.week=[$('#act-from').value,$('#act-to').value,said,still]; return out""", many)
        total = n + 84
        self.assertEqual(got['first'], [25, f'1–25 of {total} activities'])
        self.assertEqual(got['next'][0], f'26–50 of {total} activities')
        self.assertIn('Page 2 of', got['next'][1])
        self.assertEqual(got['dates'], ['3 activities', [f'Old 2-{x}CORRECTED' for x in (12, 11, 10)]])
        self.assertEqual(got['links'], ['https://connect.garmin.com/modern/activity/7', 'https://www.strava.com/activities/8'])
        self.assertIn('2019', got['date'])
        self.assertEqual(got['typing'], '3 activities')     # a half-typed year changes nothing
        self.assertEqual(got['wrong'], 'The first date is after the last.')
        self.assertEqual(got['all'], [f'1–25 of {total} activities', '', True])
        monday, sunday, said, still = got['week']
        self.assertTrue(still)     # picking a week alone leaves the log's own filters
        self.assertEqual((date.fromisoformat(monday).weekday(), date.fromisoformat(sunday) - date.fromisoformat(monday)), (0, timedelta(6)))
        self.assertIn('in the activity log', said)

    def test_the_activity_log_filters_by_text_sport_kind_and_year(self):
        def two(d):
            rows = [dict(uid='garmin:1', start='2019-05-01T07:00', name='Hill reps', type='trail_run', group='run', hours='1', tss='50', device='Watch 9'),
                    dict(uid='garmin:2', start='2018-05-01T07:00', name='Hill ride', type='ride', group='bike', hours='1', tss='50', device='Edge')]
            d['older'] = dict(cols=list(rows[0]), rows=[list(x.values()) for x in rows])
        got = self.run_js("""$('#tab-log').click(); const out={}, names=()=>$$('#recent tbody tr').map(x=>x.children[1]?.textContent);
            const set=(id,v,e='change')=>{$(id).value=v; $(id).dispatchEvent(new Event(e))}, see=(k,id,v,e)=>{set(id,v,e); out[k]=names(); $('#act-clear').click()};
            see('text','#act-q','hill','input'); see('words','#act-q','WATCH hill','input'); see('type','#act-sport','type:trail_run'); see('year','#act-when','2018');
            set('#act-q','hill','input'); set('#act-sport','bike'); out.both=names(); out.events=$$('#events tbody tr').length;
            set('#act-kind','race'); out.none=txt('#recent tbody'); $('#act-clear').click(); out.cleared=[$('#act-q').value,$('#act-sport').value,$('#act-clear').hidden]; return out""", two)
        self.assertEqual(got['text'], ['Hill reps', 'Hill ride'])
        self.assertEqual(got['words'], ['Hill reps'])
        self.assertEqual(got['type'], ['Hill reps'])
        self.assertEqual(got['year'], ['Hill ride'])
        self.assertEqual(got['both'], ['Hill ride'])
        self.assertGreater(got['events'], 1)     # the events have filters of their own
        self.assertEqual(got['none'], 'No activities match these filters.')
        self.assertEqual(got['cleared'], ['', '', True])

    def test_the_events_list_is_upcoming_ongoing_and_the_last_five(self):
        def many(d):
            e = next(e for e in d['calendar'] if e['start'] <= d['as_of'])
            d['calendar'] = [dict(e, id=f'x{i}', name=f'Past {i}', start=f'2025-0{i}-01', end=f'2025-0{i}-01') for i in range(1, 9)] + [
                dict(e, id='now', name='Long trip', start='2024-01-01', end='2027-01-01'), dict(e, id='up', name='Next', start='2026-12-01', end='2026-12-01')]
        few, label, every, dated, button = self.run_js("""const names=()=>$$('#events tbody tr:not(.div)').map(x=>x.children[2].textContent), more=()=>$('#events .ev-more .btn');
            const few=names(), label=more().textContent; more().click(); const every=names().length; more().click();
            $('#ev-from').value='2025-01-01'; $('#ev-from').dispatchEvent(new Event('change')); $('#ev-to').value='2025-02-15'; $('#ev-to').dispatchEvent(new Event('change'));
            return [few,label,every,names(),!!more()]""", many)
        self.assertEqual(few, ['Next', *(f'Past {i}' for i in (8, 7, 6, 5, 4)), 'Long trip'])
        self.assertEqual((label, every), ('Show all 10', 10))
        self.assertEqual((dated, button), (['Past 2', 'Past 1', 'Long trip'], False))     # every match, a long one by any of its days

    def test_a_saved_choice_of_columns_is_used_and_a_damaged_one_ignored(self):
        for text, shown in (('{"on":["avgp","gone"],"off":["type"]}', True), ('{"on":7}', False), ('null', False), ('{', False)):
            with self.subTest(text=text):
                page = self.page.replace('<head>', f"<head><script>localStorage.setItem('training-dashboard-activity-columns','{text}')</script>", 1)
                heads = self.run_js("return $$('#recent th').map(x=>x.textContent)", page=page)
                self.assertEqual(('Avg power' in heads, 'Type' in heads), (shown, not shown))

    def test_a_link_to_a_section_opens_its_page(self):
        for link, tab in (('sec-activities', 'Activity log'), ('progress', 'Progress'), ('training', 'Today'), ('tools', 'Data & tools'),
                          ('sec-plan-week', 'Plan'), ('nowhere', 'Today')):      # with links from before the pages changed
            page = self.page.replace('<head>', f"<head><script>history.replaceState(null,'','#{link}')</script>", 1)
            self.assertEqual(self.run_js("return $$('#tabs [aria-selected=true]').map(x=>x.textContent)", page=page), [tab])

    def test_a_race_tomorrow_shows_todays_fitness_not_the_plans(self):
        def soon(d):
            for e in d['calendar']:
                if e['name'] == 'Mountain 100':
                    e.update(start='2026-04-01', end='2026-04-01')
        tile = self.run_js("return $$('.tile').map(x=>x.textContent).find(x=>/Next A race/.test(x))", soon)
        self.assertIn('going in', tile)
        self.assertNotIn('plan CTL', tile)

    def test_no_baseline_comparison_without_a_sleep_score(self):
        def blank(d):
            for s in d['sleep'][-9:]:
                s[1] = None
        tip = self.run_js("""$('#tab-health').click(); $('#range').children[0].click(); const e=$('#sl-score svg rect[tabindex]'), b=e.getBoundingClientRect();
            e.dispatchEvent(new PointerEvent('pointermove',{clientX:b.right-12,clientY:b.top+20,bubbles:true})); return txt('#tip')""", blank)
        self.assertIn('asleep', tip)
        self.assertNotIn('vs baseline', tip)

    def test_minutes_never_read_60(self):
        def near(d):
            for s in d['sleep']:
                s[2] = 479.6
            for e in d['calendar']:
                if e['name'] == 'Spring sportive':
                    e['act_hours'] = 1.996
        sleep, events = self.run_js("return [$$('#sl-table td')[2].textContent,$$('#events td').map(x=>x.textContent)]", near)
        self.assertEqual(sleep, '8h 00m')
        self.assertIn('2:00', events)

    # ---- charts
    def test_a_high_resting_hr_baseline_is_on_the_chart(self):
        y = self.run_js("return Number($('#rhr svg line[stroke-dasharray]').getAttribute('y1'))", lambda d: d.update(rhr_baseline=62))
        self.assertGreater(y, 0)

    def test_every_power_window_has_a_colour_and_low_power_has_a_grid(self):
        def many(d):
            d['power_curve'] = [dict(name=f'W{i}', sport='bike', values=[140 - i, 120 - i, 100 - i, 80 - i, 60 - i]) for i in range(9)]
        strokes, labels = self.run_js("return [$$('#pc path').map(p=>p.getAttribute('stroke')),$$('#pc text').map(x=>x.textContent)]", many)
        self.assertEqual(len(strokes), 9)
        self.assertTrue(all(s.startswith('#') for s in strokes), strokes)
        self.assertIn('100', labels)

    def test_a_short_history_fills_the_chart_and_resets(self):
        js = """const b=[$('#pmc-reset').hidden,txt('#pmc-zoom-label')]; $('#pmc-nav .nav-win').dispatchEvent(new KeyboardEvent('keydown',{key:'ArrowUp',bubbles:true}));
            await wait(100); const z=$('#pmc-reset').hidden; $('#pmc-reset').click(); await wait(100); return [...b,z,$('#pmc-reset').hidden]"""
        self.assertEqual(self.run_js(js, lambda d: d.update(daily=d['daily'][-21:])),
                         [True, 'Showing 11 Mar 2026 – 29 Apr 2026 · 50 days', False, True])

        def first_day(d):   # one day of data and nothing ahead
            d.update(daily=d['daily'][-1:], calendar=[], plan=[], plan_info=None)
        self.assertIn('8 days', self.run_js("return txt('#pmc-zoom-label')", first_day))


@unittest.skipUnless(CHROME, 'needs Chrome')
class ChangeForm(unittest.TestCase):
    """The change form tl serve adds to the page."""
    setUpClass = classmethod(Page.setUpClass.__func__)
    run_js, flu = Page.run_js, Page.flu
    REPLY = """const sent=[];window.fetch=async(u,o)=>{const b=JSON.parse(o.body);sent.push(b);return{json:async()=>({ok:true,
      result:{op:'events.add',summary:'S',warnings:['Saved, but broke'],changes:[{}],applied:!!b.apply&&DONE,preview:'key'+sent.length,
      ...(b.apply?EXTRA:{})}})}};menu('Undo');await wait(50);button('Apply').click();await wait(50);"""

    def test_apply_names_the_preview_and_shows_a_new_one(self):
        r = self.run_js(self.REPLY.replace('DONE', 'false').replace('EXTRA', "{note:'New preview'}")
                        + "button('Apply').click();await wait(50);return{sent,text:txt('#tl-dlg .tl-out')}", live=True)
        self.assertEqual([x.get('expect') for x in r['sent']], [None, 'key1', 'key2'])
        self.assertIn('New preview', r['text'])

    def test_it_says_what_a_long_change_is_doing(self):
        r = self.run_js("""window.fetch=async(u,o)=>{const b=JSON.parse(o.body); if(u.endsWith('progress'))return{json:async()=>({ok:true,result:{running:true,seconds:7,step:'Drawing the charts'}})};
            if(b.apply) await wait(2500); return{json:async()=>({ok:true,result:{op:'x',summary:'S',warnings:[],changes:[{}],applied:false,preview:'k'}})}};
            menu('Undo'); await wait(50); button('Apply').click(); await wait(1300); const said=txt('#tl-dlg .status'); await wait(2500); return [said, txt('#tl-dlg .status')]""", live=True)
        self.assertEqual(r, ['Drawing the charts… 7 s', ''])

    def test_a_saved_change_whose_analysis_failed_cannot_be_applied_again(self):
        r = self.run_js(self.REPLY.replace('DONE', 'true').replace('EXTRA', "{follow_up_error:'x'}")
                        + "return{text:txt('#tl-dlg .tl-out'),buttons:$$('#tl-dlg button').map(b=>b.textContent)}", live=True)
        self.assertIn('Saved, but broke', r['text'])
        self.assertEqual(r['buttons'], ['Close'])


# In real time, unlike the pages above: Chrome's virtual clock stops for the network but not while a file or blob is read,
# so a wait could run out at once. The page sends its result to the server; each wait allows 30 s, for a busy machine.
FIT_PROBE = """<script>window.__err=[];addEventListener('error',e=>__err.push(e.message));
addEventListener('unhandledrejection',e=>__err.push(String(e.reason)));</script>"""
FIT_TAIL = """<script>(async()=>{const $=s=>document.querySelector(s),$$=s=>[...document.querySelectorAll(s)],
wait=async(test)=>{for(const end=Date.now()+30000;!test();await new Promise(f=>setTimeout(f,50)))if(Date.now()>end)throw new Error('waited 30 s for '+test)},button=t=>$$('#tl-dlg button').find(x=>x.textContent===t);
let r;try{let blob=null;URL.createObjectURL=b=>{blob=b;return 'blob:x'};
HTMLAnchorElement.prototype.click=function(){blob.text().then(t=>{window.__saved=[this.download,t.slice(0,5)]})};
$$('#tool-list button').find(x=>x.textContent.startsWith('Work on a FIT file')).click();await wait(()=>$('#tl-dlg select'));
const bytes=Uint8Array.from(atob('B64'),c=>c.charCodeAt(0)),dt=new DataTransfer();dt.items.add(new File([bytes],'ride.fit'));
const pick=$('#tl-dlg input[type=file]');pick.files=dt.files;pick.dispatchEvent(new Event('change'));
await wait(()=>$('#tl-dlg .tl-out').textContent);const about=$('#tl-dlg .tl-out').textContent;
const sel=$('#tl-dlg select');sel.value='sport';sel.dispatchEvent(new Event('change'));
const sp=$('#tl-dlg [name=sport]');sp.value='virtual_ride';sp.dispatchEvent(new Event('input',{bubbles:true}));
button('Preview').click();await wait(()=>!button('Save').hidden||$('#tl-dlg .err'));
const shown=$$('#tl-dlg .tl-out')[1].textContent;button('Save').click();await wait(()=>window.__saved);
const saved=window.__saved;window.__saved=null;sel.value='convert:gpx';sel.dispatchEvent(new Event('change'));
button('Preview').click();await wait(()=>!button('Save').hidden||$('#tl-dlg .err'));button('Save').click();await wait(()=>window.__saved);
const gpx=window.__saved;sel.value='compare';sel.dispatchEvent(new Event('change'));const more=$$('#tl-dlg input[type=file]')[1];
const cmp={wide:$('#tl-dlg').classList.contains('wide'),multiple:more.multiple,label:more.parentElement.hidden?'':more.parentElement.textContent,fields:$$('#tl-dlg form [name]').map(x=>x.name)};
r={about,shown,saved,gpx,cmp}}catch(e){r='probe: '+e.stack}
fetch('/api/test/result',{method:'POST',headers:{'Content-Type':'application/json','X-TL-Token':TL.token},body:JSON.stringify({r,err:__err})})})()</script></body>"""


@unittest.skipUnless(CHROME, 'needs Chrome')
class FitFileUnderServe(unittest.TestCase):
    """The FIT tools' dialog against the real tl serve: a file picked, a change previewed and saved, then converted."""
    def test_pick_preview_save_and_convert(self):
        import base64, queue, threading
        from tests.helpers import fit_activity
        from trainingload.web import server
        with Folder() as f:
            page = f.page().replace('<head>', '<head>' + FIT_PROBE, 1)
            page = page.replace('</body>', FIT_TAIL.replace('B64', base64.b64encode(fit_activity().build()).decode()))
            files.write_text(f.paths.dashboard_copy, page)
            answers: queue.Queue = queue.Queue()

            class App(server.App):
                def run(self, name, q):
                    if name != 'test/result':
                        return super().run(name, q)
                    answers.put(q)
                    return 200, dict(ok=True)
            app = App(f.paths, lambda r: None)
            srv, port = server.make_server(app, 0)
            threading.Thread(target=srv.serve_forever, daemon=True).start()
            tmp = tempfile.mkdtemp(prefix='trainingload-test-')
            try:
                chrome = subprocess.Popen([CHROME, '--headless=new', '--disable-gpu', '--no-first-run', '--no-sandbox',
                                           '--disable-dev-shm-usage', f'--user-data-dir={tmp}/profile',
                                           '--window-size=1300,900', app.url(port)],
                                          stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
                try:
                    got = answers.get(timeout=60)
                except queue.Empty:
                    self.fail('the page gave no answer')
                finally:
                    chrome.terminate()
                    try:
                        chrome.wait(10)
                    except subprocess.TimeoutExpired:
                        chrome.kill()
                        chrome.wait()
            finally:
                srv.shutdown()
                srv.server_close()
                shutil.rmtree(tmp, ignore_errors=True)
        self.assertEqual(got['err'], [])
        r = got['r']
        self.assertIsInstance(r, dict, r)
        self.assertIn('70 records', r['about'], r)
        self.assertIn('virtual ride', r['shown'].replace('_', ' '))
        self.assertEqual(r['saved'][0], 'ride.sport.fit')
        self.assertIn(ord(r['saved'][1][0]), (12, 14))   # a FIT header's size: the new file's bytes came back
        self.assertEqual(r['gpx'], ['ride.gpx', '<?xml'])
        # compare (ADR 0055): a wide dialog that takes several more files and a range; tests/test_fit_compare draws it
        self.assertEqual(r['cmp'], dict(wide=True, multiple=True, fields=['begin', 'end'],
                                        label='The other devices’ files of the same ride (up to 3); the first file is the reference'))
