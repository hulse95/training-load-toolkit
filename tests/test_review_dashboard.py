"""Regression tests for the review of the dashboard layer: the page build, and the page itself in headless Chrome
(skipped where there is no Chrome or Chromium; CI installs it for one of its jobs)."""
import copy, html, json, os, re, shutil, subprocess, tempfile, unittest
from datetime import date, timedelta

from tests import test_golden as golden
from tests.helpers import TempRoot
from trainingload.analysis import compute, report
from trainingload.dashboard import build as dashboard
from trainingload.ops import commands
from trainingload.plan import build as plan_build, revise
from trainingload.athlete import events as events_mod
from trainingload.platform import files
from trainingload.platform.paths import Paths
from trainingload.web import server

CHROME = next((p for p in (shutil.which('google-chrome'), shutil.which('chromium'), shutil.which('chromium-browser'),
                           '/Applications/Google Chrome.app/Contents/MacOS/Google Chrome') if p and os.path.exists(p)), None)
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


class Build(unittest.TestCase):
    def test_a_folder_with_an_impossible_date_is_not_a_plan(self):
        with Folder() as f:
            shutil.copytree(f.plan, os.path.join(f.paths.plans, '2026_13_01 plan'))
            self.assertEqual(payload(f.page())['plan_info']['folder'], '2026_03_31 plan')
            self.assertEqual(revise.find_plan(f.paths, golden.AS_OF), f.plan)

    def test_a_schedule_without_rows_is_no_plan(self):
        with Folder() as f:
            path = os.path.join(f.plan, 'plan_schedule.csv')
            for text in ('', files.read_text(path).splitlines()[0] + '\n'):
                files.write_text(path, text)
                self.assertIsNone(payload(f.page())['plan_info'])

    def test_a_written_rest_day_is_not_a_session(self):
        with Folder() as f:
            path = os.path.join(f.plan, 'sessions.csv')
            files.write_text(path, files.read_text(path).rstrip() + '\n1,Build,Mon,Rest,0,0,\n1,Build,Wed,Rest or 20 min walk,0.33,5,\n')
            s = payload(f.page())['plan_info']['sessions']
            self.assertNotIn('2026-04-06', s)
            self.assertIn('2026-04-08', s)   # it has hours


class EventForm(unittest.TestCase):
    def test_the_form_reads_limits_and_hours_from_the_file(self):
        with TempRoot() as t:
            e, problems = events_mod.prepare_add(t.paths, dict(name='Trip', start='2026-12-21', end='2027-01-05',
                                                               type='travel', limits='only:run'))
            self.assertEqual(problems, [])
            events_mod.add(t.paths, e)
            code, d = server.App(t.paths, on_change=None, today=date(2026, 12, 1)).run('info/events', {})
            self.assertEqual((code, d['result']['events'][0]['limits']), (200, 'only:run'))
            r = commands.call(t.paths, 'events.edit', dict(id=e['id'], notes='new'))   # what the form now sends
            self.assertEqual(list(r['changes'][0]['fields']), ['notes'])


HEAD = """<script>window.__err=[];addEventListener('error',e=>__err.push(e.message));if(LIVE){window.TL={token:'x'};window.__sent=[];
window.__event={id:'ID',name:'Flu',start:'2026-02-02',end:'2026-02-06',type:'illness',limits:'cap:z2',duration_h:1.5};
window.fetch=async(u,o)=>{const op=u.slice(5);if(op==='info/events')return{json:async()=>({ok:true,result:{events:[__event],problems:[]}})};
__sent.push(JSON.parse(o.body));return{json:async()=>({ok:true,result:{op:'x',summary:'S',warnings:[],changes:[{}],applied:false}})}}}</script>"""
TAIL = """<script>(async()=>{const $=s=>document.querySelector(s),$$=s=>[...document.querySelectorAll(s)],txt=s=>$(s).textContent,
wait=ms=>new Promise(f=>setTimeout(f,ms)),button=t=>$$('#tl-dlg button').find(x=>x.textContent===t),
menu=t=>$$('#tl-menu button').find(x=>x.textContent.startsWith(t)).click();let r;try{r=await(async()=>{PROBE})()}catch(e){r='probe: '+e.stack}
const o=document.createElement('pre');o.id='OUT';o.textContent=JSON.stringify({r,err:__err});document.body.append(o)})()</script></body>"""


@unittest.skipUnless(CHROME, 'needs Chrome')
class Page(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        with Folder() as f:
            cls.page = f.page()
            shutil.rmtree(f.paths.plans)
            cls.no_plan = f.page()
        cls.data = payload(cls.page)

    def run_js(self, js, change=None, live=False, page=None):
        """What `js` returns on the page, after change(data) on its data."""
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
            out = subprocess.run([CHROME, '--headless=new', '--disable-gpu', '--no-first-run', '--no-sandbox', '--disable-dev-shm-usage',
                                  f'--user-data-dir={tmp}/profile', '--window-size=1300,900', '--virtual-time-budget=6000',
                                  '--dump-dom', 'file://' + path], capture_output=True, text=True, timeout=120, check=False).stdout
        finally:
            shutil.rmtree(tmp, ignore_errors=True)
        m = re.search(r'<pre id="OUT">(.*?)</pre>', out, re.S)
        self.assertIsNotNone(m, 'the page gave no answer')
        got = json.loads(html.unescape(m.group(1)))
        self.assertEqual(got['err'], [])
        return got['r']

    def flu(self):
        return next(e['id'] for e in self.data['calendar'] if e['name'] == 'Flu')

    # ---- forms (tl serve)
    def test_editing_an_event_sends_only_what_changed(self):
        shown, sent = self.run_js("""$$('#events .tl-ed').find(x=>x.title==='Edit Flu').click(); await wait(100);
            const f=n=>$(`#tl-dlg [name=${n}]`), shown=[f('limits').value,f('duration_h').value]; f('notes').value='better';
            button('Preview').click(); await wait(100); f('end').value=''; f('start').value='2026-02-03'; button('Preview').click();
            await wait(100); return [shown,__sent]""", live=True)
        self.assertEqual(shown, ['cap:z2', '1.5'])
        self.assertEqual(sent[0], dict(id=self.flu(), notes='better', apply=False))
        self.assertEqual(sent[1], dict(id=self.flu(), notes='better', start='2026-02-03', end='', apply=False))

    def test_an_edit_during_a_preview_needs_a_new_preview(self):
        hidden, after = self.run_js("""let res; const real=fetch; window.fetch=(u,o)=>new Promise(r=>{res=()=>r(real(u,o))});
            menu('Record a threshold'); const i=$('#tl-dlg [name=ftp_w]'); i.value='250'; button('Preview').click();
            i.value='300'; i.dispatchEvent(new Event('input',{bubbles:true})); res(); await wait(100);
            const hidden=button('Apply').hidden; button('Preview').click(); res(); await wait(100);
            return [hidden,[button('Apply').hidden,__sent.at(-1).ftp_w]]""", live=True)
        self.assertTrue(hidden)
        self.assertEqual(after, [False, '300'])

    def test_enter_previews_instead_of_closing(self):
        got = self.run_js("""menu('Record a threshold'); $('#tl-dlg form').requestSubmit(); await wait(100);
            return [$('#tl-dlg').open,__sent.length]""", live=True)
        self.assertEqual(got, [True, 1])

    def test_a_withdrawn_race_is_not_offered_or_aimed_at(self):
        def dns(d):
            for e in d['calendar']:
                if e['name'] == 'Mountain 100':
                    e.update(start='2126-04-25', end='2126-04-26', status='dns')
        self.assertEqual(self.run_js("menu('Make a new plan'); return $$('#tl-dlg [name=event_id] option').length", dns, live=True), 0)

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
        tile, title, width = self.run_js("return [$$('.tile').at(-1).textContent,txt('#plan-title'),$('#plan-meter').style.width]", over)
        self.assertIn('Finished', tile)
        self.assertIn('finished', title)
        self.assertEqual(width, '100%')

    def test_no_plan_no_calendar_in_the_menu(self):
        names, current = self.run_js("""const a=$$('#nav-list a'); return [a.map(x=>x.textContent),
            a.filter(x=>x.getAttribute('aria-current')==='true').map(x=>x.textContent)]""", page=self.no_plan)
        self.assertNotIn('Plan calendar', names)
        self.assertNotEqual(current, [])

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
        tip = self.run_js("""$('#range').children[0].click(); const e=$('#sl-score svg rect[tabindex]'), b=e.getBoundingClientRect();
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


if __name__ == '__main__':
    unittest.main()
