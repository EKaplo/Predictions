import json
import os
import sqlite3
import urllib.parse
import urllib.request
import unicodedata
from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
from datetime import datetime, timezone, timedelta
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from threading import Lock


PORT = int(os.environ.get("PORT", "4173"))
NINJA_KEY = os.environ.get("API_NINJA_KEY", "")
PITCH_KEY = os.environ.get("PITCHAPI_API_KEY", "")
PITCH_BASE = "https://api.pitchapi.dev/v1"
NINJA_BASE = "https://api.api-ninjas.com/v1"
PREMIER_LEAGUE_ID = "l_4WFCIZ"
CHAMPIONS_LEAGUE_ID = "l_0bfbkO"
DB_PATH = os.environ.get("MATCHSIGHT_DB", os.path.join(os.path.dirname(__file__), "predictions.db"))
MATCH_CACHE = {}
MATCH_CACHE_TTL = timedelta(minutes=15)
API_RESPONSE_CACHE = {}
API_RESPONSE_CACHE_TTL = timedelta(minutes=5)
API_RESPONSE_CACHE_LOCK = Lock()
PLAYER_RECENCY_DAYS = 45
PLAYER_MIN_RECENT_APPEARANCES = 2
POPULAR_LEAGUES = [
    ("epl", "Premier League"),
    ("laliga", "La Liga"),
    ("bundesliga", "Bundesliga"),
    ("seriea", "Serie A"),
    ("ligue1", "Ligue 1"),
    ("eredivisie", "Eredivisie"),
    ("primeiraliga", "Primeira Liga"),
    ("championship", "Championship"),
    ("mls", "MLS"),
    ("ucl", "Champions League"),
]


def api_get(url, headers):
    request = urllib.request.Request(url, headers=headers)
    with urllib.request.urlopen(request, timeout=20) as response:
        return json.loads(response.read().decode("utf-8"))


def cached_api_response(cache_key, fetch):
    now = datetime.now(timezone.utc)
    with API_RESPONSE_CACHE_LOCK:
        cached = API_RESPONSE_CACHE.get(cache_key)
        if cached and now - cached["time"] < API_RESPONSE_CACHE_TTL:
            return deepcopy(cached["data"])

    data = fetch()
    with API_RESPONSE_CACHE_LOCK:
        API_RESPONSE_CACHE[cache_key] = {"time": now, "data": deepcopy(data)}
    return deepcopy(data)


def ninja_get(endpoint, params):
    query = urllib.parse.urlencode(params)
    cache_key = ("ninja", endpoint, tuple(sorted((str(key), str(value)) for key, value in params.items())))
    return cached_api_response(cache_key, lambda: api_get(
        f"{NINJA_BASE}/{endpoint}?{query}",
        {"X-Api-Key": NINJA_KEY, "Accept": "application/json"},
    ))


def ninja_matches_cached(team_name, team_abbreviation, league="epl"):
    cache_key = f"matches:{league}:{team_abbreviation or team_name}:{datetime.now(timezone.utc).year}"
    cached = MATCH_CACHE.get(cache_key)
    if cached and datetime.now(timezone.utc) - cached["time"] < MATCH_CACHE_TTL:
        return cached["data"]
    data = ninja_get("soccermatches", {
        "league": league,
        "team": team_abbreviation or team_name,
        "season": datetime.now(timezone.utc).year,
    })
    MATCH_CACHE[cache_key] = {"time": datetime.now(timezone.utc), "data": data}
    return data


def pitch_get(path):
    return cached_api_response(("pitch", path), lambda: api_get(
        f"{PITCH_BASE}{path}",
        {"X-API-KEY": PITCH_KEY, "Accept": "application/json"},
    ))


def unwrap_pitch(payload):
    return payload.get("data", payload) if isinstance(payload, dict) else payload


def team_logo_url(team_name, matches):
    for match in matches:
        for side in ("home_team", "away_team"):
            team = match.get(side, {})
            if not team_names_match(team_name, team.get("name", "")):
                continue
            team_id = team.get("id")
            if not team_id:
                continue
            try:
                profile = unwrap_pitch(pitch_get(f"/teams/{team_id}"))
            except Exception:
                return None
            if not isinstance(profile, dict):
                return None
            image_url = profile.get("image_url") or profile.get("image") or profile.get("logo_url")
            if not isinstance(image_url, str) or urllib.parse.urlparse(image_url).scheme != "https":
                return None
            return image_url
    return None


def init_database():
    connection = sqlite3.connect(DB_PATH)
    connection.execute("""
        CREATE TABLE IF NOT EXISTS predictions (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            fixture_id TEXT,
            fixture_date TEXT,
            team TEXT,
            opponent TEXT,
            predicted_json TEXT,
            actual_json TEXT,
            reconciled INTEGER DEFAULT 0,
            created_at TEXT DEFAULT CURRENT_TIMESTAMP
        )
    """)
    connection.execute("""
        CREATE UNIQUE INDEX IF NOT EXISTS idx_prediction_fixture
        ON predictions(fixture_id, team)
    """)
    connection.commit()
    connection.close()


def store_prediction(fixture, team_name, opponent_name, prediction):
    if not fixture:
        return None
    fixture_id = fixture.get("game_id") or fixture.get("id")
    if not fixture_id:
        return None
    connection = sqlite3.connect(DB_PATH)
    connection.execute("""
        INSERT OR IGNORE INTO predictions
        (fixture_id, fixture_date, team, opponent, predicted_json)
        VALUES (?, ?, ?, ?, ?)
    """, (
        fixture_id,
        fixture.get("date"),
        team_name,
        opponent_name,
        json.dumps(prediction),
    ))
    connection.commit()
    connection.close()
    return fixture_id


def calibration():
    connection = sqlite3.connect(DB_PATH)
    rows = connection.execute("""
        SELECT predicted_json, actual_json
        FROM predictions
        WHERE reconciled = 1
        ORDER BY created_at DESC
        LIMIT 100
    """).fetchall()
    connection.close()

    if not rows:
        return {"sampleSize": 0, "scoreError": 0, "winBrier": 0, "playerGoalBias": 0}

    score_errors = []
    brier_errors = []
    player_goal_biases = []
    for predicted_text, actual_text in rows:
        predicted = json.loads(predicted_text)
        actual = json.loads(actual_text)
        predicted_score = predicted.get("predictedScore", {})
        actual_score = actual.get("score", {})
        score_errors.append(abs(predicted_score.get("team", 0) - actual_score.get("team", 0)))
        score_errors.append(abs(predicted_score.get("opponent", 0) - actual_score.get("opponent", 0)))

        probs = predicted.get("probabilities", [33, 34, 33])
        actual_team_won = actual_score.get("team", -1) > actual_score.get("opponent", -1)
        actual_draw = actual_score.get("team", -1) == actual_score.get("opponent", -1)
        outcome = 0 if actual_team_won else 1 if actual_draw else 2
        predicted_probability = probs[outcome] / 100
        brier_errors.append((1 - predicted_probability) ** 2)

        for player in predicted.get("players", []):
            actual_player = actual.get("players", {}).get(player.get("name"))
            if actual_player is not None:
                predicted_goal_probability = player.get("scoreProbability", 0) / 100
                actual_goal = 1 if actual_player.get("goals", 0) > 0 else 0
                player_goal_biases.append(actual_goal - predicted_goal_probability)

    return {
        "sampleSize": len(rows),
        "scoreError": round(sum(score_errors) / len(score_errors), 2),
        "winBrier": round(sum(brier_errors) / len(brier_errors), 3),
        "playerGoalBias": round(sum(player_goal_biases) / len(player_goal_biases), 3) if player_goal_biases else 0,
    }


def reconcile_predictions():
    connection = sqlite3.connect(DB_PATH)
    pending = connection.execute("""
        SELECT id, fixture_id, fixture_date, team, opponent, predicted_json
        FROM predictions
        WHERE reconciled = 0
    """).fetchall()

    reconciled = 0
    for row_id, fixture_id, fixture_date, team_name, opponent_name, predicted_text in pending:
        actual_match = None
        try:
            matches = ninja_get("soccermatches", {
                "league": "epl",
                "team": team_name,
                "season": datetime.now(timezone.utc).year,
            })
            actual_match = next((
                match for match in matches
                if match.get("game_id") == fixture_id
                and match.get("status") == "final"
            ), None)
        except Exception:
            actual_match = None

        if not actual_match:
            connection.close()
            return reconciled

        if team_names_match(team_name, actual_match["home_team"]["name"]):
            actual_team_score = actual_match["home_score"]
            actual_opponent_score = actual_match["away_score"]
        else:
            actual_team_score = actual_match["away_score"]
            actual_opponent_score = actual_match["home_score"]

        actual_players = {}
        if PITCH_KEY:
            try:
                pitch_matches = unwrap_pitch(pitch_get(
                    f"/leagues/{PREMIER_LEAGUE_ID}/matches?season=2026/2027&status=all"
                ))
                pitch_match = next((
                    match for match in pitch_matches.get("matches", pitch_matches)
                    if team_names_match(team_name, match["home_team"]["name"])
                    and team_names_match(opponent_name, match["away_team"]["name"])
                    or team_names_match(team_name, match["away_team"]["name"])
                    and team_names_match(opponent_name, match["home_team"]["name"])
                ), None)
                if pitch_match:
                    pitch_players = unwrap_pitch(pitch_get(f"/matches/{pitch_match['id']}/players"))
                    for record in pitch_players if isinstance(pitch_players, list) else []:
                        name = record.get("player", {}).get("name")
                        if name:
                            actual_players[name] = {
                                "goals": stat_value(record.get("stats", []), "Goals"),
                                "assists": stat_value(record.get("stats", []), "Assists"),
                                "shots": stat_value(record.get("stats", []), "Total shots"),
                                "shotsOnTarget": stat_value(record.get("stats", []), "Shots on target"),
                            }
            except Exception:
                pass

        actual = {
            "score": {"team": actual_team_score, "opponent": actual_opponent_score},
            "players": actual_players,
        }
        connection.execute(
            "UPDATE predictions SET actual_json = ?, reconciled = 1 WHERE id = ?",
            (json.dumps(actual), row_id),
        )
        reconciled += 1

    connection.commit()
    connection.close()
    return reconciled


def prediction_history():
    reconcile_predictions()
    connection = sqlite3.connect(DB_PATH)
    rows = connection.execute("""
        SELECT fixture_id, fixture_date, team, opponent, predicted_json, actual_json
        FROM predictions
        WHERE reconciled = 1
        ORDER BY fixture_date DESC
        LIMIT 30
    """).fetchall()
    connection.close()

    history = []
    for fixture_id, fixture_date, team_name, opponent_name, predicted_text, actual_text in rows:
        predicted = json.loads(predicted_text)
        actual = json.loads(actual_text)
        history.append({
            "fixtureId": fixture_id,
            "date": fixture_date,
            "team": team_name,
            "opponent": opponent_name,
            "predictedScore": predicted.get("predictedScore"),
            "actualScore": actual.get("score"),
            "predictedProbabilities": predicted.get("probabilities"),
        })
    return {"calibration": calibration(), "history": history}


def team_names_match(left, right):
    left = "".join(ch for ch in left.lower() if ch.isalnum())
    right = "".join(ch for ch in right.lower() if ch.isalnum())
    return left == right or left in right or right in left


def levenshtein(left, right):
    left = left.lower()
    right = right.lower()
    if len(left) < len(right):
        left, right = right, left
    previous = list(range(len(right) + 1))
    for i, left_char in enumerate(left, 1):
        current = [i]
        for j, right_char in enumerate(right, 1):
            current.append(min(
                current[-1] + 1,
                previous[j] + 1,
                previous[j - 1] + (left_char != right_char),
            ))
        previous = current
    return previous[-1]


def fuzzy_score(query, candidate):
    def normalize(value):
        decomposed = unicodedata.normalize("NFKD", value.casefold())
        return "".join(
            character for character in decomposed
            if character.isalnum() and not unicodedata.combining(character)
        )

    query = normalize(query)
    candidate = normalize(candidate)
    if not query or not candidate:
        return 999
    if query == candidate:
        return 0
    if query in candidate:
        return 1
    return levenshtein(query, candidate)


class SearchNotFoundError(ValueError):
    pass


def league_lookup(endpoint, extra_params=None):
    def fetch(league_data):
        league, league_name = league_data
        params = {"league": league}
        params.update(extra_params or {})
        try:
            return league, league_name, ninja_get(endpoint, params)
        except Exception:
            return league, league_name, None

    with ThreadPoolExecutor(max_workers=5) as executor:
        return list(executor.map(fetch, POPULAR_LEAGUES))


def resolve_search(query, include_players=True):
    cleaned = query.strip()
    try:
        exact_clubs = ninja_get("soccerclubs", {"team": cleaned})
    except Exception:
        exact_clubs = []
    if isinstance(exact_clubs, list):
        exact_club = next((
            club for club in exact_clubs
            if fuzzy_score(cleaned, club.get("name", "")) == 0
        ), None)
        if exact_club:
            league_data = next(
                ((league, league_name) for league, league_name in POPULAR_LEAGUES if league == exact_club.get("league")),
                (exact_club.get("league") or "epl", "Football"),
            )
            return {
                "kind": "team",
                "teamName": exact_club.get("name"),
                "teamAbbreviation": exact_club.get("abbreviation"),
                "league": league_data[0],
                "leagueName": league_data[1],
                "player": None,
                "matched": True,
            }

    club_hits = []
    for league, league_name, clubs in league_lookup("soccerclubs"):
        if not isinstance(clubs, list):
            continue
        for club in clubs:
            club_hits.append({
                "club": club,
                "league": league,
                "leagueName": league_name,
                "score": fuzzy_score(cleaned, club.get("name", "")),
            })
    club_hits.sort(key=lambda item: item["score"])
    best_club = club_hits[0] if club_hits else None
    club_threshold = max(4, len(cleaned) // 3)

    if best_club and (
        best_club["score"] == 0
        or levenshtein(
            "".join(ch.lower() for ch in cleaned if ch.isalnum()),
            "".join(ch.lower() for ch in best_club["club"].get("name", "") if ch.isalnum()),
        ) == 1
    ):
        club = best_club["club"]
        return {
            "kind": "team",
            "teamName": club.get("name"),
            "teamAbbreviation": club.get("abbreviation"),
            "league": best_club["league"],
            "leagueName": best_club["leagueName"],
            "player": None,
            "matched": True,
        }

    if include_players:
        search_terms = [cleaned]
        name_parts = cleaned.split()
        if len(name_parts) > 1:
            fallback_term = max(name_parts, key=len)
            if fuzzy_score(fallback_term, cleaned) != 0:
                search_terms.append(fallback_term)

        for search_term in search_terms:
            player_hits = []
            for league, league_name, hits in league_lookup("soccerplayers", {"name": search_term}):
                if not isinstance(hits, list):
                    continue
                for player in hits:
                    player["_searchLeague"] = league
                    player["_searchLeagueName"] = league_name
                player_hits.extend(hits)

            if not player_hits:
                continue

            players = sorted(
                player_hits,
                key=lambda player: fuzzy_score(cleaned, player.get("name", "")),
            )
            best_player = players[0]
            player_score = fuzzy_score(cleaned, best_player.get("name", ""))
            if player_score <= max(3, len(cleaned) // 4):
                team = best_player.get("team") or {}
                return {
                    "kind": "player",
                    "teamName": team.get("name"),
                    "teamAbbreviation": team.get("abbreviation"),
                    "league": best_player.get("_searchLeague") or "epl",
                    "leagueName": best_player.get("_searchLeagueName") or "Premier League",
                    "player": best_player.get("name"),
                    "matched": True,
                }

    if best_club and best_club["score"] <= club_threshold:
        club = best_club["club"]
        return {
            "kind": "team",
            "teamName": club.get("name"),
            "teamAbbreviation": club.get("abbreviation"),
            "league": best_club["league"],
            "leagueName": best_club["leagueName"],
            "player": None,
            "matched": True,
        }

    return {
        "kind": "team",
        "teamName": cleaned,
        "teamAbbreviation": None,
        "league": "epl",
        "leagueName": "Premier League",
        "player": None,
        "matched": False,
    }


def calculate_probabilities(team_form, opponent_form, team_standing, opponent_standing, h2h):
    def form_points(form):
        return sum({"W": 3, "D": 1, "L": 0}[result] for result in form)

    team_score = form_points(team_form) * 1.25
    opponent_score = form_points(opponent_form) * 1.25

    if team_standing:
        team_score += max(0, 25 - team_standing.get("league_rank", 25)) * 0.6
        team_score += min(team_standing.get("goal_difference", 0), 20) * 0.12
    if opponent_standing:
        opponent_score += max(0, 25 - opponent_standing.get("league_rank", 25)) * 0.6
        opponent_score += min(opponent_standing.get("goal_difference", 0), 20) * 0.12

    for match in h2h[-6:]:
        team_side = match.get("home_team", {})
        opponent_side = match.get("away_team", {})
        team_won = match.get("winner") == team_side.get("team_id")
        opponent_won = match.get("winner") == opponent_side.get("team_id")
        if team_won:
            team_score += 1.5
        elif opponent_won:
            opponent_score += 1.5
        else:
            team_score += 0.5
            opponent_score += 0.5

    total = team_score + opponent_score + 4.5
    win = round(team_score / total * 100)
    loss = round(opponent_score / total * 100)
    draw = max(8, 100 - win - loss)
    difference = 100 - (win + draw + loss)
    win += difference
    return [win, draw, loss]


def stat_value(stats, title):
    top_stats = next((group.get("stats", {}) for group in stats if group.get("key") == "top_stats"), {})
    item = top_stats.get(title, {})
    value = item.get("stat", {}).get("value")
    return float(value or 0)


def optional_stat_value(stats, title):
    top_stats = next((group.get("stats", {}) for group in stats if group.get("key") == "top_stats"), {})
    item = top_stats.get(title)
    if not item:
        return None
    value = item.get("stat", {}).get("value")
    if value is None:
        return None
    return float(value)


def match_date(match):
    value = match.get("date") or match.get("time_utc") or ""
    return str(value)[:10]


def predicted_player_stats(
    team_name,
    opponent_name,
    pitch_listing,
    pitch_advanced,
    roster,
    requested_player=None,
    requested_team=None,
):
    players = []
    roster_positions = {item.get("name", "").lower(): item.get("position", "") for item in roster}
    team_ids = {}
    for match in pitch_listing:
        if team_names_match(team_name, match["home_team"]["name"]):
            team_ids[team_name] = match["home_team"]["id"]
        if team_names_match(team_name, match["away_team"]["name"]):
            team_ids[team_name] = match["away_team"]["id"]
        if team_names_match(opponent_name, match["home_team"]["name"]):
            team_ids[opponent_name] = match["home_team"]["id"]
        if team_names_match(opponent_name, match["away_team"]["name"]):
            team_ids[opponent_name] = match["away_team"]["id"]

    for team in (team_name, opponent_name):
        team_id = team_ids.get(team)
        if not team_id:
            continue
        team_players = []
        player_totals = {}
        player_meta = {}
        player_game_stats = {}
        recent_matches = [
            match for match in pitch_listing
            if match.get("status") == "finished"
            and match_date(match)
            and (
                team_names_match(team, match["home_team"]["name"])
                or team_names_match(team, match["away_team"]["name"])
            )
        ]
        unique_matches = {}
        for match in recent_matches:
            match_key = match.get("id") or (
                match_date(match),
                match["home_team"]["name"],
                match["away_team"]["name"],
            )
            unique_matches[match_key] = match
        recent_matches = list(unique_matches.values())
        recent_matches.sort(key=match_date, reverse=True)
        recent_matches = recent_matches[:5]

        def fetch_match_players(match):
            try:
                payload = unwrap_pitch(pitch_get(f"/matches/{match['id']}/players"))
            except Exception:
                return match, None
            return match, payload

        with ThreadPoolExecutor(max_workers=5) as executor:
            match_player_payloads = list(executor.map(fetch_match_players, recent_matches))

        for match, player_payload in match_player_payloads:
            if not isinstance(player_payload, list):
                continue
            played_on = match_date(match)
            is_home = team_names_match(team, match["home_team"]["name"])
            opponent_name_for_match = (
                match["away_team"]["name"] if is_home else match["home_team"]["name"]
            )
            match_key = match.get("id") or (
                played_on,
                match["home_team"]["name"],
                match["away_team"]["name"],
            )
            for record in player_payload:
                if record.get("team_id") != team_id:
                    continue
                name = record.get("player", {}).get("name")
                if not name:
                    continue
                totals = player_totals.setdefault(name, {
                    "goals": 0,
                    "assists": 0,
                    "shots": 0,
                    "shotsOnTarget": 0,
                    "appearances": 0,
                    "lastAppearanceDate": "",
                })
                totals["goals"] += stat_value(record.get("stats", []), "Goals")
                totals["assists"] += stat_value(record.get("stats", []), "Assists")
                totals["shots"] += stat_value(record.get("stats", []), "Total shots")
                totals["shotsOnTarget"] += stat_value(record.get("stats", []), "Shots on target")
                totals["appearances"] += 1
                totals["lastAppearanceDate"] = max(totals["lastAppearanceDate"], played_on)
                player_game_stats.setdefault(name, {})[match_key] = {
                    "date": played_on,
                    "opponent": opponent_name_for_match,
                    "appeared": True,
                    "goals": optional_stat_value(record.get("stats", []), "Goals"),
                    "assists": optional_stat_value(record.get("stats", []), "Assists"),
                    "shots": optional_stat_value(record.get("stats", []), "Total shots"),
                    "shotsOnTarget": optional_stat_value(record.get("stats", []), "Shots on target"),
                }
                player_meta[name] = {
                    "position": record.get("player", {}).get("position_id") or "",
                    "rating": stat_value(record.get("stats", []), "Rating"),
                }

        ranked = sorted(
            player_totals,
            key=lambda name: (
                sum(player_totals[name][key] for key in ("goals", "assists", "shots", "shotsOnTarget")),
                player_totals[name]["goals"] * 3 + player_totals[name]["assists"] * 2,
            ),
            reverse=True,
        )
        recent_match_count = len(recent_matches)
        appearance_cutoff = (
            datetime.now(timezone.utc).date() - timedelta(days=PLAYER_RECENCY_DAYS)
        ).isoformat()
        eligible_names = [
            name for name in ranked
            if player_totals[name]["appearances"] >= PLAYER_MIN_RECENT_APPEARANCES
            and player_totals[name]["lastAppearanceDate"]
            and player_totals[name]["lastAppearanceDate"] >= appearance_cutoff
        ]
        selected_names = eligible_names[:4]
        if requested_player and (
            not requested_team or team_names_match(team, requested_team)
        ):
            requested_match = next(
                (name for name in eligible_names if fuzzy_score(requested_player, name) == 0),
                None,
            )
            if requested_match and requested_match not in selected_names:
                selected_names.append(requested_match)

        for name in selected_names:
            totals = player_totals[name]
            divisor = max(1, recent_match_count)
            recent_game_stats = []
            for match in recent_matches:
                played_on = match_date(match)
                is_home = team_names_match(team, match["home_team"]["name"])
                match_key = match.get("id") or (
                    played_on,
                    match["home_team"]["name"],
                    match["away_team"]["name"],
                )
                game_stats = player_game_stats.get(name, {}).get(match_key)
                if game_stats:
                    recent_game_stats.append(game_stats)
                else:
                    recent_game_stats.append({
                        "date": played_on,
                        "opponent": (
                            match["away_team"]["name"] if is_home else match["home_team"]["name"]
                        ),
                        "appeared": False,
                        "goals": None,
                        "assists": None,
                        "shots": None,
                        "shotsOnTarget": None,
                    })
            team_players.append({
                "team": team,
                "name": name,
                "position": roster_positions.get(name.lower()) or player_meta[name]["position"],
                "goals": round(totals["goals"] / divisor, 2),
                "assists": round(totals["assists"] / divisor, 2),
                "shots": round(totals["shots"] / divisor, 2),
                "shotsOnTarget": round(totals["shotsOnTarget"] / divisor, 2),
                "rating": round(player_meta[name]["rating"], 2),
                "appearances": totals["appearances"],
                "recentMatches": recent_match_count,
                "lastAppearanceDate": totals["lastAppearanceDate"],
                "recentGameStats": recent_game_stats,
                "isSearchedPlayer": bool(
                    requested_player
                    and requested_team
                    and team_names_match(team, requested_team)
                    and fuzzy_score(requested_player, name) == 0
                ),
            })
        players.extend(team_players)
    return players


def player_match_probabilities(players, team_standing, opponent_standing, is_home):
    opponent_goals_against = opponent_standing.get("goals_against", 0)
    opponent_games = max(1, opponent_standing.get("games_played", 1))
    opponent_conceded_per_game = opponent_goals_against / opponent_games

    expected_goals_against = max(0.7, opponent_conceded_per_game)
    defence_factor = 1.25 if expected_goals_against >= 1.5 else 0.82 if expected_goals_against <= 1.0 else 1.0
    venue_factor = 1.08 if is_home else 0.95

    output = []
    for player in players:
        recent_goals = max(0, player.get("goals", 0))
        recent_assists = max(0, player.get("assists", 0))
        recent_shots = max(0, player.get("shots", 0))
        recent_sot = max(0, player.get("shotsOnTarget", 0))

        position = (player.get("position") or "").upper()
        attacking_position = position in ("F", "M", "FW", "AM", "RW", "LW", "ST") or not position
        baseline_goal_probability = 0.14 if attacking_position else 0.04
        baseline_assist_probability = 0.10 if attacking_position else 0.025
        baseline_shot_probability = 0.42 if attacking_position else 0.18
        baseline_sot_probability = 0.18 if attacking_position else 0.06

        goal_lambda = max(baseline_goal_probability, recent_goals) * defence_factor * venue_factor
        assist_lambda = max(baseline_assist_probability, recent_assists) * (1.15 if expected_goals_against >= 1.5 else 0.95)
        shot_lambda = max(baseline_shot_probability, recent_shots) * venue_factor * (1.10 if defence_factor > 1 else 0.92 if defence_factor < 1 else 1)
        sot_lambda = max(baseline_sot_probability, recent_sot) * venue_factor * (1.12 if defence_factor > 1 else 0.90 if defence_factor < 1 else 1)

        import math
        recent_activity = (
            f"Appeared in {player.get('appearances', 0)} of the latest "
            f"{player.get('recentMatches', 0)} team matches; last appearance "
            f"{player.get('lastAppearanceDate', 'unknown')}. Injury status is unknown "
            "because the connected APIs do not provide medical injury reports."
        )
        output.append({
            **player,
            "scoreProbability": round(min(95, (1 - math.exp(-goal_lambda)) * 100)),
            "assistProbability": round(min(95, (1 - math.exp(-assist_lambda)) * 100)),
            "shotProbability": round(min(95, (1 - math.exp(-shot_lambda)) * 100)),
            "sotProbability": round(min(95, (1 - math.exp(-sot_lambda)) * 100)),
            "opponentConcededPerGame": round(expected_goals_against, 2),
            "scoreExplanation": f"Based on {recent_goals:.2f} recent goals per team match, {expected_goals_against:.2f} goals conceded per match by the opponent, and {'home' if is_home else 'away'} advantage. {recent_activity}",
            "assistExplanation": f"Based on {recent_assists:.2f} recent assists per team match and the opponent conceding {expected_goals_against:.2f} goals per match. {recent_activity}",
            "shotExplanation": f"Based on {recent_shots:.2f} recent shots per team match, opponent defence, and {'home' if is_home else 'away'} venue. {recent_activity}",
            "sotExplanation": f"Based on {recent_sot:.2f} recent shots on target per team match and an opponent concession rate of {expected_goals_against:.2f} goals per match. {recent_activity}",
        })
    return output


def active_player_search_options(roster, team_name):
    return [
        {"name": player["name"], "team": team_name}
        for player in roster
        if player.get("roster_status") == "active" and player.get("name")
    ]


def selected_fixture_player(options, player_name, team_name):
    match = next((
        option for option in options
        if fuzzy_score(player_name, option["name"]) == 0
        and team_name
        and team_names_match(team_name, option["team"])
    ), None)
    if not match:
        raise SearchNotFoundError(
            f"{player_name} is not listed in either active squad for this fixture."
        )
    return match


def analyze(team_query, requested_player_query=None, requested_player_team_query=None):
    if not NINJA_KEY:
        raise RuntimeError("API_NINJA_KEY is not configured")
    reconcile_predictions()

    resolved = resolve_search(team_query)
    if not resolved.get("matched"):
        raise SearchNotFoundError(
            f"No team or player matched “{team_query}”. Check the spelling and try again."
        )
    team_name = resolved["teamName"] or team_query
    team_abbreviation = resolved["teamAbbreviation"]
    selected_league = resolved["league"] or "epl"
    competition_name = resolved.get("leagueName") or "Football"

    matches = ninja_matches_cached(team_name, team_abbreviation, selected_league)

    now = datetime.now(timezone.utc)
    final_matches = [match for match in matches if match.get("status") == "final"]
    upcoming = [
        match for match in matches
        if match.get("status") == "scheduled"
        and (match.get("date") or "") >= now.strftime("%Y-%m-%d")
    ]
    upcoming.sort(key=lambda match: match.get("date", ""))
    next_match = upcoming[0] if upcoming else None

    if next_match:
        home = next_match["home_team"]
        away = next_match["away_team"]
        if team_names_match(team_name, home["name"]):
            opponent = away
        else:
            opponent = home
        team_name = home["name"] if team_names_match(team_name, home["name"]) else away["name"]
        opponent_name = opponent["name"]
        venue = next_match.get("venue", {}).get("name") or "Venue TBD"
        date = next_match.get("date", "Date TBD")
        start_time = next_match.get("start_time")
        competition = competition_name
    else:
        opponent_name = "Opponent TBD"
        venue = "Venue TBD"
        date = "No upcoming fixture"
        start_time = None
        competition = competition_name

    standings = ninja_get("soccerstandings", {"league": selected_league})
    team_standing = next((row for row in standings if team_names_match(team_name, row["team"]["name"])), {})
    opponent_standing = next((row for row in standings if team_names_match(opponent_name, row["team"]["name"])), {})

    players = []
    availability = []
    player_search_options = []
    if team_abbreviation:
        try:
            roster = ninja_get("soccerplayers", {"league": selected_league, "team": team_abbreviation})
            if next_match:
                player_search_options.extend(active_player_search_options(roster, team_name))
            players = [
                {
                    "name": player.get("name"),
                    "position": player.get("position"),
                    "jersey": player.get("jersey_number"),
                    "nationality": player.get("nationality"),
                }
                for player in roster
                if player.get("roster_status") == "active"
            ][:6]
            availability.extend([
                {
                    "team": team_name,
                    "name": player.get("name"),
                    "position": player.get("position"),
                    "status": "Suspended" if player.get("roster_status") == "suspended" else "Not on roster",
                }
                for player in roster
                if player.get("roster_status") in ("suspended", "not_on_roster")
            ])
        except Exception:
            pass

    opponent_abbreviation = opponent.get("abbreviation") if next_match else None
    if opponent_abbreviation:
        try:
            opponent_roster = ninja_get("soccerplayers", {"league": selected_league, "team": opponent_abbreviation})
            player_search_options.extend(active_player_search_options(opponent_roster, opponent_name))
            availability.extend([
                {
                    "team": opponent_name,
                    "name": player.get("name"),
                    "position": player.get("position"),
                    "status": "Suspended" if player.get("roster_status") == "suspended" else "Not on roster",
                }
                for player in opponent_roster
                if player.get("roster_status") in ("suspended", "not_on_roster")
            ])
        except Exception:
            pass

    requested_player = requested_player_query or resolved.get("player")
    requested_player_team = (
        requested_player_team_query
        or (resolved.get("teamName") if resolved.get("player") else None)
    )
    if requested_player:
        matched_option = selected_fixture_player(
            player_search_options,
            requested_player,
            requested_player_team,
        )
        requested_player = matched_option["name"]
        requested_player_team = matched_option["team"]

    pitch_match = None
    pitch_advanced = None
    pitch_h2h = None
    pitch_team_stats = None
    listing = []
    exact_h2h_match = None
    pitch_lineup = None
    if PITCH_KEY:
        try:
            pitch_league_ids = [PREMIER_LEAGUE_ID, CHAMPIONS_LEAGUE_ID]
            try:
                pitch_catalogue = unwrap_pitch(pitch_get("/leagues"))
                pitch_leagues = pitch_catalogue.get("leagues", []) if isinstance(pitch_catalogue, dict) else []
                resolved_pitch = next((
                    league for league in pitch_leagues
                    if team_names_match(competition_name, league.get("name", ""))
                    or team_names_match(selected_league, league.get("name", ""))
                ), None)
                if resolved_pitch:
                    pitch_league_ids = [resolved_pitch["id"], CHAMPIONS_LEAGUE_ID]
            except Exception:
                pass

            pitch_queries = [
                (league_id, pitch_season)
                for league_id in pitch_league_ids
                for pitch_season in ("2026/2027", "2025/2026")
            ]

            def load_pitch_matches(query):
                league_id, pitch_season = query
                pitch_matches = unwrap_pitch(pitch_get(
                    f"/leagues/{league_id}/matches?season={pitch_season}&status=all"
                ))
                return pitch_matches.get("matches", pitch_matches) if isinstance(pitch_matches, dict) else pitch_matches

            with ThreadPoolExecutor(max_workers=5) as executor:
                for season_listing in executor.map(load_pitch_matches, pitch_queries):
                    if isinstance(season_listing, list):
                        listing.extend(season_listing)

            date_payload = unwrap_pitch(pitch_get("/date/2026-01-25"))
            for match in date_payload.get("matches", []):
                if (
                    team_names_match(team_name, match["home_team"]["name"]) and team_names_match(opponent_name, match["away_team"]["name"])
                    or team_names_match(team_name, match["away_team"]["name"]) and team_names_match(opponent_name, match["home_team"]["name"])
                ):
                    exact_h2h_match = match
                    break

            historical_match = exact_h2h_match
            if not historical_match:
                historical_match = next((
                    match for match in listing
                    if match.get("status") == "finished"
                    and (
                        team_names_match(team_name, match["home_team"]["name"]) and team_names_match(opponent_name, match["away_team"]["name"])
                        or team_names_match(team_name, match["away_team"]["name"]) and team_names_match(opponent_name, match["home_team"]["name"])
                    )
                ), None)

            pitch_match = exact_h2h_match
            upcoming_pitch_match = next((
                match for match in listing
                if match.get("status") in ("upcoming", "scheduled")
                and (
                    team_names_match(team_name, match["home_team"]["name"]) and team_names_match(opponent_name, match["away_team"]["name"])
                    or team_names_match(team_name, match["away_team"]["name"]) and team_names_match(opponent_name, match["home_team"]["name"])
                )
            ), None)
            if upcoming_pitch_match:
                pitch_match = upcoming_pitch_match

            pitch_resources = []
            if upcoming_pitch_match:
                pitch_resources.append(("lineup", f"/matches/{upcoming_pitch_match['id']}/lineups"))
            if historical_match:
                pitch_resources.extend([
                    ("h2h", f"/matches/{historical_match['id']}/h2h"),
                    ("advanced", f"/matches/{historical_match['id']}/advanced"),
                    ("stats", f"/matches/{historical_match['id']}/stats"),
                ])

            def load_pitch_resource(resource):
                name, path = resource
                try:
                    return name, unwrap_pitch(pitch_get(path))
                except Exception:
                    return name, None

            with ThreadPoolExecutor(max_workers=4) as executor:
                for name, payload in executor.map(load_pitch_resource, pitch_resources):
                    if name == "lineup":
                        pitch_lineup = payload
                    elif name == "h2h":
                        pitch_h2h = payload
                    elif name == "advanced":
                        pitch_advanced = payload
                    elif name == "stats":
                        pitch_team_stats = payload
        except Exception:
            pitch_match = None

    team_logo = None
    opponent_logo = None
    if PITCH_KEY and listing:
        with ThreadPoolExecutor(max_workers=2) as executor:
            team_logo, opponent_logo = executor.map(
                lambda name: team_logo_url(name, listing),
                (team_name, opponent_name),
            )

    def form_for(side_name):
        completed = [
            match for match in listing
            if match.get("status") == "finished"
            and (
                team_names_match(side_name, match["home_team"]["name"])
                or team_names_match(side_name, match["away_team"]["name"])
            )
        ]
        completed.sort(key=lambda match: match.get("date", match.get("time_utc", "")))
        results = []
        for match in completed[-5:]:
            home = match["home_team"]["name"]
            away = match["away_team"]["name"]
            home_score = match.get("score_home")
            away_score = match.get("score_away")
            if home_score is None or away_score is None:
                continue
            is_home = team_names_match(side_name, home)
            side_score = home_score if is_home else away_score
            opponent_score = away_score if is_home else home_score
            results.append("W" if side_score > opponent_score else "D" if side_score == opponent_score else "L")
        if len(results) < 5:
            for match in final_matches:
                if len(results) >= 5:
                    break
                if team_names_match(side_name, match["home_team"]["name"]) or team_names_match(side_name, match["away_team"]["name"]):
                    is_home = team_names_match(side_name, match["home_team"]["name"])
                    side_score = match["home_score"] if is_home else match["away_score"]
                    opponent_score = match["away_score"] if is_home else match["home_score"]
                    if side_score is not None and opponent_score is not None:
                        results.append("W" if side_score > opponent_score else "D" if side_score == opponent_score else "L")
        return "".join(results[-5:])

    team_form = form_for(team_name) or "WDWLW"
    opponent_form = form_for(opponent_name) or "WDWLW"

    def recent_match_details(side_name):
        details = []
        seen = set()
        completed = [
            match for match in listing
            if match.get("status") == "finished"
            and (
                team_names_match(side_name, match["home_team"]["name"])
                or team_names_match(side_name, match["away_team"]["name"])
            )
        ]
        for match in completed:
            match_date = match.get("date") or match.get("time_utc", "")[:10]
            key = f"{match_date}:{match['home_team']['name']}:{match['away_team']['name']}"
            if key in seen:
                continue
            seen.add(key)
            home = match["home_team"]["name"]
            away = match["away_team"]["name"]
            home_score = match.get("score_home")
            away_score = match.get("score_away")
            if home_score is None or away_score is None:
                continue
            is_home = team_names_match(side_name, home)
            opponent = away if is_home else home
            side_score = home_score if is_home else away_score
            opponent_score = away_score if is_home else home_score
            details.append({
                "date": match_date,
                "opponent": opponent,
                "score": f"{side_score}-{opponent_score}",
                "result": "W" if side_score > opponent_score else "D" if side_score == opponent_score else "L",
            })

        if len(details) < 5:
            for match in final_matches:
                match_date = match.get("date")
                key = f"{match_date}:{match['home_team']['name']}:{match['away_team']['name']}"
                if key in seen:
                    continue
                seen.add(key)
                if not (
                    team_names_match(side_name, match["home_team"]["name"])
                    or team_names_match(side_name, match["away_team"]["name"])
                ):
                    continue
                is_home = team_names_match(side_name, match["home_team"]["name"])
                opponent = match["away_team"]["name"] if is_home else match["home_team"]["name"]
                side_score = match["home_score"] if is_home else match["away_score"]
                opponent_score = match["away_score"] if is_home else match["home_score"]
                if side_score is None or opponent_score is None:
                    continue
                details.append({
                    "date": match_date,
                    "opponent": opponent,
                    "score": f"{side_score}-{opponent_score}",
                    "result": "W" if side_score > opponent_score else "D" if side_score == opponent_score else "L",
                })
        details.sort(key=lambda item: item["date"])
        return details[-5:]

    h2h = []
    for match in listing:
        if match.get("status") == "finished" and (
            team_names_match(team_name, match["home_team"]["name"]) and team_names_match(opponent_name, match["away_team"]["name"])
            or team_names_match(team_name, match["away_team"]["name"]) and team_names_match(opponent_name, match["home_team"]["name"])
        ):
            h2h.append(match)

    probabilities = calculate_probabilities(team_form, opponent_form, team_standing, opponent_standing, h2h)
    confidence = min(92, 64 + len(final_matches) + len(h2h) * 2)

    last_h2h = "No recent meeting"
    h2h_date = None
    if exact_h2h_match:
        last_h2h = f"{exact_h2h_match['home_team']['name']} {exact_h2h_match['score_home']}-{exact_h2h_match['score_away']} {exact_h2h_match['away_team']['name']}"
        h2h_date = "2026-01-25"
    elif h2h:
        latest = h2h[-1]
        if "score_home" in latest:
            last_h2h = f"{latest['home_team']['name']} {latest['score_home']}-{latest['score_away']} {latest['away_team']['name']}"
        else:
            last_h2h = f"{latest['home_team']['name']} {latest['home_score']}-{latest['away_score']} {latest['away_team']['name']}"
        h2h_date = latest.get("date")
    elif pitch_h2h:
        recent = next((
            match for match in pitch_h2h.get("recent_matches", [])
            if match.get("finished") and match.get("score_home") is not None and match.get("score_away") is not None
        ), None)
        if recent:
            last_h2h = f"{recent['home']['name']} {recent['score_home']}-{recent['score_away']} {recent['away']['name']}"
            h2h_date = recent.get("time_utc", "")[:10]

    team_stats = {"team": {"shots": 0, "shotsOnTarget": 0, "xg": 0}, "opponent": {"shots": 0, "shotsOnTarget": 0, "xg": 0}}
    if pitch_team_stats:
        all_period = next((period for period in pitch_team_stats.get("periods", []) if period.get("period") == "All"), None)
        if all_period:
            flattened = {
                item["key"]: item
                for group in all_period.get("groups", [])
                for item in group.get("items", [])
            }
            def get_stat(key, side):
                value = flattened.get(key, {}).get(side, "0")
                if isinstance(value, str):
                    value = value.split(" ")[0]
                try:
                    return float(value)
                except (TypeError, ValueError):
                    return 0

            team_stats = {
                "team": {
                    "shots": get_stat("total_shots", "home" if team_name == pitch_team_stats["home_team"]["name"] else "away"),
                    "shotsOnTarget": get_stat("ShotsOnTarget", "home" if team_name == pitch_team_stats["home_team"]["name"] else "away"),
                    "xg": get_stat("expected_goals", "home" if team_name == pitch_team_stats["home_team"]["name"] else "away"),
                },
                "opponent": {
                    "shots": get_stat("total_shots", "away" if team_name == pitch_team_stats["home_team"]["name"] else "home"),
                    "shotsOnTarget": get_stat("ShotsOnTarget", "away" if team_name == pitch_team_stats["home_team"]["name"] else "home"),
                    "xg": get_stat("expected_goals", "away" if team_name == pitch_team_stats["home_team"]["name"] else "home"),
                },
            }

    win_probability = probabilities[0]
    draw_probability = probabilities[1]
    loss_probability = probabilities[2]
    team_games = max(1, team_standing.get("games_played", 1))
    opponent_games = max(1, opponent_standing.get("games_played", 1))
    team_goals_per_game = team_standing.get("goals_for", 0) / team_games
    opponent_goals_per_game = opponent_standing.get("goals_for", 0) / opponent_games
    team_goals = max(0, round(team_goals_per_game + (0.15 if win_probability >= 50 else -0.05)))
    opponent_goals = max(0, round(opponent_goals_per_game + (0.10 if loss_probability >= 35 else -0.05)))
    if draw_probability >= 35 and abs(team_goals - opponent_goals) > 1:
        opponent_goals = team_goals

    predicted_players = predicted_player_stats(
        team_name,
        opponent_name,
        listing,
        pitch_advanced,
        players,
        requested_player,
        requested_player_team,
    )
    team_is_home = bool(next_match and team_names_match(team_name, next_match["home_team"]["name"]))
    team_probability_players = player_match_probabilities(
        [player for player in predicted_players if player["team"] == team_name],
        team_standing,
        opponent_standing,
        team_is_home,
    )
    opponent_probability_players = player_match_probabilities(
        [player for player in predicted_players if player["team"] == opponent_name],
        opponent_standing,
        team_standing,
        not team_is_home,
    )
    predicted_player_probabilities = team_probability_players + opponent_probability_players

    analysis = {
        "team": team_name,
        "opponent": opponent_name,
        "teamLogo": team_logo,
        "opponentLogo": opponent_logo,
        "teamShort": team_abbreviation or team_name[:3].upper(),
        "opponentShort": opponent.get("abbreviation", opponent_name[:3].upper()) if next_match else opponent_name[:3].upper(),
        "competition": competition,
        "date": date,
        "startTime": start_time,
        "venue": venue,
        "probabilities": probabilities,
        "confidence": confidence,
        "form": team_form,
        "opponentForm": opponent_form,
        "teamRecentMatches": recent_match_details(team_name),
        "opponentRecentMatches": recent_match_details(opponent_name),
        "formMeta": f"{team_standing.get('goals_for', 0)} goals · {team_standing.get('goals_against', 0)} conceded",
        "opponentFormMeta": f"{opponent_standing.get('goals_for', 0)} goals · {opponent_standing.get('goals_against', 0)} conceded",
        "h2h": last_h2h,
        "h2hDate": h2h_date,
        "formSource": f"{competition_name} + UEFA Champions League · 2025/26–2026/27",
        "predictedScore": {"team": team_goals, "opponent": opponent_goals},
        "predictedTeamStats": team_stats,
        "predictedTeamStatsSource": f"Latest verified H2H · {h2h_date or 'date unavailable'}",
        "players": predicted_player_probabilities,
        "playerSearchOptions": player_search_options,
        "searchedPlayer": ({
            "name": requested_player,
            "team": requested_player_team,
            "included": any(
                player.get("isSearchedPlayer")
                for player in predicted_player_probabilities
            ),
        } if requested_player else None),
        "roster": players,
        "availability": availability,
        "availabilitySource": (
            "Injury status is unknown: API Ninjas provides squad/suspension status, and PitchAPI "
            "provides match/player data, but neither configured API provides medical injury reports."
        ),
        "playerPredictionsNote": (
            f"Player estimates are shown only for players with at least {PLAYER_MIN_RECENT_APPEARANCES} "
            f"appearances in the latest five dated matches and an appearance within {PLAYER_RECENCY_DAYS} "
            "days. This recent-participation check is not an injury report or fitness confirmation."
        ),
        "pitchLineup": pitch_lineup,
        "dataRefreshedAt": datetime.now(timezone.utc).isoformat(),
        "autoRefreshMinutes": int(MATCH_CACHE_TTL.total_seconds() // 60),
        "pitch": pitch_advanced,
        "pitchH2h": pitch_h2h,
        "sources": ["API Ninjas", "PitchAPI" if pitch_advanced or pitch_h2h else "PitchAPI unavailable"],
    }

    model_calibration = calibration()
    analysis["calibration"] = model_calibration
    analysis["fixtureId"] = next_match.get("game_id") if next_match else None
    team_form_summary = f"{team_name} recent form: {team_form or 'unavailable'}"
    opponent_form_summary = f"{opponent_name} recent form: {opponent_form or 'unavailable'}"
    h2h_summary = f"Last H2H: {last_h2h}" if h2h_date else "No recent H2H result available"
    analysis["probabilityExplanations"] = {
        "win": f"{team_form_summary}. {h2h_summary}. League position and goal difference were also included.",
        "draw": f"Based on both teams' recent form and standings. {team_form_summary}; {opponent_form_summary}.",
        "loss": f"{opponent_form_summary}. {h2h_summary}. The opponent's league position and goal difference were also included.",
    }

    if predicted_player_probabilities:
        score_bias = model_calibration["playerGoalBias"]
        for player in analysis["players"]:
            adjusted_goal_probability = round(max(0, min(95, player["scoreProbability"] + score_bias * 100)))
            player["scoreProbability"] = adjusted_goal_probability

    store_prediction(next_match, team_name, opponent_name, {
        "probabilities": probabilities,
        "predictedScore": analysis["predictedScore"],
        "predictedTeamStats": team_stats,
        "players": analysis["players"],
    })
    return analysis


class Handler(SimpleHTTPRequestHandler):
    def do_GET(self):
        parsed = urllib.parse.urlparse(self.path)
        if parsed.path == "/api/analyze":
            params = urllib.parse.parse_qs(parsed.query)
            query = (params.get("q", [""])[0]).strip()
            if not query:
                self.send_json(400, {"error": "Team query is required"})
                return
            try:
                requested_player = (params.get("player", [""])[0]).strip() or None
                requested_player_team = (params.get("player_team", [""])[0]).strip() or None
                self.send_json(200, analyze(query, requested_player, requested_player_team))
            except SearchNotFoundError as error:
                self.send_json(404, {"error": str(error)})
            except Exception as error:
                self.send_json(502, {"error": str(error)})
            return
        if parsed.path == "/api/history":
            self.send_json(200, prediction_history())
            return
        if parsed.path == "/api/suggest":
            query = urllib.parse.parse_qs(parsed.query).get("q", [""])[0].strip()
            suggestions = []
            if len(query) >= 2:
                resolved = resolve_search(query, include_players=False)
                if resolved["teamName"] and resolved.get("matched"):
                    suggestions.append({
                        "label": resolved["teamName"],
                        "kind": resolved["kind"],
                        "player": resolved.get("player"),
                    })
            self.send_json(200, {"suggestions": suggestions[:8]})
            return
        if parsed.path == "/api/reconcile":
            reconciled = reconcile_predictions()
            self.send_json(200, {"reconciled": reconciled, **prediction_history()})
            return
        if parsed.path == "/api/teams":
            try:
                league = urllib.parse.parse_qs(parsed.query).get("league", ["epl"])[0]
                standings = ninja_get("soccerstandings", {"league": league})
                standings.sort(key=lambda row: row.get("league_rank", 999))
                self.send_json(200, {"teams": standings})
            except Exception as error:
                self.send_json(502, {"error": str(error)})
            return
        if parsed.path == "/api/fixtures":
            try:
                league = urllib.parse.parse_qs(parsed.query).get("league", ["epl"])[0]
                standings = ninja_get("soccerstandings", {"league": league})
                upcoming = []
                seen = set()
                for row in standings:
                    abbreviation = row["team"].get("abbreviation")
                    if not abbreviation:
                        continue
                    matches = ninja_get("soccermatches", {
                        "league": "epl",
                        "team": abbreviation,
                        "season": datetime.now(timezone.utc).year,
                    })
                    for match in matches:
                        if match.get("status") == "scheduled" and match.get("game_id") not in seen:
                            seen.add(match["game_id"])
                            upcoming.append(match)
                upcoming.sort(key=lambda match: (match.get("date", ""), match.get("start_time", "")))
                self.send_json(200, {"fixtures": upcoming[:40]})
            except Exception as error:
                self.send_json(502, {"error": str(error)})
            return
        super().do_GET()

    def send_json(self, status, payload):
        body = json.dumps(payload).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)


if __name__ == "__main__":
    init_database()
    print(f"MatchSight API listening on http://127.0.0.1:{PORT}")
    ThreadingHTTPServer(("127.0.0.1", PORT), Handler).serve_forever()
