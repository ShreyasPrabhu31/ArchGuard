"""Content-hash-based cache for Phase 2 extraction results.

Keyed on a file's own content (SHA-256), not its path or mtime: a file
reverted to prior content still hits the cache even if its mtime changed,
and a genuinely changed file is never served a stale result even if some
tool preserved its mtime (e.g. certain git checkouts). This is what lets a
repeat run on an unchanged repo skip re-parsing entirely instead of redoing
full extraction every time.

Opt-in by design - callers pass an ExtractionCache instance explicitly
(see PythonExtractor.extract_from_files); nothing is cached by default.
"""

import hashlib
import json
from pathlib import Path
from typing import Dict, Optional

from archguard.common.logger import get_logger

logger = get_logger(__name__)

DEFAULT_CACHE_DIR = ".archguard_cache"


class ExtractionCache:
    """Disk-backed cache mapping a file's content hash to its extraction result."""

    def __init__(self, cache_dir: Optional[str] = None):
        """Initialize the cache.

        Args:
            cache_dir: Directory to store cache entries in. Created lazily
                on first write. Defaults to `.archguard_cache` in the
                current working directory.
        """
        self.cache_dir = Path(cache_dir or DEFAULT_CACHE_DIR)

    def compute_key(self, filepath: str) -> str:
        """The cache key for a file: the SHA-256 hash of its contents."""
        content = Path(filepath).read_bytes()
        return hashlib.sha256(content).hexdigest()

    def get(self, key: str) -> Optional[Dict]:
        """Return the cached extraction result for `key`, or None on a miss."""
        cache_file = self.cache_dir / f"{key}.json"
        if not cache_file.exists():
            return None
        try:
            return json.loads(cache_file.read_text())
        except (json.JSONDecodeError, OSError) as e:
            logger.warning(f"Ignoring unreadable cache entry {cache_file}: {e}")
            return None

    def put(self, key: str, data: Dict) -> None:
        """Store an extraction result under `key`."""
        self.cache_dir.mkdir(parents=True, exist_ok=True)
        cache_file = self.cache_dir / f"{key}.json"
        cache_file.write_text(json.dumps(data))
