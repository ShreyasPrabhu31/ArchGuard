"""Unit tests for ExtractionCache (Batch 5)."""

import pytest

from archguard.phase2_code_abstraction.extraction_cache import ExtractionCache


class TestExtractionCache:
    """Tests for the content-hash-keyed extraction cache."""

    def test_miss_returns_none(self, tmp_path):
        cache = ExtractionCache(str(tmp_path / "cache"))
        assert cache.get("nonexistent-key") is None

    def test_put_then_get_round_trips(self, tmp_path):
        cache = ExtractionCache(str(tmp_path / "cache"))
        data = {"classes": {"A": {"name": "A"}}, "calls": []}

        cache.put("some-key", data)

        assert cache.get("some-key") == data

    def test_key_is_deterministic_for_same_content(self, tmp_path):
        file1 = tmp_path / "a.py"
        file2 = tmp_path / "b.py"
        file1.write_text("class A:\n    pass")
        file2.write_text("class A:\n    pass")  # identical content, different path

        cache = ExtractionCache(str(tmp_path / "cache"))
        assert cache.compute_key(str(file1)) == cache.compute_key(str(file2))

    def test_key_changes_when_content_changes(self, tmp_path):
        file1 = tmp_path / "a.py"
        file1.write_text("class A:\n    pass")
        cache = ExtractionCache(str(tmp_path / "cache"))
        key_before = cache.compute_key(str(file1))

        file1.write_text("class A:\n    def method(self):\n        pass")
        key_after = cache.compute_key(str(file1))

        assert key_before != key_after

    def test_cache_dir_created_lazily(self, tmp_path):
        cache_dir = tmp_path / "does_not_exist_yet"
        cache = ExtractionCache(str(cache_dir))
        assert not cache_dir.exists()

        cache.put("key", {"classes": {}, "calls": []})

        assert cache_dir.exists()

    def test_corrupted_cache_entry_is_ignored_not_raised(self, tmp_path):
        cache_dir = tmp_path / "cache"
        cache_dir.mkdir()
        (cache_dir / "bad-key.json").write_text("{not valid json")

        cache = ExtractionCache(str(cache_dir))

        assert cache.get("bad-key") is None
