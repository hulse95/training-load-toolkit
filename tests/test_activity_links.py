"""Links from the dashboard's activity table to each source's activity page."""
import unittest

from trainingload.dashboard.build import activity_links
from trainingload.domain.schema import activity_url


class ActivityUrl(unittest.TestCase):
    def test_platform_ids_link_to_their_pages(self):
        self.assertEqual(activity_url('garmin:20512345678'), 'https://connect.garmin.com/modern/activity/20512345678')
        self.assertEqual(activity_url('strava:16345678901'), 'https://www.strava.com/activities/16345678901')

    def test_no_link_without_a_platform_id(self):
        self.assertIsNone(activity_url('garmin:20261206T070000'))   # a FIT file filed with --option source=garmin
        self.assertIsNone(activity_url('wahoo:123'))                 # a source with no known web page
        self.assertIsNone(activity_url('fit:20261206T070000_1'))
        self.assertIsNone(activity_url('strava:'))


class ActivityLinks(unittest.TestCase):
    def test_one_link_per_source_record_in_order(self):
        self.assertEqual(activity_links('garmin:1 strava:2 fit:20260101T070000'),
                         [{'source': 'garmin', 'url': 'https://connect.garmin.com/modern/activity/1'},
                          {'source': 'strava', 'url': 'https://www.strava.com/activities/2'}])

    def test_runs_before_analysis_3_5_have_no_links(self):
        self.assertEqual(activity_links(''), [])


if __name__ == '__main__':
    unittest.main()
