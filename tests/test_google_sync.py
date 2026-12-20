"""
Author: Auto
Created: 2026-12-20
Scope: Google model sync — extraction-only filter, skip already-mapped API ids, stub ctx.
"""

from providers.google.sync import (
    is_extraction_model,
    make_stub,
    new_model_records,
)


class TestGoogleSyncShould:
    """Verifies which live Gemini ids become registry stubs."""

    def test_given_chat_gemini_id_when_filtered_then_it_is_kept(self) -> None:
        """
        Scenario: Chat Gemini models are eligible for extraction stubs
        Slice: google-model-sync

        Given a standard Gemini chat model id,
        When the extraction filter runs,
        Then the model is kept.
        """
        ### Given
        model_id = "gemini-3.5-flash"

        ### When
        kept = is_extraction_model(model_id)

        ### Then
        assert kept is True, f"Expected {model_id} to be kept for extraction"

    def test_given_gemma_instruct_id_when_filtered_then_it_is_kept(self) -> None:
        """
        Scenario: Gemma instruct models are eligible, matching other providers
        Slice: google-model-sync

        Given a Gemma instruct id,
        When the extraction filter runs,
        Then the model is kept.
        """
        ### Given
        model_id = "gemma-4-31b-it"

        ### When
        kept = is_extraction_model(model_id)

        ### Then
        assert kept is True, f"Expected {model_id} to be kept for extraction"

    def test_given_tts_id_when_filtered_then_it_is_skipped(self) -> None:
        """
        Scenario: TTS models cannot return extraction JSON
        Slice: google-model-sync

        Given a Gemini TTS model id,
        When the extraction filter runs,
        Then the model is skipped.
        """
        ### Given
        model_id = "gemini-3.8-flash-tts"

        ### When
        kept = is_extraction_model(model_id)

        ### Then
        assert kept is False, f"Expected {model_id} to be skipped"

    def test_given_image_generation_id_when_filtered_then_it_is_skipped(self) -> None:
        """
        Scenario: Image-generation models are not document extractors
        Slice: google-model-sync

        Given a Nano Banana / image model id,
        When the extraction filter runs,
        Then the model is skipped.
        """
        ### Given
        model_id = "gemini-2.5-flash-image"

        ### When
        kept = is_extraction_model(model_id)

        ### Then
        assert kept is False, f"Expected {model_id} to be skipped"

    def test_given_already_mapped_preview_id_when_diffing_then_it_is_not_new(self) -> None:
        """
        Scenario: API ids already stored under another registry key are not duplicated
        Slice: google-model-sync

        Given gemini-3.1-pro-preview already mapped as google-gemini-3.1-pro,
        When new records are computed,
        Then that API id is not treated as new.
        """
        ### Given
        records = [{"id": "gemini-3.1-pro-preview", "ctx": 1_048_576}]
        registry = {
            "google-gemini-3.1-pro": {"model": "gemini-3.1-pro-preview"},
        }

        ### When
        fresh = new_model_records(records, registry)

        ### Then
        assert fresh == [], f"Expected no new records, got {fresh}"

    def test_given_api_ctx_when_stub_built_then_ctx_is_positive_int(self) -> None:
        """
        Scenario: Stubs copy the live input token limit
        Slice: google-model-sync

        Given an API record with inputTokenLimit,
        When a stub is built,
        Then ctx is that positive integer so registry validation still passes.
        """
        ### Given
        record = {"id": "gemini-4-neon", "ctx": 1_048_576}

        ### When
        stub = make_stub(record)

        ### Then
        assert stub["ctx"] == 1_048_576, f"Expected ctx 1048576, got {stub['ctx']!r}"
        assert stub["model"] == "gemini-4-neon"
