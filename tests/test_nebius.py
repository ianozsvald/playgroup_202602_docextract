"""
Author: Mani Sarkar
Created: 2026-12-20
Scope: Unit tests for the Nebius Token Factory client: timeout retry, Retry-After,
       SDK retry disable, and the raised request timeout.
"""

from types import SimpleNamespace
from unittest.mock import MagicMock, patch


def _fake_chat_response(text: str, prompt_tokens: int = 10, completion_tokens: int = 5):
    return SimpleNamespace(
        choices=[SimpleNamespace(message=SimpleNamespace(content=text))],
        usage=SimpleNamespace(prompt_tokens=prompt_tokens, completion_tokens=completion_tokens),
    )


class TestNebiusClientShould:
    """Verifies Nebius retry and timeout handling."""

    def test_given_timeout_then_success_when_call_llm_runs_then_retries(self, monkeypatch) -> None:
        """
        Scenario: Request timed out is retried
        Slice: rate-limit-robustness
        Given a Nebius client that times out once and then succeeds
        When call_llm runs
        Then the extracted JSON is returned after one backoff wait
        """
        ### Given
        import providers.nebius.client as llm_nebius

        monkeypatch.setenv("NEBIUS_TOKEN_FACTORY_KEY", "test-key")
        client = MagicMock()
        client.chat.completions.create.side_effect = [
            Exception("Request timed out."),
            _fake_chat_response('```\n{"charity_number": "1132766"}\n```'),
        ]

        ### When
        with patch.object(llm_nebius, "_get_client", return_value=client), \
             patch.object(llm_nebius, "_pace_before_call"), \
             patch("utils.time.sleep") as mock_sleep:
            result = llm_nebius.call_llm(
                "nebius-deepseek-ai/DeepSeek-V4-Pro-0813", "PROMPT ", "doc text"
            )

        ### Then
        assert "1132766" in result["text"]
        mock_sleep.assert_called_once_with(10)

    def test_given_client_built_when_created_then_timeout_and_sdk_retries_set(self, monkeypatch) -> None:
        """
        Scenario: Nebius client uses a 300s timeout and disables SDK retries
        Slice: rate-limit-robustness
        Given a Nebius API key
        When _get_client is called
        Then timeout is 300s and max_retries is 0
        """
        ### Given
        import providers.nebius.client as llm_nebius

        monkeypatch.setenv("NEBIUS_TOKEN_FACTORY_KEY", "test-key")

        ### When
        with patch.object(llm_nebius, "OpenAI") as openai_cls:
            llm_nebius._get_client()

        ### Then
        assert openai_cls.call_args.kwargs["timeout"] == 300.0
        assert openai_cls.call_args.kwargs["max_retries"] == 0
