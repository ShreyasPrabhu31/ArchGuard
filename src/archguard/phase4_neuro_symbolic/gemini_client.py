"""Google Gemini API client for Phase 4: Neuro-Symbolic Handoff."""

import os
from typing import List, Optional

from google import genai
from google.genai import errors as genai_errors
from google.genai import types as genai_types

from archguard.common.exceptions import APIError, ConfigurationError
from archguard.common.logger import get_logger
from archguard.phase3_logic_engine.models import Violation
from archguard.phase4_neuro_symbolic.explanation_formatter import ExplanationFormatter
from archguard.phase4_neuro_symbolic.models import LLMResponse
from archguard.phase4_neuro_symbolic.prompt_generator import RESPONSE_SCHEMA, PromptGenerator

logger = get_logger(__name__)

DEFAULT_MODEL = "gemini-2.5-flash"
DEFAULT_BATCH_SIZE = 10


class GeminiClient:
    """Client for Google's Gemini API (via the google-genai SDK).

    Responsible only for the API call itself - PromptGenerator builds what
    to ask, ExplanationFormatter parses what comes back. This class
    orchestrates those two plus batching and per-batch error handling.
    """

    def __init__(self, api_key: Optional[str] = None, model: str = DEFAULT_MODEL):
        """Initialize Gemini client.

        Args:
            api_key: Google Gemini API key. Falls back to the GEMINI_API_KEY
                environment variable if not given.
            model: Model name to use for explanations.

        Raises:
            ConfigurationError: If no API key is available from either source.
        """
        resolved_key = api_key or os.environ.get("GEMINI_API_KEY")
        if not resolved_key:
            raise ConfigurationError(
                "No Gemini API key provided. Pass api_key explicitly or set "
                "the GEMINI_API_KEY environment variable."
            )

        self.model = model
        self.client = genai.Client(api_key=resolved_key)
        logger.info(f"Initialized Gemini client (model={model})")

    def generate(self, prompt: str) -> str:
        """Make a single raw call to Gemini, returning the response text.

        The response is constrained to PromptGenerator.RESPONSE_SCHEMA via
        structured output, rather than just asking for JSON in the prompt
        text - more reliable than hoping the model's prose matches a shape.

        Args:
            prompt: Prompt text, typically from PromptGenerator.generate_prompt

        Returns:
            Raw response text (expected to be JSON matching RESPONSE_SCHEMA)

        Raises:
            APIError: If the call fails (auth, rate limit, network, or an
                empty response) for any reason.
        """
        try:
            response = self.client.models.generate_content(
                model=self.model,
                contents=prompt,
                config=genai_types.GenerateContentConfig(
                    response_mime_type="application/json",
                    response_schema=RESPONSE_SCHEMA,
                ),
            )
        except genai_errors.APIError as e:
            raise APIError(str(e), api_name="Gemini") from e
        except Exception as e:
            raise APIError(f"Unexpected error calling Gemini: {e}", api_name="Gemini") from e

        if not response.text:
            raise APIError("Gemini returned an empty response", api_name="Gemini")

        return response.text

    def explain_violations(
        self, violations: List[Violation], batch_size: int = DEFAULT_BATCH_SIZE
    ) -> LLMResponse:
        """Get natural language explanations and fix suggestions for violations.

        Violations are chunked into batches (one API call per batch, not per
        violation, to keep cost/latency down) and explained together. A batch
        whose API call fails is logged and skipped rather than aborting the
        whole run - Phase 4 is optional enrichment on top of an already-valid
        symbolic analysis, and a transient Gemini failure shouldn't discard
        results Phases 1-3 already produced successfully.

        Args:
            violations: Violations to explain
            batch_size: Max violations sent per API call

        Returns:
            LLMResponse aggregating explanations/fixes across all batches
            that succeeded. Empty if every batch failed or there was nothing
            to explain.
        """
        violations = list(violations)
        if not violations:
            logger.debug("No violations to explain")
            return LLMResponse()

        logger.info(
            f"Requesting explanations for {len(violations)} violations "
            f"in batches of {batch_size}"
        )

        result = LLMResponse()
        for start in range(0, len(violations), batch_size):
            batch = violations[start:start + batch_size]
            prompt = PromptGenerator.generate_prompt(batch)

            try:
                raw_response = self.generate(prompt)
            except APIError as e:
                logger.warning(
                    f"Skipping batch of {len(batch)} violations after Gemini "
                    f"call failed: {e}"
                )
                continue

            batch_result = ExplanationFormatter.format_response(raw_response, batch)
            result.explanations.extend(batch_result.explanations)
            result.code_fixes.extend(batch_result.code_fixes)

        logger.info(
            f"Got {len(result.explanations)} explanations, "
            f"{len(result.code_fixes)} fix suggestions"
        )
        return result
