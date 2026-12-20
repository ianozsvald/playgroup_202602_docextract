"""
Author: Auto
Created: 2026-12-20
Scope: Fireworks model sync — extraction-only filter, registry keys, stub metadata.
"""

from providers.fireworks.sync import (
    get_account_id,
    is_extraction_model,
    make_stub,
    new_model_records,
    registry_key,
)


class TestFireworksSyncShould:
    """Verifies which live Fireworks ids become registry stubs."""

    def test_given_chat_model_id_when_filtered_then_it_is_kept(self) -> None:
        """
        Scenario: Chat/instruct models are eligible for extraction stubs
        Slice: fireworks-provider
        Given a Fireworks chat model id
        When the extraction filter runs
        Then the model is kept
        """
        ### Given
        model_id = "accounts/fireworks/models/glm-5p3-flash"

        ### When
        kept = is_extraction_model(model_id)

        ### Then
        assert kept is True, f"Expected {model_id} to be kept for extraction"

    def test_given_embedding_id_when_filtered_then_it_is_skipped(self) -> None:
        """
        Scenario: Embedding models cannot return extraction JSON
        Slice: fireworks-provider
        Given a Fireworks embedding model id
        When the extraction filter runs
        Then the model is skipped
        """
        ### Given
        model_id = "accounts/fireworks/models/nomic-embed-text-v1.5"

        ### When
        kept = is_extraction_model(model_id)

        ### Then
        assert kept is False, f"Expected {model_id} to be skipped"

    def test_given_router_id_when_filtered_then_it_is_skipped(self) -> None:
        """
        Scenario: Spot/flex routers are not extraction catalog models
        Slice: fireworks-provider
        Given a Fireworks router model id
        When the extraction filter runs
        Then the model is skipped
        """
        ### Given
        model_id = "accounts/fireworks/routers/glm-5p3-flash-spot"

        ### When
        kept = is_extraction_model(model_id)

        ### Then
        assert kept is False, f"Expected {model_id} to be skipped"

    def test_given_reranker_id_when_filtered_then_it_is_skipped(self) -> None:
        """
        Scenario: Rerankers are not document extractors
        Slice: fireworks-provider
        Given a Fireworks reranker model id
        When the extraction filter runs
        Then the model is skipped
        """
        ### Given
        model_id = "accounts/fireworks/models/qwen3-reranker-8b"

        ### When
        kept = is_extraction_model(model_id)

        ### Then
        assert kept is False, f"Expected {model_id} to be skipped"

    def test_given_full_resource_name_when_keyed_then_prefix_and_slug_are_used(self) -> None:
        """
        Scenario: Registry keys drop the accounts/fireworks/models/ prefix
        Slice: fireworks-provider
        Given a full Fireworks resource name
        When a registry key is built
        Then the key is fireworks-<slug>
        """
        ### Given
        model_id = "accounts/fireworks/models/glm-5p3-flash"

        ### When
        key = registry_key(model_id)

        ### Then
        assert key == "fireworks-glm-5p3-flash"

    def test_given_already_mapped_api_id_when_diffing_then_it_is_not_new(self) -> None:
        """
        Scenario: API ids already stored under a registry key are not duplicated
        Slice: fireworks-provider
        Given glm-5p3-flash already mapped as fireworks-glm-5p3-flash
        When new records are computed
        Then that API id is not treated as new
        """
        ### Given
        records = [{"id": "accounts/fireworks/models/glm-5p3-flash", "ctx": 1_048_576}]
        registry = {
            "fireworks-glm-5p3-flash": {"model": "accounts/fireworks/models/glm-5p3-flash"},
        }

        ### When
        fresh = new_model_records(records, registry)

        ### Then
        assert fresh == [], f"Expected no new records, got {fresh}"

    def test_given_api_ctx_when_stub_built_then_ctx_is_copied(self) -> None:
        """
        Scenario: Stubs copy the live context window when the API provides it
        Slice: fireworks-provider
        Given an API record with contextLength
        When a stub is built
        Then ctx is that integer and prices start at 0
        """
        ### Given
        record = {
            "id": "accounts/fireworks/models/glm-5p3-flash",
            "ctx": 1_048_576,
            "price_in": 0,
            "price_out": 0,
            "multimodal": False,
        }

        ### When
        stub = make_stub(record)

        ### Then
        assert stub["ctx"] == 1_048_576
        assert stub["model"] == "accounts/fireworks/models/glm-5p3-flash"
        assert stub["price_in"] == 0 and stub["price_out"] == 0

    def test_given_legacy_account_env_when_read_then_fallback_is_used(self, monkeypatch) -> None:
        """
        Scenario: Existing FIREWORK_ACCOUNT_ID still works
        Slice: fireworks-provider
        Given FIREWORKS_ACCOUNT_ID is unset and FIREWORK_ACCOUNT_ID is set
        When the account id is read
        Then the legacy value is returned
        """
        ### Given
        monkeypatch.delenv("FIREWORKS_ACCOUNT_ID", raising=False)
        monkeypatch.setenv("FIREWORK_ACCOUNT_ID", "legacy-account")

        ### When
        account_id = get_account_id()

        ### Then
        assert account_id == "legacy-account"
