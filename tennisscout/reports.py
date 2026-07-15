"""Report persistence: writes markdown scouting reports with metadata."""

from __future__ import annotations

import json
import re
from datetime import datetime
from pathlib import Path


def _slug(name: str) -> str:
    return re.sub(r"[^a-z0-9]+", "_", name.lower()).strip("_")


def save_report(output_dir: Path, report_text: str, player1: str, player2: str,
                prediction: dict | None = None) -> Path:
    output_dir.mkdir(parents=True, exist_ok=True)
    filename = f"scouting_report_{_slug(player1)}_vs_{_slug(player2)}.md"
    path = output_dir / filename

    header = (
        f"# TennisScout AI — Scouting Report\n\n"
        f"**{player1} vs {player2}**  \n"
        f"Generated: {datetime.now().strftime('%Y-%m-%d %H:%M')} · TennisScout AI v3\n\n---\n\n"
    )
    footer = (
        "\n\n---\n\n"
        "*Data sources: Tennis API (RapidAPI), OpenWeatherMap, NewsAPI.org, "
        "Wikipedia, TennisScout knowledge base. "
        "This report is analysis for scouting purposes, not betting advice.*\n"
    )
    path.write_text(header + report_text + footer, encoding="utf-8")

    if prediction:
        (output_dir / f"prediction_{_slug(player1)}_vs_{_slug(player2)}.json").write_text(
            json.dumps(prediction, indent=2), encoding="utf-8"
        )
    return path
