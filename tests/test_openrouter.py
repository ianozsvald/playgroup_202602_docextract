"""
Author: Mani Sarkar
Created: 2026-12-20
Scope: Unit tests for OpenRouter client retry handling: 503/timeout retries,
       Retry-After, and disabled SDK retries.
"""

from types import SimpleNamespace
from unittest.mock import MagicMock, patch


def _fake_chat_response(text: str):
    return SimpleNamespace(
        choices=[SimpleNamespace(message=SimpleNamespace(content=text))],
        usage=SimpleNamespace(prompt_tokens=10, completion_tokens=5),
    )


class TestOpenRouterClientShould:
    """Verifies OpenRouter retry coverage after the shared hardening."""

    def test_given_503_then_success_when_call_llm_runs_then_retries(self, monkeypatch) -> None:
        """
        Scenario: OpenRouter retries overload errors
        Slice: rate-limit-robustness
        Given a client that returns 503 once and then succeeds
        When call_llm runs
        Then the extracted JSON is returned
        """
        ### Given
        import providers.openrouter.client as llm_openrouter

        client = MagicMock()
        client.chat.completions.create.side_effect = [
            Exception("Error code: 503 - overloaded"),
            _fake_chat_response('```\n{"charity_number": "1132766"}\n```'),
        ]
        monkeypatch.setattr(llm_openrouter, "client", client)

        ### When
        with patch("utils.time.sleep"):
            result = llm_openrouter.call_llm(
                "anthropic/claude-3.5-haiku", "PROMPT ", "doc text"
            )

        ### Then
        assert "1132766" in result["text"]
        assert client.chat.completions.create.call_count == 2

    def test_given_429_with_retry_after_when_call_llm_runs_then_header_wait_used(
        self, monkeypatch
    ) -> None:
        """
        Scenario: OpenRouter honours Retry-After
        Slice: rate-limit-robustness
        Given a 429 whose Retry-After header is 18
        When call_llm retries
        Then it sleeps 18 seconds
        """
        ### Given
        import providers.openrouter.client as llm_openrouter

        limited = Exception("Error code: 429 - rate limited")
        limited.response = SimpleNamespace(headers={"retry-after": "18"})
        client = MagicMock()
        client.chat.completions.create.side_effect = [
            limited,
            _fake_chat_response('```\n{"charity_number": "1"}\n```'),
        ]
        monkeypatch.setattr(llm_openrouter, "client", client)

        ### When
        with patch("utils.time.sleep") as mock_sleep:
            llm_openrouter.call_llm("anthropic/claude-3.5-haiku", "PROMPT ", "doc text")

        ### Then
        mock_sleep.assert_called_once_with(18)

    def test_given_client_built_when_created_then_sdk_retries_disabled(self) -> None:
        """
        Scenario: OpenRouter SDK retries are off
        Slice: rate-limit-robustness
        Given OpenRouter client construction
        When _get_client is called
        Then max_retries is 0 and timeout is 600 seconds
        """
        ### Given
        import providers.openrouter.client as llm_openrouter

        ### When
        with patch.object(llm_openrouter, "OpenAI") as openai_cls:
            llm_openrouter._get_client()

        ### Then
        assert openai_cls.call_args.kwargs["max_retries"] == 0
        assert openai_cls.call_args.kwargs["timeout"] == 600.0


class TestExtractorOpenRouterRetryShould:
    """Verifies OpenRouter --retry-failed keeps filled rows."""

    def test_given_error_row_when_retry_failed_then_only_that_row_is_recalled(self, tmp_path, monkeypatch) -> None:
        """
        Scenario: OpenRouter --retry-failed keeps good rows
        Slice: rate-limit-robustness
        Given an OpenRouter TSV with one filled row and one 429 error row
        When _run_openrouter is called with retry_failed=True
        Then only the error row is re-called
        """
        ### Given
        import extractor
        from providers.openrouter.models import OPENROUTER_MODELS

        model_short_name = next(iter(OPENROUTER_MODELS))
        data_dir = tmp_path / "data"
        data_dir.mkdir()
        (data_dir / "playgroup_dev_in.tsv").write_text(
            "pdf1.pdf\tkeys\tocr1\tocr2\tocr3\tcombined1\n"
            "pdf2.pdf\tkeys\tocr1\tocr2\tocr3\tcombined2\n"
        )
        out = data_dir / f"playgroup_dev_extracted__openrouter__{model_short_name}.tsv"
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
        with patch("extractor.llm_openrouter.call_llm", return_value=mock_result) as call_llm:
            status = extractor._run_openrouter(model_short_name, retry_failed=True)

        ### Then
        assert status == "completed"
        assert call_llm.call_count == 1
        lines = out.read_text().splitlines()
        assert lines[0] == "charity_number=1111111"
        assert "2222222" in lines[1]
