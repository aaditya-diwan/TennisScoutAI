"""Tennis data client (RapidAPI: tennis-api-atp-wta-itf)."""

from __future__ import annotations

from datetime import datetime, timedelta

import requests

from tennisscout.config import Settings
from tennisscout.http import DiskCache, cached_get_json
from tennisscout.security import sanitize_text

RANKINGS_TTL = 6 * 3600
MATCHES_TTL = 3 * 3600


def _parse_date(raw: str) -> str:
    return raw[:10] if raw else ""


class TennisClient:
    def __init__(self, settings: Settings, cache: DiskCache | None = None):
        self.settings = settings
        self.cache = cache
        self.headers = {
            "x-rapidapi-key": settings.tennis_api_key,
            "x-rapidapi-host": settings.tennis_api_host,
        }
        # player_id -> "atp" | "wta", learned during search
        self._tour_by_player: dict[str, str] = {}
        # player_id -> match list, reused for fallback charting
        self.match_cache: dict[str, list[dict]] = {}

    # ── internals ────────────────────────────────────────────

    def _get(self, path: str, ttl: int) -> dict:
        return cached_get_json(
            f"{self.settings.tennis_base_url}/{path}",
            headers=self.headers,
            cache=self.cache,
            ttl=ttl,
        )

    def _rankings(self, tour: str) -> list[dict]:
        data = self._get(f"{tour}/ranking/singles?pageSize=500&pageNo=1", ttl=RANKINGS_TTL)
        return data.get("data", [])

    def _find_in_rankings(self, player_name: str) -> tuple[dict | None, str]:
        """Search ATP then WTA rankings. Returns (entry, tour) or (None, '')."""
        search = player_name.lower()
        last = player_name.split()[-1].lower()
        for tour in ("atp", "wta"):
            try:
                entries = self._rankings(tour)
            except requests.RequestException:
                continue
            for entry in entries:
                name = (entry.get("player") or {}).get("name", "").lower()
                if search in name or name in search:
                    return entry, tour
            for entry in entries:
                if last in (entry.get("player") or {}).get("name", "").lower():
                    return entry, tour
        return None, ""

    def tour_for(self, player_key: str) -> str:
        return self._tour_by_player.get(player_key, "atp")

    # ── tools ────────────────────────────────────────────────

    def get_player_key(self, player_name: str) -> dict:
        try:
            entry, tour = self._find_in_rankings(player_name)
            if not entry:
                return {"error": f"Player '{player_name}' not found in ATP/WTA top-500 rankings"}
            player = entry.get("player") or {}
            pid = str(player["id"])
            self._tour_by_player[pid] = tour
            return {
                "player_key": pid,
                "player_name": sanitize_text(player.get("name", player_name), 100).text,
                "country": player.get("countryAcr", "Unknown"),
                "tour": tour.upper(),
            }
        except requests.RequestException as exc:
            return {"error": f"Tennis API request failed: {exc}"}
        except Exception as exc:  # defensive: agent must always get a dict back
            return {"error": f"Unexpected error in get_player_key: {exc}"}

    def get_player_ranking(self, player_name: str, tour: str = "ATP") -> dict:
        try:
            search = player_name.lower()
            last = player_name.split()[-1].lower()
            entries = self._rankings(tour.lower())

            found = None
            for entry in entries:
                name = (entry.get("player") or {}).get("name", "").lower()
                if search in name or name in search:
                    found = entry
                    break
            if not found:
                for entry in entries:
                    if last in (entry.get("player") or {}).get("name", "").lower():
                        found = entry
                        break
            if not found:
                return {"player": player_name, "ranking": "Not ranked / Not found",
                        "points": "N/A", "tour": tour}

            player = found.get("player") or {}
            return {
                "player": sanitize_text(player.get("name", player_name), 100).text,
                "ranking": found.get("position", "N/A"),
                "points": found.get("point", "N/A"),
                "tour": tour,
            }
        except requests.RequestException as exc:
            return {"error": f"Error fetching ranking: {exc}"}

    def get_recent_matches(self, player_key: str, num_months: int = 6) -> dict:
        try:
            tour = self.tour_for(player_key)
            today = datetime.today()
            cutoff = (today - timedelta(days=30 * num_months)).strftime("%Y-%m-%d")
            years = sorted(
                {str((today - timedelta(days=30 * i)).year) for i in range(num_months + 2)},
                reverse=True,
            )
            path = (
                f"{tour}/player/past-matches/{player_key}"
                f"?include=round,tournament,tournament.court"
                f"&filter=GameYear:{','.join(years)}&pageSize=40&pageNo=1"
            )
            raw_matches = self._get(path, ttl=MATCHES_TTL).get("data", [])

            matches = []
            for m in raw_matches:
                date = _parse_date(m.get("date", ""))
                if date < cutoff:
                    continue
                winner_id = str(m.get("match_winner", ""))
                p1_id = str(m.get("player1Id", ""))
                opponent = (
                    (m.get("player2") or {}).get("name", "Unknown")
                    if p1_id == player_key
                    else (m.get("player1") or {}).get("name", "Unknown")
                )
                tournament = m.get("tournament") or {}
                matches.append({
                    "date": date,
                    "tournament": sanitize_text(tournament.get("name", ""), 120).text,
                    "round": (m.get("round") or {}).get("name", ""),
                    "opponent": sanitize_text(opponent, 100).text,
                    "result": "W" if winner_id == player_key else "L",
                    "score": m.get("result", ""),
                    "surface": (tournament.get("court") or {}).get("name", "Unknown"),
                })

            matches.sort(key=lambda x: x["date"], reverse=True)
            matches = matches[:20]
            wins = sum(1 for m in matches if m["result"] == "W")
            losses = len(matches) - wins
            self.match_cache[player_key] = matches

            result = {
                "player_key": player_key,
                "matches": matches,
                "total_fetched": len(matches),
                "wins": wins,
                "losses": losses,
                "win_rate": round(wins / len(matches) * 100, 1) if matches else 0.0,
            }
            if not matches:
                result["note"] = "No matches found for this period"
            return result
        except requests.RequestException as exc:
            return {"error": f"Error fetching recent matches: {exc}", "matches": []}

    def get_head_to_head(self, player1_key: str, player2_key: str) -> dict:
        try:
            tour = self._tour_by_player.get(player1_key, self._tour_by_player.get(player2_key, "atp"))

            info_rows = self._get(f"{tour}/h2h/info/{player1_key}/{player2_key}", ttl=MATCHES_TTL).get("data", [])
            p1_wins = sum(int(row.get("player1wins", 0)) for row in info_rows)
            p2_wins = sum(int(row.get("player2wins", 0)) for row in info_rows)

            if p1_wins == 0 and p2_wins == 0:
                return {"total_meetings": 0, "player1_wins": 0, "player2_wins": 0,
                        "matches": [], "last_5": [],
                        "note": "No head-to-head history found between these players"}

            raw = self._get(
                f"{tour}/h2h/matches/{player1_key}/{player2_key}"
                f"?include=round,tournament,tournament.court&pageSize=50&pageNo=1",
                ttl=MATCHES_TTL,
            ).get("data", [])

            matches = []
            for m in raw:
                tournament = m.get("tournament") or {}
                matches.append({
                    "date": _parse_date(m.get("date", "")),
                    "tournament": sanitize_text(tournament.get("name", ""), 120).text,
                    "round": (m.get("round") or {}).get("name", ""),
                    "winner": "Player 1" if str(m.get("match_winner", "")) == player1_key else "Player 2",
                    "score": m.get("result", ""),
                    "surface": (tournament.get("court") or {}).get("name", "Unknown"),
                })
            matches.sort(key=lambda x: x["date"], reverse=True)

            return {"total_meetings": len(matches), "player1_wins": p1_wins,
                    "player2_wins": p2_wins, "matches": matches, "last_5": matches[:5]}
        except requests.RequestException as exc:
            return {"error": f"Error fetching H2H: {exc}", "matches": []}
