import unittest
from unittest.mock import Mock

from integrations.fpl_api.api_handler import FPLAPIClient


class RecommendationTeamTests(unittest.TestCase):
    def setUp(self):
        self.client = FPLAPIClient.__new__(FPLAPIClient)
        self.client._parser = Mock()
        self.client._parser.parse_manager_team_picks.side_effect = lambda record: record['picks']
        self.client.fetch_manager_team_data = Mock()

    def test_skips_free_hit_and_uses_previous_squad_and_bank(self):
        latest = {'active_chip': 'freehit'}
        previous = {'active_chip': None, 'picks': [1, 2], 'entry_history': {'bank': 17}}
        self.client.fetch_manager_team_data.return_value = previous
        self.assertEqual(self.client.load_recommendation_team(12, latest), ([1, 2], 11, 17))
        self.client.fetch_manager_team_data.assert_called_once_with(11)

    def test_keeps_latest_team_including_wildcard(self):
        for chip in (None, 'wildcard', 'bboost', '3xc'):
            with self.subTest(chip=chip):
                latest = {'active_chip': chip, 'picks': [3], 'entry_history': {'bank': 0}}
                self.assertEqual(self.client.load_recommendation_team(12, latest), ([3], 12, 0))
        self.client.fetch_manager_team_data.assert_not_called()

    def test_no_eligible_gameweek(self):
        self.assertIsNone(self.client.load_recommendation_team(1, {'active_chip': 'freehit'}))
        self.client.fetch_manager_team_data.assert_not_called()

    def test_skips_consecutive_free_hits(self):
        self.client.fetch_manager_team_data.side_effect = [
            {'active_chip': 'freehit'},
            {'active_chip': None, 'picks': [4], 'entry_history': {'bank': 5}},
        ]
        self.assertEqual(self.client.load_recommendation_team(3, {'active_chip': 'freehit'}), ([4], 1, 5))


if __name__ == '__main__':
    unittest.main()
