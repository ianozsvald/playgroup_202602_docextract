"""Cerebras Inference Cloud API client.

Direct caller for Cerebras models via the OpenAI-compatible endpoint. Mirrors
llm_google.py: exponential backoff on rate limits, context truncation, triple-backtick
JSON parsing, and dedicated call logging.
"""

import os
import time
from typing import Any

from dotenv import load_dotenv
from openai import OpenAI

import utils
from config_models_cerebras import CEREBRAS_MODELS
from utils import add_file_logger, get_logger

logger = get_logger(__name__)
add_file_logger("llm_cerebras_calls.log", name_filter=__name__)

load_dotenv()

BASE_URL = "https://api.cerebras.ai/v1"
# Cerebras signals rate limits as 429 and overload as 503. Transient network drops
# ("Connection error.") also fail a row, so they are retried with the same backoff.
RETRY_MARKERS = ("429", "503", "connection error")


def _get_api_key() -> str:
    """Retrieve the Cerebras API key from the environment."""
    api_key = os.getenv("CEREBRAS_API_KEY")
    if not api_key:
        raise ValueError(
            "CEREBRAS_API_KEY must be set in your environment or .env file "
            "to call Cerebras models."
        )
    return api_key


def _get_client() -> OpenAI:
    """Create an OpenAI client pointed at the Cerebras endpoint."""
    return OpenAI(
        base_url=BASE_URL,
        api_key=_get_api_key(),
        timeout=60.0,
        max_retries=2,
    )


def _resolve_api_model(model_name: str) -> str:
    """Map registry short names (cerebras-llama3.1-8b) to Cerebras model ids (llama3.1-8b)."""
    if model_name in CEREBRAS_MODELS:
        return CEREBRAS_MODELS[model_name]["model"]
    if model_name.startswith("cerebras-"):
        return model_name[len("cerebras-"):]
    return model_name


def call_llm(
    model_name: str,
    prompt_template: str,
    extracted_text: str,
    max_ctx_tokens: int | None = None,
) -> dict[str, Any]:
    """Call Cerebras and return text, timing, token counts, and usage availability.

    Args:
        model_name: Registry key (e.g. cerebras-llama3.1-8b) or raw Cerebras model id.
        prompt_template: Extraction prompt instructions and format example.
        extracted_text: Raw OCR document text to process.
        max_ctx_tokens: Optional token limit for context truncation.

    Returns:
        dict with text, elapsed_secs, prompt_tokens, completion_tokens, usage_available.
    """
    instructions = "Follow the instructions in the prompt template.\n"
    extracted_text = utils.truncate_to_ctx(extracted_text, prompt_template, max_ctx_tokens,
                                           model_name, log=logger)
    prompt = prompt_template + extracted_text
    api_model = _resolve_api_model(model_name)
    logger.info("[Cerebras] Calling {} (api_model={})", model_name, api_model)

    messages = [
        {"role": "system", "content": instructions},
        {"role": "user", "content": prompt},
    ]

    client = _get_client()
    t0 = time.time()
    response = utils.call_with_backoff(
        lambda: client.chat.completions.create(model=api_model, messages=messages),
        label="Cerebras",
        model_name=api_model,
        retry_markers=RETRY_MARKERS,
        log=logger,
    )
    elapsed_secs = round(time.time() - t0, 2)
    prompt_tokens, completion_tokens, usage_available = utils.read_usage(response)

    raw_text = response.choices[0].message.content or ""
    logger.info("[Cerebras] Response from {}, len={}", api_model, len(raw_text))

    extracted = utils.extract_from_triple_backticks(raw_text)
    logger.info("[Cerebras] Extracted answer from {}:\n{}", api_model, extracted)

    return {
        "text": extracted,
        "elapsed_secs": elapsed_secs,
        "prompt_tokens": prompt_tokens,
        "completion_tokens": completion_tokens,
        "usage_available": usage_available,
    }
