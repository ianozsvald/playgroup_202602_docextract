"""
Author: Mani Sarkar
Created: 2026-12-12
Scope: Unit tests for the Cerebras retry-failed helpers in extractor.py: which TSV rows are retried,
and how a merged TSV is counted for the stats row.
"""

import os
import sys

PROJECT_ROOT = os.path.join(os.path.dirname(__file__), "..")
sys.path.insert(0, PROJECT_ROOT)

import extractor  # noqa: E402


class TestCerebrasFailedRowIndices:
    """Scenario: a retry must re-call exactly the rows that have no values yet."""

    def test_error_and_blank_rows_are_selected_for_retry(self) -> None:
        """
        Scenario: rows that failed with a 429 error or came back blank are retried.
        Slice: error lines and blank lines are both included; filled rows are excluded.
        """
        ### Given
        tsv_lines = [
            "address__post_town=WARE\tcharity_number=1",
            "error=Error code: 429 ...",
            "",
            "address__post_town=LONDON",
        ]

        ### When
        indices = extractor._cerebras_failed_row_indices(tsv_lines)

        ### Then
        assert indices == {1, 2}

    def test_fully_populated_file_selects_no_rows(self) -> None:
        """
        Scenario: a TSV where every row has values has nothing to retry.
        Slice: no error or blank lines yields an empty set.
        """
        ### Given
        tsv_lines = ["charity_number=1", "address__post_town=WARE"]

        ### When
        indices = extractor._cerebras_failed_row_indices(tsv_lines)

        ### Then
        assert indices == set()


class TestCerebrasTsvCounts:
    """Scenario: stats must reflect the merged TSV, not just the rows retried in one run."""

    def test_counts_filled_rows_empty_rows_and_field_fill(self) -> None:
        """
        Scenario: a merged file with two filled rows, one error and one blank row.
        Slice: rows_with_values, rows_empty and per-field counts all come from the file.
        """
        ### Given
        tsv_lines = [
            "charity_number=1\taddress__post_town=WARE",
            "error=429 quota",
            "charity_number=2",
            "",
        ]

        ### When
        with_values, empty, field_counts = extractor._cerebras_tsv_counts(tsv_lines)

        ### Then
        assert with_values == 2
        assert empty == 2
        assert field_counts == {"charity_number": 2, "address__post_town": 1}


class TestSharedSyncRetryHelpers:
    """Scenario: OpenRouter and Google reuse the same failed-row selection as Cerebras."""

    def test_shared_helper_matches_cerebras_selection(self) -> None:
        """
        Scenario: shared helper selects the same retry rows
        Slice: rate-limit-robustness
        Given a TSV with a filled row, an error row, and a blank row
        When _sync_failed_row_indices is called
        Then it matches the Cerebras helper
        """
        ### Given
        tsv_lines = ["charity_number=1", "error=429", ""]

        ### When / Then
        assert extractor._sync_failed_row_indices(tsv_lines) == extractor._cerebras_failed_row_indices(tsv_lines)

    def test_retry_state_skips_when_every_row_has_values(self, tmp_path) -> None:
        """
        Scenario: retry-failed with a complete TSV is a no-op
        Slice: rate-limit-robustness
        Given an existing TSV whose rows all have values
        When _sync_retry_state is called with retry_failed=True
        Then the status is skipped
        """
        ### Given
        out = tmp_path / "out.tsv"
        out.write_text("charity_number=1\ncharity_number=2\n")

        ### When
        status, retry_rows, prior = extractor._sync_retry_state(
            str(out), True, "Google", "google-gemini-4-argon"
        )

        ### Then
        assert status == "skipped"
        assert retry_rows is None
        assert prior == ["charity_number=1", "charity_number=2"]
