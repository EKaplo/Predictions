import unittest
from datetime import datetime, timedelta, timezone
from unittest.mock import patch

import server


class RecentPlayerAvailabilityTests(unittest.TestCase):
    def test_player_suggestions_are_limited_to_active_fixture_rosters(self):
        roster = [
            {"name": "Fixture Player", "roster_status": "active"},
            {"name": "Suspended Player", "roster_status": "suspended"},
            {"name": "Former Player", "roster_status": "not_on_roster"},
        ]

        options = server.active_player_search_options(roster, "Arsenal")

        self.assertEqual(options, [{"name": "Fixture Player", "team": "Arsenal"}])
        self.assertEqual(
            server.selected_fixture_player(options, "Fixture Player", "Arsenal"),
            options[0],
        )
        with self.assertRaises(server.SearchNotFoundError):
            server.selected_fixture_player(options, "Fixture Player", "Chelsea")

    def test_only_recently_active_players_are_eligible_for_predictions(self):
        today = datetime.now(timezone.utc).date()
        matches = []
        player_records = {}

        for days_ago in range(1, 6):
            match_id = f"recent-{days_ago}"
            matches.append({
                "id": match_id,
                "date": (today - timedelta(days=days_ago)).isoformat(),
                "status": "finished",
                "home_team": {"id": "chelsea", "name": "Chelsea"},
                "away_team": {"id": "arsenal", "name": "Arsenal"},
            })
            records = []
            if days_ago <= 2:
                records.append({
                    "team_id": "chelsea",
                    "player": {"name": "Recently Active", "position_id": "F"},
                    "stats": [],
                })
            if days_ago == 1:
                records.append({
                    "team_id": "chelsea",
                    "player": {"name": "One Recent Appearance", "position_id": "F"},
                    "stats": [],
                })
            player_records[match_id] = records

        old_match_id = "old-match"
        matches.append({
            "id": old_match_id,
            "date": (today - timedelta(days=120)).isoformat(),
            "status": "finished",
            "home_team": {"id": "chelsea", "name": "Chelsea"},
            "away_team": {"id": "arsenal", "name": "Arsenal"},
        })
        player_records[old_match_id] = [{
            "team_id": "chelsea",
            "player": {"name": "Inactive for Months", "position_id": "F"},
            "stats": [],
        }]

        def fake_pitch_get(path):
            match_id = path.split("/")[-2]
            return player_records[match_id]

        with patch.object(server, "pitch_get", side_effect=fake_pitch_get):
            players = server.predicted_player_stats("Chelsea", "Arsenal", matches, None, [])

        by_name = {player["name"]: player for player in players}
        self.assertIn("Recently Active", by_name)
        self.assertEqual(by_name["Recently Active"]["appearances"], 2)
        self.assertEqual(by_name["Recently Active"]["recentMatches"], 5)
        self.assertEqual(
            by_name["Recently Active"]["lastAppearanceDate"],
            (today - timedelta(days=1)).isoformat(),
        )
        self.assertEqual(len(by_name["Recently Active"]["recentGameStats"]), 5)
        self.assertTrue(by_name["Recently Active"]["recentGameStats"][0]["appeared"])
        self.assertFalse(by_name["Recently Active"]["recentGameStats"][2]["appeared"])
        self.assertIsNone(by_name["Recently Active"]["recentGameStats"][2]["goals"])
        self.assertNotIn("One Recent Appearance", by_name)
        self.assertNotIn("Inactive for Months", by_name)

    def test_player_detail_stats_are_returned_in_newest_first_order(self):
        today = datetime.now(timezone.utc).date()
        matches = []
        player_records = {}
        for days_ago in range(1, 6):
            match_id = f"detail-{days_ago}"
            matches.append({
                "id": match_id,
                "date": (today - timedelta(days=days_ago)).isoformat(),
                "status": "finished",
                "home_team": {"id": "chelsea", "name": "Chelsea"},
                "away_team": {"id": "arsenal", "name": "Arsenal"},
            })
            player_records[match_id] = [{
                "team_id": "chelsea",
                "player": {"name": "Player One", "position_id": "F"},
                "stats": [{
                    "key": "top_stats",
                    "stats": {
                        "Goals": {"stat": {"value": days_ago}},
                        "Assists": {"stat": {"value": days_ago + 1}},
                        "Total shots": {"stat": {"value": days_ago + 2}},
                        "Shots on target": {"stat": {"value": days_ago + 3}},
                    },
                }],
            }]

        with patch.object(
            server,
            "pitch_get",
            side_effect=lambda path: player_records[path.split("/")[-2]],
        ):
            players = server.predicted_player_stats("Chelsea", "Arsenal", matches, None, [])

        player = next(item for item in players if item["name"] == "Player One")
        games = player["recentGameStats"]
        self.assertEqual([game["goals"] for game in games], [1, 2, 3, 4, 5])
        self.assertEqual([game["assists"] for game in games], [2, 3, 4, 5, 6])
        self.assertEqual([game["shots"] for game in games], [3, 4, 5, 6, 7])
        self.assertEqual([game["shotsOnTarget"] for game in games], [4, 5, 6, 7, 8])
        self.assertTrue(all(game["opponent"] == "Arsenal" for game in games))

    def test_requested_player_is_added_outside_the_top_four(self):
        today = datetime.now(timezone.utc).date()
        matches = []
        player_records = {}
        for days_ago in range(1, 6):
            match_id = f"requested-{days_ago}"
            matches.append({
                "id": match_id,
                "date": (today - timedelta(days=days_ago)).isoformat(),
                "status": "finished",
                "home_team": {"id": "chelsea", "name": "Chelsea"},
                "away_team": {"id": "arsenal", "name": "Arsenal"},
            })
            player_records[match_id] = [
                *[{
                    "team_id": "chelsea",
                    "player": {"name": f"Top Player {index}", "position_id": "F"},
                    "stats": [{
                        "key": "top_stats",
                        "stats": {"Goals": {"stat": {"value": 1}}},
                    }],
                } for index in range(4)],
                {
                    "team_id": "chelsea",
                    "player": {"name": "Requested Player", "position_id": "F"},
                    "stats": [],
                },
            ]

        with patch.object(
            server,
            "pitch_get",
            side_effect=lambda path: player_records[path.split("/")[-2]],
        ):
            players = server.predicted_player_stats(
                "Chelsea",
                "Arsenal",
                matches,
                None,
                [],
                requested_player="Requested Player",
                requested_team="Chelsea",
            )

        searched = [player for player in players if player.get("isSearchedPlayer")]
        self.assertEqual(len(searched), 1)
        self.assertEqual(searched[0]["name"], "Requested Player")
        self.assertEqual(len(players), 5)

    def test_exact_team_search_skips_player_lookups(self):
        def fake_ninja_get(endpoint, params):
            if endpoint == "soccerclubs" and params == {"team": "Arsenal"}:
                return [{"name": "Arsenal", "abbreviation": "ARS", "league": "epl"}]
            return []

        with patch.object(server, "ninja_get", side_effect=fake_ninja_get) as mock_get:
            result = server.resolve_search("Arsenal")

        self.assertEqual(result["teamName"], "Arsenal")
        self.assertTrue(result["matched"])
        self.assertEqual(mock_get.call_count, 1)

    def test_single_typo_team_search_resolves_from_club_catalog(self):
        def fake_ninja_get(endpoint, params):
            if endpoint == "soccerclubs" and params == {"team": "Arsenl"}:
                return []
            if endpoint == "soccerclubs" and params.get("league") == "epl":
                return [{"name": "Arsenal", "abbreviation": "ARS"}]
            return []

        with patch.object(server, "ninja_get", side_effect=fake_ninja_get) as mock_get:
            result = server.resolve_search("Arsenl", include_players=False)

        self.assertEqual(result["teamName"], "Arsenal")
        self.assertTrue(result["matched"])
        self.assertFalse(any(call.args[0] == "soccerplayers" for call in mock_get.call_args_list))

    def test_misspelled_player_search_retries_using_last_name(self):
        def fake_league_lookup(endpoint, extra_params=None):
            if endpoint == "soccerclubs":
                return [(league, name, []) for league, name in server.POPULAR_LEAGUES]
            if extra_params == {"name": "Jao Pedro"}:
                return [(league, name, []) for league, name in server.POPULAR_LEAGUES]
            if extra_params == {"name": "Pedro"}:
                return [(
                    "epl",
                    "Premier League",
                    [{
                        "name": "João Pedro",
                        "team": {"name": "Chelsea", "abbreviation": "CHE"},
                    }],
                )]
            self.fail(f"Unexpected player lookup: {extra_params}")

        with patch.object(server, "ninja_get", return_value=[]), patch.object(
            server, "league_lookup", side_effect=fake_league_lookup
        ):
            result = server.resolve_search("Jao Pedro")

        self.assertEqual(result["kind"], "player")
        self.assertEqual(result["player"], "João Pedro")
        self.assertEqual(result["teamName"], "Chelsea")
        self.assertTrue(result["matched"])

    def test_unmatched_search_does_not_fall_through_to_provider_error(self):
        with patch.object(server, "NINJA_KEY", "configured"), patch.object(
            server, "reconcile_predictions"
        ), patch.object(
            server,
            "resolve_search",
            return_value={"teamName": "Unknown", "matched": False},
        ):
            with self.assertRaises(server.SearchNotFoundError):
                server.analyze("Unknown")

    def test_team_logo_uses_https_pitch_image(self):
        matches = [{
            "home_team": {"id": "t_arsenal", "name": "Arsenal"},
            "away_team": {"id": "t_other", "name": "Other"},
        }]
        with patch.object(
            server,
            "pitch_get",
            return_value={"data": {"image_url": "https://assets.example/arsenal.svg"}},
        ):
            logo = server.team_logo_url("Arsenal", matches)

        self.assertEqual(logo, "https://assets.example/arsenal.svg")

    def test_team_logo_rejects_non_https_image(self):
        matches = [{
            "home_team": {"id": "t_arsenal", "name": "Arsenal"},
            "away_team": {"id": "t_other", "name": "Other"},
        }]
        with patch.object(
            server,
            "pitch_get",
            return_value={"data": {"image_url": "http://assets.example/arsenal.svg"}},
        ):
            logo = server.team_logo_url("Arsenal", matches)

        self.assertIsNone(logo)


if __name__ == "__main__":
    unittest.main()
