"""Unit tests for the disk TTL cache. No network required."""

import time

from tennisscout.http import DiskCache


class TestDiskCache:
    def test_set_and_get(self, tmp_path):
        cache = DiskCache(tmp_path)
        cache.set("key1", {"a": 1})
        assert cache.get("key1") == {"a": 1}

    def test_miss_returns_none(self, tmp_path):
        assert DiskCache(tmp_path).get("nope") is None

    def test_expiry(self, tmp_path):
        cache = DiskCache(tmp_path)
        cache.set("short", "value", ttl=0)
        time.sleep(0.01)
        assert cache.get("short") is None

    def test_corrupt_entry_treated_as_miss(self, tmp_path):
        cache = DiskCache(tmp_path)
        cache.set("key", "value")
        for f in tmp_path.glob("*.json"):
            f.write_text("not json", encoding="utf-8")
        assert cache.get("key") is None

    def test_distinct_keys_dont_collide(self, tmp_path):
        cache = DiskCache(tmp_path)
        cache.set("a", 1)
        cache.set("b", 2)
        assert cache.get("a") == 1
        assert cache.get("b") == 2
