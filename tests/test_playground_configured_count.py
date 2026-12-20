"""
Author: Auto
Created: 2026-12-20
Scope: Provider Analysis must count unique configured models, not slash-aliased duplicates.
"""

from pathlib import Path


class TestPlaygroundConfiguredCountShould:
    """Verifies the Provider Analysis configured-model count matches the catalog."""

    def test_given_slash_aliased_model_meta_when_provider_configured_count_rendered_then_catalog_models_are_used(self) -> None:
        """
        Scenario: Slash registry keys must not inflate Models configured
        Slice: fireworks-provider
        Given playground metadata aliases `/` registry keys onto TSV `__` names
        When Provider Analysis renders the Models configured card
        Then the count uses catalogModels(), which skips slash keys
        """
        ### Given
        src = Path("playground.py").read_text()
        start = src.index("function renderProviderAnalysis")
        end = src.index("\nfunction ", start + 1)
        chunk = src[start:end]

        ### When
        uses_catalog = "const totalConfigured = catalogModels().length" in chunk
        uses_raw_meta_len = "Object.keys(RAW.model_meta||{}).length" in chunk

        ### Then
        assert uses_catalog
        assert not uses_raw_meta_len

    def test_given_seven_backends_when_provider_stats_bar_rendered_then_each_backend_has_a_card(self) -> None:
        """
        Scenario: Provider Analysis names every current backend
        Slice: fireworks-provider
        Given the playground tracks seven extraction backends
        When Provider Analysis renders the stats bar
        Then Google, Cerebras, Nebius, and Fireworks each have a scored-model card
        """
        ### Given
        src = Path("playground.py").read_text()
        start = src.index("function renderProviderAnalysis")
        end = src.index("\nfunction ", start + 1)
        chunk = src[start:end]

        ### When
        labels = ["Google DeepMind", "Cerebras", "Nebius", "Fireworks AI"]

        ### Then
        for label in labels:
            assert label in chunk

    def test_given_unrun_fireworks_registry_keys_when_provider_summary_built_then_only_scored_providers_are_listed(self) -> None:
        """
        Scenario: Unrun Fireworks stubs must not appear as a scored provider
        Slice: fireworks-provider
        Given registry metadata backfills Fireworks keys before any Fireworks TSV exists
        When Rankings Provider Summary and Provider Analysis aggregates are built
        Then providerAggRows uses scoredProviders(), not every catalog provider
        """
        ### Given
        src = Path("playground.py").read_text()

        ### When
        has_scored_helper = "function scoredProviders()" in src
        agg_start = src.index("function providerAggRows")
        agg_end = src.index("\nfunction ", agg_start + 1)
        agg_chunk = src[agg_start:agg_end]
        rankings_start = src.index("function renderRankings")
        rankings_end = src.index("\nfunction ", rankings_start + 1)
        rankings_chunk = src[rankings_start:rankings_end]

        ### Then
        assert has_scored_helper
        assert "return scoredProviders().sort().map(p=>{" in agg_chunk
        assert "return allProviders().sort().map(p=>{" not in agg_chunk
        assert "const providers = scoredProviders()" in rankings_chunk
