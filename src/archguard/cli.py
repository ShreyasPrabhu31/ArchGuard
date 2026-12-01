"""Command-line interface for ArchGuard.

Installed as the `archguard` command (see [project.scripts] in pyproject.toml):

    archguard analyze --architecture arch.puml --code src/
    archguard export-architecture --architecture arch.puml --output arch.json

Output: results go to stdout; logs go to stderr. Only warnings and errors are
logged by default - pass -v for phase-by-phase progress, -vv for full debug
detail.

Exit codes follow the linter convention so CI can tell drift apart from a
broken run:
    0  analysis ran, no violations found
    1  analysis ran, violations found
    2  usage or runtime error (missing file, invalid spec, unparseable code)
"""

import argparse
import logging
import sys
from typing import List, Optional

from archguard.common.exceptions import ArchGuardError
from archguard.common.logger import set_log_level
from archguard.core import ArchGuard

EXIT_OK = 0
EXIT_VIOLATIONS = 1
EXIT_ERROR = 2


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="archguard",
        description="ArchGuard: Neuro-Symbolic Referee for Architectural Drift Detection",
    )
    parser.add_argument(
        "-v",
        "--verbose",
        action="count",
        default=0,
        help="Show progress logs (-v) or full debug logs (-vv)",
    )

    # Also accept -v after the subcommand. SUPPRESS keeps an unset subcommand
    # flag from overwriting a -v given before the subcommand (argparse
    # otherwise applies the subparser's default on top).
    verbose_after_subcommand = argparse.ArgumentParser(add_help=False)
    verbose_after_subcommand.add_argument(
        "-v",
        "--verbose",
        action="count",
        default=argparse.SUPPRESS,
        help="Show progress logs (-v) or full debug logs (-vv)",
    )

    subparsers = parser.add_subparsers(dest="command", required=True)

    analyze = subparsers.add_parser(
        "analyze",
        parents=[verbose_after_subcommand],
        help="Check source code against an architecture specification",
    )
    analyze.add_argument(
        "--architecture",
        required=True,
        help="Path to PlantUML architecture specification",
    )
    analyze.add_argument(
        "--code",
        required=True,
        help="Path to source code file or directory to analyze",
    )
    analyze.add_argument(
        "--output",
        default="violations.json",
        help="Output path for violations JSON (default: violations.json)",
    )
    analyze.add_argument(
        "--explain",
        action="store_true",
        help="Use Gemini API to generate natural language explanations",
    )
    analyze.add_argument(
        "--api-key",
        help="Google Gemini API key (falls back to GEMINI_API_KEY env var)",
    )
    analyze.add_argument(
        "--cache",
        action="store_true",
        help="Cache per-file extraction results between runs",
    )
    analyze.add_argument(
        "--cache-dir",
        default=None,
        help="Directory for the extraction cache (default: .archguard_cache)",
    )

    export = subparsers.add_parser(
        "export-architecture",
        parents=[verbose_after_subcommand],
        help="Parse an architecture specification and export it as JSON",
    )
    export.add_argument(
        "--architecture",
        required=True,
        help="Path to PlantUML architecture specification",
    )
    export.add_argument(
        "--output",
        default="architecture.json",
        help="Output path for architecture JSON (default: architecture.json)",
    )

    return parser


def _run_analyze(args: argparse.Namespace) -> int:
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
    print(f"Violations written to {args.output}")
    if explanations:
        print(f"Generated {len(explanations.explanations)} explanations:")
        for exp in explanations.explanations:
            print(
                f"  - [{exp.confidence}] {exp.source_class} -> {exp.target_class}: "
                f"{exp.explanation}"
            )
    elif args.explain:
        print("Explanations were requested but unavailable (see log for details).")

    return EXIT_VIOLATIONS if violations else EXIT_OK


def _run_export_architecture(args: argparse.Namespace) -> int:
    referee = ArchGuard()
    referee.load_architecture(args.architecture)
    referee.export_architecture(args.output)
    print(f"Architecture written to {args.output}")
    return EXIT_OK


def _log_level_for(verbosity: int) -> int:
    """Map the -v count to a log level: quiet by default, -v progress, -vv debug."""
    if verbosity >= 2:
        return logging.DEBUG
    if verbosity == 1:
        return logging.INFO
    return logging.WARNING


def main(argv: Optional[List[str]] = None) -> int:
    """Entry point for the `archguard` command.

    Args:
        argv: Arguments to parse; defaults to sys.argv[1:]

    Returns:
        Process exit code (see module docstring)
    """
    args = _build_parser().parse_args(argv)
    set_log_level(_log_level_for(args.verbose))

    handlers = {
        "analyze": _run_analyze,
        "export-architecture": _run_export_architecture,
    }

    try:
        return handlers[args.command](args)
    except (FileNotFoundError, SyntaxError, ArchGuardError) as e:
        print(f"archguard: error: {e}", file=sys.stderr)
        return EXIT_ERROR


if __name__ == "__main__":
    sys.exit(main())
