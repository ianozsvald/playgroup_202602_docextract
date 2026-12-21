"""
Author: Mani Sarkar
Created: 2026-12-21
Scope: Unit tests for the 429 retry-hint parser and the fail-fast rule in
       utils.call_with_backoff: daily limits and long waits stop instead of sleeping.
"""

import pytest


DAILY_MSG = (
    "Rate limit exceeded for model gemini-omni-1.2-flash (limit: 40 requests per day "
    "on Tier 1). Please retry in 5h49m57s or upgrade your tier."
)
SHORT_MSG = "Error code: 429 - retryDelay': '32s'"


class TestParseRetryHintShould:
    """Verifies the retry hint and daily-limit flag are read from error text."""

    def test_given_daily_limit_message_when_parsed_then_wait_and_daily_flag_returned(self) -> None:
        """
        Scenario: omni daily limit message with a 5h49m57s hint
        Slice: quota-retry-hints
        Given the daily-limit 429 message
        When parse_retry_hint runs
        Then the wait is 5h49m57s in seconds and the daily flag is set
        """
        ### Given
        import utils

        ### When
        wait, is_daily = utils.parse_retry_hint(DAILY_MSG)

        ### Then
        assert wait == 5 * 3600 + 49 * 60 + 57
        assert is_daily is True

    def test_given_retry_delay_field_when_parsed_then_seconds_returned_not_daily(self) -> None:
        """
        Scenario: per-minute 429 with a retryDelay field
        Slice: quota-retry-hints
        Given an error carrying retryDelay '32s'
        When parse_retry_hint runs
        Then 32 is returned and the daily flag is clear
        """
        ### Given
        import utils

        ### When
        wait, is_daily = utils.parse_retry_hint(SHORT_MSG)

        ### Then
        assert wait == 32
        assert is_daily is False

    def test_given_no_hint_when_parsed_then_wait_is_none(self) -> None:
        """
        Scenario: a plain 429 with no retry information
        Slice: quota-retry-hints
        Given a message with no retry hint or daily wording
        When parse_retry_hint runs
        Then wait is None and the daily flag is clear
        """
        ### Given
        import utils

        ### When
        wait, is_daily = utils.parse_retry_hint("Error code: 429 Too Many Requests")

        ### Then
        assert wait is None
        assert is_daily is False


class TestCallWithBackoffFailFastShould:
    """Verifies daily and long waits raise QuotaExceeded instead of sleeping."""

    def test_given_daily_limit_when_call_with_backoff_runs_then_raises_without_sleeping(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """
        Scenario: omni daily limit on the first attempt
        Slice: quota-retry-hints
        Given a call that always returns the daily-limit 429
        When call_with_backoff runs
        Then QuotaExceeded is raised on the first attempt and no sleep happens
        """
        ### Given
        import utils

        sleeps: list[float] = []
        monkeypatch.setattr(utils.time, "sleep", lambda s: sleeps.append(s))

        def always_daily() -> None:
            raise RuntimeError(DAILY_MSG)

        ### When / Then
        with pytest.raises(utils.QuotaExceeded):
            utils.call_with_backoff(always_daily, label="Test", model_name="m")
        assert sleeps == []

    def test_given_wait_over_cap_when_call_with_backoff_runs_then_raises_without_sleeping(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """
        Scenario: server asks for a 20-minute wait (over the 5-minute cap)
        Slice: quota-retry-hints
        Given a 429 whose retryDelay is 1200s
        When call_with_backoff runs
        Then QuotaExceeded is raised and no sleep happens
        """
        ### Given
        import utils

        sleeps: list[float] = []
        monkeypatch.setattr(utils.time, "sleep", lambda s: sleeps.append(s))

        def long_wait() -> None:
            raise RuntimeError("Error code: 429 retryDelay': '1200s'")

        ### When / Then
        with pytest.raises(utils.QuotaExceeded):
            utils.call_with_backoff(long_wait, label="Test", model_name="m")
        assert sleeps == []

    def test_given_short_hint_when_call_with_backoff_runs_then_retries_and_succeeds(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """
        Scenario: a 32s per-minute hint on the first attempt, success on the second
        Slice: quota-retry-hints
        Given a call that fails once with retryDelay 32s then succeeds
        When call_with_backoff runs
        Then it sleeps 32s once and returns the success value
        """
        ### Given
        import utils

        sleeps: list[float] = []
        monkeypatch.setattr(utils.time, "sleep", lambda s: sleeps.append(s))
        outcomes = [RuntimeError(SHORT_MSG), "ok"]

        def flaky() -> str:
            result = outcomes.pop(0)
            if isinstance(result, Exception):
                raise result
            return result

        ### When
        result = utils.call_with_backoff(flaky, label="Test", model_name="m")

        ### Then
        assert result == "ok"
        assert sleeps == [32]
