"""End-to-end tests for examples/bookstore.

Runs the full pipeline on the example app exactly as its README shows, so the
example (and the output documented there) can't silently go stale.
"""

import json
from pathlib import Path

import pytest

from archguard.cli import EXIT_OK, EXIT_VIOLATIONS, main
from archguard.core import ArchGuard

EXAMPLE_DIR = Path(__file__).resolve().parents[2] / "examples" / "bookstore"
ARCHITECTURE = str(EXAMPLE_DIR / "architecture.puml")
COMPLIANT = str(EXAMPLE_DIR / "compliant")
DRIFTED = str(EXAMPLE_DIR / "drifted")

pytestmark = pytest.mark.e2e


def _analyze(code_path):
    referee = ArchGuard()
    referee.load_architecture(ARCHITECTURE)
    violations, _ = referee.analyze(code_path)
    return referee, violations


class TestCompliantBookstore:
    def test_has_no_violations(self):
        _, violations = _analyze(COMPLIANT)

        assert violations == set()

    def test_every_dependency_is_actually_seen(self):
        """Zero violations only means something if the dependencies were
        found - an extractor that saw nothing would also report zero."""
        referee, _ = _analyze(COMPLIANT)

        assert set(referee.code_graph.graph.edges()) == {
            ("BookController", "BookService"),
            ("OrderController", "OrderService"),
            ("OrderService", "BookService"),
            ("BookService", "BookRepository"),
            ("OrderService", "OrderRepository"),
            ("BookRepository", "BaseRepository"),   # super().__init__()
            ("OrderRepository", "BaseRepository"),  # super().__init__()
        }

    def test_cli_exits_zero(self, tmp_path):
        output = tmp_path / "violations.json"

        code = main(["analyze", "--architecture", ARCHITECTURE, "--code", COMPLIANT,
                     "--output", str(output)])

        assert code == EXIT_OK
        assert json.loads(output.read_text())["total_violations"] == 0


class TestDriftedBookstore:
    def test_reports_exactly_the_documented_violations(self):
        _, violations = _analyze(DRIFTED)

        assert {(v.type, v.source_class, v.target_class) for v in violations} == {
            # Drift 1: controller reads stock straight from the data layer
            ("DIRECT_VIOLATION", "OrderController", "BookRepository"),
            # Drift 2: the catalog service calls back into ordering...
            ("DIRECT_VIOLATION", "BookService", "OrderService"),
            # ...which already calls the catalog, so they form a cycle...
            ("CIRCULAR_DEPENDENCY", "BookService", "OrderService"),
            # ...and ordering becomes reachable from places it shouldn't be.
            ("TRANSITIVE_VIOLATION", "BookController", "OrderService"),
            ("TRANSITIVE_VIOLATION", "BookController", "OrderRepository"),
            ("TRANSITIVE_VIOLATION", "BookService", "OrderRepository"),
        }

    def test_direct_violation_confidence(self):
        """The annotated shortcut is high confidence; the unannotated
        order_service dependency is inferred, so medium."""
        _, violations = _analyze(DRIFTED)
        confidence = {
            (v.source_class, v.target_class): v.confidence
            for v in violations
            if v.type == "DIRECT_VIOLATION"
        }

        assert confidence == {
            ("OrderController", "BookRepository"): "high",
            ("BookService", "OrderService"): "medium",
        }

    def test_cli_exits_one(self, tmp_path):
        output = tmp_path / "violations.json"

        code = main(["analyze", "--architecture", ARCHITECTURE, "--code", DRIFTED,
                     "--output", str(output)])

        assert code == EXIT_VIOLATIONS
        assert json.loads(output.read_text())["total_violations"] == 6
