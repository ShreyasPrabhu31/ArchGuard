"""Constraint checker for Phase 3: Logic Engine."""

from collections import deque
from itertools import islice
from typing import List, Set

import networkx as nx

from archguard.common.logger import get_logger
from archguard.phase3_logic_engine.models import Violation

logger = get_logger(__name__)


class ConstraintChecker:
    """Checks code against architectural constraints."""

    # Max individual cycles listed for a single strongly-connected component.
    # Enumerating *every* simple cycle in a densely-connected cluster is
    # combinatorially explosive (the count can grow factorially with cluster
    # size). A component with more cycles than this is reported as one
    # cluster-level violation instead - SCC detection (always O(V+E)) still
    # proves it's circular.
    MAX_CYCLES_PER_COMPONENT = 50

    def __init__(self, architecture_graph, code_graph):
        """Initialize constraint checker.

        Args:
            architecture_graph: ArchitectureGraph from Phase 1
            code_graph: ImplementationGraph from Phase 2
        """
        self.architecture_graph = architecture_graph
        self.code_graph = code_graph
        logger.info("ConstraintChecker initialized")

    def find_violations(self) -> Set[Violation]:
        """Find all direct violations in the code.

        A direct violation is any implementation edge (u, v) where no direct
        edge (u, v) exists in the architecture graph.

        Returns:
            Set of Violation objects
        """
        logger.info("Checking constraints...")
        violations: Set[Violation] = set()

        code_edges = self.code_graph.calls if hasattr(self.code_graph, 'calls') else set()

        for call in code_edges:
            # Unresolved calls carry a guessed target, not an observed fact —
            # asserting a violation off of one would be asserting a guess.
            if not getattr(call, "is_resolved", True):
                continue
            # A class calling its own methods isn't a dependency between
            # classes, so the architecture has nothing to say about it.
            if call.source_class == call.target_class:
                continue

            source_class = call.source_class
            target_class = call.target_class

            if not self._is_call_allowed(source_class, target_class):
                violation = Violation(
                    type="DIRECT_VIOLATION",
                    source_class=source_class,
                    target_class=target_class,
                    violation_path=(f"{source_class} → {target_class}",),
                    line_number=getattr(call, 'line_number', 0),
                    filename=getattr(call, 'filename', ""),
                    severity="high",
                    resolution_method=getattr(call, 'resolution_method', 'explicit'),
                )
                violations.add(violation)

        logger.info(f"Found {len(violations)} direct violations")
        return violations

    def _is_call_allowed(self, source_class: str, target_class: str) -> bool:
        """Check if a direct call is permitted by the architecture.

        Only a direct edge in the architecture graph constitutes permission.
        Transitive reachability does NOT count — that is the definition of a
        layer bypass violation.

        Args:
            source_class: Calling class
            target_class: Called class

        Returns:
            True only if a direct architecture edge (source, target) exists
        """
        return self.architecture_graph.is_edge_allowed(source_class, target_class)

    def find_transitive_violations(self) -> Set[Violation]:
        """Find transitive violations — targets reachable in code only via a
        path that includes at least one architecture-forbidden hop.

        A target with *any* fully architecture-compliant path from the source
        is not a violation, even if a separate, shorter, non-compliant path
        also happens to exist — the code has a legitimate route available, so
        the mere existence of a shortcut elsewhere isn't itself the problem.
        This differs from checking only the shortest path (the previous
        approach), which could flag a class as violating even when a
        compliant route was available, or miss a violation whenever the
        shortest path happened to be clean but no longer path was.

        For each source, a single traversal computes the full descendant set
        and the subset reachable via arch-permitted edges only; the
        difference between the two is exactly the violating targets. This
        replaces one shortest_path call per (source, descendant) pair with
        one traversal per source: O(V·(V+E)) instead of O(V²·(V+E)).

        Returns:
            Set of Violation objects for transitive violations
        """
        violations: Set[Violation] = set()
        code_graph_nx = self.code_graph.to_networkx()
        arch_graph = self.architecture_graph.to_networkx()

        for source in code_graph_nx.nodes():
            descendants = nx.descendants(code_graph_nx, source)
            if not descendants:
                continue

            compliant_reachable = self._compliant_reachable(code_graph_nx, arch_graph, source)

            for target in descendants:
                if target == source:
                    continue
                # Pairs with a direct code edge are already covered by find_violations
                if code_graph_nx.has_edge(source, target):
                    continue
                if target in compliant_reachable:
                    continue  # a fully architecture-compliant route exists

                # The verdict doesn't depend on which path we show; shortest
                # just makes the cleanest example for a human to read.
                example_path = nx.shortest_path(code_graph_nx, source, target)
                violations.add(Violation(
                    type="TRANSITIVE_VIOLATION",
                    source_class=source,
                    target_class=target,
                    violation_path=tuple(example_path),
                    severity="medium",
                ))

        logger.info(f"Found {len(violations)} transitive violations")
        return violations

    def _compliant_reachable(
        self, code_graph_nx: nx.DiGraph, arch_graph: nx.DiGraph, source: str
    ) -> Set[str]:
        """Nodes reachable from source using only edges that are also
        permitted in the architecture graph — a BFS restricted to the
        intersection of both graphs' edges.
        """
        visited = {source}
        queue = deque([source])
        while queue:
            node = queue.popleft()
            for neighbor in code_graph_nx.successors(node):
                if neighbor in visited:
                    continue
                if arch_graph.has_edge(node, neighbor):
                    visited.add(neighbor)
                    queue.append(neighbor)
        visited.discard(source)
        return visited

    def find_circular_violations(self) -> Set[Violation]:
        """Find circular dependency violations in the implementation graph.

        Enumerating every simple cycle directly (nx.simple_cycles over the
        whole graph) is combinatorially explosive on a densely-connected
        subgraph — a cluster of even a few dozen mutually-calling classes can
        have far more simple cycles than is useful to report, and the count
        can blow up regardless of how large the rest of the codebase is.

        Instead: strongly-connected components are found first (O(V+E),
        always cheap) — any SCC with more than one node is definitively
        circular, no enumeration required. A component with at most
        MAX_CYCLES_PER_COMPONENT cycles has every cycle listed; a larger one
        is reported as a single cluster-level violation naming all its
        classes. Never listing a partial sample keeps the report identical
        from run to run - which cycles networkx yields first varies between
        runs, so a truncated list would too.

        Returns:
            Set of Violation objects for circular dependencies
        """
        violations: Set[Violation] = set()
        code_graph_nx = self.code_graph.to_networkx()
        limit = self.MAX_CYCLES_PER_COMPONENT

        for component in nx.strongly_connected_components(code_graph_nx):
            # A single class is never a circular dependency on its own -
            # calling its own methods is internal behavior, not a cycle.
            if len(component) < 2:
                continue

            # Pull at most one past the limit: enough to know whether the
            # component exceeds it, without enumerating the whole explosion.
            cycles = list(islice(nx.simple_cycles(code_graph_nx.subgraph(component)), limit + 1))

            if len(cycles) > limit:
                logger.warning(
                    f"Circular-dependency cluster of {len(component)} classes has "
                    f"more than {limit} cycles; reporting the cluster as a whole "
                    f"instead of listing individual cycles."
                )
                members = sorted(component)
                violations.add(Violation(
                    type="CIRCULAR_DEPENDENCY",
                    source_class=members[0],
                    target_class=members[-1],
                    violation_path=tuple(members),
                    severity="critical",
                    description=(
                        f"{len(component)} classes form a circular-dependency cluster "
                        f"with more than {limit} distinct cycles"
                    ),
                ))
                continue

            for cycle in cycles:
                cycle = self._canonical_cycle(cycle)
                violations.add(Violation(
                    type="CIRCULAR_DEPENDENCY",
                    source_class=cycle[0],
                    target_class=cycle[-1],
                    violation_path=tuple(cycle) + (cycle[0],),
                    severity="critical",
                ))

        logger.info(f"Found {len(violations)} circular violations")
        return violations

    @staticmethod
    def _canonical_cycle(cycle: List[str]) -> List[str]:
        """Rotate a cycle to start at its alphabetically first class.

        A -> B -> A and B -> A -> B are the same cycle; without this, which
        rotation got reported varied from run to run, so identical code
        produced different reports (and a baseline would see a known cycle
        as new).
        """
        start = cycle.index(min(cycle))
        return cycle[start:] + cycle[:start]
