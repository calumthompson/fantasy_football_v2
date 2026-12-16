import json
import unittest
from pathlib import Path
from types import SimpleNamespace

from app.services.app_data import AppData
from integrations.fpl_api.api_handler import FPLParser


class PlayerAvailabilityTests(unittest.TestCase):
    def test_api_status_mapping_and_nullable_chance(self):
        bootstrap = json.loads(
            (
                Path(__file__).resolve().parents[1]
                / "src/integrations/fpl_api/examples/bootstrap-static.json"
            ).read_text()
        )
        record = bootstrap["elements"][0]
        for code, label in (
            ("a", "Available"),
            ("d", "Doubtful"),
            ("i", "Injured"),
            ("s", "Suspended"),
            ("u", "Unavailable"),
            ("n", "Not available"),
            ("new", "Unknown"),
            (None, "Unknown"),
        ):
            for chance in (None, 0, 25, 50, 75, 100):
                with self.subTest(code=code, chance=chance):
                    player = FPLParser.parse_player(
                        {
                            **record,
                            "status": code,
                            "chance_of_playing_next_round": chance,
                        },
                        {"history": [], "history_past": [], "fixtures": []},
                        {record["team"]: "Test team"},
                        {record["element_type"]: "GKP"},
                        {},
                    )
                    self.assertEqual(player.status, label)
                    self.assertEqual(player.chance_of_playing_next_round, chance)
                    self.assertEqual(
                        type(player).model_validate(player.model_dump()), player
                    )

    def test_forecast_getter_applies_setting_once_across_gameweeks(self):
        fixtures = [
            SimpleNamespace(fixture_id=1, gameweek_number=2),
            SimpleNamespace(fixture_id=2, gameweek_number=2),
            SimpleNamespace(fixture_id=3, gameweek_number=3),
            SimpleNamespace(fixture_id=4, gameweek_number=3),
        ]
        lookup = {(1, 1): 4.0, (1, 2): 6.0, (1, 3): 8.0}
        predictions = SimpleNamespace(
            results=[
                SimpleNamespace(player_id=p, fixture_id=f, predicted_points=score)
                for (p, f), score in lookup.items()
            ]
        )
        for status in (
            "Available",
            "Doubtful",
            "Injured",
            "Suspended",
            "Unavailable",
            "Not available",
            "Unknown",
        ):
            for chance in (None, 0, 25, 75, 100):
                player = SimpleNamespace(
                    player_id=1,
                    status=status,
                    upcoming_fixtures=fixtures,
                    chance_of_playing_next_round=chance,
                )
                for haircut in (0.0, 0.20, 1.0):
                    with self.subTest(status=status, chance=chance, haircut=haircut):
                        factor = (
                            1.0
                            if status == "Available"
                            else (chance or 0) / 100 * (1 - haircut)
                        )
                        snapshot = SimpleNamespace(
                            players=[player], get_player_by_id=lambda pid: player
                        )
                        app_data = AppData(
                            snapshot, predictions, playing_chance_haircut=haircut
                        )
                        view = {
                            gw: app_data.get_forecast_points_for_gameweek_player(1, gw)
                            for gw in (2, 3, 4)
                        }
                        self.assertAlmostEqual(view[2], 10.0 * factor)
                        self.assertAlmostEqual(view[3], 8.0 * factor)
                        self.assertEqual(view[4], 0.0)


if __name__ == "__main__":
    unittest.main()
