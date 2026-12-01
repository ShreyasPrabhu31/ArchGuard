"""Python code extractor for Phase 2: Code Abstraction.

High-level interface for extracting architectural facts from Python source code.
Uses TreeSitterWrapper and ASTWalker internally.
"""

import os
from concurrent.futures import ProcessPoolExecutor
from typing import Dict, List, Optional, Tuple

from archguard.common.logger import get_logger
from archguard.phase2_code_abstraction.extraction_cache import ExtractionCache
from archguard.phase2_code_abstraction.extractors.base import Extractor
from archguard.phase2_code_abstraction.tree_sitter_wrapper import TreeSitterWrapper
from archguard.phase2_code_abstraction.ast_walker import ASTWalker

logger = get_logger(__name__)


def _extract_single_file(filepath: str) -> Dict:
    """Extract one file. Kept at module level (not a bound method) so it can
    run in a separate worker process - a PythonExtractor's ASTWalker/
    TreeSitterWrapper aren't meant to be shared across process boundaries,
    so each worker builds its own.
    """
    return PythonExtractor().extract_from_file(filepath)


class PythonExtractor(Extractor):
    """Extracts architectural facts from Python source code.

    Provides high-level interface for extracting classes and method calls
    from Python files or code strings.
    """

    # Below this many files needing extraction, process-spawn overhead isn't
    # worth it. Measured directly: each worker re-importing this package
    # (networkx and friends included) costs ~30-70ms *per worker* before it
    # parses anything, so a pool of even a few workers can easily cost more
    # than parsing dozens of small files sequentially would. On 300 files of
    # realistic size, 4 workers cut wall time from 1.53s to 0.58s; on 40
    # small files, the same pool made things slower (0.03s -> 0.15s). This
    # default only auto-engages once file count is comfortably past where
    # that fixed cost is paid back - pass max_workers explicitly to override
    # the heuristic in either direction.
    PARALLEL_THRESHOLD = 100

    def __init__(self):
        """Initialize Python extractor."""
        self.wrapper = TreeSitterWrapper(language="python")
        self.walker = ASTWalker()
        logger.info("Initialized Python code extractor")

    def extract_from_file(self, filepath: str) -> Dict:
        """Extract classes and method calls from a Python file.

        Args:
            filepath: Path to Python source file

        Returns:
            Dictionary with 'classes' and 'calls' keys containing extracted facts

        Raises:
            FileNotFoundError: If file doesn't exist
            SyntaxError: If file contains invalid Python syntax
        """
        logger.debug(f"Extracting from Python file: {filepath}")

        # Parse the file
        parsed_tree = self.wrapper.parse_file(filepath)

        # Extract facts from AST
        extracted = self.walker.walk(parsed_tree)

        logger.debug(
            f"Extraction complete: {len(extracted['classes'])} classes, "
            f"{len(extracted['calls'])} method calls"
        )

        return extracted

    def extract_from_string(self, code: str) -> Dict:
        """Extract classes and method calls from Python code string.

        Args:
            code: Python source code as string

        Returns:
            Dictionary with 'classes' and 'calls' keys containing extracted facts

        Raises:
            SyntaxError: If code contains invalid Python syntax
        """
        logger.debug("Extracting from Python code string")

        # Parse the code
        parsed_tree = self.wrapper.parse_string(code)

        # Extract facts from AST
        extracted = self.walker.walk(parsed_tree)

        logger.debug(
            f"Extraction complete: {len(extracted['classes'])} classes, "
            f"{len(extracted['calls'])} method calls"
        )

        return extracted

    def extract_from_files(
        self,
        filepaths: List[str],
        source_root: Optional[str] = None,
        cache: Optional[ExtractionCache] = None,
        max_workers: Optional[int] = None,
    ) -> Dict:
        """Extract from multiple Python files, resolving cross-file references.

        Each file is still walked in isolation (so within-file resolution -
        Batch 1 - stays correct and uncontaminated by unrelated files), but
        calls that came back "unresolved" from their own file get one more
        chance here, using facts only visible once every file is in hand:
        - If the file that made the call actually has `from module import
          Name`, and `module` matches where one of the extracted files
          defines that class, resolve to it (high confidence - it's an
          explicit, unambiguous import).
        - Otherwise, if exactly one extracted file defines a class with that
          bare name, it's safe to use (medium confidence). If more than one
          file defines a class with the same name, we genuinely can't tell
          which one is meant without an import to disambiguate, so it stays
          unresolved rather than guessing - same "unique candidates only"
          principle as the within-file fuzzy match in Batch 1.

        Args:
            filepaths: List of file paths to Python source files
            source_root: Root directory the project's import statements are
                written relative to. Defaults to the common ancestor
                directory of filepaths.
            cache: Optional ExtractionCache. When given, a file whose content
                hash is already cached skips re-parsing entirely; a cache
                miss is parsed and the result stored for next time. Off by
                default - nothing is cached unless a cache is passed in.
            max_workers: Worker process count for parsing cache misses in
                parallel. Only kicks in once there are enough files to be
                worth the process-spawn cost (PARALLEL_THRESHOLD); pass 1 to
                force strictly sequential extraction regardless of count.

        Returns:
            Dictionary with aggregated 'classes' and 'calls' from all files

        Raises:
            FileNotFoundError: If any file doesn't exist
            SyntaxError: If any file contains invalid Python syntax
        """
        if not filepaths:
            return {"classes": {}, "calls": []}

        root = source_root or self._common_root(filepaths)
        raw_by_file = self._extract_all(filepaths, cache=cache, max_workers=max_workers)

        per_file = []
        name_to_modules: Dict[str, List[str]] = {}

        for filepath in filepaths:
            extracted = raw_by_file[filepath]
            module_path = self._module_path(filepath, root)

            for class_name, class_info in extracted["classes"].items():
                class_info["file_path"] = filepath
                class_info["module"] = module_path
                name_to_modules.setdefault(class_name, []).append(module_path)

            per_file.append((
                filepath,
                module_path,
                extracted["classes"],
                extracted["calls"],
                extracted.get("imports", {}),
            ))

        all_classes: Dict[str, Dict] = {}
        all_calls: List[Dict] = []

        for filepath, module_path, classes, calls, imports in per_file:
            for class_name, class_info in classes.items():
                if class_name in all_classes and len(name_to_modules[class_name]) > 1:
                    logger.warning(
                        f"Class name '{class_name}' is defined in multiple files "
                        f"({', '.join(name_to_modules[class_name])}). ArchGuard's "
                        f"architecture graph has no per-module identity, so these "
                        f"are treated as one node; the definition from '{filepath}' "
                        f"is what's kept in the merged registry."
                    )
                all_classes[class_name] = class_info

            for call in calls:
                if call.get("resolution_method") == "unresolved":
                    self._resolve_across_files(call, imports, name_to_modules)
                all_calls.append(call)

        logger.info(
            f"Extraction complete from {len(filepaths)} files: "
            f"{len(all_classes)} total classes, {len(all_calls)} total method calls"
        )

        return {
            "classes": all_classes,
            "calls": all_calls
        }

    def _extract_all(
        self,
        filepaths: List[str],
        cache: Optional[ExtractionCache],
        max_workers: Optional[int],
    ) -> Dict[str, Dict]:
        """Get the raw per-file extraction result for every filepath, using
        the cache where possible and parallelizing whatever's left.

        Splitting it this way means the (cheap) cache lookup always runs
        first and decides what actually needs the (expensive) AST walk -
        parallelism then only has to help with genuine cache misses, not
        redo hits that didn't need any work at all.
        """
        cache_keys: Dict[str, str] = {}
        to_extract: List[str] = []
        raw_by_file: Dict[str, Dict] = {}

        if cache:
            for filepath in filepaths:
                key = cache.compute_key(filepath)
                cache_keys[filepath] = key
                cached = cache.get(key)
                if cached is not None:
                    logger.debug(f"Cache hit for {filepath}")
                    raw_by_file[filepath] = cached
                else:
                    to_extract.append(filepath)
        else:
            to_extract = list(filepaths)

        if to_extract:
            # An explicit max_workers means the caller has made a deliberate
            # choice (1 to force sequential, >1 to force parallel regardless
            # of count) - only fall back to the file-count heuristic when
            # they haven't specified one.
            if max_workers is not None:
                use_parallel = max_workers > 1
            else:
                use_parallel = len(to_extract) >= self.PARALLEL_THRESHOLD

            if use_parallel:
                logger.info(f"Extracting {len(to_extract)} files in parallel")
                with ProcessPoolExecutor(max_workers=max_workers) as pool:
                    results = list(pool.map(_extract_single_file, to_extract))
            else:
                results = [self.extract_from_file(fp) for fp in to_extract]

            for filepath, result in zip(to_extract, results):
                raw_by_file[filepath] = result
                if cache:
                    cache.put(cache_keys[filepath], result)

        return raw_by_file

    @staticmethod
    def _resolve_across_files(
        call: Dict, imports: Dict[str, Tuple[str, str]], name_to_modules: Dict[str, List[str]]
    ) -> None:
        """Retry resolving a within-file-unresolved call using cross-file facts.

        Mutates `call` in place if it can be upgraded.
        """
        target = call.get("target_class")
        if not target:
            return

        imported = imports.get(target)
        if imported is None and imports:
            # No exact match on a local import alias - the target is often an
            # abbreviated guess (e.g. "Repo" for an imported "Repository"),
            # not the literal imported name. Same bounded rule as the
            # within-file fuzzy match: only trust it if exactly one imported
            # name plausibly matches.
            candidates = [
                alias for alias in imports
                if target.lower() in alias.lower() or alias.lower() in target.lower()
            ]
            if len(candidates) == 1:
                imported = imports[candidates[0]]

        if imported:
            module, original_name = imported
            if module in name_to_modules.get(original_name, []):
                call["target_class"] = original_name
                call["resolution_method"] = "cross_file_import"
                return

        modules_defining = name_to_modules.get(target, [])
        if len(modules_defining) == 1:
            call["resolution_method"] = "cross_file_unique_name"

    @staticmethod
    def _common_root(filepaths: List[str]) -> str:
        """Best-effort project root: the common ancestor directory of the
        files being analyzed, which import statements are assumed to be
        written relative to.

        Analyzing a subset of files under a package (e.g. just `app/`, not
        the project root above it) would otherwise make the common ancestor
        deeper than the real import root. Climbing past ancestor directories
        that are themselves packages (contain `__init__.py`) recovers the
        actual root in that case, matching how Python resolves imports.
        """
        abs_paths = [os.path.abspath(fp) for fp in filepaths]
        root = os.path.dirname(abs_paths[0]) if len(abs_paths) == 1 else os.path.commonpath(abs_paths)

        while os.path.isfile(os.path.join(root, "__init__.py")):
            parent = os.path.dirname(root)
            if parent == root:
                break
            root = parent

        return root

    @staticmethod
    def _module_path(filepath: str, source_root: str) -> str:
        """Derive a dotted module path from a file path relative to the
        project root, e.g. `<root>/app/services/user.py` -> `app.services.user`.
        """
        rel = os.path.relpath(os.path.abspath(filepath), source_root)
        if rel.endswith(".py"):
            rel = rel[:-3]
        parts = [p for p in rel.split(os.sep) if p not in ("", ".", "..")]
        if parts and parts[-1] == "__init__":
            parts = parts[:-1]
        return ".".join(parts)
