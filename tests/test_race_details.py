"""A race's details and routes (ADR 0113): its columns in events.csv, GPX files in routes/, and tl events."""
import base64, contextlib, io, json, os, tempfile, unittest, zipfile
from datetime import date
from unittest import mock

from tests.helpers import TempRoot, has_mode
from tests.test_ops import FakeHost
from trainingload.athlete import events, race_details, routes
from trainingload.cli import tl
from trainingload.dashboard import build as dashboard
from trainingload.ingestion import backup
from trainingload.ops import commands, export, queries
from trainingload.platform import files
from trainingload.platform.errors import DataError

TODAY = date(2027, 2, 10)
DETAILS = dict(website='hills.example.org/race', start_time='7:30', place='Upper Town')


def gpx(heights=True, n=101):
    """A line north of about 11 km that climbs 500 m to its middle and comes down again."""
    pts = ''.join(f'<trkpt lat="{40 + i / 1000:.5f}" lon="10.0">' + (f'<ele>{100 + 10 * min(i, n - 1 - i)}</ele>' if heights else '') + '</trkpt>' for i in range(n))
    return f'<gpx version="1.1"><trk><trkseg>{pts}</trkseg></trk></gpx>'.encode()


class Case(unittest.TestCase):
    def setUp(self):
        self.r = self.enterContext(TempRoot())
        self.p = self.r.paths

    def call(self, op, apply=True, **q):
        return commands.call(self.p, op, dict(q, apply=apply), today=TODAY)

    def race(self, **kw):
        r = self.call('events.add', **{**dict(name='Hill ultra', start='2027-05-10', end='2027-05-12', type='race', sport='bike'), **kw})
        return events.read(self.p)[0][-1]['id'] if r['applied'] else None

    def route(self, eid, name='Day one.gpx', data=None, **kw):
        return self.call('events.route_add', id=eid, name=name, data=base64.b64encode(data or gpx()).decode(), **kw)


class Details(Case):
    def test_they_are_kept_in_one_form(self):
        eid = self.race(**DETAILS)
        e = events.find(events.read(self.p)[0], eid)
        self.assertEqual({k: e[k] for k in race_details.COLUMNS}, dict(DETAILS, website='https://hills.example.org/race', start_time='07:30'))

    def test_what_cannot_be_right_is_refused(self):
        for k, v in (('website', 'javascript:alert(1)'), ('website', 'javascript://x.example/%0aalert(1)'), ('website', 'https://a.example/"x'), ('start_time', '25:00'),):
            with self.subTest(k=k, v=v), self.assertRaises(DataError) as e:
                self.race(**{k: v})
            self.assertIn(k, str(e.exception) + str(e.exception.details))
        self.assertFalse(os.path.exists(self.p.events_file))

    def test_an_older_file_gains_the_columns_only_when_used(self):
        files.write_text(self.p.events_file, 'id,name,start,type,mine\nev-1,Old race,2027-05-10,race,keep\n')
        self.call('events.edit', id='ev-1', place='Upper Town')
        self.assertEqual(files.read_text(self.p.events_file).lstrip('\ufeff').splitlines(), ['id,name,start,type,mine,place', 'ev-1,Old race,2027-05-10,race,keep,Upper Town'])


class Routes(Case):
    def test_a_route_is_previewed_then_kept_with_its_profile(self):
        eid = self.race()
        r = self.route(eid, apply=False)
        self.assertFalse(os.path.exists(self.p.routes))
        self.assertIn("'Day one'", r['summary'])
        self.route(eid)
        got, = routes.read(self.p, eid)
        self.assertEqual((got['name'], got['km'], got['start']), ('Day one', 11.1, [40.0, 10.0]))
        self.assertTrue(470 <= got['up_m'] <= 500 and 470 <= got['down_m'] <= 500, got)
        self.assertEqual((got['lowest_m'], got['highest_m'], len(got['profile'])), (100, 600, 240))
        self.assertEqual((got['profile'][0], got['profile'][-1]), ([0.0, 100], [11.1, 100]))
        kept = os.path.join(self.p.routes, eid, 'Day one.gpx')
        self.assertEqual(files.read_bytes(kept), gpx())
        self.assertTrue(has_mode(kept, 0o600))
        self.assertIn(kept, [p for p, _ in backup.own_files(self.p)])

    def test_the_same_name_replaces_whatever_its_case(self):
        eid = self.race()
        self.route(eid)
        self.assertIn('in place of', self.route(eid, name='DAY ONE.GPX', data=gpx(n=51))['summary'])
        self.assertEqual([(x['name'], x['km']) for x in routes.read(self.p, eid)], [('Day one', 5.6)])

    def test_a_route_without_heights_says_so(self):
        eid = self.race()
        r = self.route(eid, data=gpx(heights=False))
        self.assertIn('no heights', ' '.join(r['warnings']))
        got, = routes.read(self.p, eid)
        self.assertEqual((got['up_m'], got['profile']), (None, []))

    def test_a_route_much_longer_than_the_race_is_questioned(self):
        self.assertIn('the event says 50 km', ' '.join(self.route(self.race(distance_km=50))['warnings']))

    def test_a_name_never_leaves_the_folder(self):
        for given, want in (('../../config.gpx', 'config'), ('C:\\x\\Day 2.GPX', 'Day 2'), ('..', 'route'), ('a:b?.gpx', 'a_b_'), ('', 'route')):
            self.assertEqual(routes.clean_name(given), want)

    def test_not_a_gpx_an_unknown_event_or_route(self):
        eid = self.race()
        for q in (dict(op='events.route_add', id=eid, name='x', data=base64.b64encode(b'hello').decode()), dict(op='events.route_add', id=eid, name='x', data='%'),
                  dict(op='events.route_add', id='ev-none', name='x', data=base64.b64encode(gpx()).decode()), dict(op='events.route_remove', id=eid, name='x')):
            with self.subTest(q=q['op']), self.assertRaises(DataError):
                self.call(**q)
        self.assertFalse(os.path.exists(self.p.routes))

    def test_removing_a_route_or_its_event_can_be_undone(self):
        eid = self.race()
        self.route(eid)
        self.route(eid, name='Day two.gpx')
        self.call('events.route_remove', id=eid, name='day one')
        self.assertEqual([x['name'] for x in routes.read(self.p, eid)], ['Day two'])
        self.call('changes.undo')
        self.assertEqual(len(routes.read(self.p, eid)), 2)
        self.assertIn('Its 2 routes go with it', ' '.join(self.call('events.remove', id=eid)['warnings']))
        self.assertFalse(os.path.exists(os.path.join(self.p.routes, eid)))
        self.call('changes.undo')
        self.assertEqual(files.read_bytes(os.path.join(self.p.routes, eid, 'Day one.gpx')), gpx())

    def test_the_copy_to_share_leaves_them_out(self):
        self.route(self.race())
        for tables_only, n in ((False, 2), (True, 0)):
            with tempfile.TemporaryDirectory() as dest:
                made = export.export(self.p, dest, tables_only=tables_only)
                with zipfile.ZipFile(made['path']) as z:
                    self.assertEqual(sum('/routes/' in x for x in z.namelist()), n)

    def test_the_page_and_an_assistant_get_them_but_not_where_they_start(self):
        eid = self.race(**DETAILS)
        self.route(eid)
        e, = queries.events(self.p)['events']
        self.assertEqual((e['website'], e['routes'][0]['km']), ('https://hills.example.org/race', 11.1))
        self.assertNotIn('start', e['routes'][0])
        got = dashboard.with_details(self.p, [dict(id=eid, name='Hill ultra'), dict(id='ev-gone', name='Old')])
        self.assertEqual((got[0]['place'], got[0]['routes'][0]['name'], got[1]), ('Upper Town', 'Day one', dict(id='ev-gone', name='Old')))


class CommandLine(Case):
    def tl(self, *argv):
        out = io.StringIO()
        with mock.patch.dict(os.environ, {'TRAININGLOAD_ROOT': self.r.dir}), contextlib.redirect_stdout(out), contextlib.redirect_stderr(io.StringIO()):
            tl.main([*argv, '--no-open', '--json'], host=FakeHost())
        return json.loads(out.getvalue())

    def test_route_show_and_unroute(self):
        eid, path = self.race(**DETAILS), os.path.join(self.r.dir, 'in.gpx')
        with open(path, 'wb') as f:
            f.write(gpx())
        self.assertFalse(self.tl('events', 'route', eid, path, '--name', 'Whole')['applied'])
        self.assertEqual(routes.read(self.p, eid), [])
        self.assertTrue(self.tl('events', 'route', eid, path, '--name', 'Whole', '--apply')['applied'])
        e = self.tl('events', 'show', eid)['event']
        self.assertEqual((e['place'], e['routes'][0]['name']), ('Upper Town', 'Whole'))
        self.assertTrue(self.tl('events', 'unroute', eid, 'Whole', '--apply')['applied'])
        self.assertNotIn('routes', self.tl('events', 'show', eid)['event'])

    def test_details_are_options(self):
        r = self.tl('events', 'add', '--name', 'Hill ultra', '--start', '2027-05-10', '--type', 'race', '--website', 'hills.example.org', '--place', 'Upper Town')
        self.assertEqual({k: r['changes'][0]['after'][k] for k in ('website', 'place')}, dict(website='https://hills.example.org', place='Upper Town'))
