"""Prediction ledger: append-only JSONL log of predictions for calibration.

Every accepted prediction is recorded at report time with both the LLM's
probability and the Elo baseline's, so over time we can answer two questions:
is "70%" really 70% (calibration), and does the LLM beat plain Elo at all?

CLI (from the repo root):
    python -m tennisscout.ledger report      # calibration + Brier scores
    python -m tennisscout.ledger backfill    # resolve outcomes via the match API
"""

from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path


class PredictionLedger:
    def __init__(self, path: Path):
        self.path = Path(path)

    def record(self, player1: str, player2: str, prediction: dict,
               baseline: dict | None = None, venue: str | None = None,
               model: str = "") -> dict:
        """Append one prediction entry. Returns the entry as written."""
        now = datetime.now()
        entry = {
            "id": f"{now.strftime('%Y%m%dT%H%M%S')}_{_slug(player1)}_vs_{_slug(player2)}",
            "created_at": now.isoformat(timespec="seconds"),
            "player1": player1,
            "player2": player2,
            "venue": venue,
            "model": model,
            "predicted_winner": prediction.get("predicted_winner"),
            "confidence": prediction.get("confidence"),
            "llm_win_probability_pct": prediction.get("win_probability_pct"),
            "baseline_win_probability_pct": prediction.get("baseline_win_probability_pct"),
            # player1-perspective Elo probability, straight from the tool
            "elo_player1_win_probability_pct": (
                baseline.get("player1_win_probability_pct") if baseline else None
            ),
            "elo_detail": {
                "player1": (baseline or {}).get("player1", {}).get("elo"),
                "player2": (baseline or {}).get("player2", {}).get("elo"),
                "surface": (baseline or {}).get("surface"),
            } if baseline else None,
            "actual_winner": None,
            "resolved_at": None,
        }
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self.path.open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(entry) + "\n")
        return entry

    def entries(self) -> list[dict]:
        if not self.path.exists():
            return []
        out = []
        for line in self.path.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if line:
                out.append(json.loads(line))
        return out

    def unresolved(self) -> list[dict]:
        return [e for e in self.entries() if not e.get("actual_winner")]

    def resolve(self, entry_id: str, actual_winner: str) -> bool:
        """Set the actual winner on one entry (rewrites the file)."""
        entries = self.entries()
        hit = False
        for entry in entries:
            if entry["id"] == entry_id:
                entry["actual_winner"] = actual_winner
                entry["resolved_at"] = datetime.now().isoformat(timespec="seconds")
                hit = True
        if hit:
            self.path.write_text(
                "".join(json.dumps(e) + "\n" for e in entries), encoding="utf-8"
            )
        return hit

    def backfill(self, tennis) -> int:
        """Resolve unresolved entries from the tennis backend's match data.

        Looks for player1's first completed match against player2 on or after
        the prediction date. Returns the number of entries resolved.
        """
        resolved = 0
        for entry in self.unresolved():
            key_result = tennis.get_player_key(entry["player1"])
            player_key = key_result.get("player_key")
            if not player_key:
                continue
            matches = tennis.get_recent_matches(player_key).get("matches", [])
            opponent_last = entry["player2"].split()[-1].lower()
            predicted_on = entry["created_at"][:10]
            candidates = [
                m for m in matches
                if m.get("date", "") >= predicted_on
                and opponent_last in (m.get("opponent") or "").lower()
                and m.get("result") in ("W", "L")
            ]
            if not candidates:
                continue
            first = min(candidates, key=lambda m: m["date"])
            winner = entry["player1"] if first["result"] == "W" else entry["player2"]
            if self.resolve(entry["id"], winner):
                resolved += 1
        return resolved


def _slug(name: str) -> str:
    return "".join(c if c.isalnum() else "_" for c in name.lower()).strip("_")


# ── Calibration analysis ─────────────────────────────────────────────────────

def _outcome(entry: dict) -> int | None:
    """1 if the LLM's predicted winner actually won, 0 if not, None unresolved."""
    actual = entry.get("actual_winner")
    if not actual or not entry.get("predicted_winner"):
        return None
    return int(actual.strip().lower() == entry["predicted_winner"].strip().lower())


def calibration_report(entries: list[dict]) -> dict:
    """Brier scores and probability-bucket calibration for LLM and Elo."""
    resolved = [e for e in entries if _outcome(e) is not None]

    llm_pairs = [
        (e["llm_win_probability_pct"] / 100.0, _outcome(e))
        for e in resolved if e.get("llm_win_probability_pct") is not None
    ]
    # Elo is scored on the same event (did player1 win) so both models are
    # judged on identical outcomes.
    elo_pairs = [
        (e["elo_player1_win_probability_pct"] / 100.0,
         int(e["actual_winner"].strip().lower() == e["player1"].strip().lower()))
        for e in resolved if e.get("elo_player1_win_probability_pct") is not None
    ]

    def brier(pairs):
        return round(sum((p - o) ** 2 for p, o in pairs) / len(pairs), 4) if pairs else None

    def buckets(pairs):
        out = []
        for lo in (50, 60, 70, 80, 90):
            hits = [(p, o) for p, o in pairs if lo <= p * 100 < lo + 10]
            if hits:
                out.append({
                    "bucket": f"{lo}-{lo + 9}%",
                    "n": len(hits),
                    "predicted_pct": round(sum(p for p, _ in hits) / len(hits) * 100, 1),
                    "actual_pct": round(sum(o for _, o in hits) / len(hits) * 100, 1),
                })
        return out

    llm_accuracy = (
        round(sum(o for _, o in llm_pairs) / len(llm_pairs) * 100, 1) if llm_pairs else None
    )
    return {
        "total_entries": len(entries),
        "resolved": len(resolved),
        "unresolved": len(entries) - len(resolved),
        "llm_accuracy_pct": llm_accuracy,
        "llm_brier": brier(llm_pairs),
        "elo_brier": brier(elo_pairs),
        "llm_calibration_buckets": buckets(llm_pairs),
    }


# ── CLI ──────────────────────────────────────────────────────────────────────

def main() -> int:
    import argparse

    parser = argparse.ArgumentParser(
        prog="python -m tennisscout.ledger",
        description="Inspect and backfill the prediction ledger.",
    )
    parser.add_argument("command", choices=["report", "backfill"])
    args = parser.parse_args()

    from tennisscout.config import get_settings

    settings = get_settings()
    ledger = PredictionLedger(settings.ledger_path)
    entries = ledger.entries()
    if not entries:
        print(f"Ledger is empty ({ledger.path}). Generate some reports first.")
        return 0

    if args.command == "backfill":
        from tennisscout.clients import TennisClient
        from tennisscout.http import DiskCache

        if not settings.tennis_api_key:
            print("TENNIS_API_KEY is required for backfill.")
            return 1
        tennis = TennisClient(settings, DiskCache(settings.cache_dir, settings.cache_ttl_seconds))
        resolved = ledger.backfill(tennis)
        print(f"Resolved {resolved} entr{'y' if resolved == 1 else 'ies'}; "
              f"{len(ledger.unresolved())} still pending.")
        return 0

    # ASCII only: Windows consoles often default to cp1252.
    report = calibration_report(entries)
    print(f"Ledger: {ledger.path} - {report['total_entries']} predictions, "
          f"{report['resolved']} resolved, {report['unresolved']} pending")
    if not report["resolved"]:
        print("No resolved entries yet - run backfill after the matches are played.")
        return 0
    print(f"  LLM accuracy: {report['llm_accuracy_pct']}%")
    print(f"  Brier score (lower is better): LLM {report['llm_brier']} "
          f"vs Elo baseline {report['elo_brier']}")
    for bucket in report["llm_calibration_buckets"]:
        print(f"  {bucket['bucket']}: predicted {bucket['predicted_pct']}% "
              f"-> actual {bucket['actual_pct']}% (n={bucket['n']})")
    return 0


if __name__ == "__main__":
    import sys

    sys.exit(main())
