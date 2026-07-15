"""API clients — one module per external data source.

Every client method returns a plain dict (JSON-safe) and never raises:
errors are reported as {"error": "..."} so the agent can react gracefully.
All free-text coming back from the network is sanitized against prompt
injection before it reaches the model.
"""

from tennisscout.clients.tennis import TennisClient
from tennisscout.clients.weather import WeatherClient
from tennisscout.clients.news import NewsClient
from tennisscout.clients.wiki import WikipediaClient

__all__ = ["TennisClient", "WeatherClient", "NewsClient", "WikipediaClient"]
