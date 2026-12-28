"""The athlete's own calendar (ADR 0076) against a fake Google, every event made up: an event keeps its key when it moves,
nothing affects training until chosen, choosing marks the days and undoes whole, and what isn't chosen stays private."""
import contextlib, io, json, os, shutil, tempfile, threading, unittest, urllib.error, urllib.parse, urllib.request
from datetime import date, timezone
from unittest import mock

from tests import test_undo   # not its class by name: that would run its tests here too
from tests.helpers import remove
from tests.test_ops import write_text
from tests.test_strava_connector import keychain, run_tl
from trainingload.athlete import availability, config, events as events_mod, personal_calendar as store
from trainingload.cli import tl
from trainingload.connectors import google_calendar as gc
from trainingload.dashboard import build as dashboard
from trainingload.domain import calendar_events as ce
from trainingload.ingestion import backup
from trainingload.ops import commands, health, history, personal_calendar as ops
from trainingload.platform import changelog, clock, files
from trainingload.platform.errors import DataError
from trainingload.platform.paths import Paths

TODAY = date(2026, 12, 10)
MAIN, SHARED = 'someone@example.com', 'shared@group.calendar.google.com'
KEYS = {'client_id': '1.apps.googleusercontent.com', 'client_secret': 'sec', 'refresh_token': 'ref'}


def ev(uid, start, end, title='Dinner', series=None, original=None, **kw):
    side = lambda v: {'date': v} if len(v) == 10 else {'dateTime': v, 'timeZone': 'Europe/London'}
    e = dict(id=uid, iCalUID=(series or uid) + '@google.com', status='confirmed', summary=title, start=side(start), end=side(end), **kw)
    return dict(e, recurringEventId=series, originalStartTime=side(original or start)) if series else e


def weekly(days, uid='yoga', title='Yoga', at='18:00'):
    return [ev(f'{uid}_{d}', f'{d}T{at}:00Z', f'{d}T19:30:00Z', title, series=uid) for d in days]


class FakeGoogle:
    def __init__(self, main=(), shared=()):
        self.events, self.calls, self.fail = {MAIN: list(main), SHARED: list(shared)}, [], None

    def __call__(self, method, url, data=None, token=None):
        u = urllib.parse.urlparse(url)
        q = dict(urllib.parse.parse_qsl(u.query))
        self.calls.append((method, u.path, q, data))
        if self.fail:
            code, reason = self.fail
            err = urllib.error.HTTPError(url, code, 'no', {}, io.BytesIO(json.dumps({'error': {'errors': [{'reason': reason}]}}).encode()))
            raise err
        if url == gc.TOKEN:
            return {'access_token': 'acc', 'refresh_token': 'ref', 'scope': ' '.join(gc.SCOPES)}
        if url == gc.REVOKE:
            return {}
        assert token == 'acc'
        if u.path.endswith('/calendarList'):
            return {'items': [dict(id=SHARED, summary='Home'), dict(id=MAIN, summary=MAIN, primary=True)]}
        rows, page = self.events[urllib.parse.unquote(u.path.split('/')[-2])], int(q.get('pageToken', 0))
        return dict(items=rows[page:page + 2], **({'nextPageToken': str(page + 2)} if len(rows) > page + 2 else {}))


class Keys(unittest.TestCase):
    """Which event is which (domain/calendar_events.py, connectors/google_calendar.py)."""

    def key(self, e):
        return gc.event(e, 'tag')['key']

    def test_a_moved_or_renamed_event_keeps_its_key(self):
        was = ev('a', '2027-01-14T18:00:00Z', '2027-01-14T21:00:00Z')
        self.assertEqual(self.key(was), self.key(ev('a', '2027-01-15T19:00:00Z', '2027-01-15T22:00:00Z', 'Dinner, moved')))
        self.assertNotEqual(self.key(was), self.key(ev('b', '2027-01-14T18:00:00Z', '2027-01-14T21:00:00Z')))   # same time and title, another event

    def test_a_title_has_no_control_characters(self):
        e = ev('a', '2027-01-14T18:00:00Z', '2027-01-14T21:00:00Z', 'Din\x1b[2Jner\n late')
        self.assertEqual(gc.event(e, 'tag')['title'], 'Din [2Jner late')

    def test_a_date_of_a_series_keeps_the_date_the_series_gave_it(self):
        was = ev('y_1', '2027-01-14T18:00:00Z', '2027-01-14T19:00:00Z', series='y')
        moved = ev('y_1', '2027-01-16T09:00:00Z', '2027-01-16T10:00:00Z', series='y', original='2027-01-14T18:00:00Z')
        self.assertEqual(self.key(was), self.key(moved))
        self.assertTrue(self.key(was).endswith('/2027-01-14'))

    def test_the_date_is_the_series_own_not_utcs(self):
        late = ev('y_1', '2027-01-15T04:30:00Z', '2027-01-15T05:30:00Z', series='y')
        late['originalStartTime'] = {'dateTime': '2027-01-15T04:30:00Z', 'timeZone': 'America/New_York'}
        self.assertTrue(self.key(late).endswith('/2027-01-14'))

    def test_this_and_following_is_the_same_series(self):
        self.assertEqual(ce.series_key('abc123@google.com'), ce.series_key('abc123_R20270114T180000@google.com'))
        self.assertEqual(ce.series_key('abc123@google.com'), ce.series_key('abc123_R20270114@google.com'))
        self.assertNotEqual(ce.series_key('abc123@google.com'), ce.series_key('abc124@google.com'))

    def test_one_event_in_two_calendars_is_listed_once(self):
        e = ev('a', '2027-01-14', '2027-01-15')
        got = ce.merged([gc.event(e, 'one'), gc.event(e, 'two')])
        self.assertEqual([x['calendars'] for x in got], [['one', 'two']])

    def test_two_times_on_one_date_of_a_series_are_two(self):
        got = ce.merged([gc.event(ev(f'y_{h}', f'2027-01-14T{h}:00:00Z', f'2027-01-14T{h}:30:00Z', series='y'), 't') for h in ('07', '19')])
        self.assertEqual(len({x['key'] for x in got}), 2)

    def test_what_is_left_out(self):
        base = ('a', '2027-01-14', '2027-01-15')
        for kw in (dict(eventType='birthday'), dict(eventType='workingLocation'), dict(attendees=[dict(self=True, responseStatus='declined')])):
            self.assertIsNone(gc.event(ev(*base, **kw), 't'), kw)
        self.assertIsNone(gc.event(dict(ev(*base), status='cancelled'), 't'))
        self.assertIsNotNone(gc.event(ev(*base, attendees=[dict(responseStatus='declined')]), 't'))   # someone else declined

    def test_the_days_an_event_takes(self):
        days = lambda s, e: ce.days_of(gc.event(ev('a', s, e), 't'), timezone.utc)
        self.assertEqual(days('2027-01-14', '2027-01-17'), ['2027-01-14', '2027-01-16'])             # Google's end is the day after
        self.assertEqual(days('2027-01-14T19:00:00Z', '2027-01-15T01:00:00Z'), ['2027-01-14'] * 2)     # a late evening is its own day
        self.assertEqual(days('2027-01-14T22:00:00Z', '2027-01-15T10:00:00Z'), ['2027-01-14', '2027-01-15'])   # a night flight is both

    def test_marks_where_two_events_meet_are_the_strictest(self):
        c = lambda kind, h='', sport='any': dict(choice=kind, max_h=h, sport=sport, slots='2', title=kind + h, dates=[['2027-01-14', '2027-01-14']])
        self.assertEqual(ce.marks({'a': c('limit', '2'), 'b': c('off')})['2027-01-14']['max_h'], 0)
        m = ce.marks({'a': c('limit', '2', 'run'), 'b': c('limit', '1')})['2027-01-14']
        self.assertEqual((m['max_h'], m['sport']), (1, 'run'))
        self.assertEqual(ce.marks({'a': c('show'), 'b': c('ignore'), 'c': c('trip')}), {})

    def test_the_two_lists_of_choices_agree(self):
        self.assertEqual(store.CHOICES, ce.CHOICES)


class Base(unittest.TestCase):
    """An analysed folder with a generated plan, and a fake Google."""
    setUpClass, tearDownClass = test_undo.Undo.__dict__['setUpClass'], test_undo.Undo.__dict__['tearDownClass']

    def setUp(self):
        self.dir = tempfile.mkdtemp()
        self.p = Paths(os.path.join(os.path.realpath(self.dir), 'data'))
        shutil.copytree(self.made.paths.root, self.p.root)
        self.google = FakeGoogle([ev('dinner', '2026-12-16T18:00:00Z', '2026-12-16T21:00:00Z'), ev('bins', '2026-12-17', '2026-12-18', 'Bins out', transparency='transparent'),
                                  ev('away', '2027-01-08', '2027-01-11', 'Lakes'), *weekly(['2026-12-15', '2026-12-22', '2026-12-29', '2027-02-02'])])
        for m in (mock.patch.object(clock, 'today', lambda paths=None: TODAY), mock.patch.object(gc, 'http_json', self.google)):
            m.start()
            self.addCleanup(m.stop)
        self.addCleanup(remove, self.dir)
        self.pull()

    def pull(self, **settings):
        with keychain(KEYS):
            got = gc.pull(mock.Mock(paths=self.p, settings=settings))[0]
        store.save_fetched(self.p, got.calendar)
        return got

    def list(self):
        return {x['title']: x for x in ops.listing(self.p, TODAY)['items']}

    def choose(self, apply=True, ignore=(), **by_title):
        rows = self.list()
        return commands.call(self.p, 'calendar.choose', dict(events={rows[t.replace('_', ' ')]['key']: q for t, q in by_title.items()}, ignore=list(ignore), apply=apply), today=TODAY)

    def marks(self):
        return availability.read_checked(self.p)

    def swap(self, uid, *new):
        self.google.events[MAIN] = [e for e in self.google.events[MAIN] if e['id'] != uid] + list(new)
        return self.pull()


class Choosing(Base):
    def test_a_fetch_alone_changes_nothing_in_training(self):
        self.assertEqual({k: x['state'] for k, x in self.list().items()}, dict.fromkeys(('Dinner', 'Bins out', 'Lakes', 'Yoga'), 'new'))
        self.assertEqual(len(self.list()['Yoga']['dates']), 4)   # a series is one thing to choose
        self.assertEqual(self.marks(), {})
        self.assertEqual(events_mod.read(self.p)[0][0]['name'], 'Fondo')
        self.assertLess(self.list()['Lakes']['rank'], self.list()['Bins out']['rank'])

    def test_a_preview_writes_nothing(self):
        before = history.snapshot(self.p)
        r = self.choose(apply=False, Dinner=dict(choice='off'))
        self.assertFalse(r['applied'])
        self.assertIn("Dinner: can't train", r['summary'])
        self.assertEqual(history.snapshot(self.p), before)

    def test_choosing_marks_the_day_and_clearing_takes_it_back(self):
        r = self.choose(Dinner=dict(choice='limit', max_h=1, sport='run', slots=1))
        self.assertTrue(r['plans'])   # the plan that holds the day is rebuilt
        m = self.marks()['2026-12-16']
        self.assertEqual((float(m['max_h']), m['sport'], int(m['slots']), m['notes']), (1, 'run', 1, 'Dinner'))
        self.choose(Dinner=dict(choice='clear'))
        self.assertEqual(self.marks(), {})
        self.assertEqual(self.list()['Dinner']['state'], 'new')

    def test_a_trip_goes_into_the_events_and_out_again(self):
        self.choose(Lakes=dict(choice='trip', type='holiday', limits='only:run'))
        e = next(e for e in events_mod.read(self.p)[0] if e['name'] == 'Lakes')
        self.assertEqual((e['start'], e['end'], e['type'], e['limits']), ('2027-01-08', '2027-01-10', 'holiday', 'only:run'))
        self.assertEqual(self.list()['Lakes']['chosen']['event_id'], e['id'])
        self.choose(Lakes=dict(choice='ignore'))
        self.assertNotIn('Lakes', [e['name'] for e in events_mod.read(self.p)[0]])

    def test_undo_puts_back_every_file_together(self):
        before = history.snapshot(self.p)
        self.choose(Dinner=dict(choice='off'), Lakes=dict(choice='trip'), Yoga=dict(choice='show'))
        commands.call(self.p, 'changes.undo', dict(apply=True), today=TODAY)
        self.assertEqual(history.snapshot(self.p), before)

    def test_a_write_that_fails_leaves_everything_as_it_was(self):
        before = history.snapshot(self.p)
        with mock.patch.object(store, 'write', side_effect=OSError('disk full')), self.assertRaises(OSError):
            self.choose(Dinner=dict(choice='off'), Lakes=dict(choice='trip'))
        self.assertEqual(history.snapshot(self.p), before)

    def test_a_day_you_marked_yourself_is_never_overwritten(self):
        commands.call(self.p, 'availability.set', dict(days={'2026-12-16': dict(max_h=2, notes='mine')}, apply=True), today=TODAY)
        r = self.choose(Dinner=dict(choice='off'))
        self.assertTrue(any('you marked it yourself' in w for w in r['warnings']), r['warnings'])
        self.assertEqual(self.marks()['2026-12-16']['notes'], 'mine')
        self.choose(Dinner=dict(choice='clear'))
        self.assertEqual(self.marks()['2026-12-16']['notes'], 'mine')

    def test_one_date_of_a_series_by_itself(self):
        key = self.list()['Yoga']['key']
        self.choose(Yoga=dict(choice='off'))
        self.assertEqual(len(self.marks()), 4)
        commands.call(self.p, 'calendar.choose', dict(events={key + '/2026-12-22': dict(choice='ignore')}, apply=True), today=TODAY)
        self.assertEqual(sorted(self.marks()), ['2026-12-15', '2026-12-29', '2027-02-02'])
        rows = {x['key']: x for x in ops.listing(self.p, TODAY)['items']}
        self.assertEqual((rows[key]['state'], len(rows[key]['dates']), rows[key + '/2026-12-22']['state']), ('set', 3, 'ignored'))

    def test_ignoring_the_rest_is_one_step_and_lasts(self):
        rows = self.list()
        self.choose(ignore=[x['key'] for t, x in rows.items() if t != 'Dinner'], Dinner=dict(choice='show'))
        self.swap('bins', ev('bins', '2026-12-18', '2026-12-19', 'Bins out late'), ev('new', '2026-12-20', '2026-12-21', 'Lunch'))
        self.assertEqual({t: x['state'] for t, x in self.list().items()}, {'Dinner': 'set', 'Bins out late': 'ignored', 'Lakes': 'ignored', 'Yoga': 'ignored', 'Lunch': 'new'})

    def test_bad_choices_are_refused(self):
        for title, q, why in (('Dinner', dict(choice='maybe'), 'choice is one of'), ('Dinner', dict(choice='limit'), 'a number'), ('Dinner', dict(choice='limit', max_h=0), 'more than 0'),
                              ('Dinner', dict(choice='off', first='soon'), 'YYYY-MM-DD'), ('Dinner', dict(choice='off', first='2026-12-20', last='2026-12-16'), 'before the first'),
                              ('Yoga', dict(choice='trip'), 'repeats'), ('Lakes', dict(choice='trip', type='race'), 'type is one of'), ('Dinner', dict(choice='clear'), 'Nothing was chosen')):
            with self.subTest(q=q), self.assertRaisesRegex(DataError, why):
                self.choose(**{title: q})
        with self.assertRaisesRegex(DataError, 'No event'):
            commands.call(self.p, 'calendar.choose', dict(events={'cal-nope': dict(choice='off')}), today=TODAY)

    def test_other_days_than_its_own(self):
        self.choose(Dinner=dict(choice='off', first='2026-12-17', last='2026-12-18'))
        self.assertEqual(sorted(self.marks()), ['2026-12-17', '2026-12-18'])


class Changed(Base):
    def test_a_moved_event_is_flagged_and_its_mark_moves_with_it(self):
        self.choose(Dinner=dict(choice='off'))
        self.swap('dinner', ev('dinner', '2026-12-18T18:00:00Z', '2026-12-18T21:00:00Z', 'Dinner'))
        x = self.list()['Dinner']
        self.assertEqual((x['state'], x['moved']), ('changed', ['2026-12-18'] * 2))
        self.assertTrue(x['was']['start'].startswith('2026-12-16'))
        self.assertEqual(sorted(self.marks()), ['2026-12-16'])   # a refresh alone moves nothing
        self.assertTrue(any(i['about'] == 'calendar' for i in health.report(self.p, False, None)))
        self.choose(Dinner=dict(choice='off', first=x['moved'][0], last=x['moved'][1]))
        self.assertEqual(sorted(self.marks()), ['2026-12-18'])
        self.assertEqual(self.list()['Dinner']['state'], 'set')

    def test_a_new_time_on_the_same_day_is_flagged_too_and_can_be_left(self):
        self.choose(Dinner=dict(choice='off'))
        self.swap('dinner', ev('dinner', '2026-12-16T12:00:00Z', '2026-12-16T13:00:00Z', 'Dinner'))
        self.assertEqual(self.list()['Dinner']['state'], 'changed')
        self.choose(Dinner=dict(choice='keep'))
        self.assertEqual((self.list()['Dinner']['state'], sorted(self.marks())), ('set', ['2026-12-16']))

    def test_a_moved_trip_moves_its_event_and_keeps_its_id(self):
        self.choose(Lakes=dict(choice='trip', limits='only:run'))
        was = next(e for e in events_mod.read(self.p)[0] if e['name'] == 'Lakes')
        self.swap('away', ev('away', '2027-01-15', '2027-01-19', 'Lakes'))
        x = self.list()['Lakes']
        self.assertEqual(x['moved'], ['2027-01-15', '2027-01-18'])   # a day longer, as it is now
        self.choose(Lakes=dict(choice='trip', first=x['moved'][0], last=x['moved'][1]))
        now = next(e for e in events_mod.read(self.p)[0] if e['name'] == 'Lakes')
        self.assertEqual((now['id'], now['start'], now['end'], now['limits']), (was['id'], '2027-01-15', '2027-01-18', 'only:run'))

    def test_a_cancelled_event_is_said_and_taken_out(self):
        self.choose(Dinner=dict(choice='off'))
        self.swap('dinner')
        self.assertEqual(self.list()['Dinner']['state'], 'gone')
        self.choose(Dinner=dict(choice='clear'))
        self.assertEqual((self.marks(), 'Dinner' in self.list()), ({}, False))

    def test_a_calendar_no_longer_read_is_not_a_cancelled_event(self):
        self.choose(Dinner=dict(choice='off'))
        self.pull(calendars=[SHARED])
        self.assertNotIn('Dinner', self.list())
        self.assertEqual(sorted(self.marks()), ['2026-12-16'])

    def test_a_series_that_only_rolls_on_is_not_news(self):
        self.choose(Yoga=dict(choice='show'))
        self.google.events[MAIN] += weekly(['2027-05-04'])
        self.pull()
        self.assertEqual(self.list()['Yoga']['state'], 'set')      # far off: not asked about yet
        self.google.events[MAIN] += weekly(['2027-01-05'])
        self.pull()
        self.assertEqual(self.list()['Yoga']['state'], 'changed')


class Private(Base):
    def test_only_chosen_events_leave_the_fetched_file(self):
        rows = self.list()
        self.choose(ignore=[rows['Bins out']['key'], rows['Yoga']['key']], Dinner=dict(choice='show'))
        page = files.read_text(dashboard.build(self.p, os.path.join(self.p.runs, sorted(os.listdir(self.p.runs))[-1])))
        rest = page + json.dumps(changelog.read(self.p)) + json.dumps(health.report(self.p, True, None)) + files.read_text(self.p.calendar_choices_file)
        self.assertIn('Dinner', page)
        for title in ('Bins out', 'Yoga', 'Lakes'):
            self.assertNotIn(title, rest)

    def test_the_choices_are_the_athletes_own_file_and_the_fetch_is_not(self):
        self.choose(Dinner=dict(choice='show'))
        own = [f for f, _ in backup.own_files(self.p)]
        self.assertIn(self.p.calendar_choices_file, own)
        self.assertNotIn(self.p.calendar_events_file, own)

    def test_an_invitation_cannot_put_a_formula_in_a_spreadsheet(self):
        self.google.events[MAIN].append(ev('x', '2026-12-20', '2026-12-21', '=HYPERLINK("http://x")'))
        self.pull()
        key = self.list()['=HYPERLINK("http://x")']['key']
        commands.call(self.p, 'calendar.choose', dict(events={key: dict(choice='show')}, apply=True), today=TODAY)
        self.assertIn("'=HYPERLINK", files.read_text(self.p.calendar_choices_file))
        self.assertEqual(store.read(self.p)[0][key]['title'], '=HYPERLINK("http://x")')

    def test_guests_notes_and_places_are_not_asked_for(self):
        fields = next(q['fields'] for m, path, q, _ in self.google.calls if path.endswith('/events'))
        for word in ('description', 'location', 'email', 'displayName', 'organizer', 'hangout'):
            self.assertNotIn(word, fields)

    def test_a_damaged_choices_file_is_said_not_lost(self):
        write_text(self.p.calendar_choices_file, 'key,title,choice\ncal-1,X,maybe\n')
        with self.assertRaisesRegex(DataError, '1 problem'):
            ops.listing(self.p, TODAY)
        self.assertTrue(any(i['about'] == 'calendar' for i in health.report(self.p, False, None)))


class Google(Base):
    def test_only_the_chosen_calendars_are_read_and_every_page(self):
        self.assertEqual(len(store.fetched(self.p)['events']), 7)   # two a page
        self.assertEqual({p for _, p, _, _ in self.google.calls if p.endswith('/events')}, {f'/calendar/v3/calendars/{urllib.parse.quote(MAIN, safe="")}/events'})
        self.assertIn('can\'t be read any more', self.pull(calendars=[MAIN, 'gone']).note)

    def test_tl_pull_and_refresh_keep_the_events_and_ingest_nothing(self):
        said = []
        with keychain(KEYS):
            run_tl(mock.Mock(dir=self.p.root), ['pull', 'google-calendar', '--no-open'], said)
            out = io.StringIO()
            with mock.patch.dict(os.environ, {'TRAININGLOAD_ROOT': self.p.root}), contextlib.redirect_stdout(out):
                tl.main(['refresh', '--source', 'google-calendar', '--no-open', '--json'], host=mock.Mock(say=lambda m: None))
        self.assertTrue(any('4 not chosen yet' in s for s in said), said)
        self.assertEqual(json.loads(out.getvalue())['connectors']['google-calendar']['calendar']['new'], 4)

    def test_the_terminal_lists_and_chooses(self):
        said, t = [], mock.Mock(dir=self.p.root)
        run_tl(t, ['calendar'], said)
        text = '\n'.join(said)
        self.assertIn('Lakes', text)
        key = self.list()['Dinner']['key']
        run_tl(t, ['calendar', 'choose', f'{key}=limit:1.5:run/1', '--no-open'], said)
        self.assertEqual(self.marks(), {})                 # a preview
        with mock.patch('trainingload.cli.change.after_change', lambda p, host, r, open_it: r):
            run_tl(t, ['calendar', 'choose', f'{key}=limit:1.5:run/1', '--no-open', '--apply'], said)
            self.assertEqual(float(self.marks()['2026-12-16']['max_h']), 1.5)
            run_tl(t, ['calendar', 'ignore-rest', '--no-open', '--apply'], said)
            run_tl(t, ['calendar', 'use', 'home', '--no-open', '--apply'], said)
        self.assertEqual(ops.listing(self.p, TODAY)['counts']['new'], 0)
        self.assertEqual(config.raw(self.p)['connectors']['google-calendar']['calendars'], [SHARED])

    def test_connecting_keeps_the_tokens_in_the_keychain_only(self):
        with keychain({}) as kc:
            state = gc.new_state()
            url = dict(urllib.parse.parse_qsl(urllib.parse.urlparse(gc.connect_url(KEYS['client_id'], 'http://127.0.0.1:9', state)).query))
            self.assertEqual((url['code_challenge_method'], url['access_type'], set(url['scope'].split())), ('S256', 'offline', set(gc.SCOPES)))
            self.assertTrue(all(s.endswith('.readonly') for s in gc.SCOPES))
            gc.finish_connect(KEYS['client_id'], 'sec', 'code', '', 'http://127.0.0.1:9', state)
            self.assertEqual(kc, KEYS)
            self.assertTrue(self.google.calls[-1][3]['code_verifier'])
            gc.disconnect()
            self.assertEqual(kc, {})
            self.assertEqual(self.google.calls[-1][3], {'token': 'ref'})
        with self.assertRaisesRegex(DataError, 'nothing saved'):
            gc.check_client('12345', 'sec')

    def test_tl_connect_from_the_first_page_to_the_calendars_chosen(self):
        opened, said = [], []

        def browser(url):   # the person approves: Google sends them to the address it was given, with no path of its own
            opened.append(url)
            q = dict(urllib.parse.parse_qsl(urllib.parse.urlparse(url).query))
            if 'redirect_uri' in q:
                back = f"{q['redirect_uri']}/?{urllib.parse.urlencode(dict(state=q['state'], code='abc', scope=q['scope']))}"
                threading.Thread(target=lambda: urllib.request.urlopen(back, timeout=10).read()).start()
        host, answers = mock.Mock(say=said.append, open_url=browser), iter([KEYS['client_id'], '2'])
        with keychain({}) as kc, mock.patch('trainingload.cli.term.interactive', return_value=True), mock.patch('getpass.getpass', return_value='sec'), \
                mock.patch('builtins.input', lambda prompt='': next(answers)), mock.patch.dict(os.environ, {'TRAININGLOAD_ROOT': self.p.root}), \
                contextlib.redirect_stdout(io.StringIO()):
            tl.main(['connect', 'google-calendar'], host=host)
        self.assertEqual(kc, KEYS)
        self.assertEqual(opened[0], gc.APP_SETTINGS)
        self.assertEqual(config.raw(self.p)['connectors']['google-calendar']['calendars'], [SHARED])   # the main one is listed first
        text = files.read_text(self.p.config_file) + ' '.join(map(str, said))
        self.assertNotIn(KEYS['client_id'], text)

    def test_half_the_permissions_is_not_connected(self):
        with keychain({}) as kc, mock.patch.object(gc, 'http_json', lambda *a, **k: {'refresh_token': 'r', 'scope': gc.SCOPES[0]}), \
                self.assertRaisesRegex(DataError, 'both calendar permissions'):
            gc.finish_connect(KEYS['client_id'], 'sec', 'code')
        self.assertEqual(kc, {})

    def test_errors_say_what_to_do(self):
        with keychain(KEYS):
            for (code, reason), why, kind in (((400, 'invalid_grant'), 'tl connect google-calendar', 'needs_connect'), ((503, ''), 'try again later', None)):
                self.google.fail = code, reason
                with self.subTest(code), self.assertRaisesRegex(DataError, why) as e:
                    gc.access_token()
                if kind:
                    self.assertEqual(e.exception.code, kind)
            for (code, reason), why in (((403, 'accessNotConfigured'), 'API is off'), ((403, 'rateLimitExceeded'), 'wait')):
                self.google.fail = code, reason
                with self.subTest(reason), self.assertRaisesRegex(DataError, why):
                    gc.calendars('acc')


if __name__ == '__main__':
    unittest.main()
