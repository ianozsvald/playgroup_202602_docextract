"""
Author: Auto
Created: 2026-12-20
Scope: Registry keys with `/` must resolve to TSV `__` names in score.py and playground.py.
"""

import csv
import os
import sys

PROJECT_ROOT = os.path.join(os.path.dirname(__file__), "..")
sys.path.insert(0, PROJECT_ROOT)

from playground import load_extraction_stats, load_model_meta  # noqa: E402
from score import _load_stats, _model_cfg_for_tag, score_all_models  # noqa: E402


class TestModelKeyAliasesShould:
    """Verifies slash registry keys resolve to the double-underscore TSV names."""

    def test_given_slash_stats_key_when_loaded_then_tsv_alias_keeps_elapsed(self, tmp_path) -> None:
        """
        Scenario: Nebius stats rows stay findable after filename sanitising
        Slice: fireworks-provider
        Given extraction_stats.csv stores a Nebius registry key with a slash
        When score.py loads stats
        Then the TSV `__` name returns the same elapsed time
        """
        ### Given
        stats_path = tmp_path / "extraction_stats.csv"
        call_log_path = tmp_path / "extraction_call_log.csv"
        with stats_path.open("w", newline="") as handle:
            writer = csv.DictWriter(
                handle,
                fieldnames=["model_short_name", "total_elapsed_secs", "total_cost_usd"],
            )
            writer.writeheader()
            writer.writerow({
                "model_short_name": "nebius-Qwen/Qwen3.8-27B",
                "total_elapsed_secs": "100.14",
                "total_cost_usd": "0.0",
            })
        call_log_path.write_text("model_short_name,status,elapsed_secs,prompt_tokens,completion_tokens,cost_usd\n")

        ### When
        stats = _load_stats(str(stats_path), str(call_log_path))

        ### Then
        assert stats["nebius-Qwen__Qwen3.8-27B"]["elapsed_secs"] == 100.14

    def test_given_nebius_tsv_name_when_mod_tag_resolved_then_registry_cfg_is_found(self) -> None:
        """
        Scenario: Leaderboard Mod column uses the registry after slash sanitising
        Slice: fireworks-provider
        Given a Nebius TSV model name with `__` instead of `/`
        When the model config is resolved
        Then the multimodal Nebius VL registry entry is found
        """
        ### When
        cfg = _model_cfg_for_tag("nebius-nvidia__Nemotron-3.5-Super-VL")

        ### Then
        assert cfg is not None
        assert cfg.get("multimodal") is True

    def test_given_scored_nebius_tsv_when_leaderboard_built_then_elapsed_time_is_present(self) -> None:
        """
        Scenario: Scored Nebius rows keep recorded extraction time
        Slice: fireworks-provider
        Given Nebius TSVs use `__` names and extraction_stats.csv uses `/` keys
        When the leaderboard is scored
        Then at least one Nebius row has a positive elapsed time
        """
        ### When
        results = score_all_models("data/playgroup_dev_expected.tsv")
        nebius = [row for row in results if row["provider"] == "nebius"]

        ### Then
        assert nebius, "expected scored Nebius TSV rows"
        missing = [row["model_name"] for row in nebius if not row.get("elapsed_secs")]
        assert missing == []

    def test_given_playground_loaders_when_read_then_nebius_tsv_names_resolve(self) -> None:
        """
        Scenario: Playground Rankings looks up Nebius time and metadata by TSV name
        Slice: fireworks-provider
        Given playground model ids come from TSV filenames with `__`
        When stats and metadata are loaded
        Then the Nebius TSV names have elapsed time and registry metadata
        """
        ### When
        stats = load_extraction_stats()
        meta = load_model_meta()

        ### Then
        assert stats["nebius-Qwen__Qwen3.8-27B"]["total_elapsed_secs"] > 0
        assert "nebius-nvidia__Nemotron-3.5-Super-VL" in meta
        assert meta["nebius-nvidia__Nemotron-3.5-Super-VL"]["multimodal"] is True
        slash_stats = [name for name in stats if name.startswith("nebius-") and "/" in name]
        assert slash_stats == []
