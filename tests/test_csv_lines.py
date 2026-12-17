"""Messages about a CSV the athlete edits name the line as an editor shows it: blank lines and cells holding a line
break count."""
import os, unittest

from tests.helpers import CONFIG, TempRoot
from trainingload.plan import build, revise
from trainingload.platform import activity_corrections, event_links, events
from trainingload.platform.errors import DataError


class LineNumbers(unittest.TestCase):
    def setUp(self):
        self.t = self.enterContext(TempRoot(CONFIG))

    def write(self, name, text):
        with open(os.path.join(self.t.dir, name), 'w', encoding='utf-8', newline='') as f:
            f.write(text)

    def test_events_links_and_corrections(self):
        self.write('events.csv', 'name,start,type\r\nA,2026-01-01,race\r\n\r\n\r\nB,soon,race\r\n')
        self.write('event_activities.csv', 'event_id,uid\nev-1,garmin:1\n\nev-1,nonsense\n')
        self.write('activity_corrections.csv', 'uid,tss\n\ngarmin:1,80\n\ngarmin:1,90\n\nnonsense,80\n')
        self.assertIn('events.csv line 5 (B): start', events.read(self.t.paths)[1][0])
        self.assertIn('line 4: uid', event_links.read_links(self.t.paths)[1][0])
        twice, bad = activity_corrections.read(self.t.paths)[1]
        self.assertIn('line 5: garmin:1 is corrected twice', twice)
        self.assertIn('line 7: uid', bad)

    def test_a_cell_with_a_line_break(self):
        self.write('events.csv', 'name,start,type,notes\nA,2026-01-01,race,"one\ntwo\n\nthree"\nB,soon,race,"x\ny"\n')
        self.assertIn('events.csv line 6 (B)', events.read(self.t.paths)[1][0])

    def test_a_plan_folders_files(self):
        self.write('availability.csv', 'day_or_date,max_h\nMon,1\n\nTue,lots\n')
        self.write('plan_matches.csv', 'date,slot,uid\n\nsoon,1,\n')
        self.write('sessions.csv', 'week,day,date,session,hours,planned_tss,template,pinned\n\n1,Mon,2026-01-05,x,lots,5,easy,1\n')
        for read, line in ((lambda: build.read_availability(self.t.dir), 'availability.csv line 4'),
                           (lambda: revise.read_matches(self.t.dir), 'plan_matches.csv line 3'),
                           (lambda: build.read_pinned(self.t.dir, build.date(2026, 1, 5)), 'sessions.csv line 3'),
                           (lambda: build.schedule(self.t.dir, {}, None, None, None, 0, 0, 0, None), 'sessions.csv line 3')):
            with self.assertRaisesRegex(DataError, line):
                read()


if __name__ == '__main__':
    unittest.main()
