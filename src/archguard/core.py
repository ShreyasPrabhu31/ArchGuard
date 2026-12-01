"""Core orchestrator for ArchGuard - Main facade integrating all 4 phases."""

import json
from pathlib import Path
from typing import List, Optional, Set, Tuple

from archguard.common.exceptions import ConfigurationError
from archguard.common.logger import get_logger
from archguard.phase1_symbolic_brain.graph_builder import GraphBuilder
from archguard.phase1_symbolic_brain.models import ArchitectureGraph
from archguard.phase1_symbolic_brain.plantuml_parser import PlantUMLParser
from archguard.phase2_code_abstraction.code_graph_builder import CodeGraphBuilder
from archguard.phase2_code_abstraction.extraction_cache import ExtractionCache
from archguard.phase2_code_abstraction.extractors.python_extractor import PythonExtractor
from archguard.phase2_code_abstraction.models import ImplementationGraph
from archguard.phase3_logic_engine.models import Violation
from archguard.phase3_logic_engine.trace_generator import TraceGenerator
from archguard.phase3_logic_engine.violation_detector import ViolationDetector
from archguard.phase4_neuro_symbolic.gemini_client import GeminiClient
from archguard.phase4_neuro_symbolic.models import LLMResponse

logger = get_logger(__name__)


class ArchGuard:
    """Main orchestrator class for ArchGuard neuro-symbolic referee.

    This class provides the high-level interface to the entire ArchGuard pipeline,
    connecting all four phases:
    1. Symbolic Brain (PlantUML → Architecture Graph)
    2. Code Abstraction (Source Code → Implementation Graph)
    3. Logic Engine (Constraint Satisfaction & Violation Detection)
    4. Neuro-Symbolic Handoff (JSON → Gemini → Natural Language)

    Phases 1-3 are deterministic and required - a failure there (a malformed
    architecture file, code that doesn't parse) fails the whole call, since
    there's nothing meaningful to report without them. Phase 4 is optional
    enrichment (only runs when explain=True) and is fail-soft by design, same
    as GeminiClient itself: a broken or missing API key skips explanations
    rather than discarding the violations Phases 1-3 already found.

    Attributes:
        architecture_graph: Loaded architecture specification as NetworkX DiGraph
        code_graph: Extracted code facts as NetworkX DiGraph
    """

    def __init__(self):
        """Initialize ArchGuard orchestrator."""
        self.architecture_graph: Optional[ArchitectureGraph] = None
        self.code_graph: Optional[ImplementationGraph] = None
        logger.info("ArchGuard orchestrator initialized")

    def load_architecture(self, architecture_path: str) -> None:
        """Load and parse architecture specification from PlantUML file.

        This method implements Phase 1: Symbolic Brain.

        Args:
            architecture_path: Path to PlantUML architecture file

        Raises:
            FileNotFoundError: If architecture file not found
            ParsingError: If PlantUML parsing fails
        """
        logger.info(f"Loading architecture from {architecture_path}")
        parser = PlantUMLParser()
        parsed = parser.parse(architecture_path)
        self.architecture_graph = GraphBuilder.build_from_parsed(parsed)
        logger.info(
            f"Architecture loaded: {len(self.architecture_graph.classes)} classes, "
            f"{len(self.architecture_graph.edges)} edges"
        )

    def analyze(
        self,
        code_path: str,
        explain: bool = False,
        api_key: Optional[str] = None,
        use_cache: bool = False,
        cache_dir: Optional[str] = None,
        max_workers: Optional[int] = None,
    ) -> Tuple[Set[Violation], Optional[LLMResponse]]:
        """Analyze source code against loaded architecture.

        This method orchestrates Phases 2, 3, and optionally 4.

        Args:
            code_path: Path to a single Python file, or a directory to
                search recursively for Python files
            explain: Whether to use Gemini to generate natural language
                explanations for detected violations
            api_key: API key for Gemini (falls back to GEMINI_API_KEY env
                var if not given; only consulted when explain=True)
            use_cache: Whether to cache per-file extraction results (Batch 5)
                so an unchanged file skips re-parsing on a later run
            cache_dir: Directory for the extraction cache, if use_cache=True
            max_workers: Worker count for parallel extraction of cache
                misses; see PythonExtractor.extract_from_files

        Returns:
            Tuple of (violations, explanations):
            - violations: Set of detected Violation objects (empty if none)
            - explanations: LLMResponse if explain=True and it succeeded,
              otherwise None (explain=False, or Phase 4 failed - a failure
              there never raises, per the fail-soft design above)

        Raises:
            ConfigurationError: If called before load_architecture()
            FileNotFoundError: If code_path doesn't exist
            SyntaxError: If a discovered Python file fails to parse
        """
        if self.architecture_graph is None:
            raise ConfigurationError(
                "No architecture loaded - call load_architecture() before analyze()"
            )

        logger.info(f"Analyzing code at {code_path}")
        filepaths = self._discover_python_files(code_path)

        if not filepaths:
            logger.warning(f"No Python files found at {code_path}")
            self.code_graph = ImplementationGraph()
            return set(), None

        logger.info("Phase 2: Extracting implementation facts...")
        extractor = PythonExtractor()
        cache = ExtractionCache(cache_dir) if use_cache else None
        extracted = extractor.extract_from_files(
            filepaths, cache=cache, max_workers=max_workers
        )
        self.code_graph = CodeGraphBuilder.build_from_extracted(extracted)

        logger.info("Phase 3: Detecting architectural violations...")
        violations = ViolationDetector.detect(self.architecture_graph, self.code_graph)

        explanations: Optional[LLMResponse] = None
        if explain:
            logger.info("Phase 4: Generating natural language explanations...")
            try:
                client = GeminiClient(api_key=api_key)
                explanations = client.explain_violations(list(violations))
            except ConfigurationError as e:
                logger.warning(f"Skipping explanations - {e}")

        return violations, explanations

    def export_violations(self, output_path: str, violations: Set[Violation]) -> None:
        """Export violations to a JSON file.

        Args:
            output_path: Path where JSON should be written
            violations: Set of Violation objects to export
        """
        logger.info(f"Exporting {len(violations)} violations to {output_path}")
        json_output = TraceGenerator.generate_json_traces(violations)
        Path(output_path).write_text(json_output)

    def export_architecture(self, output_path: str) -> None:
        """Export the loaded architecture graph to a JSON file.

        Args:
            output_path: Path where the graph should be written

        Raises:
            ConfigurationError: If called before load_architecture()
        """
        if self.architecture_graph is None:
            raise ConfigurationError(
                "No architecture loaded - call load_architecture() first"
            )

        logger.info(f"Exporting architecture graph to {output_path}")
        graph = self.architecture_graph
        data = {
            "layers": {
                name: sorted(layer.classes) for name, layer in graph.layers.items()
            },
            "classes": {
                name: {"layer": cls.layer, "description": cls.description}
                for name, cls in graph.classes.items()
            },
            "edges": [
                {
                    "source": edge.source,
                    "target": edge.target,
                    "edge_type": edge.edge_type,
                    "description": edge.description,
                }
                for edge in graph.edges
            ],
        }
        Path(output_path).write_text(json.dumps(data, indent=2))

    @staticmethod
    def _discover_python_files(code_path: str) -> List[str]:
        """Resolve a file or directory into a sorted list of Python file paths.

        Args:
            code_path: Path to a .py file, or a directory to search
                recursively

        Returns:
            Sorted list of file paths (empty if a directory has no .py files)

        Raises:
            FileNotFoundError: If code_path doesn't exist
        """
        path = Path(code_path)
        if not path.exists():
            raise FileNotFoundError(f"Code path not found: {code_path}")

        if path.is_file():
            return [str(path)]

        return sorted(str(p) for p in path.rglob("*.py"))


def main():
    """Main entry point for ArchGuard CLI."""
    import argparse

    parser = argparse.ArgumentParser(
        description="ArchGuard: Neuro-Symbolic Referee for Architectural Drift Detection"
    )
    parser.add_argument(
        "--architecture",
        required=True,
        help="Path to PlantUML architecture specification",
    )
    parser.add_argument(
        "--code",
        required=True,
        help="Path to source code file or directory to analyze",
    )
    parser.add_argument(
        "--output",
        default="violations.json",
        help="Output path for violations JSON (default: violations.json)",
    )
    parser.add_argument(
        "--explain",
        action="store_true",
        help="Use Gemini API to generate natural language explanations",
    )
    parser.add_argument(
        "--api-key",
        help="Google Gemini API key (falls back to GEMINI_API_KEY env var)",
    )
    parser.add_argument(
        "--cache",
        action="store_true",
        help="Cache per-file extraction results between runs (see Batch 5)",
    )
    parser.add_argument(
        "--cache-dir",
        default=None,
        help="Directory for the extraction cache (default: .archguard_cache)",
    )
    parser.add_argument(
        "-v",
        "--verbose",
        action="store_true",
        help="Enable verbose logging",
    )

    args = parser.parse_args()

    if args.verbose:
        import logging
        from archguard.common.logger import set_log_level

        set_log_level(logging.DEBUG)

    # Initialize and run ArchGuard
    referee = ArchGuard()
    referee.load_architecture(args.architecture)
    violations, explanations = referee.analyze(
        args.code,
        explain=args.explain,
        api_key=args.api_key,
        use_cache=args.cache,
        cache_dir=args.cache_dir,
    )
    referee.export_violations(args.output, violations)

    print(f"Analysis complete. {len(violations)} violations found.")
    if explanations:
        print(f"Generated {len(explanations.explanations)} explanations:")
        for exp in explanations.explanations:
            print(f"  - [{exp.confidence}] {exp.source_class} -> {exp.target_class}: {exp.explanation}")
    elif args.explain:
        print("Explanations were requested but unavailable (see log for details).")


if __name__ == "__main__":
    main()
