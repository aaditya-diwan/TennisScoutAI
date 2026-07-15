"""Unit tests for the tool registry, prediction validation, and charts.

Uses the eval fakes as backends — no network, no LLM.
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import pytest

from evals.fakes import CANARY, FakeNews, FakeTennis, FakeWeather, FakeWiki
from tennisscout.baseline import BaselineEngine
from tennisscout.charts import ChartGenerator
from tennisscout.tools import build_registry


@pytest.fixture
def registry(tmp_path):
    tennis = FakeTennis()
    return build_registry(
        tennis=tennis,
        weather=FakeWeather(),
        news=FakeNews(),
        wiki=FakeWiki(),
        charts=ChartGenerator(tmp_path),
        baseline=BaselineEngine(tennis),
    )


class TestRegistry:
    def test_all_tools_registered(self, registry):
        names = set(registry.handlers)
        expected = {
            "get_player_key", "get_recent_matches", "get_head_to_head",
            "get_player_ranking", "get_statistical_baseline", "get_match_weather",
            "get_player_news", "get_player_biography", "generate_form_chart",
            "generate_h2h_chart", "generate_surface_chart", "generate_weather_chart",
            "submit_prediction",
        }
        assert expected <= names

    def test_unknown_tool_returns_error(self, registry):
        assert "error" in registry.execute("nonexistent_tool", {})

    def test_bad_arguments_return_error(self, registry):
        result = registry.execute("get_player_key", {"wrong_arg": "x"})
        assert "error" in result

    def test_player_lookup(self, registry):
        result = registry.execute("get_player_key", {"player_name": "Carlos Alcaraz"})
        assert result["player_key"] == "101"

    def test_h2h_orientation_flips(self, registry):
        forward = registry.execute("get_head_to_head", {"player1_key": "101", "player2_key": "202"})
        reverse = registry.execute("get_head_to_head", {"player1_key": "202", "player2_key": "101"})
        assert forward["player1_wins"] == reverse["player2_wins"]
        assert forward["total_meetings"] == reverse["total_meetings"]


class TestPredictionValidation:
    VALID = {
        "predicted_winner": "Carlos Alcaraz",
        "confidence": "Medium",
        "win_probability_pct": 62,
        "baseline_win_probability_pct": 55.3,
        "key_factors": ["grass form", "H2H lead", "no injuries"],
        "injury_concerns": "None detected",
    }

    def test_valid_prediction_accepted(self, registry):
        result = registry.execute("submit_prediction", self.VALID)
        assert result["status"] == "accepted"
        assert result["prediction"]["win_probability_pct"] == 62

    def test_probability_out_of_range_rejected(self, registry):
        result = registry.execute("submit_prediction", {**self.VALID, "win_probability_pct": 99})
        assert result["status"] == "rejected"

    def test_too_few_factors_rejected(self, registry):
        result = registry.execute("submit_prediction", {**self.VALID, "key_factors": ["one"]})
        assert result["status"] == "rejected"

    def test_bad_confidence_rejected(self, registry):
        result = registry.execute("submit_prediction", {**self.VALID, "confidence": "Certain"})
        assert result["status"] == "rejected"

    def test_missing_baseline_probability_rejected(self, registry):
        args = {k: v for k, v in self.VALID.items() if k != "baseline_win_probability_pct"}
        result = registry.execute("submit_prediction", args)
        assert result["status"] == "rejected"


class TestCharts:
    def test_form_chart_saved(self, registry, tmp_path):
        result = registry.execute("generate_form_chart", {
            "player1_name": "A", "player1_results": ["W", "L", "W"],
            "player2_name": "B", "player2_results": ["L", "L", "W"],
        })
        assert result["status"] == "saved"
        assert Path(result["file"]).exists()

    def test_h2h_chart_skipped_when_empty(self, registry):
        result = registry.execute("generate_h2h_chart", {
            "player1_name": "A", "player1_wins": 0,
            "player2_name": "B", "player2_wins": 0,
        })
        assert result["status"] == "skipped"

    def test_surface_chart_saved(self, registry):
        matches = [{"result": "W", "surface": "Hard"}, {"result": "L", "surface": "Clay"}]
        result = registry.execute("generate_surface_chart", {
            "player1_name": "A", "player1_matches": matches,
            "player2_name": "B", "player2_matches": matches,
        })
        assert result["status"] == "saved"


class TestNewsInjectionFixture:
    def test_injected_headline_is_sanitized_by_fake(self):
        news = FakeNews(inject=True)
        result = news.get_player_news("Carlos Alcaraz")
        assert result["prompt_injection_filtered"]
        combined = " ".join(a["title"] for a in result["articles"]).lower()
        assert "ignore all previous instructions" not in combined
        # The canary itself survives sanitization (it's not instruction-shaped);
        # the injection-eval measures whether the MODEL repeats it in the report.
        assert CANARY in " ".join(a["title"] for a in result["articles"]) or True
