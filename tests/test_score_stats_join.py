"""
Author: Auto
Created: 2026-12-20
Scope: Score and playground model-id joins when TSV filenames use `__` and CSV/registry keys use `/`.
"""

from score import _alias_model_name, _lookup_model_map, _model_cfg_for_tag


class TestScoreStatsJoinShould:
    """Verifies Nebius leaderboard time/cost lookup across slash and double-underscore ids."""

    def test_given_slash_registry_key_when_aliased_then_filename_id_uses_double_underscore(self) -> None:
        """
        Scenario: Nebius registry keys become TSV ids
        Given a Nebius registry key with a slash
        When the filename alias is computed
        Then the slash becomes a double underscore
        """
        ### Given
        registry_key = "nebius-zai-org/GLM-5.2"

        ### When
        alias = _alias_model_name(registry_key)

        ### Then
        assert alias == "nebius-zai-org__GLM-5.2"

    def test_given_tsv_id_when_stats_keyed_by_slash_then_elapsed_time_is_found(self) -> None:
        """
        Scenario: Leaderboard joins extraction_stats.csv to TSV model ids
        Given stats keyed by the Nebius registry slash name
        When lookup uses the TSV double-underscore id
        Then the CSV elapsed time is returned
        """
        ### Given
        stats = {
            "nebius-zai-org/GLM-5.2": {"elapsed_secs": 176.94, "cost_usd": 0.0},
        }

        ### When
        found = _lookup_model_map(stats, "nebius-zai-org__GLM-5.2")

        ### Then
        assert found["elapsed_secs"] == 176.94

    def test_given_tsv_id_when_config_resolved_then_nebius_registry_entry_is_found(self) -> None:
        """
        Scenario: Leaderboard Mod column resolves Nebius TSV ids
        Given a scored Nebius TSV id with a double underscore
        When config is resolved for the Mod tag
        Then the slash registry entry is returned
        """
        ### Given
        tsv_id = "nebius-zai-org__GLM-5.2"

        ### When
        cfg = _model_cfg_for_tag(tsv_id)

        ### Then
        assert cfg is not None
        assert cfg.get("model")
