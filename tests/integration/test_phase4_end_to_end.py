"""End-to-end integration test for Phase 4: Neuro-Symbolic Handoff.

Confirms the full Phase 3 -> Phase 4 handoff: real Violation objects, as
ConstraintChecker actually produces them, flow through PromptGenerator ->
GeminiClient -> ExplanationFormatter correctly. The Gemini API call itself
is mocked - this test is about the handoff wiring, not the live API.
"""

import json
from unittest.mock import MagicMock

from archguard.phase1_symbolic_brain.models import ArchitectureClass, ArchitectureEdge, ArchitectureGraph
from archguard.phase2_code_abstraction.models import ClassDefinition, ImplementationGraph, MethodCall
from archguard.phase3_logic_engine.constraint_checker import ConstraintChecker
from archguard.phase4_neuro_symbolic.gemini_client import GeminiClient


class TestPhase4EndToEnd:
    """End-to-end test for the Phase 3 -> Phase 4 handoff."""

    def test_real_violations_flow_through_to_explanations(self, monkeypatch):
        # Phase 1: architecture allows View -> Service -> Repository, not View -> Repository
        arch_graph = ArchitectureGraph()
        arch_graph.add_class(ArchitectureClass("View", "ui"))
        arch_graph.add_class(ArchitectureClass("Service", "service"))
        arch_graph.add_class(ArchitectureClass("Repository", "data"))
        arch_graph.add_edge(ArchitectureEdge("View", "Service", "calls"))
        arch_graph.add_edge(ArchitectureEdge("Service", "Repository", "calls"))

        # Phase 2: code has a layer-bypass violation
        code_graph = ImplementationGraph()
        code_graph.add_class(ClassDefinition("View", "view.py", 1))
        code_graph.add_class(ClassDefinition("Repository", "repo.py", 5))
        code_graph.add_call(MethodCall(
            source_class="View",
            target_class="Repository",
            source_method="render",
            target_method="find_all",
            resolution_method="type_annotated",
        ))

        # Phase 3: detect the violation
        checker = ConstraintChecker(arch_graph, code_graph)
        violations = list(checker.find_violations())
        assert len(violations) == 1

        # Phase 4: explain it, with the Gemini call itself mocked
        monkeypatch.setenv("GEMINI_API_KEY", "test-key")
        client = GeminiClient()
        client.client.models.generate_content = MagicMock(
            return_value=MagicMock(text=json.dumps([{
                "index": 0,
                "explanation": "View skips the Service layer and calls Repository directly.",
                "suggested_fix": "Route the call through Service instead.",
            }]))
        )

        result = client.explain_violations(violations)

        assert len(result.explanations) == 1
        explanation = result.explanations[0]
        assert explanation.source_class == "View"
        assert explanation.target_class == "Repository"
        assert explanation.confidence == "high"  # type_annotated -> high confidence
        assert "Service" in explanation.explanation

        assert len(result.code_fixes) == 1
        assert "Service" in result.code_fixes[0].explanation
