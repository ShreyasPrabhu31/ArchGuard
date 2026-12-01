"""Unit tests for PromptGenerator."""

import pytest

from archguard.phase3_logic_engine.models import Violation
from archguard.phase4_neuro_symbolic.prompt_generator import PromptGenerator


class TestPromptGenerator:
    """Tests for PromptGenerator.generate_prompt."""

    def test_empty_violations_returns_empty_prompt(self):
        assert PromptGenerator.generate_prompt([]) == ""

    def test_prompt_includes_violation_details(self):
        violation = Violation(
            type="DIRECT_VIOLATION",
            source_class="View",
            target_class="Repository",
            severity="high",
            resolution_method="type_annotated",
        )

        prompt = PromptGenerator.generate_prompt([violation])

        assert "DIRECT_VIOLATION" in prompt
        assert "View" in prompt
        assert "Repository" in prompt
        assert "high" in prompt  # severity and confidence both render as "high"

    def test_prompt_includes_index_per_violation(self):
        violations = [
            Violation(type="DIRECT_VIOLATION", source_class="A", target_class="B"),
            Violation(type="DIRECT_VIOLATION", source_class="C", target_class="D"),
        ]

        prompt = PromptGenerator.generate_prompt(violations)

        assert "Violation 0:" in prompt
        assert "Violation 1:" in prompt

    def test_prompt_includes_confidence_explanation(self):
        """The model needs to know confidence isn't uniform - low-confidence
        violations shouldn't be explained as if they were certain fact."""
        violation = Violation(
            type="DIRECT_VIOLATION",
            source_class="A",
            target_class="B",
            resolution_method="fuzzy_match",
        )

        prompt = PromptGenerator.generate_prompt([violation])

        assert "confidence" in prompt.lower()
        assert "low" in prompt.lower()  # this violation's actual confidence

    def test_prompt_includes_architecture_context_when_given(self):
        violation = Violation(type="DIRECT_VIOLATION", source_class="A", target_class="B")

        prompt = PromptGenerator.generate_prompt(
            [violation], architecture_context="Layered MVC architecture"
        )

        assert "Layered MVC architecture" in prompt

    def test_prompt_omits_architecture_context_when_not_given(self):
        violation = Violation(type="DIRECT_VIOLATION", source_class="A", target_class="B")

        prompt = PromptGenerator.generate_prompt([violation])

        assert "Architecture context:" not in prompt

    def test_prompt_includes_violation_path_when_present(self):
        violation = Violation(
            type="TRANSITIVE_VIOLATION",
            source_class="A",
            target_class="C",
            violation_path=("A", "B", "C"),
        )

        prompt = PromptGenerator.generate_prompt([violation])

        assert "A -> B -> C" in prompt

    def test_prompt_requests_json_array_response(self):
        violation = Violation(type="DIRECT_VIOLATION", source_class="A", target_class="B")

        prompt = PromptGenerator.generate_prompt([violation])

        assert "JSON array" in prompt
        assert "index" in prompt
        assert "explanation" in prompt
        assert "suggested_fix" in prompt
