"""The dashboard's Data review page: what it is given (dashboard/review.py) and the changes it can ask for."""
import os, re, unittest
from datetime import date

from tests.test_dashboard_in_chrome import Folder, payload
from trainingload.analysis import report
from trainingload.athlete import data_reviews
from trainingload.dashboard import build, page, review
from trainingload.ops import commands
from trainingload.platform import files


def findings(run_dir, rows):
    files.write_csv(os.path.join(run_dir, 'data_checks.csv'), report.CHECK_COLUMNS, rows)


class Review(unittest.TestCase):
    def test_open_findings_of_90_days_newest_first_named_and_counted(self):
        with Folder() as f:
            recent = build.read_run(f.run)['recent']
            uid, as_of = recent[0]['uid'], date.fromisoformat(recent[0]['start'][:10])
            findings(f.run, [['speed:a', 'speed', '2026-03-01', uid, 'old'], ['speed:b', 'speed', str(as_of), uid, 'new'],
                             ['speed:c', 'speed', '2025-01-01', uid, 'long ago'], ['speed:d', 'speed', str(as_of), uid, 'fine']])
            data_reviews.write(f.paths, {'speed:d': dict(id='speed:d', note='ferry', at='x')})
            got = review.gather(f.paths, f.run, as_of, recent)
            self.assertEqual([x['id'] for x in got['findings']], ['speed:b', 'speed:a'])
            self.assertEqual((got['older'], got['reviewed']), (1, 1))
            self.assertTrue(got['findings'][0]['names'][0].startswith(recent[0]['start'][:10]))
            self.assertIn('review', payload(f.page()))

    def test_the_page_can_mark_a_finding_fine_and_preview_first(self):
        with Folder() as f:
            recent = build.read_run(f.run)['recent']
            findings(f.run, [['speed:b', 'speed', recent[0]['start'][:10], recent[0]['uid'], 'new']])
            today = date.fromisoformat(recent[0]['start'][:10])
            preview = commands.OPS['checks.review'](f.paths, {'ids': ['speed:b']}, False, today)
            self.assertFalse(preview['applied'])
            self.assertEqual(data_reviews.read(f.paths), {})
            done = commands.OPS['checks.review'](f.paths, {'ids': 'speed:b', 'note': 'ok'}, True, today)
            self.assertEqual(done['follow_up'], ['dashboard'])   # the page drops it at once
            self.assertEqual(data_reviews.read(f.paths)['speed:b']['note'], 'ok')


    def test_no_element_has_a_pages_name_as_its_id(self):
        """#tools opens the Tools page: an element with that id would have the browser scroll to it instead."""
        html, app = page.template(), files.read_text(os.path.join(page.HERE, 'js', 'app.js'))
        tabs = re.findall(r"\['([a-z]+)', '[A-Z][^']*'\]", app.split('const TABS = ', 1)[1].split('\n', 1)[0])
        self.assertEqual(tabs, ['training', 'plan', 'health', 'activities', 'tools', 'review'])
        self.assertEqual([t for t in tabs if f'id="{t}"' in html or f"id: '{t}'" in html], [])


if __name__ == '__main__':
    unittest.main()
