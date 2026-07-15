"""Wikipedia biography client. No API key required.

Wikipedia is publicly editable, so summaries are sanitized like any other
external text before reaching the model.
"""

from __future__ import annotations

import re

from tennisscout.config import Settings
from tennisscout.security import sanitize_text

_NATIONALITIES = (
    "Spanish|Italian|Serbian|Swiss|British|American|French|German|"
    "Australian|Argentine|Russian|Greek|Norwegian|Danish|Canadian|Polish|Czech"
)


def _not_found(player_name: str) -> dict:
    return {
        "player": player_name,
        "wikipedia_title": "Not found",
        "summary": "Wikipedia article not found for this player.",
        "grand_slam_titles": "Unknown",
        "career_high_ranking": "Unknown",
        "turned_pro": "Unknown",
        "nationality": "Unknown",
        "key_facts": [],
        "wikipedia_url": "",
        "data_source": "Wikipedia",
    }


class WikipediaClient:
    def __init__(self, settings: Settings):
        import wikipediaapi

        self.wiki = wikipediaapi.Wikipedia(
            language="en", user_agent=settings.wikipedia_user_agent
        )

    def get_player_biography(self, player_name: str) -> dict:
        try:
            page = self.wiki.page(player_name)
            if not page.exists():
                page = self.wiki.page(f"{player_name} (tennis player)")
            if not page.exists():
                return _not_found(player_name)

            full_summary = page.summary
            clean = sanitize_text(full_summary, max_len=1200)
            summary = clean.text

            slam_titles = "Unknown"
            for pattern in (r"(\d+)\s+Grand Slam", r"(\d+)\s+major", r"won\s+(\d+)\s+singles titles"):
                m = re.search(pattern, full_summary, re.IGNORECASE)
                if m:
                    slam_titles = m.group(1)
                    break

            career_high = "Unknown"
            if re.search(r"world No\.\s*1", full_summary, re.IGNORECASE):
                career_high = "World No. 1"
            else:
                for pattern in (r"ranked No\.\s*(\d+)", r"career-high ranking of No\.\s*(\d+)",
                                r"reached a career-high of\s+(\d+)"):
                    m = re.search(pattern, full_summary, re.IGNORECASE)
                    if m:
                        career_high = f"No. {m.group(1)}"
                        break

            turned_pro = "Unknown"
            m = re.search(r"turned professional in (\d{4})|went pro in (\d{4})|professional in (\d{4})",
                          full_summary, re.IGNORECASE)
            if m:
                turned_pro = next(g for g in m.groups() if g)

            nationality = "Unknown"
            m = re.search(rf"({_NATIONALITIES}) professional tennis player",
                          full_summary, re.IGNORECASE)
            if m:
                nationality = m.group(1)

            key_facts = [s.strip() for s in summary.split(".") if len(s.strip()) > 40][:5]

            return {
                "player": player_name,
                "wikipedia_title": sanitize_text(page.title, 120).text,
                "summary": summary,
                "grand_slam_titles": slam_titles,
                "career_high_ranking": career_high,
                "turned_pro": turned_pro,
                "nationality": nationality,
                "key_facts": key_facts,
                "prompt_injection_filtered": clean.injection_detected,
                "wikipedia_url": page.fullurl,
                "data_source": "Wikipedia",
            }
        except Exception as exc:
            result = _not_found(player_name)
            result["summary"] = f"Could not retrieve Wikipedia data: {exc}"
            result["wikipedia_title"] = "Error"
            return result
