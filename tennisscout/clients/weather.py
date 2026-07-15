"""OpenWeatherMap forecast client with tennis-specific impact analysis."""

from __future__ import annotations

from datetime import datetime

import requests

from tennisscout.config import Settings
from tennisscout.http import DiskCache, cached_get_json
from tennisscout.security import sanitize_text

WEATHER_TTL = 30 * 60


def _wind_description(wind_kmh: float) -> str:
    if wind_kmh < 10:
        return "Calm (minimal effect on play)"
    if wind_kmh < 20:
        return "Light breeze (slight ball movement)"
    if wind_kmh < 30:
        return "Breezy (noticeable serve and toss disruption)"
    if wind_kmh < 45:
        return "Strong wind (significant disruption — favours experienced players)"
    return "Very strong wind (extreme disruption — high variance match likely)"


def _tennis_impact(temp_c: float, wind_kmh: float, humidity: int, description: str) -> str:
    parts = []
    if temp_c >= 35:
        parts.append(f"Extreme heat ({temp_c}°C) will test endurance severely — favours the "
                     f"physically fitter player and may trigger heat rule delays.")
    elif temp_c >= 28:
        parts.append(f"Hot conditions ({temp_c}°C) will increase fatigue in long rallies — "
                     f"advantages the more conditioned athlete.")
    elif temp_c <= 12:
        parts.append(f"Cold conditions ({temp_c}°C) slow ball speed and may reduce serve effectiveness.")
    else:
        parts.append(f"Comfortable temperature ({temp_c}°C) — neutral impact on play.")

    if wind_kmh >= 20:
        parts.append(_wind_description(wind_kmh))
    if humidity >= 80:
        parts.append(f"High humidity ({humidity}%) will slow the ball further, extending rally "
                     f"lengths and favouring grinders.")
    if "rain" in description.lower():
        parts.append("Rain forecast — possible match delay or surface change "
                     "(clay becomes slippery, grass becomes unpredictable).")
    return " ".join(parts)


class WeatherClient:
    def __init__(self, settings: Settings, cache: DiskCache | None = None):
        self.settings = settings
        self.cache = cache

    def get_match_weather(self, city: str, match_date: str | None = None) -> dict:
        try:
            data = cached_get_json(
                self.settings.weather_base_url,
                params={"q": city, "appid": self.settings.weather_api_key,
                        "units": "metric", "cnt": 16},
                cache=self.cache,
                ttl=WEATHER_TTL,
            )
        except requests.HTTPError as exc:
            if exc.response is not None and exc.response.status_code == 404:
                return {"error": f"City '{city}' not found in OpenWeatherMap",
                        "city": city, "tennis_impact": "Weather data unavailable"}
            return {"error": f"Weather API error: {exc}", "city": city,
                    "tennis_impact": "Weather data unavailable"}
        except requests.RequestException as exc:
            return {"error": f"Weather API request failed: {exc}", "city": city,
                    "tennis_impact": "Weather data unavailable"}

        forecast = data.get("list", [])
        if not forecast:
            return {"error": "No forecast data returned", "city": city,
                    "tennis_impact": "Weather data unavailable"}

        target = None
        if match_date:
            try:
                target_date = datetime.strptime(match_date, "%Y-%m-%d").date()
                best_diff = None
                for slot in forecast:
                    slot_dt = datetime.fromtimestamp(slot["dt"])
                    if slot_dt.date() == target_date:
                        diff = abs(slot_dt.hour - 13)  # aim for early-afternoon play
                        if best_diff is None or diff < best_diff:
                            best_diff, target = diff, slot
            except ValueError:
                pass
        if target is None:
            target = next(
                (s for s in forecast if 10 <= datetime.fromtimestamp(s["dt"]).hour <= 16),
                forecast[0],
            )

        temp_c = round(target["main"]["temp"], 1)
        humidity = target["main"]["humidity"]
        wind_kmh = round(target["wind"]["speed"] * 3.6, 1)
        description = sanitize_text(target["weather"][0]["description"], 80).text.capitalize()
        city_info = data.get("city", {})

        return {
            "city": sanitize_text(city_info.get("name", city), 80).text,
            "country": city_info.get("country", ""),
            "forecast_date": datetime.fromtimestamp(target["dt"]).strftime("%Y-%m-%d %H:%M"),
            "temperature_c": temp_c,
            "feels_like_c": round(target["main"]["feels_like"], 1),
            "humidity_pct": humidity,
            "wind_speed_kmh": wind_kmh,
            "wind_description": _wind_description(wind_kmh),
            "weather_condition": target["weather"][0]["main"],
            "weather_description": description,
            "tennis_impact": _tennis_impact(temp_c, wind_kmh, humidity, description),
            "data_source": "OpenWeatherMap",
        }
