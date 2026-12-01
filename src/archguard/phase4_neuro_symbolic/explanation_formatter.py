"""Explanation formatter for Phase 4: Neuro-Symbolic Handoff."""

import json
from typing import List

from archguard.common.logger import get_logger
from archguard.phase3_logic_engine.models import Violation
from archguard.phase4_neuro_symbolic.models import CodeFix, Explanation, LLMResponse

logger = get_logger(__name__)


class ExplanationFormatter:
    """Formats LLM responses into structured explanations."""

    @staticmethod
    def format_response(llm_response: str, violations: List[Violation]) -> LLMResponse:
        """Parse a batched JSON response into Explanation/CodeFix objects.

        A malformed or unmatched item is skipped with a warning rather than
        raising - one bad entry in a batch of otherwise-valid explanations
        shouldn't discard the rest of the response.

        Args:
            llm_response: Raw JSON text from Gemini, expected to match
                PromptGenerator.RESPONSE_SCHEMA (an array of {index,
                explanation, suggested_fix} objects)
            violations: The violations this response corresponds to, in the
                same order given to PromptGenerator.generate_prompt - each
                item's "index" is looked up against this list.

        Returns:
            LLMResponse with whatever explanations/fixes could be parsed.
            Empty (not raised) if the response can't be parsed at all.
        """
        result = LLMResponse()

        try:
            items = json.loads(llm_response)
        except (json.JSONDecodeError, TypeError) as e:
            logger.warning(f"Could not parse Gemini response as JSON: {e}")
            return result

        if not isinstance(items, list):
            logger.warning("Gemini response was valid JSON but not a list of items; ignoring")
            return result

        for item in items:
            explanation = ExplanationFormatter._parse_item(item, violations)
            if explanation is None:
                continue
            result.explanations.append(explanation)

            suggested_fix = item.get("suggested_fix")
            if suggested_fix:
                violation = violations[item["index"]]
                result.code_fixes.append(CodeFix(
                    violation_id=(
                        f"{violation.type}:{violation.source_class}->{violation.target_class}"
                    ),
                    # No source snippet is available to build a real before/
                    # after diff from - Violation doesn't carry one today -
                    # so the suggestion is textual guidance, not a code patch.
                    original_code="",
                    suggested_code="",
                    explanation=suggested_fix,
                    priority=1 if violation.severity in ("critical", "high") else 2,
                ))

        logger.debug(
            f"Parsed {len(result.explanations)} explanations, "
            f"{len(result.code_fixes)} fix suggestions from response"
        )
        return result

    @staticmethod
    def _parse_item(item, violations: List[Violation]):
        """Validate one response item and build its Explanation, or None if
        the item can't be matched to a violation."""
        if not isinstance(item, dict):
            logger.warning(f"Skipping non-object item in Gemini response: {item!r}")
            return None

        index = item.get("index")
        if not isinstance(index, int) or not (0 <= index < len(violations)):
            logger.warning(f"Skipping item with unmatched index: {item!r}")
            return None

        explanation_text = item.get("explanation")
        if not explanation_text:
            logger.warning(f"Skipping item with no explanation text: {item!r}")
            return None

        violation = violations[index]
        return Explanation(
            violation_type=violation.type,
            source_class=violation.source_class,
            target_class=violation.target_class,
            explanation=explanation_text,
            severity=violation.severity,
            confidence=violation.confidence,
        )
