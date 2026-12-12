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
