"""What only Windows needs (ADR 0112). What an access list says, and asking the system, are tested anywhere; the rest on Windows."""
import os, subprocess, tempfile, unittest
from unittest import mock

from tests.helpers import CONFIG, TempRoot
from trainingload.platform import clock, files, windows

ME = 'S-1-5-21-1-2-3-1001'


class AccessList(unittest.TestCase):
    def test_who_else_can_open_it(self):
        for sddl, others in ((f'D:PAI(A;OICI;FA;;;SY)(A;OICI;FA;;;BA)(A;OICI;FA;;;{ME})', set()),
                             (f'D:AI(A;OICIID;FA;;;{ME})(A;OICIID;0x1200a9;;;BU)', {'BU'}),          # Users may read
                             (f'D:(A;;FA;;;{ME})(A;;FA;;;S-1-5-21-1-2-3-1002)', {'S-1-5-21-1-2-3-1002'}),
                             (f'D:(D;;FA;;;WD)(A;;FA;;;{ME})', set()),                                 # refused, not let in
                             ('D:(A;;FA;;;LA)', {'LA'}), ('D:NO_ACCESS_CONTROL', {'WD'}), ('', {'WD'}),
                             ('D:P', set())):                                                          # an empty list: nobody
            with self.subTest(sddl=sddl):
                self.assertEqual(windows.others(sddl, ME), others)
        self.assertEqual(windows.others('D:(A;;FA;;;LA)', 'S-1-5-21-1-2-3-500'), set())

    def test_the_account_is_whoamis(self):
        self.addCleanup(windows.account.cache_clear)
        windows.account.cache_clear()
        with mock.patch.object(windows.subprocess, 'run', return_value=subprocess.CompletedProcess([], 0, f'"pc\\a, b","{ME}"\n', '')):
            self.assertEqual(windows.account(), ME)

    def test_files_ask_it_there(self):
        with mock.patch.object(windows, 'here', True), mock.patch.object(windows, 'exposed', return_value=True), \
                mock.patch.object(windows, 'make_private') as made:
            self.assertTrue(files.exposed('x'))
            self.assertEqual(files.make_private('x'), 1)
            made.assert_called_once_with('x')

    def test_the_computers_zone_dates_files_where_an_adapter_cannot_find_it(self):
        with TempRoot(CONFIG) as t:
            with mock.patch.object(windows, 'zone_name', return_value=None):
                self.assertIsNone(clock.zone_text(t.paths))
            with mock.patch.object(windows, 'zone_name', return_value='Europe/Paris'):
                self.assertIn('Europe/Paris', clock.zone_text(t.paths))


@unittest.skipUnless(windows.here, 'needs Windows')
class Real(unittest.TestCase):
    def test_a_folder_and_all_in_it_are_made_private(self):
        with tempfile.TemporaryDirectory() as d:
            root = os.path.join(d, 'my é data')
            sub = os.path.join(root, 'raw')
            os.makedirs(sub)
            one = os.path.join(sub, 'one.json')
            files.write_text(one, 'x')
            for p in (root, one):
                windows.run(['icacls', p, '/grant', '*S-1-5-32-545:R'])   # Users, by name on the file itself too
                self.assertTrue(files.exposed(p))
            files.make_private(root)
            files.write_text(os.path.join(sub, 'two.json'), 'x')
            for p in (root, sub, one, os.path.join(sub, 'two.json')):
                self.assertFalse(files.exposed(p), p)
            self.assertEqual(files.read_text(one), 'x')
            files.write_text(one, 'y')   # and still ours to change

    def test_its_zone_has_a_usual_name(self):
        self.assertTrue(clock.zone_ok(windows.zone_name()))

    def test_powershell_takes_and_gives_any_letter(self):
        self.assertEqual(windows.powershell('$env:TL_X', TL_X='é 数').stdout.strip(), 'é 数')


if __name__ == '__main__':
    unittest.main()
