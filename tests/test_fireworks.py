"""
Author: Auto
Created: 2026-12-20
Scope: Unit tests for the Fireworks AI provider: registry, API client, extractor wiring,
       and model sync filters.
"""

import importlib
import os
import subprocess
import sys
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import pytest

PROJECT_ROOT = os.path.join(os.path.dirname(__file__), "..")
sys.path.insert(0, PROJECT_ROOT)


def _fake_chat_response(
    text: str,
    prompt_tokens: int = 10,
    completion_tokens: int = 5,
    reasoning_content: str | None = None,
) -> SimpleNamespace:
    """Minimal stand-in for an OpenAI chat completion response."""
    return SimpleNamespace(
        choices=[
            SimpleNamespace(
                message=SimpleNamespace(content=text, reasoning_content=reasoning_content)
            )
        ],
        usage=SimpleNamespace(prompt_tokens=prompt_tokens, completion_tokens=completion_tokens),
    )


class TestFireworksRegistryShould:
    """Verifies the starter Fireworks registry shape."""

    def test_given_registry_when_loaded_then_smoke_model_is_present(self) -> None:
        """
        Scenario: Starter registry includes the quickstart smoke model
        Slice: fireworks-provider
        Given providers.fireworks.models
        When FIREWORKS_MODELS is loaded
        Then fireworks-glm-5p3-flash maps to the full Fireworks resource name
        """
        ### Given
        from providers.fireworks.models import FIREWORKS_MODELS

        ### When
        entry = FIREWORKS_MODELS["fireworks-glm-5p3-flash"]

        ### Then
        assert entry["model"] == "accounts/fireworks/models/glm-5p3-flash"
        assert all(key.startswith("fireworks-") for key in FIREWORKS_MODELS)


class TestFireworksClientShould:
    """Verifies the Fireworks API client's request and response handling."""

    def test_given_registry_key_when_resolved_then_full_api_id_is_sent(self) -> None:
        """
        Scenario: Registry key maps to the Fireworks resource name
        Slice: fireworks-provider
        Given the registry key fireworks-glm-5p3-flash
        When the API model is resolved
        Then accounts/fireworks/models/glm-5p3-flash is returned
        """
        ### Given
        import providers.fireworks.client as llm_fireworks

        ### When
        api_model = llm_fireworks._resolve_api_model("fireworks-glm-5p3-flash")

        ### Then
        assert api_model == "accounts/fireworks/models/glm-5p3-flash"

    def test_given_model_response_when_called_then_text_and_usage_are_returned(self, monkeypatch) -> None:
        """
        Scenario: A successful call returns extracted JSON and token counts
        Slice: fireworks-provider
        Given a mocked Fireworks client that answers with a fenced JSON block
        When call_llm runs
        Then the fenced content is extracted and token counts are read from usage
        """
        ### Given
        import providers.fireworks.client as llm_fireworks

        monkeypatch.setenv("FIREWORKS_API_KEY", "test-key")
        client = MagicMock()
        client.chat.completions.create.return_value = _fake_chat_response(
            '```\n{"charity_number": "1132766"}\n```', prompt_tokens=42, completion_tokens=7
        )

        ### When
        with patch.object(llm_fireworks, "_get_client", return_value=client):
            result = llm_fireworks.call_llm("fireworks-glm-5p3-flash", "PROMPT ", "doc text")

        ### Then
        assert '"1132766"' in result["text"]
        assert result["prompt_tokens"] == 42
        assert result["completion_tokens"] == 7
        assert (
            client.chat.completions.create.call_args.kwargs["model"]
            == "accounts/fireworks/models/glm-5p3-flash"
        )
        assert client.chat.completions.create.call_args.kwargs["max_tokens"] > 8192

    def test_given_default_fireworks_cap_when_called_then_max_tokens_exceeds_2048(self, monkeypatch) -> None:
        """
        Scenario: Fireworks defaults omitted max_tokens to 2048, which can truncate JSON
        Slice: fireworks-provider
        Given a mocked Fireworks client
        When call_llm runs
        Then the request sets max_tokens above the 8192 cap that still truncated one PDF
        """
        ### Given
        import providers.fireworks.client as llm_fireworks

        monkeypatch.setenv("FIREWORKS_API_KEY", "test-key")
        client = MagicMock()
        client.chat.completions.create.return_value = _fake_chat_response(
            '```\n{"charity_number": "1132766"}\n```'
        )

        ### When
        with patch.object(llm_fireworks, "_get_client", return_value=client):
            llm_fireworks.call_llm("fireworks-glm-5p3-flash", "PROMPT ", "doc text")

        ### Then
        assert client.chat.completions.create.call_args.kwargs["max_tokens"] == llm_fireworks.MAX_COMPLETION_TOKENS
        assert llm_fireworks.MAX_COMPLETION_TOKENS > 8192

    def test_given_empty_content_when_called_then_reasoning_content_is_used(self, monkeypatch) -> None:
        """
        Scenario: Thinking models may put the JSON in reasoning_content
        Slice: fireworks-provider
        Given a response whose content is empty and reasoning_content holds JSON
        When call_llm runs
        Then the reasoning text is extracted
        """
        ### Given
        import providers.fireworks.client as llm_fireworks

        monkeypatch.setenv("FIREWORKS_API_KEY", "test-key")
        client = MagicMock()
        client.chat.completions.create.return_value = _fake_chat_response(
            "",
            reasoning_content='```\n{"charity_number": "1132766"}\n```',
        )

        ### When
        with patch.object(llm_fireworks, "_get_client", return_value=client):
            result = llm_fireworks.call_llm("fireworks-glm-5p3-flash", "PROMPT ", "doc text")

        ### Then
        assert '"1132766"' in result["text"]

    def test_given_no_api_key_when_client_built_then_clear_error_is_raised(self, monkeypatch) -> None:
        """
        Scenario: Missing key gives an actionable error
        Slice: fireworks-provider
        Given FIREWORKS_API_KEY is unset
        When the client is requested
        Then a ValueError names FIREWORKS_API_KEY
        """
        ### Given
        import providers.fireworks.client as llm_fireworks

        monkeypatch.delenv("FIREWORKS_API_KEY", raising=False)
        monkeypatch.delenv("FIREWORK_API_KEY", raising=False)

        ### When / Then
        with pytest.raises(ValueError, match="FIREWORKS_API_KEY"):
            llm_fireworks._get_client()

    def test_given_legacy_api_key_env_when_read_then_fallback_is_used(self, monkeypatch) -> None:
        """
        Scenario: Existing FIREWORK_API_KEY still works
        Slice: fireworks-provider
        Given FIREWORKS_API_KEY is unset and FIREWORK_API_KEY is set
        When the API key is read
        Then the legacy value is returned
        """
        ### Given
        import providers.fireworks.client as llm_fireworks

        monkeypatch.delenv("FIREWORKS_API_KEY", raising=False)
        monkeypatch.setenv("FIREWORK_API_KEY", "legacy-key")

        ### When
        api_key = llm_fireworks._get_api_key()

        ### Then
        assert api_key == "legacy-key"

    def test_given_both_api_key_envs_when_read_then_fireworks_api_key_is_preferred(self, monkeypatch) -> None:
        """
        Scenario: FIREWORKS_API_KEY wins when both names are set
        Slice: fireworks-provider
        Given FIREWORKS_API_KEY and FIREWORK_API_KEY are both set
        When the API key is read
        Then the preferred FIREWORKS_API_KEY value is returned
        """
        ### Given
        import providers.fireworks.client as llm_fireworks

        monkeypatch.setenv("FIREWORKS_API_KEY", "preferred-key")
        monkeypatch.setenv("FIREWORK_API_KEY", "legacy-key")

        ### When
        api_key = llm_fireworks._get_api_key()

        ### Then
        assert api_key == "preferred-key"


class TestFireworksExtractorIntegrationShould:
    """Verifies that the extractor CLI exposes the Fireworks backend."""

    def test_given_extractor_when_help_requested_then_all_fireworks_flag_appears(self) -> None:
        """
        Scenario: CLI help lists the Fireworks run mode
        Slice: fireworks-provider
        Given extractor.py with the Fireworks backend wired in
        When --help is requested
        Then --all-fireworks appears in the help text
        """
        ### Given
        cmd = [sys.executable, "extractor.py", "--help"]

        ### When
        result = subprocess.run(cmd, capture_output=True, text=True, cwd=PROJECT_ROOT)

        ### Then
        assert result.returncode == 0, result.stderr
        assert "--all-fireworks" in result.stdout

    def test_given_fireworks_key_when_resolved_then_backend_is_fireworks(self) -> None:
        """
        Scenario: Registry key routes to the Fireworks backend
        Slice: fireworks-provider
        Given the starter registry entry fireworks-glm-5p3-flash
        When extractor._resolve_model is called with that key
        Then it returns "fireworks"
        """
        ### Given
        extractor = importlib.import_module("extractor")

        ### When
        backend = extractor._resolve_model("fireworks-glm-5p3-flash")

        ### Then
        assert backend == "fireworks"

    def test_given_existing_output_tsv_when_run_fireworks_called_then_skips(self) -> None:
        """
        Scenario: Idempotent extraction skip
        Slice: fireworks-provider
        Given the Fireworks output TSV already exists
        When _run_fireworks is called
        Then it returns skipped without calling the API
        """
        ### Given
        import extractor

        ### When
        with patch("extractor.os.path.exists", return_value=True):
            status = extractor._run_fireworks("fireworks-glm-5p3-flash")

        ### Then
        assert status == "skipped"

    def test_given_missing_output_tsv_when_run_fireworks_called_then_writes_extracted_rows(self, tmp_path, monkeypatch) -> None:
        """
        Scenario: First Fireworks extraction writes one TSV line per input row
        Slice: fireworks-provider
        Given no existing Fireworks output TSV and two input rows
        When _run_fireworks is called
        Then each row is extracted and written to the Fireworks TSV
        """
        ### Given
        import extractor

        data_dir = tmp_path / "data"
        data_dir.mkdir()
        (data_dir / "playgroup_dev_in.tsv").write_text(
            "pdf1.pdf\tkeys\tocr1\tocr2\tocr3\tcombined1\n"
            "pdf2.pdf\tkeys\tocr1\tocr2\tocr3\tcombined2\n"
        )
        out = data_dir / "playgroup_dev_extracted__fireworks__fireworks-glm-5p3-flash.tsv"
        monkeypatch.chdir(tmp_path)
        monkeypatch.setattr(extractor, "IN_FILENAME", "data/playgroup_dev_in.tsv")
        monkeypatch.setattr(extractor, "STATS_FILENAME", "data/extraction_stats.csv")
        monkeypatch.setattr(extractor, "CALL_LOG_FILENAME", "data/extraction_call_log.csv")

        mock_result = {
            "text": '{"charity_number": "3333333"}',
            "elapsed_secs": 0.4,
            "prompt_tokens": 10,
            "completion_tokens": 5,
            "usage_available": True,
        }

        ### When
        with patch("extractor.llm_fireworks.call_llm", return_value=mock_result) as call_llm:
            status = extractor._run_fireworks("fireworks-glm-5p3-flash")

        ### Then
        assert status == "completed"
        assert call_llm.call_count == 2
        lines = out.read_text().splitlines()
        assert len(lines) == 2
        assert all("3333333" in line for line in lines)

    def test_given_error_row_when_retry_failed_then_only_that_row_is_recalled(self, tmp_path, monkeypatch) -> None:
        """
        Scenario: Fireworks --retry-failed keeps good rows
        Slice: fireworks-provider
        Given a Fireworks TSV with one filled row and one error row
        When _run_fireworks is called with retry_failed=True
        Then only the error row is sent to the API and the filled row is kept
        """
        ### Given
        import extractor

        data_dir = tmp_path / "data"
        data_dir.mkdir()
        (data_dir / "playgroup_dev_in.tsv").write_text(
            "pdf1.pdf\tkeys\tocr1\tocr2\tocr3\tcombined1\n"
            "pdf2.pdf\tkeys\tocr1\tocr2\tocr3\tcombined2\n"
        )
        out = data_dir / "playgroup_dev_extracted__fireworks__fireworks-glm-5p3-flash.tsv"
        out.write_text("charity_number=1111111\nerror=Error code: 429\n")
        monkeypatch.chdir(tmp_path)
        monkeypatch.setattr(extractor, "IN_FILENAME", "data/playgroup_dev_in.tsv")
        monkeypatch.setattr(extractor, "STATS_FILENAME", "data/extraction_stats.csv")
        monkeypatch.setattr(extractor, "CALL_LOG_FILENAME", "data/extraction_call_log.csv")

        mock_result = {
            "text": '{"charity_number": "2222222"}',
            "elapsed_secs": 0.4,
            "prompt_tokens": 10,
            "completion_tokens": 5,
            "usage_available": True,
        }

        ### When
        with patch("extractor.llm_fireworks.call_llm", return_value=mock_result) as call_llm:
            status = extractor._run_fireworks("fireworks-glm-5p3-flash", retry_failed=True)

        ### Then
        assert status == "completed"
        assert call_llm.call_count == 1
        lines = out.read_text().splitlines()
        assert lines[0] == "charity_number=1111111"
        assert "2222222" in lines[1]

    def test_given_blank_row_when_retry_failed_then_only_that_row_is_recalled(self, tmp_path, monkeypatch) -> None:
        """
        Scenario: Fireworks --retry-failed also retries blank rows
        Slice: fireworks-provider
        Given a Fireworks TSV with one filled row and one blank row
        When _run_fireworks is called with retry_failed=True
        Then only the blank row is sent to the API and the filled row is kept
        """
        ### Given
        import extractor

        data_dir = tmp_path / "data"
        data_dir.mkdir()
        (data_dir / "playgroup_dev_in.tsv").write_text(
            "pdf1.pdf\tkeys\tocr1\tocr2\tocr3\tcombined1\n"
            "pdf2.pdf\tkeys\tocr1\tocr2\tocr3\tcombined2\n"
        )
        out = data_dir / "playgroup_dev_extracted__fireworks__fireworks-glm-5p3-flash.tsv"
        out.write_text("charity_number=1111111\n\n")
        monkeypatch.chdir(tmp_path)
        monkeypatch.setattr(extractor, "IN_FILENAME", "data/playgroup_dev_in.tsv")
        monkeypatch.setattr(extractor, "STATS_FILENAME", "data/extraction_stats.csv")
        monkeypatch.setattr(extractor, "CALL_LOG_FILENAME", "data/extraction_call_log.csv")

        mock_result = {
            "text": '{"charity_number": "2222222"}',
            "elapsed_secs": 0.4,
            "prompt_tokens": 10,
            "completion_tokens": 5,
            "usage_available": True,
        }

        ### When
        with patch("extractor.llm_fireworks.call_llm", return_value=mock_result) as call_llm:
            status = extractor._run_fireworks("fireworks-glm-5p3-flash", retry_failed=True)

        ### Then
        assert status == "completed"
        assert call_llm.call_count == 1
        lines = out.read_text().splitlines()
        assert lines[0] == "charity_number=1111111"
        assert "2222222" in lines[1]


class TestFireworksRegistryShould:
    """Tests for FIREWORKS_MODELS registry filtering behaviour."""

    def test_given_rune_registry_entry_when_filtering_unsupported_then_it_is_excluded(self) -> None:
        """
        Scenario: rune is a decision-model endpoint that rejects /v1/chat/completions
        Slice: fireworks-provider
        Given the FIREWORKS_MODELS registry contains a rune entry marked UNSUPPORTED
        When the --all-fireworks selection filter is applied
        Then rune is not in the included list and all other models are
        """
        from providers.fireworks.models import FIREWORKS_MODELS

        ### Given / When
        included = [k for k, v in FIREWORKS_MODELS.items()
                    if not v.get("notes", "").startswith("UNSUPPORTED:")]
        excluded = [k for k, v in FIREWORKS_MODELS.items()
                    if v.get("notes", "").startswith("UNSUPPORTED:")]

        ### Then
        assert "fireworks-rune" in excluded
        assert "fireworks-rune" not in included
        assert len(included) == len(FIREWORKS_MODELS) - len(excluded)


class TestFireworksTPMPacingShould:
    """Tests for the optional FIREWORKS_TPM_BUDGET rolling TPM guard."""

    def test_given_zero_budget_when_pace_called_then_no_sleep_occurs(self, monkeypatch) -> None:
        """
        Scenario: Default budget=0 means pacing is disabled; calls go through immediately
        Slice: fireworks-provider
        Given FIREWORKS_TPM_BUDGET is not set (defaults to 0)
        When _pace_before_call is invoked
        Then time.sleep is never called
        """
        import providers.fireworks.client as fw

        ### Given
        monkeypatch.setitem(fw._PACE, "budget", 0)
        fw._PACE["window"].clear()

        ### When / Then
        with patch("providers.fireworks.client.time") as mock_time:
            mock_time.time.return_value = 1000.0
            fw._pace_before_call(500_000)
            mock_time.sleep.assert_not_called()

    def test_given_positive_budget_when_tokens_fit_then_no_sleep_occurs(self, monkeypatch) -> None:
        """
        Scenario: Usage is within budget so the call proceeds without sleeping
        Slice: fireworks-provider
        Given FIREWORKS_TPM_BUDGET=600000 and rolling window is empty
        When _pace_before_call is called with 50000 tokens
        Then time.sleep is never called
        """
        import providers.fireworks.client as fw

        ### Given
        monkeypatch.setitem(fw._PACE, "budget", 600_000)
        fw._PACE["window"].clear()

        ### When / Then
        with patch("providers.fireworks.client.time") as mock_time:
            mock_time.time.return_value = 1000.0
            fw._pace_before_call(50_000)
            mock_time.sleep.assert_not_called()

    def test_given_record_tokens_with_zero_budget_then_window_stays_empty(self, monkeypatch) -> None:
        """
        Scenario: Token recording is skipped when pacing is disabled
        Slice: fireworks-provider
        Given budget=0
        When _record_tokens is called
        Then the rolling window remains empty
        """
        import providers.fireworks.client as fw

        ### Given
        monkeypatch.setitem(fw._PACE, "budget", 0)
        fw._PACE["window"].clear()

        ### When
        fw._record_tokens(10_000)

        ### Then
        assert len(fw._PACE["window"]) == 0

    def test_given_record_tokens_with_positive_budget_then_window_has_entry(self, monkeypatch) -> None:
        """
        Scenario: Token recording appends to window when pacing is active
        Slice: fireworks-provider
        Given budget=600000
        When _record_tokens is called with 10000 tokens
        Then the rolling window has one entry with that token count
        """
        import providers.fireworks.client as fw

        ### Given
        monkeypatch.setitem(fw._PACE, "budget", 600_000)
        fw._PACE["window"].clear()

        ### When
        fw._record_tokens(10_000)

        ### Then
        assert len(fw._PACE["window"]) == 1
        _, recorded = fw._PACE["window"][0]
        assert recorded == 10_000
