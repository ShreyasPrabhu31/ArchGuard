"""Prompt generator for Phase 4: Neuro-Symbolic Handoff."""

from typing import Dict, List

from archguard.common.logger import get_logger
from archguard.phase3_logic_engine.models import Violation

logger = get_logger(__name__)


# JSON schema the model is constrained to (via GenerateContentConfig.response_schema
# in GeminiClient), not just asked for in prose - see google-genai's structured
# output support. "index" is how ExplanationFormatter matches each item back to
# the Violation it explains, since the batch order isn't otherwise guaranteed.
RESPONSE_SCHEMA: Dict = {
    "type": "array",
    "items": {
        "type": "object",
        "properties": {
            "index": {
                "type": "integer",
                "description": "The violation number this explanation corresponds to",
            },
            "explanation": {
                "type": "string",
                "description": "Why this call violates the intended architecture",
            },
            "suggested_fix": {
                "type": "string",
                "description": "A concrete suggestion for resolving the violation",
            },
        },
        "required": ["index", "explanation", "suggested_fix"],
    },
}


class PromptGenerator:
    """Generates LLM prompts from violation traces."""

    @staticmethod
    def generate_prompt(violations: List[Violation], architecture_context: str = "") -> str:
        """Generate a single prompt covering a batch of violations.

        Args:
            violations: Violations to explain (typically one batch, not the
                full violation set - see GeminiClient.explain_violations)
            architecture_context: Optional free-text description of the
                intended architecture, for extra context

        Returns:
            Prompt string for the Gemini API. Empty string if given no
            violations - there's nothing to ask about.
        """
        if not violations:
            logger.debug("No violations to prompt for")
            return ""

        lines = [
            "You are reviewing architectural violations detected by ArchGuard, "
            "a static analysis tool, in a Python codebase.",
            "",
            "For each violation below, briefly explain why the call violates the "
            "intended architecture, and suggest a concrete fix (e.g. which layer "
            "should mediate the call, or how the code should be refactored).",
            "",
            "Each violation has a confidence level reflecting how its target "
            "class was determined: 'high' means it was directly observed in the "
            "code (e.g. a type-annotated dependency or an explicit import); "
            "'medium' or 'low' means it was inferred by name-matching and could "
            "occasionally be wrong. Do not assert a low- or medium-confidence "
            "violation as certain fact - note the uncertainty in your explanation.",
            "",
        ]

        if architecture_context:
            lines.append(f"Architecture context: {architecture_context}")
            lines.append("")

        for index, violation in enumerate(violations):
            lines.append(f"Violation {index}:")
            lines.append(f"  Type: {violation.type}")
            lines.append(f"  From: {violation.source_class}")
            lines.append(f"  To: {violation.target_class}")
            if violation.violation_path:
                lines.append(f"  Path: {' -> '.join(violation.violation_path)}")
            lines.append(f"  Severity: {violation.severity}")
            lines.append(f"  Confidence: {violation.confidence}")
            lines.append("")

        lines.append(
            "Respond with a JSON array with exactly one object per violation "
            "above, each containing 'index' (matching the violation number), "
            "'explanation', and 'suggested_fix'."
        )

        prompt = "\n".join(lines)
        logger.debug(f"Generated prompt for {len(violations)} violations")
        return prompt
