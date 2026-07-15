"""Central configuration. All secrets come from environment variables (.env supported).

Nothing in this module performs network I/O, so it is always safe to import.
"""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path

try:
    from dotenv import load_dotenv

    load_dotenv()
except ImportError:  # dotenv is optional; plain env vars still work
    pass


def _env(name: str, default: str = "") -> str:
    return os.environ.get(name, default).strip()


@dataclass(frozen=True)
class Settings:
    openai_api_key: str = field(default_factory=lambda: _env("OPENAI_API_KEY"))
    openai_model: str = field(default_factory=lambda: _env("OPENAI_MODEL", "gpt-4o"))

    tennis_api_key: str = field(default_factory=lambda: _env("TENNIS_API_KEY"))
    tennis_api_host: str = "tennis-api-atp-wta-itf.p.rapidapi.com"
    tennis_base_url: str = "https://tennis-api-atp-wta-itf.p.rapidapi.com/tennis/v2"

    weather_api_key: str = field(default_factory=lambda: _env("WEATHER_API_KEY"))
    weather_base_url: str = "https://api.openweathermap.org/data/2.5/forecast"

    news_api_key: str = field(default_factory=lambda: _env("NEWS_API_KEY"))
    news_base_url: str = "https://newsapi.org/v2/everything"

    wikipedia_contact: str = field(default_factory=lambda: _env("WIKIPEDIA_CONTACT", "unknown@example.com"))

    cache_ttl_seconds: int = field(default_factory=lambda: int(_env("CACHE_TTL_SECONDS", "3600")))
    output_dir: Path = field(default_factory=lambda: Path(_env("OUTPUT_DIR", "output")))
    ledger_path: Path = field(default_factory=lambda: Path(_env("LEDGER_PATH", "output/predictions.jsonl")))
    cache_dir: Path = field(default_factory=lambda: Path(_env("CACHE_DIR", ".cache")))
    max_agent_iterations: int = field(default_factory=lambda: int(_env("MAX_AGENT_ITERATIONS", "30")))

    @property
    def wikipedia_user_agent(self) -> str:
        return f"TennisScoutAI/3.0 ({self.wikipedia_contact})"

    def missing_keys(self) -> list[str]:
        """Names of required keys that are not configured."""
        missing = []
        if not self.openai_api_key:
            missing.append("OPENAI_API_KEY")
        if not self.tennis_api_key:
            missing.append("TENNIS_API_KEY")
        return missing


def get_settings() -> Settings:
    return Settings()


# Venue → "City,CC" for the weather API. Lowercased keys.
VENUE_CITY_MAP: dict[str, str] = {
    "roland garros": "Paris,FR",
    "french open": "Paris,FR",
    "wimbledon": "London,GB",
    "us open": "New York,US",
    "australian open": "Melbourne,AU",
    "madrid": "Madrid,ES",
    "rome": "Rome,IT",
    "monte carlo": "Monaco,MC",
    "barcelona": "Barcelona,ES",
    "miami": "Miami,US",
    "indian wells": "Palm Springs,US",
    "cincinnati": "Cincinnati,US",
    "paris": "Paris,FR",
    "shanghai": "Shanghai,CN",
    "toronto": "Toronto,CA",
    "montreal": "Montreal,CA",
    "vienna": "Vienna,AT",
    "basel": "Basel,CH",
    "dubai": "Dubai,AE",
    "doha": "Doha,QA",
    "queens": "London,GB",
    "halle": "Halle,DE",
}


def resolve_venue(venue: str) -> str:
    """Map a tournament/venue name to a weather-API city string."""
    return VENUE_CITY_MAP.get(venue.strip().lower(), venue.strip())
