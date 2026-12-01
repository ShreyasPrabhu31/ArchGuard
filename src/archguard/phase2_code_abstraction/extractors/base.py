"""Extractor interface for Phase 2: Code Abstraction.

Defines the contract every language-specific extractor satisfies, so
CodeGraphBuilder and the rest of the pipeline can work with any of them
polymorphically. Python is the only implementation today; a Java or
TypeScript extractor (see CLAUDE.md's roadmap) plugs in here without
touching CodeGraphBuilder or the orchestrator.
"""

from abc import ABC, abstractmethod
from typing import Dict, List


class Extractor(ABC):
    """Extracts architectural facts (classes, methods, calls) from source code."""

    @abstractmethod
    def extract_from_file(self, filepath: str) -> Dict:
        """Extract facts from a single source file.

        Returns:
            Dictionary with at least 'classes' and 'calls' keys.
        """
        raise NotImplementedError

    @abstractmethod
    def extract_from_string(self, code: str) -> Dict:
        """Extract facts from a source code string.

        Returns:
            Dictionary with at least 'classes' and 'calls' keys.
        """
        raise NotImplementedError

    @abstractmethod
    def extract_from_files(self, filepaths: List[str]) -> Dict:
        """Extract and merge facts from multiple source files.

        Returns:
            Dictionary with aggregated 'classes' and 'calls' keys.
        """
        raise NotImplementedError
