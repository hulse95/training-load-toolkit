"""The FIT tools under tl serve (ADR 0051, phase 4): a file sent by the page, a preview, and on save the new file in
the reply. Nothing is written to the disk and the data folder doesn't change."""
import base64, gzip, json, os, unittest
from datetime import timedelta

from tests.helpers import T0, fit_activity
from tests.test_web import Served
from trainingload.fittools import codec, profile as P, tools
from trainingload.platform import changelog
from trainingload.platform.errors import DataError
from trainingload.web import fit as web_fit


def b64(data):
    return base64.b64encode(data).decode('ascii')


RIDE = fit_activity().build()
LATER = fit_activity(start=T0 + timedelta(minutes=3)).build()


class FitTools(Served):
    def call(self, op, body, **kw):
        status, data = self.req('POST', '/api/' + op, body, **kw)
        return status, json.loads(data)

    def files(self, *pairs):
        return [dict(name=n, data=b64(d)) for n, d in pairs]

    def listing(self):
        return sorted(os.path.relpath(os.path.join(d, f), self.t.paths.root)
                      for d, _, fs in os.walk(self.t.paths.root) for f in fs)

    def test_info_says_what_the_file_holds(self):
        status, r = self.call('fit/info', dict(files=self.files(('ride.fit', RIDE))))
        self.assertEqual(status, 200)
        self.assertTrue(r['ok'], r)
        self.assertEqual((r['result']['name'], len(r['result']['sessions']), r['result']['valid']), ('ride.fit', 1, True))
        self.assertNotIn('serial', json.dumps(r['result']['devices']).replace('serial_number', ''))

    def test_a_preview_has_no_file_and_a_save_has_the_new_one(self):
        before = self.listing()
        body = dict(files=self.files(('ride.fit', RIDE)), tool='sport', options=dict(sport='virtual_ride'))
        _, r = self.call('fit/edit', body)
        self.assertTrue(r['ok'], r)
        self.assertEqual((r['result']['name'], r['result']['applied']), ('ride.sport.fit', False))
        self.assertNotIn('data', r['result'])
        self.assertTrue(r['result']['changes'])
        _, r = self.call('fit/edit', dict(body, apply=True))
        new = codec.decode(base64.b64decode(r['result']['data']))
        self.assertEqual(new.first(P.SESSION).get('sub_sport'), 58)
        self.assertEqual(self.listing(), before)   # nothing written, and nothing for tl changes
        self.assertEqual(changelog.read(self.t.paths, 5), [])
        self.assertEqual(self.changes, [])

    def test_a_form_sends_text_and_a_gz_is_read(self):
        body = dict(files=self.files(('ride.fit.gz', gzip.compress(RIDE))), tool='power', options=dict(scale='0.9'))
        _, r = self.call('fit/edit', body)
        self.assertTrue(r['ok'], r)
        self.assertEqual(r['result']['name'], 'ride.power.fit')
        _, r = self.call('fit/edit', dict(files=body['files'], tool='strip', options=dict(what='gps, serial', scale='')))
        self.assertFalse(r['ok'])   # strip takes no scale, even blank: the page sends only the tool's own fields
        _, r = self.call('fit/edit', dict(files=body['files'], tool='strip', options=dict(what='gps, serial')))
        self.assertTrue(r['ok'], r)

    def test_join_takes_more_files_and_convert_one(self):
        _, r = self.call('fit/edit', dict(files=self.files(('a.fit', RIDE), ('b.fit', LATER)), tool='join', apply=True))
        self.assertTrue(r['ok'], r)
        self.assertEqual(r['result']['after']['sessions'][0]['total_distance'], 1104)
        _, r = self.call('fit/edit', dict(files=self.files(('a.fit', RIDE), ('b.fit', LATER)), tool='sport',
                                          options=dict(sport='run')))
        self.assertIn('one file', r['error'])
        _, r = self.call('fit/convert', dict(files=self.files(('a.fit', RIDE)), format='gpx', apply=True))
        self.assertTrue(r['ok'], r)
        self.assertEqual(r['result']['name'], 'a.gpx')
        self.assertTrue(base64.b64decode(r['result']['data']).startswith(b'<?xml'))
        self.assertIn('GPS track', r['result']['warnings'][0])

    def test_compare_lines_up_the_devices_and_writes_nothing(self):
        from tests.test_fit_compare import EDGE, T, ZWIFT, device
        two = self.files(('zwift.fit', codec.encode(device(*ZWIFT))), ('edge.fit', codec.encode(device(*EDGE, start=T + 7, scale=1.03))))
        before = self.listing()
        status, r = self.call('fit/compare', dict(files=two, begin='+5m', end=''))
        self.assertEqual(status, 200, r)
        res = r['result']
        self.assertEqual([(f['device'], f['offset_s']) for f in res['files']], [('Zwift', 0), ('Edge 840', -7)])
        self.assertEqual(res['range']['start_s'], 300)
        self.assertIn('power', res['chart']['series'])
        self.assertEqual(self.listing(), before)
        _, r = self.call('fit/compare', dict(files=two, align={'edge.fit': '-4'}))
        self.assertEqual(r['result']['files'][1]['aligned_by'], 'given')
        for bad in (dict(files=two, align=['x']), dict(files=two, begin='12km'), dict(files=two[:1])):
            with self.subTest(bad=bad):
                status, r = self.call('fit/compare', bad)
                self.assertFalse(r['ok'])

    def test_what_is_refused_says_why(self):
        ride = self.files(('ride.fit', RIDE))
        cases = [(dict(), 'Choose a file'), (dict(files=[dict(name='x.fit', data='***')]), 'not base64'),
                 (dict(files=ride, tool='nope'), 'No tool'), (dict(files=ride, tool='power', options=dict(scale='lots')), 'not a number'),
                 (dict(files=ride, tool='power', options=dict(scale='nan')), 'not a number'),
                 (dict(files=ride, tool='sport', options=dict(sport='run'), apply='yes'), 'true or false'),
                 (dict(files=self.files(('x.fit', b'not a fit file at all'))), 'x.fit'),
                 (dict(files=ride, format='docx'), 'Convert to')]
        for body, why in cases:
            op = 'fit/convert' if 'format' in body else 'fit/info' if 'tool' not in body else 'fit/edit'
            status, r = self.call(op, body)
            self.assertEqual(status, 200)
            self.assertFalse(r['ok'], body)
            self.assertIn(why, r['error'])

    def test_it_needs_the_token_and_a_bigger_body_only_here(self):
        status, _ = self.call('fit/info', dict(files=self.files(('ride.fit', RIDE))), token='wrong')
        self.assertEqual(status, 403)
        big = dict(files=[dict(name='x.fit', data='A' * (server_max() + 10))])
        status, _ = self.call('events.add', big)
        self.assertEqual(status, 413)
        status, r = self.call('fit/info', big)
        self.assertEqual(status, 200)   # read, and refused as not a FIT file rather than as too large
        self.assertFalse(r['ok'])

    def test_one_file_at_a_time(self):
        self.app.fit_busy.acquire()
        try:
            status, r = self.call('fit/info', dict(files=self.files(('ride.fit', RIDE))))
        finally:
            self.app.fit_busy.release()
        self.assertEqual((status, r['code']), (409, 'busy'))


def server_max():
    from trainingload.web import server
    return server.MAX_BODY


class Options(unittest.TestCase):
    def test_text_from_a_form_becomes_what_the_tools_take(self):
        self.assertEqual(tools.options('spikes', dict(power_max='1500', hr_max=' ', cadence_max=None)), dict(power_max=1500))
        self.assertEqual(tools.options('merge', dict(take=['heart_rate', 'power'])), dict(take=['heart_rate', 'power']))
        with self.assertRaisesRegex(DataError, "doesn't take"):
            tools.options('repair', dict(scale='1'))

    def test_too_many_or_too_large_files(self):
        with self.assertRaisesRegex(DataError, 'At most'):
            web_fit.run('fit/info', dict(files=[dict(name='x', data='')] * (web_fit.MAX_FILES + 1)))
        huge = b64(bytes(web_fit.MAX_FILE + 1))
        with self.assertRaisesRegex(DataError, 'tl fit in a terminal'):
            web_fit.run('fit/info', dict(files=[dict(name='x.fit', data=huge)]))


if __name__ == '__main__':
    unittest.main()
