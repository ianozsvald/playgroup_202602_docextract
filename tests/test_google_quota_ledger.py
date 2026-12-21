"""
Author: Mani Sarkar
Created: 2026-12-21
Scope: Unit tests for the Google quota-block ledger: a daily-limit 429 is recorded
       until midnight Pacific, and a blocked model fails fast without calling the API.
"""

from datetime import datetime, timezone
from pathlib import Path

import pytest


DAILY_MSG = (
    "Rate limit exceeded for model gemini-omni-1.2-flash (limit: 40 requests per day "
    "on Tier 1). Please retry in 5h49m57s."
)


@pytest.fixture
def ledger(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """Point the quota ledger at a temp file so tests never touch data/."""
    import providers.google.client as client

    path = tmp_path / "google_quota_blocks.json"
    monkeypatch.setattr(client, "QUOTA_STATE_PATH", path)
    return path


class TestQuotaLedgerShould:
    """Verifies blocks are recorded, respected, and reset at the right time."""

    def test_given_morning_utc_when_next_reset_computed_then_midnight_pacific_returned(
        self, ledger: Path
    ) -> None:
        """
        Scenario: a daily limit is hit at 10:00 UTC on 21 Dec 2026 (02:00 Pacific)
        Slice: google-quota-ledger
        Given a moment on 21 Dec at 10:00 UTC
        When the next daily reset is computed
        Then it is midnight Pacific on 22 Dec, which is 08:00 UTC
        """
        ### Given
        import providers.google.client as client

        now = datetime(2026, 12, 21, 10, 0, tzinfo=timezone.utc)

        ### When
        reset = client._next_pacific_midnight(now)

        ### Then
        assert reset == datetime(2026, 12, 22, 8, 0, tzinfo=timezone.utc).timestamp()

    def test_given_recorded_block_when_checked_then_model_reported_blocked(
        self, ledger: Path
    ) -> None:
        """
        Scenario: a block was recorded a moment ago
        Slice: google-quota-ledger
        Given a block recorded for a model
        When its block is checked
        Then the expiry time is returned
        """
        ### Given
        import providers.google.client as client

        client._record_quota_block("google-gemini-x", DAILY_MSG)

        ### When
        blocked = client._blocked_until("google-gemini-x")

        ### Then
        assert blocked is not None

    def test_given_blocked_model_when_call_llm_runs_then_raises_without_api_call(
        self, ledger: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """
        Scenario: a blocked model is asked for a row
        Slice: google-quota-ledger
        Given a model with an active recorded block
        When call_llm is called for it
        Then QuotaExceeded is raised and the real request path is never entered
        """
        ### Given
        import providers.google.client as client
        import utils

        client._record_quota_block("google-gemini-x", DAILY_MSG)

        def must_not_run(*_args: object, **_kwargs: object) -> None:
            raise AssertionError("API path was entered for a blocked model")

        monkeypatch.setattr(client, "_call_llm", must_not_run)

        ### When / Then
        with pytest.raises(utils.QuotaExceeded):
            client.call_llm("google-gemini-x", "prompt", "text")

    def test_given_no_ledger_file_when_checked_then_no_block_reported(self, ledger: Path) -> None:
        """
        Scenario: a fresh checkout with no ledger file yet
        Slice: google-quota-ledger
        Given no ledger file exists
        When a model's block is checked
        Then no block is reported
        """
        ### Given
        import providers.google.client as client

        ### When
        blocked = client._blocked_until("google-gemini-x")

        ### Then
        assert blocked is None
