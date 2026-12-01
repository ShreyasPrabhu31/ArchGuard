"""Unit tests for ExplanationFormatter."""

import json

import pytest

from archguard.phase3_logic_engine.models import Violation
from archguard.phase4_neuro_symbolic.explanation_formatter import ExplanationFormatter


class TestExplanationFormatter:
    """Tests for ExplanationFormatter.format_response."""

    def test_parses_well_formed_response(self):
        violations = [
            Violation(type="DIRECT_VIOLATION", source_class="View", target_class="Repository")
        ]
        raw_response = json.dumps([
            {"index": 0, "explanation": "View bypasses the service layer.", "suggested_fix": "Route through UserService instead."}
        ])

        result = ExplanationFormatter.format_response(raw_response, violations)

        assert len(result.explanations) == 1
        explanation = result.explanations[0]
        assert explanation.source_class == "View"
        assert explanation.target_class == "Repository"
        assert explanation.explanation == "View bypasses the service layer."

        assert len(result.code_fixes) == 1
        assert result.code_fixes[0].explanation == "Route through UserService instead."

    def test_explanation_carries_violation_confidence(self):
        violations = [
            Violation(
                type="DIRECT_VIOLATION",
                source_class="A",
                target_class="B",
                resolution_method="fuzzy_match",
            )
        ]
        raw_response = json.dumps([{"index": 0, "explanation": "...", "suggested_fix": "..."}])

        result = ExplanationFormatter.format_response(raw_response, violations)

        assert result.explanations[0].confidence == "low"

    def test_parses_multiple_items_in_batch(self):
        violations = [
            Violation(type="DIRECT_VIOLATION", source_class="A", target_class="B"),
            Violation(type="DIRECT_VIOLATION", source_class="C", target_class="D"),
        ]
        raw_response = json.dumps([
            {"index": 0, "explanation": "exp0", "suggested_fix": "fix0"},
            {"index": 1, "explanation": "exp1", "suggested_fix": "fix1"},
        ])

        result = ExplanationFormatter.format_response(raw_response, violations)

        assert len(result.explanations) == 2
        assert {e.source_class for e in result.explanations} == {"A", "C"}

    def test_invalid_json_returns_empty_result_not_raises(self):
        violations = [Violation(type="DIRECT_VIOLATION", source_class="A", target_class="B")]

        result = ExplanationFormatter.format_response("not valid json {{{", violations)

        assert result.explanations == []
        assert result.code_fixes == []

    def test_non_list_json_returns_empty_result(self):
        violations = [Violation(type="DIRECT_VIOLATION", source_class="A", target_class="B")]

        result = ExplanationFormatter.format_response(json.dumps({"not": "a list"}), violations)

        assert result.explanations == []

    def test_out_of_range_index_is_skipped_not_raised(self):
        violations = [Violation(type="DIRECT_VIOLATION", source_class="A", target_class="B")]
        raw_response = json.dumps([
            {"index": 5, "explanation": "exp", "suggested_fix": "fix"},  # only index 0 exists
        ])

        result = ExplanationFormatter.format_response(raw_response, violations)

        assert result.explanations == []

    def test_missing_explanation_is_skipped(self):
        violations = [Violation(type="DIRECT_VIOLATION", source_class="A", target_class="B")]
        raw_response = json.dumps([{"index": 0, "suggested_fix": "fix only, no explanation"}])

        result = ExplanationFormatter.format_response(raw_response, violations)

        assert result.explanations == []

    def test_one_bad_item_does_not_discard_the_rest_of_the_batch(self):
        violations = [
            Violation(type="DIRECT_VIOLATION", source_class="A", target_class="B"),
            Violation(type="DIRECT_VIOLATION", source_class="C", target_class="D"),
        ]
        raw_response = json.dumps([
            {"index": 0, "explanation": "valid", "suggested_fix": "fix"},
            {"index": 99, "explanation": "bad index"},  # malformed
            "not even an object",  # malformed
        ])

        result = ExplanationFormatter.format_response(raw_response, violations)

        assert len(result.explanations) == 1
        assert result.explanations[0].source_class == "A"

    def test_missing_suggested_fix_still_produces_explanation_without_a_fix(self):
        violations = [Violation(type="DIRECT_VIOLATION", source_class="A", target_class="B")]
        raw_response = json.dumps([{"index": 0, "explanation": "explained, no fix given"}])

        result = ExplanationFormatter.format_response(raw_response, violations)

        assert len(result.explanations) == 1
        assert result.code_fixes == []

    def test_empty_response_list(self):
        violations = [Violation(type="DIRECT_VIOLATION", source_class="A", target_class="B")]

        result = ExplanationFormatter.format_response("[]", violations)

        assert result.explanations == []
        assert result.code_fixes == []
