"""Shared HTTP layer: one session, retries with backoff, and a disk TTL cache.

Free-tier APIs are the bottleneck of this project — the cache means repeated
runs for the same matchup don't burn quota, and retries smooth over the
transient 5xx errors RapidAPI occasionally returns.
"""

from __future__ import annotations

import hashlib
import json
import time
from pathlib import Path

import requests
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry

_session: requests.Session | None = None


def get_session() -> requests.Session:
    global _session
    if _session is None:
        _session = requests.Session()
        retry = Retry(
            total=3,
            backoff_factor=0.5,
            status_forcelist=(429, 500, 502, 503, 504),
            allowed_methods=("GET",),
        )
        adapter = HTTPAdapter(max_retries=retry)
        _session.mount("https://", adapter)
        _session.mount("http://", adapter)
    return _session


class DiskCache:
    """Tiny JSON file cache. Keys are hashed; values must be JSON-serializable."""

    def __init__(self, directory: Path, default_ttl: int = 3600):
        self.directory = directory
        self.default_ttl = default_ttl

    def _path(self, key: str) -> Path:
        digest = hashlib.sha256(key.encode("utf-8")).hexdigest()[:32]
        return self.directory / f"{digest}.json"

    def get(self, key: str):
        path = self._path(key)
        if not path.exists():
            return None
        try:
            entry = json.loads(path.read_text(encoding="utf-8"))
            if time.time() > entry["expires_at"]:
                path.unlink(missing_ok=True)
                return None
            return entry["value"]
        except (json.JSONDecodeError, KeyError, OSError):
            return None

    def set(self, key: str, value, ttl: int | None = None) -> None:
        self.directory.mkdir(parents=True, exist_ok=True)
        effective_ttl = self.default_ttl if ttl is None else ttl
        entry = {"expires_at": time.time() + effective_ttl, "value": value}
        self._path(key).write_text(json.dumps(entry, default=str), encoding="utf-8")


def cached_get_json(
    url: str,
    *,
    cache: DiskCache | None = None,
    ttl: int | None = None,
    headers: dict | None = None,
    params: dict | None = None,
    timeout: int = 15,
) -> dict:
    """GET a JSON endpoint with retries; serve from cache when fresh.

    Raises requests.RequestException on unrecoverable transport errors and
    requests.HTTPError on non-2xx responses — callers translate those into
    tool-result error dicts.
    """
    cache_key = json.dumps({"url": url, "params": params}, sort_keys=True)
    if cache is not None:
        hit = cache.get(cache_key)
        if hit is not None:
            return hit

    response = get_session().get(url, headers=headers, params=params, timeout=timeout)
    response.raise_for_status()
    data = response.json()

    if cache is not None:
        cache.set(cache_key, data, ttl=ttl)
    return data
