"""
Author: Mani Sarkar
Created: 2026-12-12
Scope: Unit tests for _check_stats: orphan stats-row detection and rows_with_values
       count verification against the matching TSV file.
"""

import csv
import os
import sys

PROJECT_ROOT = os.path.join(os.path.dirname(__file__), "..")
sys.path.insert(0, PROJECT_ROOT)

import extractor  # noqa: E402


def _write_stats(path: str, rows: list[dict]) -> None:
    fieldnames = ["datetime", "provider", "model_short_name", "rows_with_values"]
    with open(path, "w", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=fieldnames, extrasaction="ignore")
        writer.writeheader()
        writer.writerows(rows)


def _write_tsv(path: str, lines: list[str]) -> None:
    with open(path, "w") as f:
        f.write("\n".join(lines) + ("\n" if lines else ""))


class TestCheckStatsShould:
    """Verifies that _check_stats catches orphan rows and count mismatches."""

    def test_given_stats_row_with_no_matching_tsv_then_missing_tsv_reported(
        self, tmp_path
    ) -> None:
        """
        Scenario: Stats row exists but the TSV file was deleted
        Slice: check-stats
        Given a stats CSV with one row for cerebras-test-model
        And no matching TSV file on disk
        When _check_stats runs
        Then one mismatch with issue=missing_tsv is returned
        """
        ### Given
        stats_path = str(tmp_path / "extraction_stats.csv")
        _write_stats(stats_path, [{"provider": "Cerebras",
                                   "model_short_name": "cerebras-test-model",
                                   "rows_with_values": "11"}])

        ### When
        mismatches = extractor._check_stats(stats_path, data_dir=str(tmp_path))

        ### Then
        assert len(mismatches) == 1
        assert mismatches[0]["issue"] == "missing_tsv"
        assert "cerebras-test-model" in mismatches[0]["tsv_path"]

    def test_given_stats_row_with_matching_tsv_and_correct_count_then_no_mismatch(
        self, tmp_path
    ) -> None:
        """
        Scenario: Stats row and TSV agree on rows_with_values
        Slice: check-stats
        Given a stats CSV claiming 2 rows_with_values
        And a TSV with exactly 2 filled rows and 1 blank row
        When _check_stats runs
        Then the result is empty (no mismatches)
        """
        ### Given
        stats_path = str(tmp_path / "extraction_stats.csv")
        _write_stats(stats_path, [{"provider": "Cerebras",
                                   "model_short_name": "cerebras-test-model",
                                   "rows_with_values": "2"}])
        tsv_path = tmp_path / "playgroup_dev_extracted__cerebras__cerebras-test-model.tsv"
        _write_tsv(str(tsv_path), ["charity_number=1", "charity_number=2", ""])

        ### When
        mismatches = extractor._check_stats(stats_path, data_dir=str(tmp_path))

        ### Then
        assert mismatches == []

    def test_given_stats_row_with_count_mismatch_then_count_mismatch_reported(
        self, tmp_path
    ) -> None:
        """
        Scenario: Stats row claims 11 filled rows but TSV only has 8
        Slice: check-stats
        Given a stats CSV claiming 11 rows_with_values
        And a TSV with only 8 filled rows and 3 error/blank rows
        When _check_stats runs
        Then one mismatch with issue=count_mismatch is returned with correct counts
        """
        ### Given
        stats_path = str(tmp_path / "extraction_stats.csv")
        _write_stats(stats_path, [{"provider": "Cerebras",
                                   "model_short_name": "cerebras-gpt-oss-120b",
                                   "rows_with_values": "11"}])
        tsv_path = tmp_path / "playgroup_dev_extracted__cerebras__cerebras-gpt-oss-120b.tsv"
        _write_tsv(str(tsv_path), [
            "charity_number=1\taddress__post_town=WARE",
            "charity_number=2",
            "charity_number=3",
            "charity_number=4",
            "error=Error code: 429 ...",
            "charity_number=6",
            "charity_number=7",
            "charity_number=8",
            "",
            "charity_number=10",
            "",
        ])

        ### When
        mismatches = extractor._check_stats(stats_path, data_dir=str(tmp_path))

        ### Then
        assert len(mismatches) == 1
        m = mismatches[0]
        assert m["issue"] == "count_mismatch"
        assert m["stats_rows_with_values"] == 11
        assert m["tsv_actual_filled"] == 8

    def test_given_missing_stats_file_then_no_mismatches_returned(
        self, tmp_path
    ) -> None:
        """
        Scenario: Stats CSV does not exist yet (fresh environment)
        Slice: check-stats
        Given no stats file on disk
        When _check_stats runs
        Then an empty list is returned (no crash, no false positives)
        """
        ### Given
        stats_path = str(tmp_path / "extraction_stats.csv")  # does not exist

        ### When
        mismatches = extractor._check_stats(stats_path, data_dir=str(tmp_path))

        ### Then
        assert mismatches == []

    def test_given_empty_stats_file_header_only_then_no_mismatches_returned(
        self, tmp_path
    ) -> None:
        """
        Scenario: Stats CSV exists but has only the header row (no model rows yet)
        Slice: check-stats
        Given a stats CSV with header only
        When _check_stats runs
        Then an empty list is returned
        """
        ### Given
        stats_path = str(tmp_path / "extraction_stats.csv")
        _write_stats(stats_path, [])  # header only, no data rows

        ### When
        mismatches = extractor._check_stats(stats_path, data_dir=str(tmp_path))

        ### Then
        assert mismatches == []

    def test_given_v7_model_name_with_double_underscores_then_tsv_path_constructed_correctly(
        self, tmp_path
    ) -> None:
        """
        Scenario: V7 model short name uses __ separator; TSV filename must match
        Slice: check-stats
        Given a V7 stats row with model_short_name v7-go-agent-v2__gpt4-1
        And a matching TSV at playgroup_dev_extracted__v7__v7-go-agent-v2__gpt4-1.tsv
        When _check_stats runs
        Then no mismatch is returned
        """
        ### Given
        stats_path = str(tmp_path / "extraction_stats.csv")
        _write_stats(stats_path, [{"provider": "V7",
                                   "model_short_name": "v7-go-agent-v2__gpt4-1",
                                   "rows_with_values": "1"}])
        tsv_path = tmp_path / "playgroup_dev_extracted__v7__v7-go-agent-v2__gpt4-1.tsv"
        _write_tsv(str(tsv_path), ["charity_number=1"])

        ### When
        mismatches = extractor._check_stats(stats_path, data_dir=str(tmp_path))

        ### Then
        assert mismatches == []
