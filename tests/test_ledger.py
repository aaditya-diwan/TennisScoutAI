"""Unit tests for the prediction ledger: recording, backfill, calibration."""

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import pytest

from evals.fakes import FakeTennis
from tennisscout.ledger import PredictionLedger, calibration_report

PREDICTION = {
    "predicted_winner": "Carlos Alcaraz",
    "confidence": "Medium",
    "win_probability_pct": 62.0,
    "baseline_win_probability_pct": 55.3,
    "key_factors": ["grass form", "H2H lead", "no injuries"],
    "injury_concerns": "None detected",
}

BASELINE = {
    "surface": "Grass",
    "player1": {"player_key": "101", "elo": {"blended_elo": 1580.0}},
    "player2": {"player_key": "202", "elo": {"blended_elo": 1560.0}},
    "player1_win_probability_pct": 55.3,
    "player2_win_probability_pct": 44.7,
    "favored": "player1",
}


@pytest.fixture
def ledger(tmp_path):
    return PredictionLedger(tmp_path / "predictions.jsonl")


class TestRecord:
    def test_appends_one_json_line_per_record(self, ledger):
        ledger.record("Carlos Alcaraz", "Jannik Sinner", PREDICTION,
                      baseline=BASELINE, venue="Wimbledon", model="gpt-4o")
        ledger.record("Carlos Alcaraz", "Jannik Sinner", PREDICTION)
        lines = ledger.path.read_text(encoding="utf-8").splitlines()
        assert len(lines) == 2
        assert all(json.loads(line) for line in lines)

    def test_entry_carries_both_probabilities(self, ledger):
        entry = ledger.record("Carlos Alcaraz", "Jannik Sinner", PREDICTION, baseline=BASELINE)
        assert entry["llm_win_probability_pct"] == 62.0
        assert entry["elo_player1_win_probability_pct"] == 55.3
        assert entry["actual_winner"] is None

    def test_baseline_optional(self, ledger):
        entry = ledger.record("A", "B", PREDICTION)
        assert entry["elo_player1_win_probability_pct"] is None
        assert entry["elo_detail"] is None


class TestResolveAndBackfill:
    def test_resolve_marks_entry(self, ledger):
        entry = ledger.record("Carlos Alcaraz", "Jannik Sinner", PREDICTION)
        assert ledger.resolve(entry["id"], "Jannik Sinner")
        resolved = ledger.entries()[0]
        assert resolved["actual_winner"] == "Jannik Sinner"
        assert resolved["resolved_at"]
        assert not ledger.unresolved()

    def test_resolve_unknown_id_is_a_noop(self, ledger):
        ledger.record("A", "B", PREDICTION)
        assert not ledger.resolve("nope", "A")
        assert len(ledger.unresolved()) == 1

    def test_backfill_finds_first_match_after_prediction(self, ledger):
        # Fixture: Alcaraz (101) beat "J. Sinner" at Roland Garros on 2026-06-08.
        entry = ledger.record("Carlos Alcaraz", "Jannik Sinner", PREDICTION)
        entry["created_at"] = "2026-06-01T10:00:00"
        ledger.path.write_text(json.dumps(entry) + "\n", encoding="utf-8")

        assert ledger.backfill(FakeTennis()) == 1
        assert ledger.entries()[0]["actual_winner"] == "Carlos Alcaraz"

    def test_backfill_skips_entries_without_a_played_match(self, ledger):
        ledger.record("Carlos Alcaraz", "Jannik Sinner", PREDICTION)  # created today
        # Fixture data ends 2026-07-06, before any entry created "now" — nothing resolves.
        assert ledger.backfill(FakeTennis()) == 0
        assert len(ledger.unresolved()) == 1

    def test_backfill_skips_unknown_players(self, ledger):
        ledger.record("Nobody Realname", "Jannik Sinner", PREDICTION)
        assert ledger.backfill(FakeTennis()) == 0


class TestCalibration:
    def _entry(self, llm_pct, elo_p1_pct, predicted, actual, player1="P One", player2="P Two"):
        return {
            "player1": player1, "player2": player2,
            "predicted_winner": predicted,
            "llm_win_probability_pct": llm_pct,
            "elo_player1_win_probability_pct": elo_p1_pct,
            "actual_winner": actual,
        }

    def test_perfect_predictions_score_low_brier(self):
        entries = [self._entry(90.0, 90.0, "P One", "P One") for _ in range(4)]
        report = calibration_report(entries)
        assert report["resolved"] == 4
        assert report["llm_accuracy_pct"] == 100.0
        assert report["llm_brier"] == pytest.approx(0.01)
        assert report["elo_brier"] == pytest.approx(0.01)

    def test_wrong_confident_prediction_scores_high_brier(self):
        report = calibration_report([self._entry(90.0, 20.0, "P One", "P Two")])
        assert report["llm_accuracy_pct"] == 0.0
        assert report["llm_brier"] == pytest.approx(0.81)
        # Elo said P One only 20% likely and P One indeed lost: near-perfect call.
        assert report["elo_brier"] == pytest.approx(0.04)

    def test_unresolved_entries_excluded(self):
        entries = [self._entry(70.0, 70.0, "P One", "P One"),
                   self._entry(70.0, 70.0, "P One", None)]
        report = calibration_report(entries)
        assert report["resolved"] == 1
        assert report["unresolved"] == 1

    def test_buckets_report_empirical_rate(self):
        entries = [
            self._entry(65.0, 65.0, "P One", "P One"),
            self._entry(65.0, 65.0, "P One", "P Two"),
        ]
        buckets = calibration_report(entries)["llm_calibration_buckets"]
        assert buckets == [
            {"bucket": "60-69%", "n": 2, "predicted_pct": 65.0, "actual_pct": 50.0},
        ]

    def test_empty_ledger(self):
        report = calibration_report([])
        assert report["resolved"] == 0
        assert report["llm_brier"] is None
