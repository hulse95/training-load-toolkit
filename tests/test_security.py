"""Security by design (ADR 0042, SECURITY.md): each test is one way in that stays shut."""
import contextlib, email.message, gzip, http.client, io, json, os, re, socket, unittest, urllib.request, zipfile
from unittest import mock

from tests import test_web
from tests.helpers import CONFIG, TempRoot
from trainingload import sources
from trainingload.assist import catalogue, formats, mcp
from trainingload.dashboard import page
from trainingload.ops import pending
from trainingload.athlete import config, events as events_mod
from trainingload.platform import files, secrets, unpack
from trainingload.platform.errors import ToolkitError
from trainingload.sources import activity_files, strava_export
from trainingload.web import server
from trainingload.connectors import net

EVENT = {'name': 'Fondo', 'start': '2027-04-17', 'type': 'race'}


class AssistantApproval(unittest.TestCase):
    def test_an_assistant_proposes_and_only_the_athlete_applies(self):
        with TempRoot(CONFIG) as t:
            ai = catalogue.Assistant(t.paths)
            r, err = ai.call('propose_add_event', EVENT)
            self.assertFalse(err, r)
            self.assertIn('tl changes apply ' + r['change_id'], r['next'])
            out, err = ai.call('apply_change', {'change_id': r['change_id']})   # not offered, but a client can try
            self.assertEqual((err, out['code']), (True, 'needs_approval'))
            self.assertEqual(events_mod.read(t.paths)[0], [])
            self.assertEqual([x['id'] for x in pending.Pending(t.paths).list()], [r['change_id']])   # still waiting
            self.assertTrue(pending.Pending(t.paths).apply(r['change_id'], None)['applied'])

    def test_what_the_assistant_is_offered_and_told(self):
        for fmt in formats.FORMATS:
            self.assertNotIn('apply_change', json.dumps([x.get('name') or x['function']['name'] for x in formats.tools(fmt)]))
        self.assertNotIn('call apply_change', catalogue.instructions())
        self.assertIn('call apply_change', catalogue.instructions(may_apply=True))
        for may in (False, True):
            self.assertIn(catalogue.UNTRUSTED, catalogue.instructions(may))

    def test_every_result_says_its_text_is_data(self):
        with TempRoot(CONFIG) as t:
            r = mcp.Server(catalogue.Assistant(t.paths)).handle(
                {'jsonrpc': '2.0', 'id': 1, 'method': 'tools/call', 'params': {'name': 'get_events'}})
            self.assertEqual(r['result']['content'][-1]['text'], catalogue.UNTRUSTED)

    def test_the_setting_is_off_unless_it_is_exactly_true(self):
        for value, want in ((None, False), ({}, False), ({'may_apply': False}, False), ({'may_apply': True}, True),
                            ({'may_apply': 'yes'}, False), ({'may_apply': 1}, False), ([], False)):
            cfg = dict(CONFIG, **({} if value is None else {'assistant': value}))
            with TempRoot(cfg) as t:
                self.assertIs(config.assistant_may_apply(t.paths), want, value)
        with TempRoot(CONFIG) as t:
            files.write_text(t.paths.config_file, '{broken')
            self.assertIs(config.assistant_may_apply(t.paths), False)


class HostileFiles(unittest.TestCase):
    GPX = ('<?xml version="1.0" encoding="{enc}"?>{dtd}<gpx xmlns="http://www.topografix.com/GPX/1/1"><trk><name>{name}</name>'
           '<trkseg><trkpt lat="1" lon="1"><time>2026-01-01T10:00:00Z</time></trkpt>'
           '<trkpt lat="1" lon="1.01"><time>2026-01-01T10:10:00Z</time></trkpt></trkseg></trk></gpx>')

    def gpx(self, enc, dtd='', name='Ride'):
        return self.GPX.format(enc=enc, dtd=dtd, name=name).encode(enc)

    def test_a_document_type_is_refused_in_any_encoding(self):
        for enc in ('utf-8', 'utf-16', 'iso-8859-1'):
            self.assertEqual(activity_files.parse('x.gpx', self.gpx(enc), {})[0]['name'], 'Ride', enc)
            with self.assertRaisesRegex(ValueError, 'declares a document type', msg=enc):
                activity_files.parse('x.gpx', self.gpx(enc, '<!DOCTYPE g [<!ENTITY a "boom">]>', '&a;'), {})

    def test_text_that_only_looks_like_a_declaration_is_fine(self):
        a = activity_files.parse('x.gpx', self.gpx('utf-8', name='<![CDATA[<!DOCTYPE ride>]]>'), {})
        self.assertEqual(a[0]['name'], '<!DOCTYPE ride>')

    def test_a_small_file_that_unpacks_to_a_huge_one_is_refused(self):
        big = b' ' * 5000
        with self.assertRaisesRegex(unpack.TooLarge, 'once unpacked'):
            unpack.gunzip(gzip.compress(big), 'x', 4999)
        self.assertEqual(unpack.gunzip(gzip.compress(big), 'x', 5000), big)
        z = io.BytesIO()
        with zipfile.ZipFile(z, 'w', zipfile.ZIP_DEFLATED) as w:
            w.writestr('a.csv', big)
        with zipfile.ZipFile(z) as r:
            self.assertEqual(unpack.member(r, 'a.csv', 5000), big)
            with self.assertRaises(unpack.TooLarge):
                unpack.member(r, 'a.csv', 4999)

    def test_importers_unpack_with_the_limit(self):
        """No importer decompresses by itself: the limit is in one place."""
        root = os.path.dirname(sources.__file__)
        for name in [os.path.join(root, n) for n in os.listdir(root) if n.endswith('.py')]:
            text = files.read_text(name)
            self.assertIsNone(re.search(r'gzip\.(decompress|open)\(', text), name)
        with TempRoot(CONFIG) as t, mock.patch.object(unpack, '_capped', side_effect=unpack.TooLarge('too big')):
            p = os.path.join(t.paths.root, 'x.json.gz')
            with open(p, 'wb') as f:
                f.write(gzip.compress(b'{}'))
            self.assertIn('too big', sources.load(p)[2][0])
            with self.assertRaises(strava_export.UNREADABLE):   # in an export, only that file is skipped
                activity_files.parse('x.gpx.gz', gzip.compress(b'x'), {})


class Keychain(unittest.TestCase):
    def run_put(self, value, kept):
        calls = []

        def run(cmd, **kw):
            calls.append((cmd, kw.get('input')))
            return mock.Mock(returncode=0, stdout=(kept or '') + '\n', stderr='')
        with mock.patch.object(secrets.subprocess, 'run', run):
            secrets.MacKeychain().put('trainingload-x', 'api_key', value)
        return calls

    def test_a_secret_is_never_an_argument(self):
        calls = self.run_put('s3cret "key', 's3cret "key')
        for cmd, _ in calls:
            self.assertNotIn('s3cret', ' '.join(cmd))
            self.assertNotIn(b's3cret'.hex(), ' '.join(cmd))
        self.assertIn(b's3cret "key'.hex(), calls[0][1])

    def test_a_secret_that_was_not_kept_is_an_error_that_does_not_show_it(self):
        with self.assertRaises(ToolkitError) as e:
            self.run_put('s3cret', 'older')
        self.assertNotIn('s3cret', str(e.exception))
        with self.assertRaisesRegex(ToolkitError, 'characters a key never has'):
            self.run_put('a\ndelete-generic-password', 'x')   # can't start a second command


class ServerHardening(test_web.Served):
    def raw(self, method, path, headers=None):
        c = http.client.HTTPConnection('127.0.0.1', self.port, timeout=10)
        with contextlib.closing(c):
            c.request(method, path, headers=headers or {})
            r = c.getresponse()
            return r.status, r.headers, r.read().decode()

    def test_the_page_runs_only_its_own_scripts(self):
        code, head, html = self.raw('GET', '/?t=' + self.app.token)
        csp = head['Content-Security-Policy']
        nonce = re.search(r"script-src 'nonce-([^']+)'", csp).group(1)
        self.assertEqual(code, 200)
        self.assertEqual(re.findall(r'<script[^>]*>', html, re.I), [f'<script nonce="{nonce}">'])
        self.assertIn("frame-ancestors 'none'", csp)
        self.assertNotIn("script-src 'unsafe-inline'", csp)
        self.assertNotIn(nonce, self.raw('GET', '/?t=' + self.app.token)[1]['Content-Security-Policy'])   # new each time
        self.assertNotIn('Python', head['Server'])

    def test_an_odd_key_is_refused_not_a_crash(self):
        self.assertEqual(self.raw('GET', '/?t=%C3%A9')[0], 403)
        self.assertEqual(self.raw('GET', '/?t=%FF')[0], 403)
        self.assertEqual(self.raw('POST', '/api/pending', {'X-TL-Token': '\xe9'})[0], 403)

    def test_a_silent_connection_is_closed(self):
        with mock.patch.object(self.srv.RequestHandlerClass, 'timeout', 0.3), \
                socket.create_connection(('127.0.0.1', self.port), timeout=5) as s:
            s.sendall(b'GET / HTTP/1.1\r\n')
            self.assertEqual(s.recv(10), b'')
        self.assertLessEqual(server.IDLE_S, 60)


class DashboardPage(unittest.TestCase):
    def test_the_template_allows_nothing_from_elsewhere(self):
        html = page.template()
        self.assertIn("default-src 'none'", html)
        self.assertEqual(re.findall(r'<script[^>]+>', html, re.I), [])   # tl serve marks plain <script> tags as its own
        self.assertEqual(re.findall(r'innerHTML|insertAdjacentHTML|outerHTML|document\.write|\seval\(|\son\w+="', html), [])


def redirected(url, to, code=302):
    req = urllib.request.Request(url, headers={'Authorization': 'Bearer tok', 'Accept': '*/*'})
    new = net._KeepCredentials().redirect_request(req, None, code, 'Found', email.message.Message(), to)
    return {k.lower(): v for k, v in new.header_items()}


class Redirects(unittest.TestCase):
    def test_credentials_go_only_where_they_were_meant_for(self):
        same = redirected('https://api.example.com/a', 'https://api.example.com/b')
        self.assertEqual(same.get('authorization'), 'Bearer tok')                 # the same host: kept
        for to in ('https://cdn.example.net/file', 'http://api.example.com/b', 'https://api.example.com:8443/b'):
            h = redirected('https://api.example.com/a', to)
            self.assertNotIn('authorization', h, to)                               # elsewhere: dropped
            self.assertEqual(h.get('accept'), '*/*', to)                           # the rest still goes


class StaticChecks(unittest.TestCase):
    """Findings of the security scanner (bandit) that were changed rather than accepted."""

    def test_xml_declaring_entities_is_refused_before_parsing(self):
        from trainingload.sources import activity_files
        bomb = (b'<?xml version="1.0"?><!DOCTYPE g [<!ENTITY a "aaaaaaaaaa"><!ENTITY b "&a;&a;&a;&a;&a;&a;">]>'
                b'<gpx><trk><name>&b;</name></trk></gpx>')
        for name in ('x.gpx', 'x.tcx'):
            with self.assertRaisesRegex(ValueError, 'entities'):
                activity_files.parse(name, bomb, {})

    def test_event_ids_are_unchanged(self):
        import hashlib
        from trainingload.athlete import events
        self.assertEqual(events.derived_id('2027-05-01', ' Spring Race '),
                         'ev-' + hashlib.sha1(b'2027-05-01|spring race').hexdigest()[:8])


if __name__ == '__main__':
    unittest.main()
