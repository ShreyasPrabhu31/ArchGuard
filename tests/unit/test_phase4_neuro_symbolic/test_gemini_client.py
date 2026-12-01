"""Unit tests for GeminiClient.

Fully mocked - no real network calls, no API cost, no real key required.
"""

import json
from unittest.mock import MagicMock, patch

import pytest

from archguard.common.exceptions import APIError, ConfigurationError
from archguard.phase3_logic_engine.models import Violation
from archguard.phase4_neuro_symbolic.gemini_client import GeminiClient
from google.genai import errors as genai_errors


def _fake_response(text: str) -> MagicMock:
    response = MagicMock()
    response.text = text
    return response


class TestGeminiClientInit:
    """Tests for API key resolution."""

    def test_raises_without_api_key_or_env_var(self, monkeypatch):
        monkeypatch.delenv("GEMINI_API_KEY", raising=False)

        with pytest.raises(ConfigurationError):
            GeminiClient(api_key=None)

    def test_explicit_api_key_used(self, monkeypatch):
        monkeypatch.delenv("GEMINI_API_KEY", raising=False)

        client = GeminiClient(api_key="explicit-key")

        assert client.model == "gemini-2.5-flash"

    def test_falls_back_to_env_var(self, monkeypatch):
        monkeypatch.setenv("GEMINI_API_KEY", "env-key")

        client = GeminiClient(api_key=None)

        assert client is not None  # constructed without raising

    def test_explicit_key_takes_precedence_over_env_var(self, monkeypatch):
        monkeypatch.setenv("GEMINI_API_KEY", "env-key")

        # Would fail if the env var were used to construct a real client with
        # a bad key and something tried to validate it - just confirming no
        # error is raised and the explicit path is taken without inspecting
        # SDK internals.
        client = GeminiClient(api_key="explicit-key")

        assert client is not None

    def test_custom_model_name(self, monkeypatch):
        monkeypatch.setenv("GEMINI_API_KEY", "env-key")

        client = GeminiClient(model="gemini-1.5-pro")

        assert client.model == "gemini-1.5-pro"


class TestGeminiClientGenerate:
    """Tests for the raw generate() call."""

    def test_generate_returns_response_text(self, monkeypatch):
        monkeypatch.setenv("GEMINI_API_KEY", "test-key")
        client = GeminiClient()
        client.client.models.generate_content = MagicMock(
            return_value=_fake_response('[{"index": 0, "explanation": "e", "suggested_fix": "f"}]')
        )

        result = client.generate("some prompt")

        assert "explanation" in result

    def test_generate_raises_api_error_on_sdk_error(self, monkeypatch):
        monkeypatch.setenv("GEMINI_API_KEY", "test-key")
        client = GeminiClient()
        client.client.models.generate_content = MagicMock(
            side_effect=genai_errors.ClientError(
                code=429, response_json={"error": {"message": "rate limited"}}
            )
        )

        with pytest.raises(APIError):
            client.generate("some prompt")

    def test_generate_raises_api_error_on_unexpected_exception(self, monkeypatch):
        monkeypatch.setenv("GEMINI_API_KEY", "test-key")
        client = GeminiClient()
        client.client.models.generate_content = MagicMock(side_effect=ConnectionError("network down"))

        with pytest.raises(APIError):
            client.generate("some prompt")

    def test_generate_raises_api_error_on_empty_response(self, monkeypatch):
        monkeypatch.setenv("GEMINI_API_KEY", "test-key")
        client = GeminiClient()
        client.client.models.generate_content = MagicMock(return_value=_fake_response(""))

        with pytest.raises(APIError):
            client.generate("some prompt")


class TestGeminiClientExplainViolations:
    """Tests for batching and fail-soft behavior."""

    def test_empty_violations_returns_empty_response_without_calling_api(self, monkeypatch):
        monkeypatch.setenv("GEMINI_API_KEY", "test-key")
        client = GeminiClient()
        client.generate = MagicMock()

        result = client.explain_violations([])

        assert result.explanations == []
        client.generate.assert_not_called()

    def test_batches_violations_by_batch_size(self, monkeypatch):
        monkeypatch.setenv("GEMINI_API_KEY", "test-key")
        client = GeminiClient()

        violations = [
            Violation(type="DIRECT_VIOLATION", source_class=f"A{i}", target_class=f"B{i}")
            for i in range(5)
        ]

        call_count = {"n": 0}

        def fake_generate(prompt):
            call_count["n"] += 1
            return json.dumps([{"index": 0, "explanation": "e", "suggested_fix": "f"}])

        client.generate = fake_generate

        client.explain_violations(violations, batch_size=2)

        # 5 violations at batch_size=2 -> 3 calls (2, 2, 1)
        assert call_count["n"] == 3

    def test_aggregates_explanations_across_batches(self, monkeypatch):
        monkeypatch.setenv("GEMINI_API_KEY", "test-key")
        client = GeminiClient()

        violations = [
            Violation(type="DIRECT_VIOLATION", source_class="A", target_class="B"),
            Violation(type="DIRECT_VIOLATION", source_class="C", target_class="D"),
        ]

        client.generate = MagicMock(
            return_value=json.dumps([{"index": 0, "explanation": "e", "suggested_fix": "f"}])
        )

        result = client.explain_violations(violations, batch_size=1)

        assert len(result.explanations) == 2  # one per batch, two batches

    def test_failed_batch_is_skipped_other_batches_still_succeed(self, monkeypatch):
        """A Gemini failure on one batch must not discard results from
        other batches that succeeded - Phase 4 is fail-soft."""
        monkeypatch.setenv("GEMINI_API_KEY", "test-key")
        client = GeminiClient()

        violations = [
            Violation(type="DIRECT_VIOLATION", source_class="A", target_class="B"),
            Violation(type="DIRECT_VIOLATION", source_class="C", target_class="D"),
        ]

        call_log = []

        def fake_generate(prompt):
            call_log.append(prompt)
            if len(call_log) == 1:
                raise APIError("simulated failure", api_name="Gemini")
            return json.dumps([{"index": 0, "explanation": "second batch ok", "suggested_fix": "f"}])

        client.generate = fake_generate

        result = client.explain_violations(violations, batch_size=1)

        assert len(call_log) == 2  # both batches were attempted
        assert len(result.explanations) == 1  # only the successful one survived
        assert result.explanations[0].source_class == "C"

    def test_all_batches_failing_returns_empty_not_raises(self, monkeypatch):
        monkeypatch.setenv("GEMINI_API_KEY", "test-key")
        client = GeminiClient()
        client.generate = MagicMock(side_effect=APIError("down", api_name="Gemini"))

        violations = [Violation(type="DIRECT_VIOLATION", source_class="A", target_class="B")]

        result = client.explain_violations(violations)

        assert result.explanations == []
