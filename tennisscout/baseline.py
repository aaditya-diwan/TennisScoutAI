"""Deterministic statistical baseline: form Elo, surface weighting, fatigue.

Everything here is pure computation over the match dicts the tennis backend
already fetches — no network, no LLM — so it is unit-testable offline. The
agent gets the result through the get_statistical_baseline tool and must
reconcile its own prediction against it, which anchors the LLM's probability
to an independent number.

Method caveat: opponent ratings are unknown (we only fetch each player's own
match history), so every opponent is assumed to sit at BASE_RATING. The result
is a *form* Elo over the recent window, not a career Elo. The tool output
states this so the model weighs it appropriately.
"""

from __future__ import annotations

from datetime import date, datetime, timedelta
from typing import Callable

BASE_RATING = 1500.0
K_FACTOR = 32.0
SURFACE_BLEND = 0.5  # weight of surface-specific Elo in the blended rating
FATIGUE_WINDOW_DAYS = 14
FATIGUE_SETS_THRESHOLD = 12  # sets inside the window that flag heavy workload


def expected_score(rating_a: float, rating_b: float) -> float:
    """Standard Elo expectation: P(A beats B)."""
    return 1.0 / (1.0 + 10 ** ((rating_b - rating_a) / 400.0))


def parse_sets(score: str) -> int:
    """Count completed sets in a score string like '6-4 3-6 7-6(5)'.

    Non-set tokens (RET, W/O) are ignored; an unparseable score counts 0.
    """
    return sum(
        1 for token in (score or "").split()
        if "-" in token and token[0].isdigit()
    )


def _parse_date(raw: str) -> date | None:
    try:
        return datetime.strptime((raw or "")[:10], "%Y-%m-%d").date()
    except ValueError:
        return None


def compute_elo(matches: list[dict], surface: str | None = None) -> dict:
    """Walk matches oldest→newest, updating Elo against assumed-average opponents.

    Returns overall, surface-specific, and blended ratings. The blend falls
    back to the overall rating when no surface is given or no matches were
    played on it.
    """
    overall = BASE_RATING
    surface_rating = BASE_RATING
    surface_count = 0
    counted = 0

    for m in sorted(matches, key=lambda m: m.get("date", "")):
        result = m.get("result")
        if result not in ("W", "L"):
            continue
        won = 1.0 if result == "W" else 0.0
        overall += K_FACTOR * (won - expected_score(overall, BASE_RATING))
        counted += 1
        if surface and (m.get("surface") or "").lower() == surface.lower():
            surface_rating += K_FACTOR * (won - expected_score(surface_rating, BASE_RATING))
            surface_count += 1

    if surface and surface_count:
        blended = (1 - SURFACE_BLEND) * overall + SURFACE_BLEND * surface_rating
    else:
        blended = overall

    return {
        "overall_elo": round(overall, 1),
        "surface_elo": round(surface_rating, 1) if surface_count else None,
        "surface_matches": surface_count,
        "blended_elo": round(blended, 1),
        "matches_counted": counted,
    }


def fatigue_features(matches: list[dict], today: date) -> dict:
    """Workload features over the last FATIGUE_WINDOW_DAYS days.

    Sets played is the strongest cheap fatigue signal; back-to-back
    tournaments (2+ distinct events in the window) is the second.
    """
    cutoff = today - timedelta(days=FATIGUE_WINDOW_DAYS)
    dated = [(d, m) for m in matches if (d := _parse_date(m.get("date", "")))]
    recent = [(d, m) for d, m in dated if d >= cutoff]

    sets_played = sum(parse_sets(m.get("score", "")) for _, m in recent)
    tournaments = {m.get("tournament", "") for _, m in recent if m.get("tournament")}
    days_since_last = (today - max(d for d, _ in dated)).days if dated else None

    return {
        "window_days": FATIGUE_WINDOW_DAYS,
        "matches_last_14d": len(recent),
        "sets_played_last_14d": sets_played,
        "tournaments_last_14d": len(tournaments),
        "days_since_last_match": days_since_last,
        "back_to_back_tournaments": len(tournaments) >= 2,
        "fatigue_flag": sets_played >= FATIGUE_SETS_THRESHOLD,
    }


class BaselineEngine:
    """Backend for the get_statistical_baseline tool.

    Duck-types over any tennis backend (real client or eval fake): it reuses
    matches from the backend's match_cache when the agent already fetched
    them, and fetches otherwise. `today_fn` is injectable for deterministic
    tests.
    """

    def __init__(self, tennis, today_fn: Callable[[], date] = date.today):
        self.tennis = tennis
        self.today_fn = today_fn

    def _matches_for(self, player_key: str) -> list[dict]:
        cached = getattr(self.tennis, "match_cache", {}).get(str(player_key))
        if cached:
            return cached
        result = self.tennis.get_recent_matches(player_key)
        return result.get("matches", []) if isinstance(result, dict) else []

    def get_statistical_baseline(self, player1_key: str, player2_key: str,
                                 surface: str | None = None) -> dict:
        m1 = self._matches_for(player1_key)
        m2 = self._matches_for(player2_key)
        if not m1 and not m2:
            return {"error": "No recent matches available for either player — "
                             "call get_recent_matches for both players first."}

        today = self.today_fn()
        elo1 = compute_elo(m1, surface)
        elo2 = compute_elo(m2, surface)
        p1_prob = expected_score(elo1["blended_elo"], elo2["blended_elo"])

        caveats = [
            "Form Elo over the recent match window only; opponents assumed at "
            f"an average rating of {BASE_RATING:.0f} (opponent strength not modelled)."
        ]
        for key, matches, label in ((player1_key, m1, "player1"), (player2_key, m2, "player2")):
            if not matches:
                caveats.append(f"No recent matches for {label} (key {key}); "
                               f"rating defaulted to {BASE_RATING:.0f}.")

        return {
            "method": "Surface-blended form Elo (K=32) over recent matches + fatigue features",
            "surface": surface or "unspecified",
            "as_of": today.isoformat(),
            "player1": {"player_key": str(player1_key), "elo": elo1,
                        "fatigue": fatigue_features(m1, today)},
            "player2": {"player_key": str(player2_key), "elo": elo2,
                        "fatigue": fatigue_features(m2, today)},
            "player1_win_probability_pct": round(p1_prob * 100, 1),
            "player2_win_probability_pct": round((1 - p1_prob) * 100, 1),
            "favored": "player1" if p1_prob >= 0.5 else "player2",
            "caveats": caveats,
        }
