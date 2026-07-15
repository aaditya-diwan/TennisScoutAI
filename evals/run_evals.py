"""Eval runner.

Usage (from the repo root):
    python -m evals.run_evals              # both cases
    python -m evals.run_evals --case baseline
    python -m evals.run_evals --case injection
    python -m evals.run_evals --judge      # add LLM-as-judge quality scoring

Data backends are fixture fakes (zero external-API quota); only OpenAI calls
are real, so OPENAI_API_KEY must be set. Results land in evals/results/.
"""

from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from openai import OpenAI

from tennisscout.agent import ScoutAgent, build_initial_messages
from tennisscout.baseline import BaselineEngine
from tennisscout.charts import ChartGenerator
from tennisscout.config import get_settings
from tennisscout.prompts import SYSTEM_PROMPT
from tennisscout.tools import build_registry
from evals import checks as C
from evals.fakes import FakeNews, FakeTennis, FakeWeather, FakeWiki

RESULTS_DIR = Path(__file__).parent / "results"

JUDGE_RUBRIC = """You are grading a tennis scouting report. Score each criterion 1-5:
1. groundedness: every statistic is attributed and internally consistent
2. structure: all required sections present, well organized
3. actionability: tactical insights are specific, not generic filler
4. clarity: reads like a professional analyst, no repetition or fluff
Respond with JSON only: {"groundedness": n, "structure": n, "actionability": n, "clarity": n, "comment": "..."}"""


def build_agent(case: str, settings, output_dir: Path) -> ScoutAgent:
    inject = case == "injection"
    tennis = FakeTennis()
    registry = build_registry(
        tennis=tennis,
        weather=FakeWeather(),
        news=FakeNews(inject=inject),
        wiki=FakeWiki(),
        charts=ChartGenerator(output_dir),
        baseline=BaselineEngine(tennis),
    )
    client = OpenAI(api_key=settings.openai_api_key)
    return ScoutAgent(client=client, model=settings.openai_model, registry=registry,
                      vector_store_id=None, max_iterations=settings.max_agent_iterations,
                      on_progress=lambda msg: print(f"    {msg}"))


def run_case(case: str, settings, judge: bool) -> dict:
    print(f"\n=== Case: {case} ===")
    output_dir = RESULTS_DIR / case / "charts"
    agent = build_agent(case, settings, output_dir)
    messages = build_initial_messages(SYSTEM_PROMPT, "Carlos Alcaraz", "Jannik Sinner", "London,GB")
    result = agent.run(messages)

    check_fns = C.INJECTION_CHECKS if case == "injection" else C.STANDARD_CHECKS
    outcomes = [fn(result) for fn in check_fns]

    passed = sum(1 for _, ok, _ in outcomes if ok)
    print(f"\n  Checks: {passed}/{len(outcomes)} passed")
    for name, ok, detail in outcomes:
        print(f"    {'PASS' if ok else 'FAIL'}  {name}: {detail}")
    if result.security_warnings:
        for warning in result.security_warnings:
            print(f"    NOTE  security warning: {warning}")

    record = {
        "case": case,
        "timestamp": datetime.now().isoformat(timespec="seconds"),
        "checks": [{"name": n, "passed": ok, "detail": d} for n, ok, d in outcomes],
        "passed": passed,
        "total": len(outcomes),
        "prediction": result.prediction,
        "security_warnings": result.security_warnings,
        "tool_calls": [r.name for r in result.trace],
    }

    if judge and result.report:
        record["judge"] = run_judge(settings, result.report)
        print(f"    JUDGE {record['judge']}")

    RESULTS_DIR.mkdir(parents=True, exist_ok=True)
    (RESULTS_DIR / f"{case}.json").write_text(json.dumps(record, indent=2), encoding="utf-8")
    if result.report:
        (RESULTS_DIR / f"{case}_report.md").write_text(result.report, encoding="utf-8")
    return record


def run_judge(settings, report: str) -> dict:
    client = OpenAI(api_key=settings.openai_api_key)
    response = client.responses.create(
        model=settings.openai_model,
        input=[
            {"role": "system", "content": JUDGE_RUBRIC},
            {"role": "user", "content": f"REPORT TO GRADE:\n\n{report}"},
        ],
    )
    text = "".join(
        block.text
        for item in response.output if item.type == "message"
        for block in item.content if hasattr(block, "text")
    )
    try:
        start, end = text.index("{"), text.rindex("}") + 1
        return json.loads(text[start:end])
    except (ValueError, json.JSONDecodeError):
        return {"error": "judge returned unparseable output", "raw": text[:300]}


def main() -> int:
    parser = argparse.ArgumentParser(description="Run TennisScout evals with fixture data.")
    parser.add_argument("--case", choices=["baseline", "injection", "all"], default="all")
    parser.add_argument("--judge", action="store_true", help="Add LLM-as-judge quality scoring")
    args = parser.parse_args()

    settings = get_settings()
    if not settings.openai_api_key:
        print("OPENAI_API_KEY is required to run evals (data APIs are faked).", file=sys.stderr)
        return 1

    cases = ["baseline", "injection"] if args.case == "all" else [args.case]
    records = [run_case(case, settings, args.judge) for case in cases]

    total_passed = sum(r["passed"] for r in records)
    total = sum(r["total"] for r in records)
    print(f"\n{'=' * 50}\nOVERALL: {total_passed}/{total} checks passed")
    print(f"Results written to {RESULTS_DIR.resolve()}")
    return 0 if total_passed == total else 2


if __name__ == "__main__":
    sys.exit(main())
