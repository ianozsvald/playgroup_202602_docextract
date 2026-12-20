"""
Author: Auto
Created: 2026-12-20
Scope: Fireworks model sync — extraction-only filter, registry keys, stub metadata.
"""

from unittest.mock import patch

from providers.fireworks.sync import (
    _get_api_key,
    append_stubs,
    fetch_model_records,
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

    def test_given_missing_api_ctx_when_stub_built_then_conservative_fallback_is_used(self) -> None:
        """
        Scenario: Missing live contextLength still leaves truncation enabled
        Slice: fireworks-provider
        Given an API record with no usable context window
        When a stub is built
        Then ctx is the conservative 262144 fallback
        """
        ### Given
        record = {
            "id": "accounts/fireworks/models/qwen3p8-max",
            "ctx": None,
            "price_in": 0,
            "price_out": 0,
            "multimodal": True,
        }

        ### When
        stub = make_stub(record)

        ### Then
        assert stub["ctx"] == 262144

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

    def test_given_legacy_api_key_env_when_read_then_fallback_is_used(self, monkeypatch) -> None:
        """
        Scenario: Existing FIREWORK_API_KEY still works for sync
        Slice: fireworks-provider
        Given FIREWORKS_API_KEY is unset and FIREWORK_API_KEY is set
        When the sync API key is read
        Then the legacy value is returned
        """
        ### Given
        monkeypatch.delenv("FIREWORKS_API_KEY", raising=False)
        monkeypatch.setenv("FIREWORK_API_KEY", "legacy-key")

        ### When
        api_key = _get_api_key()

        ### Then
        assert api_key == "legacy-key"

    def test_given_both_api_key_envs_when_read_then_fireworks_api_key_is_preferred(self, monkeypatch) -> None:
        """
        Scenario: FIREWORKS_API_KEY wins when both names are set for sync
        Slice: fireworks-provider
        Given FIREWORKS_API_KEY and FIREWORK_API_KEY are both set
        When the sync API key is read
        Then the preferred FIREWORKS_API_KEY value is returned
        """
        ### Given
        monkeypatch.setenv("FIREWORKS_API_KEY", "preferred-key")
        monkeypatch.setenv("FIREWORK_API_KEY", "legacy-key")

        ### When
        api_key = _get_api_key()

        ### Then
        assert api_key == "preferred-key"

    def test_given_populated_registry_file_when_stubs_appended_then_starter_entry_survives(self, tmp_path) -> None:
        """
        Scenario: Re-running the sync never removes or overwrites a hand-priced starter
        Slice: fireworks-provider
        Given a registry with a hand-priced fireworks-glm-5p3-flash entry
        When a new model record is appended
        Then the hand-priced entry keeps its price and the new stub is added
        """
        ### Given
        path = tmp_path / "config_models_fireworks.py"
        path.write_text(
            "FIREWORKS_MODELS: dict[str, dict] = {\n"
            '    "fireworks-glm-5p3-flash": {\n'
            '        "model": "accounts/fireworks/models/glm-5p3-flash",\n'
            '        "price_in": 0.10,\n'
            "    },\n"
            "}\n"
        )

        ### When
        append_stubs(str(path), [{"id": "accounts/fireworks/models/qwen3-8b"}])

        ### Then
        namespace: dict = {}
        exec(compile(path.read_text(), str(path), "exec"), namespace)
        assert namespace["FIREWORKS_MODELS"]["fireworks-glm-5p3-flash"]["price_in"] == 0.10
        assert "fireworks-qwen3-8b" in namespace["FIREWORKS_MODELS"]

    def test_given_inference_alias_absent_from_catalog_when_fetched_then_it_is_kept(self) -> None:
        """
        Scenario: Dated inference aliases that still serve chat are registered
        Slice: fireworks-provider
        Given a serverless catalog plus an inference-only chat alias
        When live model records are fetched
        Then the alias is included and on-demand catalog ids stay out
        """
        ### Given
        serverless = [{
            "id": "accounts/fireworks/models/minimax-m4",
            "ctx": 1048576,
            "price_in": 0,
            "price_out": 0,
            "multimodal": True,
            "supports_serverless": True,
        }]
        full_catalog = serverless + [{
            "id": "accounts/fireworks/models/gpt-oss-120b",
            "ctx": 131072,
            "price_in": 0,
            "price_out": 0,
            "multimodal": False,
            "supports_serverless": False,
        }]
        inference = [
            {"id": "accounts/fireworks/models/minimax-m4", "ctx": 1048576, "price_in": 0, "price_out": 0, "multimodal": True},
            {"id": "accounts/fireworks/models/minimax-m4-1209", "ctx": 1048576, "price_in": 0, "price_out": 0, "multimodal": True},
            {"id": "accounts/fireworks/models/gpt-oss-120b", "ctx": 131072, "price_in": 0, "price_out": 0, "multimodal": False},
            {"id": "accounts/fireworks/routers/glm-5p3-flash-spot", "ctx": 1048576, "price_in": 0, "price_out": 0, "multimodal": True},
        ]

        def fake_management(api_key, account_id, serverless_only=True):
            return serverless if serverless_only else full_catalog

        ### When
        with patch("providers.fireworks.sync.fetch_management_records", side_effect=fake_management), \
             patch("providers.fireworks.sync.fetch_inference_records", return_value=inference), \
             patch("providers.fireworks.sync.get_account_id", return_value=None):
            records = fetch_model_records("test-key")

        ### Then
        ids = [record["id"] for record in records]
        assert "accounts/fireworks/models/minimax-m4" in ids
        assert "accounts/fireworks/models/minimax-m4-1209" in ids
        assert "accounts/fireworks/models/gpt-oss-120b" not in ids
        assert "accounts/fireworks/routers/glm-5p3-flash-spot" not in ids
