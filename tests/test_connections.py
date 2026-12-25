"""Connecting a service from the dashboard (ADR 0094): what is typed reaches the keychain and nothing else."""
import json, os, time, unittest, urllib.parse, urllib.request
from unittest import mock

from tests import test_dashboard_in_chrome as chrome
from tests.test_secrets import Memory
from tests.test_web import Served
from trainingload.cli.connections import Connections
from trainingload.connectors import garmin_api, google_calendar, strava
from trainingload.platform import secrets

KEY = 'made-up-key-0123456789'
SECRET = 'made-up-secret-abcdef'


class Connect(Served):
    def setUp(self):
        super().setUp()
        self.kept = Memory()
        secrets.use(self.kept)
        self.addCleanup(secrets.use, None)
        self.log = []
        self.app.log = self.log.append
        self.app.connections = Connections(self.t.paths)
        self.said = []

    def ask(self, name, **q):
        code, text = self.req('POST', f'/api/connections/{name}', q)
        self.said.append(text)
        return json.loads(text)

    def service(self, key):
        return next(s for s in self.ask('list')['result']['services'] if s['key'] == key)

    def nowhere(self, *values):
        """None of these in any reply, the log or any file of the data folder."""
        text = ' '.join([*self.said, *map(str, self.log)])
        for folder, _, names in os.walk(self.t.paths.root):
            for n in names:
                with open(os.path.join(folder, n), 'rb') as f:
                    text += f.read().decode('utf-8', 'replace')
        for v in values:
            self.assertNotIn(v, text)

    def test_a_key_is_checked_kept_in_the_keychain_and_repeated_nowhere(self):
        self.assertEqual((self.service('garmin')['connected'], self.service('garmin')['asks']), (False, 'key'))
        with mock.patch.object(garmin_api, 'http', return_value=(200, b'token-abc', {})) as http:
            self.assertEqual(self.ask('key', service='garmin', key=f' {KEY} ', days=90)['result'], {'connected': 'garmin'})
            self.assertTrue(self.ask('test', service='garmin')['ok'])
        self.assertEqual(http.call_args_list[0][0][2]['Authorization'], f'ApiKey {KEY}')
        self.assertEqual(self.kept.d[('trainingload-garmin', 'api_key')], KEY)
        s = self.service('garmin')
        self.assertTrue(s['connected'] and s['expires'])
        self.nowhere(KEY, 'token-abc')
        self.assertEqual(self.ask('disconnect', service='garmin')['result']['disconnected'], 'garmin')
        self.assertEqual(self.kept.d, {})

    def test_a_refused_key_is_not_kept_nor_repeated_in_the_error(self):
        for reply in ((401, b'', {}), (garmin_api.NETWORK, f'could not send {KEY}'.encode(), {})):
            with mock.patch.object(garmin_api, 'http', return_value=reply):
                self.assertFalse(self.ask('key', service='garmin', key=KEY)['ok'])
        with mock.patch.object(garmin_api, 'http', side_effect=RuntimeError(f'a bug with {KEY}')):
            self.assertEqual(self.ask('key', service='garmin', key=KEY)['code'], 'internal')
        for bad in (dict(key=''), dict(key=5), dict(key=KEY, days=7), dict(key=KEY, days=True)):
            self.assertFalse(self.ask('key', service='garmin', **bad)['ok'], bad)
        self.assertEqual(self.kept.d, {})
        self.nowhere(KEY)

    def approve(self, url, **answer):
        """What the browser does once access is approved: back to the address in the link."""
        q = urllib.parse.parse_qs(urllib.parse.urlsplit(url).query)
        back = dict(state=q['state'][0], **answer)
        urllib.request.urlopen(q['redirect_uri'][0] + '?' + urllib.parse.urlencode(back), timeout=10).read()

    def finished(self):
        for _ in range(200):
            r = self.ask('state')['result']
            if r['stage'] not in ('waiting', 'finishing'):
                return r
            time.sleep(0.02)
        self.fail('still waiting')

    def test_an_app_is_approved_in_the_browser_and_its_secret_kept_in_the_keychain(self):
        with mock.patch.object(strava, 'http_json', return_value=({'refresh_token': 'refresh-xyz', 'access_token': 'a'}, {})) as http:
            url = self.ask('app', service='strava', client_id='12345', client_secret=SECRET)['result']['url']
            self.assertTrue(url.startswith('https://www.strava.com/'))
            self.assertEqual(self.kept.d, {})   # nothing before the approval
            self.approve(url, code='c1', scope='read,activity:read_all')
            self.assertEqual(self.finished()['stage'], 'done')
        self.assertEqual(http.call_args[0][2]['code'], 'c1')
        self.assertEqual({a: v for (_, a), v in self.kept.d.items()},
                         {'client_id': '12345', 'client_secret': SECRET, 'refresh_token': 'refresh-xyz'})
        self.assertTrue(self.service('strava')['connected'])
        self.nowhere(SECRET, 'refresh-xyz')

    def test_an_approval_that_is_not_this_ones_or_is_refused_or_stopped_keeps_nothing(self):
        start = lambda: self.ask('app', service='strava', client_id='12345', client_secret=SECRET)['result']['url']
        url = start()
        self.approve(url.replace('state=', 'state=x'), code='c1')
        self.assertIn("didn't match", self.finished()['error'])
        self.approve(start(), error='access_denied')
        self.assertIn("wasn't approved", self.finished()['error'])
        start()
        self.ask('stop')
        self.assertEqual(self.finished()['stage'], 'stopped')
        with mock.patch.object(strava, 'http_json', side_effect=RuntimeError(f'a bug with {SECRET}')):
            self.approve(start(), code='c1')
            self.assertEqual(self.finished()['stage'], 'failed')
        self.assertEqual(self.kept.d, {})
        self.nowhere(SECRET)

    def test_a_calendar_offers_which_to_read(self):
        have = [dict(id='a@x', name='Main'), dict(id='b@x', name='Club')]
        with mock.patch.object(google_calendar, 'http_json', return_value=dict(refresh_token='r-123', scope=' '.join(google_calendar.SCOPES))), \
                mock.patch.object(google_calendar, 'calendars', return_value=have):
            url = self.ask('app', service='google-calendar', client_id='x.apps.googleusercontent.com', client_secret=SECRET)['result']['url']
            self.approve(url, code='c1')
            self.assertEqual(self.finished()['calendars'], have)
            self.assertFalse(self.ask('calendars', ids=['nobody@x'])['ok'])
            self.assertEqual(self.ask('calendars', ids=['b@x'])['result'], {'reads': ['Club']})
        with open(self.t.paths.config_file, encoding='utf-8') as f:
            self.assertEqual(json.load(f)['connectors']['google-calendar']['calendars'], ['b@x'])
        self.nowhere(SECRET, 'r-123')

    def test_not_while_a_refresh_runs_and_only_with_the_pages_token(self):
        with self.app.busy:
            self.assertEqual(self.ask('key', service='garmin', key=KEY)['code'], 'busy')
            self.assertTrue(self.ask('list')['ok'])
        self.assertEqual(self.req('POST', '/api/connections/list', {}, token=False)[0], 403)
        self.assertEqual(self.req('POST', '/api/connections/key', {'service': 'garmin', 'key': KEY}, origin='https://example.com')[0], 403)
        self.assertEqual(self.ask('key', service='inbox', key=KEY)['ok'], False)
        self.assertEqual(self.ask('tokens')['code'], 'not_found')
        self.app.connections = None
        self.assertEqual(self.ask('list')['code'], 'not_found')

    def test_without_a_keychain_it_says_so(self):
        secrets.use(None)   # the tests' keychain is off
        self.assertIsNone(self.ask('list')['result']['keeps'])


class Page(chrome.Page):
    """The tile in a browser."""
    SETUP = """const svc=(o)=>({key:'garmin',name:'Garmin Connect',connected:false,asks:'key',terms:'',note:'',last:null,expires:null,attention:null,page:'https://example.com/k',days:[30,90],...o});
        let list=[svc({}),svc({key:'strava',name:'Strava',asks:'app',steps:'Make an app.',approve:'Leave it ticked.',note:'Subscribers only.',terms:'Terms.'})], sent=[], stage=['waiting','done'];
        window.fetch=async(u,o)=>{const op=u.slice(5), b=JSON.parse(o.body); if(op.startsWith('connections/')&&op!=='connections/list') sent.push([op,b]);
          const r={'connections/list':()=>({services:list,keeps:'macOS keychain'}),'connections/key':()=>{list=[svc({connected:true,expires:'2027-03-01'}),list[1]];return {}},
            'connections/app':()=>({stage:'waiting',url:'https://example.com/approve'}),'connections/state':()=>({stage:stage.shift()||'done'})}[op];
          return {json:async()=>r?{ok:true,result:r()}:{ok:false,error:'no '+op}}};
        const b=(t,x=document)=>[...x.querySelectorAll('button')].find(y=>y.textContent===t), dlg=$('#tl-dlg'), form=()=>$('#cx-form');
        $('#tab-data').click(); dispatchEvent(new Event('focus')); await wait(80); """

    def test_a_key_is_sent_once_and_leaves_the_page(self):
        got = self.run_js(self.SETUP + """const cards=$$('#cx-list .act').map(x=>x.textContent); b('Connect',$('#cx-list')).click();
            const k=form().elements.key, kind=[k.type,k.autocomplete,dlg.textContent.includes('keychain')]; k.value=' my-key '; form().elements.days.value='90'; form().requestSubmit();
            const left=k.value; await wait(80); const after=dlg.textContent; b('Close',dlg).click(); await wait(80);
            return {cards,kind,left,sent,after,now:$('#cx-list .act').textContent,html:document.documentElement.outerHTML.split('</head>')[1].includes('value="my-key"')}""", live=True)
        self.assertEqual(len(got['cards']), 2)
        self.assertIn('Not connected', got['cards'][0])
        self.assertEqual((got['kind'], got['left'], got['html']), (['password', 'off', True], '', False))
        self.assertEqual(got['sent'], [['connections/key', {'service': 'garmin', 'key': 'my-key', 'days': 90}]])
        self.assertIn('is connected', got['after'])
        self.assertIn('Connected', got['now'])
        self.assertIn('key expires', got['now'])

    def test_an_app_waits_for_the_approval(self):
        got = self.run_js(self.SETUP + """b('Connect',$$('#cx-list .act')[1]).click(); const says=dlg.textContent;
            form().elements.client_id.value='12'; form().elements.client_secret.value='s'; form().requestSubmit(); await wait(80);
            const a=[...dlg.querySelectorAll('.tl-out a')].map(x=>[x.href,x.rel]); await wait(2300); return {says,a,end:dlg.textContent,ops:sent.map(x=>x[0])}""", live=True)
        self.assertIn('Subscribers only.', got['says'])
        self.assertEqual(got['a'], [['https://example.com/approve', 'noopener noreferrer']])
        self.assertIn('Strava is connected', got['end'])
        self.assertEqual(got['ops'][:2], ['connections/app', 'connections/state'])

    def test_it_asks_only_once_its_page_is_open(self):
        got = self.run_js("""let n=0; const lost=[]; addEventListener('unhandledrejection',(e)=>lost.push(String(e.reason))); window.fetch=async(u)=>{if(u.includes('connections')) n++; return {json:async()=>({ok:true,result:{services:[],keeps:'x'}})}};
            dispatchEvent(new Event('focus')); $('#tab-plan').click(); await wait(50); const before=n; $('#tab-data').click(); await wait(50); return [before, n, lost]""", live=True)
        self.assertEqual(got, [0, 1, []])

    def test_a_saved_copy_gives_the_commands(self):
        got = self.run_js("return [txt('#cx-list'), $$('#cx-list button').length]")
        self.assertIn('tl connect garmin', got[0])
        self.assertEqual(got[1], 0)


# the browser page's own tests run in their own module
for _name in [n for n in dir(chrome.Page) if n.startswith('test_')]:
    setattr(Page, _name, None)


if __name__ == '__main__':
    unittest.main()
