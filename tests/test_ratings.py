"""The athlete's own ratings, from every platform's scale to one (domain/ratings.py, ADR 0101)."""
import json, os, shutil, struct, tempfile, unittest

from tests.helpers import T0, FitBuilder, _fit_ts, activity, bundle, strava_zip
from trainingload import sources
from trainingload.domain import combine, ratings

SUUNTO, OTHER = b'SuuntoFitExport1', b'SomeOtherAppHere'


def rated_fit(maker=1, native=None, feeling=None, app=SUUNTO, name=b'feeling', arch=0):
    """A one-hour ride rated in its session: native (feel, rpe) as Garmin writes them, feeling as a developer field."""
    t0 = _fit_ts(T0)
    b = FitBuilder().define(0, 0, [(0, 1, 0x00), (1, 2, 0x84)]).data(0, 4, maker)
    b.define(1, 207, [(1, 16, 0x0D), (3, 1, 0x02)]).data(1, app, 0)
    b.define(1, 206, [(0, 1, 0x02), (1, 1, 0x02), (2, 1, 0x02), (3, 16, 0x07)]).data(1, 0, 7, 0x02, name)
    fields = [(253, 4, 0x86), (2, 4, 0x86), (5, 1, 0x00), (7, 4, 0x86)] + ([(192, 1, 0x02), (193, 1, 0x02)] if native else [])
    b.define(2, 18, fields, dev=[(3, 2, 0), (7, 1, 0)] if feeling is not None else (), arch=arch)
    own = [struct.pack('<H', 999), bytes([feeling])] if feeling is not None else []
    return b.data(2, t0 + 3600, t0, 2, 3600000, *(native or ()), *own).build()


class Ratings(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.dir)

    def read(self, name, data):
        p = os.path.join(self.dir, name)
        with open(p, 'wb') as f:
            f.write(data)
        return self.load(p)

    def load(self, p):
        b, _, errs, _, _ = sources.load(p, None, {'tz': 'UTC'})
        self.assertEqual(errs, [])
        return [tuple(a.get(k) for k in ratings.FIELDS) for a in b['activities']]

    def test_each_scale_from_end_to_end(self):
        feel = lambda p, *vs: [ratings.convert(p, feel=v).get('rated_feel') for v in vs]
        self.assertEqual(feel('garmin', 0, 25, 50, 75, 100, 101, 255, None, True, '75'), [1, 2, 3, 4, 5, None, None, None, None, None])
        self.assertEqual(feel('suunto', 0, 1, 3, 5, 6), [None, 1, 3, 5, None])
        effort = lambda p, *vs: [ratings.convert(p, effort=v).get('rated_effort') for v in vs]
        self.assertEqual(effort('garmin', 0, 10, 45, 100, 255), [None, 1, 4.5, 10, None])
        self.assertEqual(effort('strava', 0, 1, 7, 10, 11), [None, 1, 7, 10, None])

    def test_a_fit_files_own_rating(self):
        self.assertEqual(self.read('a.fit', rated_fit(native=(75, 60))), [(6, 4, 'garmin')])
        self.assertEqual(self.read('b.fit', rated_fit(maker=294, native=(75, 60), arch=1)), [(6, 4, 'coros')])
        self.assertEqual(self.read('c.fit', rated_fit(maker=9999, native=(75, 60))), [(6, 4, 'file')])   # a maker not listed
        self.assertEqual(self.read('d.fit', rated_fit(native=(255, 255))), [(None, None, None)])

    def test_suuntos_feeling_and_nobody_elses(self):
        for arch in (0, 1):
            self.assertEqual(self.read('a.fit', rated_fit(maker=23, feeling=2, arch=arch)), [(None, 2, 'suunto')])
        self.assertEqual(self.read('b.fit', rated_fit(maker=23, feeling=255)), [(None, None, None)])
        self.assertEqual(self.read('c.fit', rated_fit(feeling=2, app=OTHER)), [(None, None, None)])
        self.assertEqual(self.read('d.fit', rated_fit(maker=23, feeling=2, name=b'fluids')), [(None, None, None)])

    def test_a_strava_export(self):
        rows = [dict(id=i, date=f'Jan {i}, 2026, 6:00:00 AM', type='Ride', elapsed=3600, metres=30000, file=f, effort=e)
                for i, f, e in ((5, '', 7), (6, 'activities/6.fit', ''), (7, 'activities/7.fit', 3), (8, '', ''))]
        files = {f'activities/{i}.fit': rated_fit(native=(75, 60)) for i in (6, 7)}
        got = self.load(strava_zip(os.path.join(self.dir, 'e.zip'), rows, files))
        # in Strava, in the watch's file, in both (Strava's stands, without the file's feel), in neither
        self.assertEqual(got, [(7, None, 'strava'), (6, 4, 'garmin'), (3, None, 'strava'), (None, None, None)])

    def test_a_bundle_is_rated_where_it_came_from_and_only_on_our_scale(self):
        load = lambda **kw: sources.load(self.write(bundle([activity(**kw)])), None, {})
        self.assertEqual(load(rated_feel=4)[0]['activities'][0]['rated_source'], 'garmin')
        self.assertEqual(load(rated_feel=4, rated_source='trainingpeaks')[0]['activities'][0]['rated_source'], 'trainingpeaks')
        self.assertNotIn('rated_source', load()[0]['activities'][0])
        self.assertIn('rated_feel must be from 1 to 5', load(rated_feel=9)[2][0])
        self.assertIn('rated_effort must be from 0 to 10', load(rated_effort=70)[2][0])

    def write(self, b):
        p = os.path.join(self.dir, 'b.json')
        with open(p, 'w', encoding='utf-8') as f:
            json.dump(b, f)
        return p

    def test_a_session_keeps_one_platforms_answer(self):
        def merged(mine, theirs):
            kept, _ = combine.dedupe([activity('garmin:1', **mine), activity('strava:1', **theirs)], {'source_priority': ['garmin', 'strava']})
            return [tuple(a.get(k) for k in ratings.FIELDS) for a in kept]
        strava = dict(rated_effort=8, rated_source='strava')
        self.assertEqual(merged(dict(rated_feel=2, rated_source='garmin'), strava), [(None, 2, 'garmin')])
        self.assertEqual(merged({}, strava), [(8, None, 'strava')])


if __name__ == '__main__':
    unittest.main()
