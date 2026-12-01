"""Unit tests for Phase 3 constraint checker."""

import pytest

from archguard.phase1_symbolic_brain.models import (
    ArchitectureEdge,
    ArchitectureClass,
    ArchitectureEdge,
    ArchitectureGraph,
)
from archguard.phase2_code_abstraction.models import (
    MethodCall,
    ImplementationGraph,
    ClassDefinition,
)
from archguard.phase3_logic_engine.constraint_checker import ConstraintChecker
from archguard.phase3_logic_engine.models import Violation


class TestConstraintChecker:
    """Tests for ConstraintChecker."""

    def test_checker_initialization(self):
        """Test initializing constraint checker."""
        arch_graph = ArchitectureGraph()
        code_graph = ImplementationGraph()

        checker = ConstraintChecker(arch_graph, code_graph)

        assert checker.architecture_graph == arch_graph
        assert checker.code_graph == code_graph

    def test_find_violations_empty_graphs(self):
        """Test finding violations in empty graphs."""
        arch_graph = ArchitectureGraph()
        code_graph = ImplementationGraph()

        checker = ConstraintChecker(arch_graph, code_graph)
        violations = checker.find_violations()

        assert len(violations) == 0

    def test_find_direct_violation(self):
        """Test detecting a direct violation."""
        # Create architecture: A can call B
        arch_graph = ArchitectureGraph()
        arch_graph.add_class(ArchitectureClass("A", "layer1"))
        arch_graph.add_class(ArchitectureClass("B", "layer2"))
        edge = ArchitectureEdge("A", "B", "calls")
        arch_graph.add_edge(edge)

        # Create code that violates: A calls C directly (not allowed)
        code_graph = ImplementationGraph()
        code_graph.add_class(ClassDefinition("A", "file.py", 1))
        code_graph.add_class(ClassDefinition("B", "file.py", 10))
        code_graph.add_class(ClassDefinition("C", "file.py", 20))

        call = MethodCall(
            source_class="A",
            target_class="C",
            source_method="method1",
            target_method="method2"
        )
        code_graph.add_call(call)

        checker = ConstraintChecker(arch_graph, code_graph)
        violations = checker.find_violations()

        # Should detect violation: A calling C when architecture doesn't allow it
        assert len(violations) > 0
        assert any(v.type == "DIRECT_VIOLATION" for v in violations)

    def test_allowed_call_not_flagged(self):
        """Test that allowed calls are not flagged."""
        # Create architecture: A can call B
        arch_graph = ArchitectureGraph()
        arch_graph.add_class(ArchitectureClass("A", "layer1"))
        arch_graph.add_class(ArchitectureClass("B", "layer2"))
        edge = ArchitectureEdge("A", "B", "calls")
        arch_graph.add_edge(edge)

        # Create code that follows architecture
        code_graph = ImplementationGraph()
        code_graph.add_class(ClassDefinition("A", "file.py", 1))
        code_graph.add_class(ClassDefinition("B", "file.py", 10))

        call = MethodCall(
            source_class="A",
            target_class="B",
            source_method="method1",
            target_method="method2"
        )
        code_graph.add_call(call)

        checker = ConstraintChecker(arch_graph, code_graph)
        violations = checker.find_violations()

        # No violations since the call is allowed
        assert len(violations) == 0

    def test_is_call_allowed_direct_edge(self):
        """Test checking if a call is allowed (direct edge)."""
        arch_graph = ArchitectureGraph()
        arch_graph.add_class(ArchitectureClass("A", "layer1"))
        arch_graph.add_class(ArchitectureClass("B", "layer2"))
        arch_graph.add_edge(ArchitectureEdge("A", "B", "calls"))

        code_graph = ImplementationGraph()
        checker = ConstraintChecker(arch_graph, code_graph)

        # Direct edge should be allowed
        assert checker._is_call_allowed("A", "B") is True

    def test_is_call_allowed_no_edge(self):
        """Test checking if a call is allowed (no edge)."""
        arch_graph = ArchitectureGraph()
        arch_graph.add_class(ArchitectureClass("A", "layer1"))
        arch_graph.add_class(ArchitectureClass("B", "layer2"))

        code_graph = ImplementationGraph()
        checker = ConstraintChecker(arch_graph, code_graph)

        # No edge should not be allowed
        assert checker._is_call_allowed("A", "B") is False

    def test_is_call_allowed_transitive_path(self):
        """Test that a transitive architecture path does NOT make a direct call allowed.

        Arch has A→B→C but no direct A→C edge. A calling C directly is a layer
        bypass and must be flagged, not silently approved via has_path.
        """
        arch_graph = ArchitectureGraph()
        arch_graph.add_class(ArchitectureClass("A", "layer1"))
        arch_graph.add_class(ArchitectureClass("B", "layer2"))
        arch_graph.add_class(ArchitectureClass("C", "layer3"))
        arch_graph.add_edge(ArchitectureEdge("A", "B", "calls"))
        arch_graph.add_edge(ArchitectureEdge("B", "C", "calls"))

        code_graph = ImplementationGraph()
        checker = ConstraintChecker(arch_graph, code_graph)

        # Only a direct arch edge constitutes permission — transitive path does not
        assert checker._is_call_allowed("A", "C") is False

    def test_layer_bypass_is_direct_violation(self):
        """Test that a layer-bypass call is detected as a DIRECT_VIOLATION.

        Architecture: View → Service → Repository (no View→Repository edge).
        Code: View calls Repository directly.
        Expected: DIRECT_VIOLATION reported for (View, Repository).
        """
        arch_graph = ArchitectureGraph()
        arch_graph.add_class(ArchitectureClass("View", "ui"))
        arch_graph.add_class(ArchitectureClass("Service", "service"))
        arch_graph.add_class(ArchitectureClass("Repository", "data"))
        arch_graph.add_edge(ArchitectureEdge("View", "Service", "calls"))
        arch_graph.add_edge(ArchitectureEdge("Service", "Repository", "calls"))

        code_graph = ImplementationGraph()
        code_graph.add_class(ClassDefinition("View", "view.py", 1))
        code_graph.add_class(ClassDefinition("Repository", "repo.py", 5))
        code_graph.add_call(MethodCall(
            source_class="View",
            target_class="Repository",
            source_method="render",
            target_method="find_all",
        ))

        checker = ConstraintChecker(arch_graph, code_graph)
        violations = checker.find_violations()

        assert len(violations) == 1
        v = list(violations)[0]
        assert v.type == "DIRECT_VIOLATION"
        assert v.source_class == "View"
        assert v.target_class == "Repository"

    def test_find_circular_violations_detected(self):
        """Test that a circular dependency in code is detected."""
        arch_graph = ArchitectureGraph()
        arch_graph.add_class(ArchitectureClass("A", "layer1"))
        arch_graph.add_class(ArchitectureClass("B", "layer2"))

        code_graph = ImplementationGraph()
        code_graph.add_class(ClassDefinition("A", "a.py", 1))
        code_graph.add_class(ClassDefinition("B", "b.py", 1))
        # A → B → A forms a cycle
        code_graph.add_call(MethodCall(source_class="A", target_class="B", source_method="m1", target_method="m2"))
        code_graph.add_call(MethodCall(source_class="B", target_class="A", source_method="m2", target_method="m1"))

        checker = ConstraintChecker(arch_graph, code_graph)
        violations = checker.find_circular_violations()

        assert len(violations) > 0
        assert all(v.type == "CIRCULAR_DEPENDENCY" for v in violations)
        assert all(v.severity == "critical" for v in violations)

    def test_find_circular_violations_none(self):
        """Test that an acyclic code graph produces no circular violations."""
        arch_graph = ArchitectureGraph()
        code_graph = ImplementationGraph()
        code_graph.add_class(ClassDefinition("A", "a.py", 1))
        code_graph.add_class(ClassDefinition("B", "b.py", 1))
        code_graph.add_call(MethodCall(source_class="A", target_class="B", source_method="m1", target_method="m2"))

        checker = ConstraintChecker(arch_graph, code_graph)
        violations = checker.find_circular_violations()

        assert len(violations) == 0

    def test_find_transitive_violations(self):
        """Test detecting transitive violations."""
        # Architecture: A → B, B cannot call C
        arch_graph = ArchitectureGraph()
        arch_graph.add_class(ArchitectureClass("A", "layer1"))
        arch_graph.add_class(ArchitectureClass("B", "layer2"))
        arch_graph.add_class(ArchitectureClass("C", "layer3"))
        arch_graph.add_edge(ArchitectureEdge("A", "B", "calls"))

        # Code: A → B → C (violates architecture)
        code_graph = ImplementationGraph()
        code_graph.add_class(ClassDefinition("A", "file.py", 1))
        code_graph.add_class(ClassDefinition("B", "file.py", 10))
        code_graph.add_class(ClassDefinition("C", "file.py", 20))

        call1 = MethodCall(
            source_class="A",
            target_class="B",
            source_method="m1",
            target_method="m2"
        )
        call2 = MethodCall(
            source_class="B",
            target_class="C",
            source_method="m2",
            target_method="m3"
        )
        code_graph.add_call(call1)
        code_graph.add_call(call2)

        checker = ConstraintChecker(arch_graph, code_graph)
        violations = checker.find_transitive_violations()

        # Should detect that A transitively reaches C (not allowed)
        assert len(violations) > 0

    def test_violation_includes_metadata(self):
        """Test that violations include proper metadata."""
        arch_graph = ArchitectureGraph()
        code_graph = ImplementationGraph()
        code_graph.add_class(ClassDefinition("A", "test.py", 1))
        code_graph.add_class(ClassDefinition("B", "test.py", 10))

        call = MethodCall(
            source_class="A",
            target_class="B",
            source_method="method1",
            target_method="method2",
            line_number=42
        )
        code_graph.add_call(call)

        checker = ConstraintChecker(arch_graph, code_graph)
        violations = checker.find_violations()

        # Verify violation has metadata
        if violations:
            v = list(violations)[0]
            assert v.source_class == "A"
            assert v.target_class == "B"
            assert v.type in ["DIRECT_VIOLATION", "TRANSITIVE_VIOLATION"]

    def test_multiple_violations_detected(self):
        """Test detecting multiple violations."""
        arch_graph = ArchitectureGraph()
        arch_graph.add_class(ArchitectureClass("A", "layer1"))
        arch_graph.add_class(ArchitectureClass("B", "layer2"))
        # No edges - no calls allowed

        code_graph = ImplementationGraph()
        code_graph.add_class(ClassDefinition("A", "file.py", 1))
        code_graph.add_class(ClassDefinition("B", "file.py", 10))
        code_graph.add_class(ClassDefinition("C", "file.py", 20))

        # Add multiple violating calls
        code_graph.add_call(MethodCall(source_class="A", source_method="m1", target_class="B", target_method="m2"))
        code_graph.add_call(MethodCall(source_class="A", source_method="m1", target_class="C", target_method="m3"))
        code_graph.add_call(MethodCall(source_class="B", source_method="m2", target_class="C", target_method="m3"))

        checker = ConstraintChecker(arch_graph, code_graph)
        violations = checker.find_violations()

        # Should detect all three violations
        assert len(violations) == 3

    def test_unresolved_call_not_flagged_as_violation(self):
        """A call whose target is only a guess (resolution_method="unresolved")
        must not be asserted as a violation - that would be reporting a guess
        as a fact."""
        arch_graph = ArchitectureGraph()
        arch_graph.add_class(ArchitectureClass("A", "layer1"))
        arch_graph.add_class(ArchitectureClass("B", "layer2"))
        # No edge - if this were trusted, it would be flagged as a violation

        code_graph = ImplementationGraph()
        code_graph.add_class(ClassDefinition("A", "file.py", 1))
        code_graph.add_call(MethodCall(
            source_class="A",
            target_class="B",
            source_method="m1",
            target_method="m2",
            resolution_method="unresolved",
        ))

        checker = ConstraintChecker(arch_graph, code_graph)
        violations = checker.find_violations()

        assert len(violations) == 0

    def test_violation_carries_resolution_method_from_call(self):
        """Violations should surface how confident the underlying call was."""
        arch_graph = ArchitectureGraph()
        arch_graph.add_class(ArchitectureClass("A", "layer1"))
        arch_graph.add_class(ArchitectureClass("B", "layer2"))

        code_graph = ImplementationGraph()
        code_graph.add_class(ClassDefinition("A", "file.py", 1))
        code_graph.add_class(ClassDefinition("B", "file.py", 10))
        code_graph.add_call(MethodCall(
            source_class="A",
            target_class="B",
            source_method="m1",
            target_method="m2",
            resolution_method="fuzzy_match",
        ))

        checker = ConstraintChecker(arch_graph, code_graph)
        violations = checker.find_violations()

        assert len(violations) == 1
        v = list(violations)[0]
        assert v.resolution_method == "fuzzy_match"
        assert v.confidence == "low"

    def test_transitive_violation_not_flagged_when_compliant_path_exists(self):
        """If a target is reachable via a fully architecture-compliant path,
        it must not be flagged as a transitive violation - even if a
        separate, non-compliant path to the same target also exists in code.

        Architecture permits A→B→C. Code has BOTH the compliant A→B→C route
        AND a second route A→X→C where neither hop is architecture-permitted.
        Edges are added so that X's route would be discovered first by a
        naive shortest-path check, to specifically catch the old
        shortest-path-only behavior this replaces.
        """
        arch_graph = ArchitectureGraph()
        arch_graph.add_class(ArchitectureClass("A", "layer1"))
        arch_graph.add_class(ArchitectureClass("B", "layer2"))
        arch_graph.add_class(ArchitectureClass("C", "layer3"))
        arch_graph.add_edge(ArchitectureEdge("A", "B", "calls"))
        arch_graph.add_edge(ArchitectureEdge("B", "C", "calls"))

        code_graph = ImplementationGraph()
        for name in ("A", "B", "C", "X"):
            code_graph.add_class(ClassDefinition(name, "file.py", 1))

        # Non-compliant route added first, so a naive shortest-path search
        # would discover it before the compliant route.
        code_graph.add_call(MethodCall(source_class="A", target_class="X", source_method="m1", target_method="m2"))
        code_graph.add_call(MethodCall(source_class="X", target_class="C", source_method="m2", target_method="m3"))
        # Fully compliant route.
        code_graph.add_call(MethodCall(source_class="A", target_class="B", source_method="m1", target_method="m2"))
        code_graph.add_call(MethodCall(source_class="B", target_class="C", source_method="m2", target_method="m3"))

        checker = ConstraintChecker(arch_graph, code_graph)
        violations = checker.find_transitive_violations()

        assert not any(v.source_class == "A" and v.target_class == "C" for v in violations)

    def test_transitive_violation_flagged_when_no_compliant_path_exists(self):
        """Sanity check the other direction: no compliant path at all should
        still be flagged, same as before."""
        arch_graph = ArchitectureGraph()
        arch_graph.add_class(ArchitectureClass("A", "layer1"))
        arch_graph.add_class(ArchitectureClass("B", "layer2"))
        arch_graph.add_class(ArchitectureClass("C", "layer3"))
        arch_graph.add_edge(ArchitectureEdge("A", "B", "calls"))
        # No B -> C edge in architecture at all.

        code_graph = ImplementationGraph()
        for name in ("A", "B", "C"):
            code_graph.add_class(ClassDefinition(name, "file.py", 1))
        code_graph.add_call(MethodCall(source_class="A", target_class="B", source_method="m1", target_method="m2"))
        code_graph.add_call(MethodCall(source_class="B", target_class="C", source_method="m2", target_method="m3"))

        checker = ConstraintChecker(arch_graph, code_graph)
        violations = checker.find_transitive_violations()

        assert any(v.source_class == "A" and v.target_class == "C" for v in violations)

    def test_find_circular_violations_bounded_for_dense_cluster(self):
        """A densely-connected cluster must not cause unbounded cycle
        enumeration. The cluster is still reported as circular (via SCC
        detection, which is always cheap) even when detailed per-cycle
        enumeration is capped."""
        arch_graph = ArchitectureGraph()
        code_graph = ImplementationGraph()

        classes = [f"C{i}" for i in range(6)]
        for name in classes:
            code_graph.add_class(ClassDefinition(name, "dense.py", 1))

        # Fully connect all pairs in both directions: a strongly-connected
        # cluster with far more than MAX_CYCLES_PER_COMPONENT simple cycles.
        for source in classes:
            for target in classes:
                if source != target:
                    code_graph.add_call(MethodCall(
                        source_class=source, target_class=target,
                        source_method="m", target_method="m",
                    ))

        checker = ConstraintChecker(arch_graph, code_graph)
        violations = checker.find_circular_violations()

        # Over the cap: one cluster-level violation naming every member,
        # never an arbitrary (run-dependent) sample of individual cycles.
        assert len(violations) == 1
        (violation,) = violations
        assert "cluster" in violation.description
        assert violation.violation_path == tuple(classes)


class TestIntraClassCalls:
    """A class calling its own methods is internal behavior, not a
    dependency between classes - it must never be reported."""

    def _graph_with_self_call(self):
        arch_graph = ArchitectureGraph()
        arch_graph.add_class(ArchitectureClass("Repo", "data"))

        code_graph = ImplementationGraph()
        code_graph.add_class(ClassDefinition("Repo", "repo.py", 1))
        code_graph.add_call(MethodCall(
            source_class="Repo", target_class="Repo",
            source_method="find", target_method="get",
            resolution_method="direct_self",
        ))
        return arch_graph, code_graph

    def test_self_call_is_not_a_direct_violation(self):
        arch_graph, code_graph = self._graph_with_self_call()

        assert ConstraintChecker(arch_graph, code_graph).find_violations() == set()

    def test_self_call_is_not_a_circular_dependency(self):
        """Regression: a single class calling itself used to be reported as a
        critical CIRCULAR_DEPENDENCY."""
        arch_graph, code_graph = self._graph_with_self_call()

        assert ConstraintChecker(arch_graph, code_graph).find_circular_violations() == set()

    def test_self_call_from_real_code_produces_no_violations(self):
        """End to end through extraction: the exact case that produced a
        DIRECT_VIOLATION and a CIRCULAR_DEPENDENCY before the fix."""
        from archguard.phase2_code_abstraction.code_graph_builder import CodeGraphBuilder
        from archguard.phase2_code_abstraction.extractors.python_extractor import PythonExtractor
        from archguard.phase3_logic_engine.violation_detector import ViolationDetector

        code = (
            "class Repo:\n"
            "    def get(self, k):\n"
            "        return k\n"
            "    def find(self, k):\n"
            "        return self.get(k)\n"
        )
        arch_graph = ArchitectureGraph()
        arch_graph.add_class(ArchitectureClass("Repo", "data"))
        code_graph = CodeGraphBuilder.build_from_extracted(
            PythonExtractor().extract_from_string(code)
        )

        assert ViolationDetector.detect(arch_graph, code_graph) == set()

    def test_real_two_class_cycle_still_detected(self):
        """The fix must not hide genuine cycles between different classes."""
        arch_graph = ArchitectureGraph()
        code_graph = ImplementationGraph()
        code_graph.add_class(ClassDefinition("A", "a.py", 1))
        code_graph.add_class(ClassDefinition("B", "b.py", 1))
        code_graph.add_call(MethodCall(source_class="A", target_class="B", source_method="m", target_method="n"))
        code_graph.add_call(MethodCall(source_class="B", target_class="A", source_method="n", target_method="m"))

        violations = ConstraintChecker(arch_graph, code_graph).find_circular_violations()

        assert any(v.type == "CIRCULAR_DEPENDENCY" for v in violations)


class TestCallsToDeclaredParent:
    """A subclass may call its declared parent (e.g. super().__init__()),
    but only when the architecture actually declares that inheritance."""

    CODE = (
        "class BaseRepository:\n"
        "    def __init__(self):\n"
        "        self._rows = {}\n"
        "\n"
        "class BookRepository(BaseRepository):\n"
        "    def __init__(self):\n"
        "        super().__init__()\n"
    )

    def _detect(self, arch_graph):
        from archguard.phase2_code_abstraction.code_graph_builder import CodeGraphBuilder
        from archguard.phase2_code_abstraction.extractors.python_extractor import PythonExtractor
        from archguard.phase3_logic_engine.violation_detector import ViolationDetector

        code_graph = CodeGraphBuilder.build_from_extracted(
            PythonExtractor().extract_from_string(self.CODE)
        )
        return ViolationDetector.detect(arch_graph, code_graph)

    def _arch(self, with_inheritance):
        arch_graph = ArchitectureGraph()
        arch_graph.add_class(ArchitectureClass("BaseRepository", "data"))
        arch_graph.add_class(ArchitectureClass("BookRepository", "data"))
        if with_inheritance:
            arch_graph.add_edge(
                ArchitectureEdge("BookRepository", "BaseRepository", edge_type="inheritance")
            )
        return arch_graph

    def test_super_call_allowed_when_inheritance_declared(self):
        """Regression: this used to be reported as a DIRECT_VIOLATION."""
        assert self._detect(self._arch(with_inheritance=True)) == set()

    def test_super_call_flagged_when_inheritance_not_declared(self):
        """Code inheriting from a class the architecture doesn't say it
        should is still drift, and must still be reported."""
        violations = self._detect(self._arch(with_inheritance=False))

        assert any(
            v.source_class == "BookRepository" and v.target_class == "BaseRepository"
            for v in violations
        )


class TestCycleReportingIsDeterministic:
    """The same cycle must always be reported the same way, or identical code
    produces different reports (and a baseline would see a known cycle as new)."""

    def test_cycle_starts_at_alphabetically_first_class(self):
        arch_graph = ArchitectureGraph()
        code_graph = ImplementationGraph()
        for name in ("Zeta", "Alpha"):
            code_graph.add_class(ClassDefinition(name, "f.py", 1))
        # Insert the edge starting from Zeta first
        code_graph.add_call(MethodCall(source_class="Zeta", target_class="Alpha", source_method="m", target_method="n"))
        code_graph.add_call(MethodCall(source_class="Alpha", target_class="Zeta", source_method="n", target_method="m"))

        (violation,) = ConstraintChecker(arch_graph, code_graph).find_circular_violations()

        assert violation.violation_path == ("Alpha", "Zeta", "Alpha")

    def test_same_report_across_hash_seeds(self):
        """Set iteration order changes with PYTHONHASHSEED, which used to
        change which rotation of a cycle was reported - and, past the cap,
        which cycles were listed at all. Compare fresh processes."""
        import os
        import subprocess
        import sys
        from pathlib import Path

        script = (
            "import logging\n"
            "from archguard.common.logger import set_log_level\n"
            "set_log_level(logging.ERROR)\n"
            "from archguard.phase1_symbolic_brain.models import ArchitectureGraph\n"
            "from archguard.phase2_code_abstraction.models import ClassDefinition, ImplementationGraph, MethodCall\n"
            "from archguard.phase3_logic_engine.constraint_checker import ConstraintChecker\n"
            "g = ImplementationGraph()\n"
            "names = [f'C{i}' for i in range(6)]\n"
            "for n in names: g.add_class(ClassDefinition(n, 'f.py', 1))\n"
            "for s in names:\n"
            "    for t in names:\n"
            "        if s != t: g.add_call(MethodCall(source_class=s, target_class=t, source_method='m', target_method='m'))\n"
            "v = ConstraintChecker(ArchitectureGraph(), g).find_circular_violations()\n"
            "print(sorted(x.violation_path for x in v))\n"
        )
        src = str(Path(__file__).resolve().parents[3] / "src")
        outputs = {
            subprocess.run(
                [sys.executable, "-c", script],
                capture_output=True, text=True, check=True,
                env={**os.environ, "PYTHONHASHSEED": seed, "PYTHONPATH": src},
            ).stdout
            for seed in ("0", "1", "2", "3")
        }

        assert len(outputs) == 1
