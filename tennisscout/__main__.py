"""CLI entry point: python -m tennisscout "Carlos Alcaraz" "Jannik Sinner" --venue Wimbledon"""

from __future__ import annotations

import argparse
import sys

from tennisscout.app import ScoutSession


def main() -> int:
    parser = argparse.ArgumentParser(
        prog="tennisscout",
        description="Generate an AI tennis scouting report for a matchup.",
    )
    parser.add_argument("player1", help="First player, e.g. 'Carlos Alcaraz'")
    parser.add_argument("player2", help="Second player, e.g. 'Jannik Sinner'")
    parser.add_argument("--venue", help="Match venue or city (e.g. Wimbledon, Paris)")
    parser.add_argument("--no-rag", action="store_true", help="Skip the knowledge-base vector store")
    args = parser.parse_args()

    print("TennisScout AI v3")
    print("-" * 40)
    try:
        session = ScoutSession(on_progress=lambda msg: print(f"  {msg}"), use_rag=not args.no_rag)
    except RuntimeError as exc:
        print(f"Configuration error: {exc}", file=sys.stderr)
        return 1

    print(f"Generating scouting report: {args.player1} vs {args.player2}")
    result = session.generate_report(args.player1, args.player2, args.venue)

    if not result.report:
        print("Failed to generate report.", file=sys.stderr)
        for record in result.trace:
            if record.error:
                print(f"  tool error [{record.name}]: {record.error}", file=sys.stderr)
        return 1

    print("\n" + "=" * 70)
    print(result.report)
    print("=" * 70)

    if result.prediction:
        pred = result.prediction
        print(f"\nStructured prediction: {pred['predicted_winner']} "
              f"({pred['confidence']} confidence, {pred['win_probability_pct']:.0f}%)")
        if pred.get("baseline_win_probability_pct") is not None:
            print(f"Elo baseline for {pred['predicted_winner']}: "
                  f"{pred['baseline_win_probability_pct']:.0f}%")
    for warning in result.security_warnings:
        print(f"⚠ Security warning: {warning}")
    print(f"\nOutputs saved to: {session.settings.output_dir.resolve()}")

    # Follow-up loop
    while True:
        try:
            question = input("\nFollow-up question (Enter to exit): ").strip()
        except (EOFError, KeyboardInterrupt):
            break
        if not question:
            break
        answer = session.ask_followup(question)
        print("\n" + (answer.report or "Could not generate a response."))

    return 0


if __name__ == "__main__":
    sys.exit(main())
