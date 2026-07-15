"""The agent loop: drives the model ↔ tool conversation, records a trace,
captures the structured prediction, and scans the output for injection signs.
"""

from __future__ import annotations

import json
import time
from dataclasses import dataclass, field
from typing import Callable

from tennisscout.security import scan_report
from tennisscout.tools import ToolRegistry, summarize_result


@dataclass
class ToolCallRecord:
    name: str
    arguments: dict
    result_summary: str
    duration_s: float
    error: str | None = None


@dataclass
class AgentResult:
    report: str | None
    prediction: dict | None
    trace: list[ToolCallRecord]
    security_warnings: list[str]
    messages: list  # full conversation, reusable for follow-ups
    baseline: dict | None = None  # last get_statistical_baseline result


class ScoutAgent:
    """Runs the tool-calling loop against the OpenAI Responses API.

    `on_progress` (optional) is called with a short string after each tool
    call — the Streamlit UI uses it for live status.
    """

    def __init__(self, client, model: str, registry: ToolRegistry,
                 vector_store_id: str | None = None,
                 max_iterations: int = 30,
                 on_progress: Callable[[str], None] | None = None):
        self.client = client
        self.model = model
        self.registry = registry
        self.max_iterations = max_iterations
        self.on_progress = on_progress or (lambda msg: None)

        self.active_tools = list(registry.definitions)
        if vector_store_id:
            self.active_tools.append({"type": "file_search", "vector_store_ids": [vector_store_id]})

    def run(self, messages: list) -> AgentResult:
        trace: list[ToolCallRecord] = []
        prediction: dict | None = None
        baseline: dict | None = None

        for _ in range(self.max_iterations):
            response = self.client.responses.create(
                model=self.model, input=messages, tools=self.active_tools
            )
            output = response.output
            fn_calls = [item for item in output if item.type == "function_call"]
            message_items = [item for item in output if item.type == "message"]

            if fn_calls:
                messages.extend(output)
                for call in fn_calls:
                    self.on_progress(f"Running {call.name}…")
                    args = self._parse_args(call.arguments)
                    started = time.time()
                    result = self.registry.execute(call.name, args)
                    duration = time.time() - started

                    if call.name == "submit_prediction" and result.get("status") == "accepted":
                        prediction = result["prediction"]
                    if call.name == "get_statistical_baseline" and "error" not in result:
                        baseline = result

                    trace.append(ToolCallRecord(
                        name=call.name,
                        arguments=args,
                        result_summary=summarize_result(result),
                        duration_s=round(duration, 2),
                        error=result.get("error"),
                    ))
                    messages.append({
                        "type": "function_call_output",
                        "call_id": call.call_id,
                        "output": json.dumps(result, default=str),
                    })
                continue

            if message_items:
                report = "".join(
                    block.text for block in message_items[0].content if hasattr(block, "text")
                )
                messages.append({"role": "assistant", "content": report})
                warnings = scan_report(report)
                if prediction is None:
                    warnings.append("Agent finished without submitting a structured prediction.")
                return AgentResult(report=report, prediction=prediction, trace=trace,
                                   security_warnings=warnings, messages=messages,
                                   baseline=baseline)

            break  # empty/unknown response shape — bail out

        return AgentResult(report=None, prediction=prediction, trace=trace,
                           security_warnings=["Agent loop ended without a final report."],
                           messages=messages, baseline=baseline)

    @staticmethod
    def _parse_args(raw: str) -> dict:
        try:
            return json.loads(raw)
        except json.JSONDecodeError:
            return {}


def build_initial_messages(system_prompt: str, player1: str, player2: str,
                           city: str | None) -> list:
    user_message = (
        f"Generate a full professional scouting report for {player1} vs {player2}."
    )
    if city:
        user_message += f" The match is being played in {city}."
    user_message += " Complete all data gathering, charts, and the structured prediction first."
    return [
        {"role": "system", "content": system_prompt},
        {"role": "user", "content": user_message},
    ]
