"""Extract folders are named by date, source and method; tl data relabel renames older date-only ones safely."""
import os, re, unittest
from unittest import mock

from tests.helpers import TempRoot, activity, bundle
from tests.test_whoop_export import export as whoop_export
from trainingload.ingestion import lifecycle, service
from trainingload.store import extracts, master


def garmin(t, name, mode='incremental'):
    b = bundle([activity('garmin:1', '2026-01-05 07:00:00')])
    b['meta']['mode'] = mode
    return t.write(name, b)


def named(t, eid, name):
    """Give an extract a name from an earlier toolkit (as if stored so), without a rename history."""
    man = extracts.load_manifest(t.paths)
    e = extracts.find(man, eid)
    extracts.rename(t.paths, e, name)
    e.pop('renamed_from')
    extracts.save_manifest(t.paths, man)
    service.rebuild(t.paths)   # the master records extract ids
    return name


def date_only(t, i, mode):
    """An extract as stored before labels: the date alone."""
    eid = service.ingest(t.paths, garmin(t, f'{i}.json', mode))['extract_id']
    return named(t, eid, '2026_01_0%d' % (i + 1))


class Names(unittest.TestCase):
    def test_a_new_extract_says_where_it_came_from_and_how(self):
        with TempRoot() as t:
            a = service.ingest(t.paths, garmin(t, 'a.json'))['extract_id']
            b = service.ingest(t.paths, whoop_export(os.path.join(t.dir, 'w.zip')))['extract_id']
            self.assertRegex(a, r'^\d{4}-\d{2}-\d{2}-\d{2}-\d{2}_garmin_bundle$')   # a canonical bundle (no adapter)
            self.assertRegex(b, r'^\d{4}-\d{2}-\d{2}-\d{2}-\d{2}_whoop_export$')
            self.assertTrue(os.path.isdir(os.path.join(t.paths.extracts, b)))

    def test_pulls_say_full_or_incremental(self):
        self.assertEqual(service.name_for('garmin', 'garmin', 'full'), 'garmin_browser_full')
        self.assertEqual(service.name_for('strava', 'strava', 'incremental'), 'strava_api_incremental')
        self.assertEqual(service.name_for('strava', 'strava_export', 'full'), 'strava_export')
        self.assertEqual(service.name_for('wahoo', 'file', None), 'wahoo_file')

    def test_relabel_renames_old_extracts_keeps_their_old_ids_and_rebuilds(self):
        with TempRoot() as t:
            old = [date_only(t, i, mode) for i, mode in enumerate(('full', 'incremental'))]
            self.assertTrue(all(re.fullmatch(r'\d{4}_\d{2}_\d{2}(_\d+)?', x) for x in old))
            before = master.load(t.paths).activities
            done = service.relabel(t.paths)
            new = [n for _, n in done]
            self.assertEqual([o for o, _ in done], old)
            self.assertEqual([n[17:] for n in new], ['garmin_bundle', 'garmin_bundle_2'])
            self.assertTrue(all(extracts.CURRENT_ID.fullmatch(n) for n in new))
            man = extracts.load_manifest(t.paths)
            self.assertEqual(extracts.find(man, old[0])['id'], new[0])   # the old id still finds it
            self.assertTrue(all(ok for _, ok in extracts.verify(t.paths)))
            self.assertEqual(sorted(os.listdir(t.paths.extracts)), sorted(new))
            master.require_current(t.paths)                               # master rebuilt with the new ids
            self.assertEqual(master.load(t.paths).activities.keys(), before.keys())
            self.assertEqual(service.relabel(t.paths), [])                 # nothing left to do
            lifecycle.retire(t.paths, old[1])                                # tl data commands take the old id
            self.assertTrue(extracts.find(extracts.load_manifest(t.paths), new[1]).get('retired'))

    def test_the_time_is_when_the_data_was_pulled_in_local_time(self):
        from datetime import datetime, timezone
        utc = datetime(2026, 12, 7, 21, 5, tzinfo=timezone.utc)
        self.assertEqual(extracts.stamp(utc.isoformat().replace('+00:00', 'Z')), utc.astimezone().strftime('%Y-%m-%d-%H-%M'))
        self.assertEqual(extracts.stamp('2026-12-07T22:27:11'), '2026-12-07-22-27')           # local already
        self.assertEqual(extracts.stamp('2026-12-07', '2026-12-08T09:15:00'), '2026-12-08-09-15')   # no time: ingest's

    def test_relabel_renames_dated_names_too_and_keeps_every_former_id(self):
        with TempRoot() as t:
            first = date_only(t, 0, 'full')
            labelled = service.relabel(t.paths)[0][1]
            older = named(t, labelled, '2026_01_01_garmin_bundle')   # as named between labels and times
            man = extracts.load_manifest(t.paths)
            extracts.find(man, older)['renamed_from'] = [first, labelled]
            extracts.save_manifest(t.paths, man)
            done = service.relabel(t.paths)
            self.assertEqual([o for o, _ in done], [older])
            man = extracts.load_manifest(t.paths)
            for former in (first, labelled, older):
                self.assertEqual(extracts.find(man, former)['id'], done[0][1])

    def test_a_failed_relabel_puts_every_folder_back(self):
        with TempRoot() as t:
            old = [date_only(t, i, mode) for i, mode in enumerate(('full', 'incremental'))]
            with mock.patch.object(service.extracts, 'save_manifest', side_effect=KeyboardInterrupt):
                with self.assertRaises(KeyboardInterrupt):
                    service.relabel(t.paths)
            self.assertEqual(sorted(os.listdir(t.paths.extracts)), sorted(old))
            self.assertTrue(all(ok for _, ok in extracts.verify(t.paths)))


if __name__ == '__main__':
    unittest.main()
