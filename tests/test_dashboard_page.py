"""The dashboard page is put together from index.html, styles.css and js/ (trainingload/dashboard/page)."""
import os, re, unittest
from unittest import mock

from trainingload.analysis import report
from trainingload.dashboard import page
from trainingload.platform import files


class Page(unittest.TestCase):
    def test_every_script_is_in_the_page_once(self):
        found = {n[:-3] for n in os.listdir(os.path.join(page.HERE, 'js'))}
        self.assertEqual(sorted(page.SCRIPTS), sorted(found))
        html = page.template()
        for name in page.SCRIPTS:
            self.assertEqual(html.count(files.read_text(os.path.join(page.HERE, 'js', name + '.js'))), 1, name)

    def test_one_file_with_one_place_for_the_data(self):
        html = page.template()
        self.assertEqual(html.count('/*__DATA__*/null'), 1)
        for left in ('__STYLES__', '__SCRIPTS__', '<link', ' src="'):
            self.assertNotIn(left, html)

    def test_the_phones_rules_reach_nothing_wider(self):
        css = re.sub(r'/\*.*?\*/', '', files.read_text(os.path.join(page.HERE, 'phone.css')), flags=re.S)
        before, query, rest = re.split(r'@media ([^{]*)\{', css)
        self.assertEqual(sorted(s.strip() for s in re.findall(r'([^{}]+)\{', before)), ['.disp', '.phone-bar, #page-name, #disp-btn'])
        self.assertEqual(rest.count('}') - rest.count('{'), 1)   # its closing brace, and
        self.assertTrue(rest.rstrip().endswith('}\n}'))          # nothing after it
        js = files.read_text(os.path.join(page.HERE, 'js', 'phone.js'))
        self.assertIn(f"matchMedia('{query.strip()}')", js)

    def test_a_runs_code_hash_covers_the_whole_page(self):
        before = report.code_sha256()
        for part in ('index.html', 'styles.css', 'phone.css', os.path.join('js', 'app.js')):
            path, real = os.path.join(page.HERE, part), files.read_bytes
            with mock.patch.object(files, 'read_bytes', lambda p, path=path, real=real: real(p) + (b'x' if p == path else b'')):
                self.assertNotEqual(report.code_sha256(), before, part)


if __name__ == '__main__':
    unittest.main()
