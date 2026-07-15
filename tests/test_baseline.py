"""Unit tests for the statistical baseline: Elo math, fatigue, and the engine.

All pure computation — no network, no LLM.
"""

import sys
from datetime import date
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import pytest

from evals.fakes import FakeTennis
from tennisscout.baseline import (
    BASE_RATING,
    BaselineEngine,
    compute_elo,
    expected_score,
    fatigue_features,
    parse_sets,
)

TODAY = date(2026, 7, 15)


def _match(d, result, surface="Hard", score="6-4 6-4", tournament="Event"):
    return {"date": d, "result": result, "surface": surface,
            "score": score, "tournament": tournament}


class TestExpectedScore:
    def test_equal_ratings_are_a_coin_flip(self):
        assert expected_score(1500, 1500) == pytest.approx(0.5)

    def test_probabilities_are_complementary(self):
        assert expected_score(1600, 1450) + expected_score(1450, 1600) == pytest.approx(1.0)

    def test_higher_rating_is_favored(self):
        assert expected_score(1650, 1500) > 0.5


class TestParseSets:
    def test_three_setter(self):
        assert parse_sets("6-4 3-6 6-4") == 3

    def test_tiebreak_notation(self):
        assert parse_sets("7-6(5) 6-4") == 2

    def test_retirement_token_ignored(self):
        assert parse_sets("6-4 RET") == 1

    def test_empty_or_missing_score(self):
        assert parse_sets("") == 0
        assert parse_sets(None) == 0


class TestComputeElo:
    def test_winner_rises_loser_falls(self):
        wins = compute_elo([_match("2026-06-01", "W"), _match("2026-06-08", "W")])
        losses = compute_elo([_match("2026-06-01", "L"), _match("2026-06-08", "L")])
        assert wins["overall_elo"] > BASE_RATING > losses["overall_elo"]

    def test_input_order_does_not_matter(self):
        matches = [_match("2026-06-01", "W"), _match("2026-06-08", "L"),
                   _match("2026-06-15", "W")]
        assert compute_elo(matches) == compute_elo(list(reversed(matches)))

    def test_surface_weighting_favors_surface_form(self):
        # All clay wins, all hard losses: clay blend must beat hard blend.
        matches = [
            _match("2026-05-01", "W", surface="Clay"),
            _match("2026-05-08", "W", surface="Clay"),
            _match("2026-06-01", "L", surface="Hard"),
            _match("2026-06-08", "L", surface="Hard"),
        ]
        on_clay = compute_elo(matches, surface="Clay")
        on_hard = compute_elo(matches, surface="Hard")
        assert on_clay["blended_elo"] > on_hard["blended_elo"]
        assert on_clay["surface_matches"] == 2

    def test_no_surface_matches_falls_back_to_overall(self):
        matches = [_match("2026-06-01", "W", surface="Hard")]
        result = compute_elo(matches, surface="Grass")
        assert result["surface_elo"] is None
        assert result["blended_elo"] == result["overall_elo"]

    def test_unplayed_results_skipped(self):
        result = compute_elo([_match("2026-06-01", "W"), _match("2026-06-02", "")])
        assert result["matches_counted"] == 1


class TestFatigueFeatures:
    def test_window_and_set_counting(self):
        matches = [
            _match("2026-07-06", "W", score="6-4 6-3 6-4", tournament="Wimbledon"),
            _match("2026-07-03", "W", score="6-3 6-4 7-5", tournament="Wimbledon"),
            _match("2026-06-22", "W", score="7-6 6-4", tournament="Queen's Club"),  # outside window
        ]
        feats = fatigue_features(matches, today=TODAY)
        assert feats["matches_last_14d"] == 2
        assert feats["sets_played_last_14d"] == 6
        assert feats["tournaments_last_14d"] == 1
        assert feats["days_since_last_match"] == 9
        assert not feats["back_to_back_tournaments"]
        assert not feats["fatigue_flag"]

    def test_heavy_workload_flags_fatigue(self):
        matches = [
            _match(f"2026-07-{d:02d}", "W", score="6-4 3-6 7-6 4-6 6-4", tournament=t)
            for d, t in ((13, "Event A"), (10, "Event A"), (5, "Event B"))
        ]
        feats = fatigue_features(matches, today=TODAY)
        assert feats["sets_played_last_14d"] == 15
        assert feats["fatigue_flag"]
        assert feats["back_to_back_tournaments"]

    def test_no_matches(self):
        feats = fatigue_features([], today=TODAY)
        assert feats["matches_last_14d"] == 0
        assert feats["days_since_last_match"] is None


class TestBaselineEngine:
    @pytest.fixture
    def engine(self):
        return BaselineEngine(FakeTennis(), today_fn=lambda: TODAY)

    def test_probabilities_are_complementary(self, engine):
        result = engine.get_statistical_baseline("101", "202", surface="Grass")
        assert result["player1_win_probability_pct"] + result["player2_win_probability_pct"] \
            == pytest.approx(100, abs=0.11)  # each side rounded to 0.1

    def test_favored_side_matches_probability(self, engine):
        result = engine.get_statistical_baseline("101", "202", surface="Grass")
        favored_pct = result[f"{result['favored']}_win_probability_pct"]
        assert favored_pct >= 50

    def test_fatigue_features_present_for_both(self, engine):
        result = engine.get_statistical_baseline("101", "202")
        for side in ("player1", "player2"):
            assert "sets_played_last_14d" in result[side]["fatigue"]
            assert result[side]["elo"]["matches_counted"] > 0

    def test_uses_backend_match_cache_when_populated(self):
        tennis = FakeTennis()
        tennis.match_cache["101"] = [_match("2026-07-06", "W")]
        engine = BaselineEngine(tennis, today_fn=lambda: TODAY)
        result = engine.get_statistical_baseline("101", "202")
        assert result["player1"]["elo"]["matches_counted"] == 1

    def test_error_when_no_data_at_all(self):
        class EmptyTennis:
            match_cache = {}

            def get_recent_matches(self, player_key, num_months=6):
                return {"matches": []}

        engine = BaselineEngine(EmptyTennis(), today_fn=lambda: TODAY)
        assert "error" in engine.get_statistical_baseline("1", "2")

    def test_one_sided_data_yields_caveat_not_error(self):
        tennis = FakeTennis()
        engine = BaselineEngine(tennis, today_fn=lambda: TODAY)

        result = engine.get_statistical_baseline("101", "999")  # 999 has no matches
        assert "error" not in result
        assert result["player2"]["elo"]["overall_elo"] == BASE_RATING
        assert any("player2" in c for c in result["caveats"])
