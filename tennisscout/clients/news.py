"""NewsAPI.org client — the highest-risk data source for prompt injection.

Article titles and descriptions are arbitrary text published by third
parties, so every field passes through the sanitizer and the whole payload
is flagged if anything looked like an injection attempt.
"""

from __future__ import annotations

from datetime import datetime, timedelta

import requests

from tennisscout.config import Settings
from tennisscout.http import DiskCache, cached_get_json
from tennisscout.security import sanitize_fields

NEWS_TTL = 30 * 60

CONCERN_KEYWORDS = [
    "injury", "injured", "withdrawal", "withdrew", "retires", "retired",
    "retire", "pull out", "pulled out", "doubt", "doubtful", "fitness",
    "surgery", "operation", "illness", "sick",
    "wrist", "ankle", "knee", "back", "shoulder", "elbow",
]


def _empty_result(player_name: str, summary: str, error: str | None = None) -> dict:
    result = {
        "player": player_name, "article_count": 0, "articles": [],
        "injury_flag": False, "injury_keywords_found": [],
        "summary_for_agent": summary, "data_source": "NewsAPI",
    }
    if error:
        result["error"] = error
    return result


class NewsClient:
    def __init__(self, settings: Settings, cache: DiskCache | None = None):
        self.settings = settings
        self.cache = cache

    def get_player_news(self, player_name: str, days_back: int = 14) -> dict:
        try:
            from_date = (datetime.today() - timedelta(days=days_back)).strftime("%Y-%m-%d")
            data = cached_get_json(
                self.settings.news_base_url,
                params={
                    "q": f'"{player_name}" tennis',
                    "from": from_date,
                    "sortBy": "publishedAt",
                    "language": "en",
                    "pageSize": 10,
                    "apiKey": self.settings.news_api_key,
                },
                cache=self.cache,
                ttl=NEWS_TTL,
            )
        except requests.HTTPError as exc:
            status = exc.response.status_code if exc.response is not None else 0
            if status == 401:
                return _empty_result(player_name, "News data unavailable — API key issue",
                                     error="News API key invalid or missing")
            if status == 429:
                return _empty_result(player_name, "News data temporarily unavailable — rate limit",
                                     error="News API rate limit reached")
            return _empty_result(player_name, "News data unavailable", error=f"News API error: {exc}")
        except requests.RequestException as exc:
            return _empty_result(player_name, "News data unavailable", error=f"News API request failed: {exc}")

        articles = data.get("articles", [])
        if not articles:
            return _empty_result(
                player_name,
                f"No recent news found for {player_name} in the last {days_back} days.",
            )

        processed: list[dict] = []
        injury_keywords: list[str] = []
        injection_detected = False

        for art in articles[:8]:
            record = {
                "title": art.get("title", "") or "",
                "source": (art.get("source") or {}).get("name", "Unknown"),
                "published": (art.get("publishedAt", "") or "")[:10],
                "description": (art.get("description", "") or "")[:300],
                "url": art.get("url", ""),
            }
            # Third-party text — neutralize anything instruction-shaped.
            if sanitize_fields(record, ["title", "description", "source"], max_len=300):
                injection_detected = True

            combined = (record["title"] + " " + record["description"]).lower()
            injury_keywords.extend(kw for kw in CONCERN_KEYWORDS if kw in combined)
            processed.append(record)

        injury_flag = bool(injury_keywords)
        keywords_found = sorted(set(injury_keywords))

        if injury_flag:
            summary = (f"INJURY/CONCERN FLAG: recent news for {player_name} contains keywords "
                       f"[{', '.join(keywords_found[:3])}]. Review headlines carefully before prediction.\n\n")
        else:
            summary = f"No injury or withdrawal concerns detected for {player_name}.\n\n"
        summary += f"Recent headlines ({len(processed)} articles):\n"
        for i, art in enumerate(processed[:5], 1):
            summary += f"  {i}. [{art['published']}] {art['title']} — {art['source']}\n"

        return {
            "player": player_name,
            "article_count": len(processed),
            "articles": processed,
            "injury_flag": injury_flag,
            "injury_keywords_found": keywords_found,
            "prompt_injection_filtered": injection_detected,
            "summary_for_agent": summary,
            "data_source": "NewsAPI",
        }
