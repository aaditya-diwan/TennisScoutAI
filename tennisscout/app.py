"""Composition root: wires settings, clients, tools, RAG, and the agent.

Both the CLI (__main__) and the Streamlit UI build on ScoutSession so they
share identical behavior.
"""

from __future__ import annotations

from typing import Callable

from tennisscout.agent import AgentResult, ScoutAgent, build_initial_messages
from tennisscout.baseline import BaselineEngine
from tennisscout.charts import ChartGenerator
from tennisscout.clients import NewsClient, TennisClient, WeatherClient, WikipediaClient
from tennisscout.config import Settings, get_settings, resolve_venue
from tennisscout.http import DiskCache
from tennisscout.ledger import PredictionLedger
from tennisscout.prompts import SYSTEM_PROMPT
from tennisscout.rag import ensure_vector_store
from tennisscout.reports import save_report
from tennisscout.tools import build_registry


class ScoutSession:
    """One analysis session: generate a report, then answer follow-ups."""

    def __init__(self, settings: Settings | None = None,
                 on_progress: Callable[[str], None] | None = None,
                 use_rag: bool = True):
        from openai import OpenAI

        self.settings = settings or get_settings()
        missing = self.settings.missing_keys()
        if missing:
            raise RuntimeError(
                f"Missing required environment variables: {', '.join(missing)}. "
                f"Copy .env.example to .env and fill in your keys."
            )

        self.client = OpenAI(api_key=self.settings.openai_api_key)
        cache = DiskCache(self.settings.cache_dir, self.settings.cache_ttl_seconds)

        self.tennis = TennisClient(self.settings, cache)
        weather = WeatherClient(self.settings, cache)
        news = NewsClient(self.settings, cache)
        wiki = WikipediaClient(self.settings)
        self.charts = ChartGenerator(self.settings.output_dir)

        self.registry = build_registry(self.tennis, weather, news, wiki, self.charts,
                                       baseline=BaselineEngine(self.tennis))
        self.ledger = PredictionLedger(self.settings.ledger_path)

        vector_store_id = None
        if use_rag:
            vector_store_id = ensure_vector_store(self.client, self.settings.cache_dir)

        self.agent = ScoutAgent(
            client=self.client,
            model=self.settings.openai_model,
            registry=self.registry,
            vector_store_id=vector_store_id,
            max_iterations=self.settings.max_agent_iterations,
            on_progress=on_progress,
        )
        self.messages: list = []

    def generate_report(self, player1: str, player2: str, venue: str | None = None) -> AgentResult:
        city = resolve_venue(venue) if venue else None
        self.messages = build_initial_messages(SYSTEM_PROMPT, player1, player2, city)
        result = self.agent.run(self.messages)
        self.messages = result.messages

        if result.report:
            save_report(self.settings.output_dir, result.report, player1, player2,
                        prediction=result.prediction)
        if result.prediction:
            self.ledger.record(player1, player2, result.prediction,
                               baseline=result.baseline, venue=venue,
                               model=self.settings.openai_model)
        return result

    def ask_followup(self, question: str) -> AgentResult:
        if not self.messages:
            raise RuntimeError("Generate a report before asking follow-ups.")
        self.messages.append({"role": "user", "content": question})
        result = self.agent.run(self.messages)
        self.messages = result.messages
        return result
