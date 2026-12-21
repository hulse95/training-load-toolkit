"""What the activity log's column picker can show (ADR 0057): every stored field reaches it, described."""
import unittest

from trainingload.analysis import runs
from trainingload.domain import dictionary, schema


class Fields(unittest.TestCase):
    def test_every_text_or_number_an_activity_stores_reaches_the_picker(self):
        stored = {k for k, (kind, _) in schema.ACTIVITY_FIELDS.items() if kind in (str, float)}
        self.assertEqual(stored, set(runs.SESSION_FIELDS) | runs._RECENT_HAS)
        columns = runs.COLUMNS['recent_activities.csv']
        self.assertEqual(len(columns), len(set(columns)))

    def test_each_is_described(self):
        self.assertFalse([k for k in (*runs.SESSION_FIELDS, *runs.SESSION_PEAKS) if k not in dictionary.COLUMNS])


if __name__ == '__main__':
    unittest.main()
