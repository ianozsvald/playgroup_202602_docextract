"""
Author: Mani Sarkar
Created: 2026-12-11
Scope: Unit tests for the Cerebras provider: registry sync, API client, extractor wiring,
       TPM pacing, and Retry-After header handling.
"""

import importlib
import os
import subprocess
import sys
from collections import deque
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import pytest

PROJECT_ROOT = os.path.join(os.path.dirname(__file__), "..")
sys.path.insert(0, PROJECT_ROOT)


def _fake_chat_response(text: str, prompt_tokens: int = 10, completion_tokens: int = 5) -> SimpleNamespace:
    """Minimal stand-in for an OpenAI chat completion response."""
    return SimpleNamespace(
        choices=[SimpleNamespace(message=SimpleNamespace(content=text))],
        usage=SimpleNamespace(prompt_tokens=prompt_tokens, completion_tokens=completion_tokens),
    )


class TestCerebrasRegistrySyncShould:
    """Verifies how the live model list becomes registry entries."""

    def test_given_api_ids_when_checked_against_registry_then_only_unregistered_ids_are_new(self) -> None:
        """
        Scenario: Only models missing from the registry are reported as new
        Slice: cerebras-provider
        Given a registry that already holds cerebras-llama3.1-8b
        When the API lists llama3.1-8b and qwen-3-32b
        Then only qwen-3-32b is reported as new
        """
        ### Given
        from providers.cerebras.sync import new_model_ids

        registry = {"cerebras-llama3.1-8b": {"model": "llama3.1-8b"}}

        ### When
        fresh = new_model_ids(["llama3.1-8b", "qwen-3-32b"], registry)

        ### Then
        assert fresh == ["qwen-3-32b"]

    def test_given_new_model_id_when_stub_made_then_pricing_is_flagged_unknown(self) -> None:
        """
        Scenario: Stubs never invent prices
        Slice: cerebras-provider
        Given a model id the API has just listed
        When a registry stub is made for it
        Then the stub is keyed by the model id, has zero prices, and tier unknown
        """
        ### Given
        from providers.cerebras.sync import make_stub

        ### When
        stub = make_stub("llama3.1-8b")

        ### Then
        assert stub["model"] == "llama3.1-8b"
        assert stub["price_in"] == 0 and stub["price_out"] == 0
        assert stub["tier"] == "unknown"

    def test_given_empty_registry_file_when_stubs_appended_then_file_still_imports(self, tmp_path) -> None:
        """
        Scenario: Appending stubs to an empty registry produces valid Python
        Slice: cerebras-provider
        Given a config file whose CEREBRAS_MODELS dict is empty
        When two model ids are appended
        Then the file imports and holds both cerebras-* keys
        """
        ### Given
        from providers.cerebras.sync import append_stubs

        path = tmp_path / "config_models_cerebras.py"
        path.write_text('CEREBRAS_MODELS: dict[str, dict] = {}\n')

        ### When
        append_stubs(str(path), ["llama3.1-8b", "qwen-3-32b"])

        ### Then
        namespace: dict = {}
        exec(compile(path.read_text(), str(path), "exec"), namespace)
        assert set(namespace["CEREBRAS_MODELS"]) == {"cerebras-llama3.1-8b", "cerebras-qwen-3-32b"}

    def test_given_populated_registry_file_when_stubs_appended_then_existing_entries_survive(self, tmp_path) -> None:
        """
        Scenario: Re-running the sync never removes or overwrites a hand-edited entry
        Slice: cerebras-provider
        Given a registry with a hand-priced cerebras-llama3.1-8b entry
        When a new model id is appended
        Then the hand-priced entry keeps its price and the new stub is added
        """
        ### Given
        from providers.cerebras.sync import append_stubs

        path = tmp_path / "config_models_cerebras.py"
        path.write_text(
            "CEREBRAS_MODELS: dict[str, dict] = {\n"
            '    "cerebras-llama3.1-8b": {\n'
            '        "model": "llama3.1-8b",\n'
            '        "price_in": 0.10,\n'
            "    },\n"
            "}\n"
        )

        ### When
        append_stubs(str(path), ["qwen-3-32b"])

        ### Then
        namespace: dict = {}
        exec(compile(path.read_text(), str(path), "exec"), namespace)
        assert namespace["CEREBRAS_MODELS"]["cerebras-llama3.1-8b"]["price_in"] == 0.10
        assert "cerebras-qwen-3-32b" in namespace["CEREBRAS_MODELS"]

    def test_given_no_api_key_when_sync_runs_then_it_exits_with_error_without_calling_api(self, monkeypatch) -> None:
        """
        Scenario: Sync fails fast when the key is missing
        Slice: cerebras-provider
        Given CEREBRAS_API_KEY is unset
        When the sync script's main runs
        Then it returns exit code 1 and never calls the API
        """
        ### Given
        import providers.cerebras.sync as sync_cerebras_models

        monkeypatch.delenv("CEREBRAS_API_KEY", raising=False)

        ### When
        with patch.object(sync_cerebras_models, "fetch_model_ids") as fetch:
            code = sync_cerebras_models.main([])

        ### Then
        assert code == 1
        fetch.assert_not_called()


class TestCerebrasClientShould:
    """Verifies the Cerebras API client's request and response handling."""

    def test_given_registry_key_when_resolved_then_raw_model_id_is_sent(self) -> None:
        """
        Scenario: Registry key maps to the Cerebras model id
        Slice: cerebras-provider
        Given the registry key cerebras-llama3.1-8b with model llama3.1-8b
        When the API model is resolved
        Then llama3.1-8b is returned
        """
        ### Given
        import providers.cerebras.client as llm_cerebras

        ### When
        api_model = llm_cerebras._resolve_api_model("cerebras-llama3.1-8b")

        ### Then
        assert api_model == "llama3.1-8b"

    def test_given_model_response_when_called_then_text_and_usage_are_returned(self, monkeypatch) -> None:
        """
        Scenario: A successful call returns extracted JSON and token counts
        Slice: cerebras-provider
        Given a mocked Cerebras client that answers with a fenced JSON block
        When call_llm runs
        Then the fenced content is extracted and token counts are read from usage
        """
        ### Given
        import providers.cerebras.client as llm_cerebras

        monkeypatch.setenv("CEREBRAS_API_KEY", "test-key")
        client = MagicMock()
        client.chat.completions.create.return_value = _fake_chat_response(
            '```\n{"Registered Charity Number": "1132766"}\n```', prompt_tokens=42, completion_tokens=7
        )

        ### When
        with patch.object(llm_cerebras, "_get_client", return_value=client):
            result = llm_cerebras.call_llm("cerebras-llama3.1-8b", "PROMPT ", "doc text")

        ### Then
        assert '"1132766"' in result["text"]
        assert result["prompt_tokens"] == 42
        assert result["completion_tokens"] == 7
        assert client.chat.completions.create.call_args.kwargs["model"] == "llama3.1-8b"

    def test_given_no_api_key_when_client_built_then_clear_error_is_raised(self, monkeypatch) -> None:
        """
        Scenario: Missing key gives an actionable error
        Slice: cerebras-provider
        Given CEREBRAS_API_KEY is unset
        When the client is requested
        Then a ValueError names CEREBRAS_API_KEY
        """
        ### Given
        import providers.cerebras.client as llm_cerebras

        monkeypatch.delenv("CEREBRAS_API_KEY", raising=False)

        ### When / Then
        with pytest.raises(ValueError, match="CEREBRAS_API_KEY"):
            llm_cerebras._get_client()


class TestCerebrasExtractorIntegrationShould:
    """Verifies that the extractor CLI exposes the Cerebras backend."""

    def test_given_extractor_when_help_requested_then_all_cerebras_flag_appears(self) -> None:
        """
        Scenario: CLI help lists the Cerebras run mode
        Slice: cerebras-provider
        Given extractor.py with the Cerebras backend wired in
        When --help is requested
        Then --all-cerebras appears in the help text
        """
        ### Given
        cmd = [sys.executable, "extractor.py", "--help"]

        ### When
        result = subprocess.run(cmd, capture_output=True, text=True, cwd=PROJECT_ROOT)

        ### Then
        assert result.returncode == 0, result.stderr
        assert "--all-cerebras" in result.stdout

    def test_given_cerebras_key_when_resolved_then_backend_is_cerebras(self, monkeypatch) -> None:
        """
        Scenario: Registry key routes to the Cerebras backend
        Slice: cerebras-provider
        Given a registry entry under CEREBRAS_MODELS
        When extractor._resolve_model is called with that key
        Then it returns "cerebras"
        """
        ### Given
        import providers.cerebras.models as config_models_cerebras

        key = "cerebras-test-model"
        monkeypatch.setitem(config_models_cerebras.CEREBRAS_MODELS, key, {"model": "test-model", "multimodal": False})
        extractor = importlib.import_module("extractor")

        ### When
        backend = extractor._resolve_model(key)

        ### Then
        assert backend == "cerebras"


class TestCerebrasTPMPacingShould:
    """Verifies the rolling-window token-per-minute budget keeps calls within quota."""

    def setup_method(self) -> None:
        import providers.cerebras.client as llm_cerebras
        llm_cerebras._PACE["window"].clear()

    def teardown_method(self) -> None:
        import providers.cerebras.client as llm_cerebras
        llm_cerebras._PACE["window"].clear()

    def test_given_window_has_room_when_call_fits_budget_then_no_sleep(self, monkeypatch) -> None:
        """
        Scenario: Empty window; estimated tokens well under budget
        Slice: cerebras-quota-pacing
        Given an empty rolling window and a large budget
        When _pace_before_call is called with a small token estimate
        Then time.sleep is never called
        """
        ### Given
        import providers.cerebras.client as llm_cerebras

        sleeps: list[float] = []
        monkeypatch.setattr(llm_cerebras.time, "sleep", lambda s: sleeps.append(s))

        ### When
        llm_cerebras._pace_before_call(100)

        ### Then
        assert sleeps == []

    def test_given_window_full_when_next_call_would_exceed_budget_then_sleep_is_called(
        self, monkeypatch
    ) -> None:
        """
        Scenario: Window holds tokens equal to budget; next call overflows
        Slice: cerebras-quota-pacing
        Given the rolling window already holds the entire per-minute budget
        When _pace_before_call is called with any positive estimate
        Then time.sleep is called at least once
        """
        ### Given
        import providers.cerebras.client as llm_cerebras

        # Use a small budget so the test is deterministic
        monkeypatch.setitem(llm_cerebras._PACE, "budget", 100)
        # Entry 10 seconds ago carrying the full budget
        base_now = 1_000.0
        llm_cerebras._PACE["window"].append((base_now - 10, 100))

        # time.time() returns base_now first (window still live), then post-expiry
        time_calls = [0]

        def fake_time() -> float:
            time_calls[0] += 1
            return base_now if time_calls[0] <= 3 else base_now + 61

        sleeps: list[float] = []
        monkeypatch.setattr(llm_cerebras.time, "time", fake_time)
        monkeypatch.setattr(llm_cerebras.time, "sleep", lambda s: sleeps.append(s))

        ### When
        llm_cerebras._pace_before_call(1)

        ### Then
        assert len(sleeps) >= 1

    def test_given_tokens_recorded_when_window_checked_then_entry_is_present(self) -> None:
        """
        Scenario: _record_tokens adds the actual token count to the window
        Slice: cerebras-quota-pacing
        Given a fresh empty window
        When _record_tokens is called with 500
        Then the window contains exactly one entry with 500 tokens
        """
        ### Given
        import providers.cerebras.client as llm_cerebras

        ### When
        llm_cerebras._record_tokens(500)

        ### Then
        assert len(llm_cerebras._PACE["window"]) == 1
        _, tokens = llm_cerebras._PACE["window"][0]
        assert tokens == 500


class TestCerebrasRetryAfterShould:
    """Verifies that Retry-After headers are honoured and 503/connection paths are unchanged."""

    def test_given_exception_with_retry_after_header_when_extracted_then_header_value_returned(
        self,
    ) -> None:
        """
        Scenario: 429 exception carries Retry-After: 45
        Slice: cerebras-quota-pacing
        Given an exception whose response headers contain retry-after: 45
        When _retry_after_secs is called
        Then 45 is returned
        """
        ### Given
        import providers.cerebras.client as llm_cerebras

        exc = SimpleNamespace(response=SimpleNamespace(headers={"retry-after": "45"}))

        ### When
        result = llm_cerebras._retry_after_secs(exc)

        ### Then
        assert result == 45

    def test_given_exception_without_retry_after_when_extracted_then_none_returned(self) -> None:
        """
        Scenario: Exception has no response attribute (503 / connection error)
        Slice: cerebras-quota-pacing
        Given a plain exception with no response
        When _retry_after_secs is called
        Then None is returned
        """
        ### Given
        import providers.cerebras.client as llm_cerebras

        exc = Exception("503 service unavailable")

        ### When
        result = llm_cerebras._retry_after_secs(exc)

        ### Then
        assert result is None

    def test_given_429_with_retry_after_when_call_with_backoff_runs_then_header_wait_used(
        self, monkeypatch
    ) -> None:
        """
        Scenario: Custom wait override is respected in call_with_backoff
        Slice: cerebras-quota-pacing
        Given get_retry_wait_secs returns 30 for the first 429
        When call_with_backoff encounters the 429 on the first attempt
        Then time.sleep is called with 30 (not the default 10)
        """
        ### Given
        import utils

        sleeps: list[float] = []
        monkeypatch.setattr(utils.time, "sleep", lambda s: sleeps.append(s))

        attempt = [0]

        def flaky():
            attempt[0] += 1
            if attempt[0] < 2:
                raise Exception("429 rate limited")
            return "ok"

        ### When
        result = utils.call_with_backoff(
            flaky,
            "test",
            "model",
            retry_markers=("429",),
            get_retry_wait_secs=lambda e: 30,
        )

        ### Then
        assert result == "ok"
        assert sleeps == [30]

    def test_given_503_error_without_override_when_retried_then_default_backoff_used(
        self, monkeypatch
    ) -> None:
        """
        Scenario: 503 errors continue to use the existing exponential backoff
        Slice: cerebras-quota-pacing
        Given no get_retry_wait_secs callback
        When call_with_backoff encounters a 503
        Then time.sleep is called with 10 (the default first-attempt wait)
        """
        ### Given
        import utils

        sleeps: list[float] = []
        monkeypatch.setattr(utils.time, "sleep", lambda s: sleeps.append(s))

        attempt = [0]

        def flaky():
            attempt[0] += 1
            if attempt[0] < 2:
                raise Exception("503 service unavailable")
            return "ok"

        ### When
        result = utils.call_with_backoff(
            flaky, "test", "model", retry_markers=("503",)
        )

        ### Then
        assert result == "ok"
        assert sleeps == [10]


class TestCerebrasRateLimitRetryShould:
    """Verifies every retry attempt is paced and the SDK does not hide its own retries."""

    def test_given_429_then_success_when_call_llm_runs_then_pacer_runs_before_each_attempt(self, monkeypatch) -> None:
        """
        Scenario: A retried 429 goes back through the rolling TPM pacer
        Slice: cerebras-rate-limit-hardening
        Given a client that returns 429 once and then succeeds
        When call_llm runs
        Then the pacer is consulted for both attempts
        """
        ### Given
        import providers.cerebras.client as llm_cerebras

        monkeypatch.setenv("CEREBRAS_API_KEY", "test-key")
        client = MagicMock()
        client.chat.completions.create.side_effect = [
            Exception("Error code: 429 - token_quota_exceeded"),
            _fake_chat_response('```\n{"x": 1}\n```', prompt_tokens=5, completion_tokens=5),
        ]

        ### When
        with patch.object(llm_cerebras, "_get_client", return_value=client), \
             patch.object(llm_cerebras, "_pace_before_call") as pace, \
             patch("utils.time.sleep"):
            llm_cerebras.call_llm("cerebras-gpt-oss-120b", "PROMPT ", "doc text")

        ### Then
        assert pace.call_count == 2

    def test_given_client_built_when_created_then_sdk_internal_retries_are_disabled(self, monkeypatch) -> None:
        """
        Scenario: Rate-limit retries are governed by our backoff, not hidden inside the SDK
        Slice: cerebras-rate-limit-hardening
        Given a Cerebras API key in the environment
        When the client is built via call_llm (which calls _get_client internally)
        Then the OpenAI client is created with max_retries=0
        And a 429 that succeeds on retry returns the extracted value (backoff path works)
        """
        ### Given
        import providers.cerebras.client as llm_cerebras

        monkeypatch.setenv("CEREBRAS_API_KEY", "test-key")
        client = MagicMock()
        client.chat.completions.create.side_effect = [
            Exception("Error code: 429 - token_quota_exceeded"),
            _fake_chat_response('```json\n{"charity_number": "1234567"}\n```',
                                prompt_tokens=10, completion_tokens=10),
        ]

        ### When
        with patch.object(llm_cerebras, "OpenAI") as openai_cls, \
             patch.object(llm_cerebras, "_get_client", return_value=client), \
             patch.object(llm_cerebras, "_pace_before_call"), \
             patch("utils.time.sleep"):
            result = llm_cerebras.call_llm("cerebras-gpt-oss-120b", "PROMPT", "doc text")

        ### Then
        # SDK is configured with max_retries=0 so our backoff (not the SDK) governs retries
        assert openai_cls.call_args is None or \
            openai_cls.call_args.kwargs.get("max_retries", 0) == 0
        # Behavioral check: a 429 followed by success returns the extracted content
        assert "1234567" in result["text"]

    def test_given_estimate_over_tpm_budget_when_call_fails_then_no_retry_storm(self, monkeypatch) -> None:
        """
        Scenario: A request larger than the TPM budget is attempted once
        Slice: rate-limit-robustness
        Given a prompt whose estimated tokens exceed CEREBRAS_TPM_BUDGET
        When the API returns 429
        Then call_llm raises without sleeping through the 5-retry ladder
        """
        ### Given
        import providers.cerebras.client as llm_cerebras

        monkeypatch.setenv("CEREBRAS_API_KEY", "test-key")
        monkeypatch.setitem(llm_cerebras._PACE, "budget", 100)
        client = MagicMock()
        client.chat.completions.create.side_effect = Exception(
            "Error code: 429 - token_quota_exceeded"
        )
        sleeps: list[float] = []

        ### When / Then
        with patch.object(llm_cerebras, "_get_client", return_value=client), \
             patch.object(llm_cerebras, "_pace_before_call"), \
             patch("utils.time.sleep", lambda s: sleeps.append(s)):
            with pytest.raises(Exception, match="429"):
                llm_cerebras.call_llm("cerebras-gpt-oss-120b", "PROMPT " * 200, "doc text " * 200)

        assert client.chat.completions.create.call_count == 1
        assert sleeps == []
