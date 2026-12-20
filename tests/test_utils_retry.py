"""
Author: Mani Sarkar
Created: 2026-12-20
Scope: Unit tests for shared sync-client retry helpers: Retry-After parsing,
       timeout/connection retries, and non-retryable 400/404 errors.
"""

from types import SimpleNamespace

import pytest


class TestRetryAfterSecsShould:
    """Verifies Retry-After header parsing for 429 responses."""

    def test_given_retry_after_header_when_parsed_then_seconds_returned(self) -> None:
        """
        Scenario: 429 exception carries Retry-After: 45
        Slice: rate-limit-robustness
        Given an exception whose response headers contain retry-after: 45
        When retry_after_secs is called
        Then 45 is returned
        """
        ### Given
        import utils

        exc = SimpleNamespace(response=SimpleNamespace(headers={"retry-after": "45"}))

        ### When
        result = utils.retry_after_secs(exc)

        ### Then
        assert result == 45

    def test_given_exception_without_response_when_parsed_then_none_returned(self) -> None:
        """
        Scenario: Exception has no response attribute
        Slice: rate-limit-robustness
        Given a plain exception with no response
        When retry_after_secs is called
        Then None is returned
        """
        ### Given
        import utils

        exc = Exception("503 service unavailable")

        ### When
        result = utils.retry_after_secs(exc)

        ### Then
        assert result is None


class TestCallWithBackoffShould:
    """Verifies shared retry markers and non-retryable client errors."""

    def test_given_timeout_error_when_retried_then_default_backoff_used(self, monkeypatch) -> None:
        """
        Scenario: Request timed out is retryable
        Slice: rate-limit-robustness
        Given a call that times out once and then succeeds
        When call_with_backoff runs with the shared sync retry markers
        Then it waits the default 10s and returns the successful result
        """
        ### Given
        import utils

        sleeps: list[float] = []
        monkeypatch.setattr(utils.time, "sleep", lambda s: sleeps.append(s))
        attempt = [0]

        def flaky():
            attempt[0] += 1
            if attempt[0] < 2:
                raise Exception("Request timed out.")
            return "ok"

        ### When
        result = utils.call_with_backoff(
            flaky, "test", "model", retry_markers=utils.SYNC_RETRY_MARKERS
        )

        ### Then
        assert result == "ok"
        assert sleeps == [10]

    def test_given_connection_error_when_retried_then_call_succeeds_on_retry(self, monkeypatch) -> None:
        """
        Scenario: Transient connection drop is retryable
        Slice: rate-limit-robustness
        Given a call that raises Connection error once and then succeeds
        When call_with_backoff runs with the shared sync retry markers
        Then the second attempt succeeds
        """
        ### Given
        import utils

        monkeypatch.setattr(utils.time, "sleep", lambda s: None)
        attempt = [0]

        def flaky():
            attempt[0] += 1
            if attempt[0] < 2:
                raise Exception("Connection error.")
            return "ok"

        ### When
        result = utils.call_with_backoff(
            flaky, "test", "model", retry_markers=utils.SYNC_RETRY_MARKERS
        )

        ### Then
        assert result == "ok"
        assert attempt[0] == 2

    def test_given_429_with_retry_after_when_backoff_runs_then_header_wait_used(self, monkeypatch) -> None:
        """
        Scenario: Retry-After overrides exponential backoff
        Slice: rate-limit-robustness
        Given a 429 whose Retry-After header is 30
        When call_with_backoff uses retry_after_secs
        Then it sleeps 30 seconds rather than the default 10
        """
        ### Given
        import utils

        sleeps: list[float] = []
        monkeypatch.setattr(utils.time, "sleep", lambda s: sleeps.append(s))
        attempt = [0]
        exc = Exception("429 rate limited")
        exc.response = SimpleNamespace(headers={"Retry-After": "30"})

        def flaky():
            attempt[0] += 1
            if attempt[0] < 2:
                raise exc
            return "ok"

        ### When
        result = utils.call_with_backoff(
            flaky,
            "test",
            "model",
            retry_markers=utils.SYNC_RETRY_MARKERS,
            get_retry_wait_secs=utils.retry_after_secs,
        )

        ### Then
        assert result == "ok"
        assert sleeps == [30]

    @pytest.mark.parametrize("message", [
        "Error code: 400 - invalid model ID",
        "Error code: 404 - No endpoints found",
    ])
    def test_given_non_retryable_http_error_when_called_then_raised_immediately(
        self, monkeypatch, message
    ) -> None:
        """
        Scenario: 400 and 404 are not retried
        Slice: rate-limit-robustness
        Given a call that fails with a 400 or 404
        When call_with_backoff runs with the shared sync retry markers
        Then the error is raised without sleeping
        """
        ### Given
        import utils

        sleeps: list[float] = []
        monkeypatch.setattr(utils.time, "sleep", lambda s: sleeps.append(s))

        def boom():
            raise Exception(message)

        ### When / Then
        with pytest.raises(Exception, match="Error code: 40"):
            utils.call_with_backoff(
                boom, "test", "model", retry_markers=utils.SYNC_RETRY_MARKERS
            )
        assert sleeps == []
