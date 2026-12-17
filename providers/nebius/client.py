"""Nebius Token Factory API client.

Direct caller for Nebius models via the OpenAI-compatible endpoint at
https://api.studio.nebius.ai/v1. Mirrors llm_cerebras.py: exponential backoff on
rate limits, context truncation, triple-backtick JSON parsing, and dedicated call
logging.

Requires NEBIUS_TOKEN_FACTORY_KEY in the environment or .env.
"""

import os
import time
from collections import deque
from typing import Any

from dotenv import load_dotenv
from openai import OpenAI

import utils
from providers.nebius.models import NEBIUS_MODELS
from utils import add_file_logger, get_logger

logger = get_logger(__name__)
add_file_logger("logs/llm_nebius_calls.log", name_filter=__name__)

load_dotenv()

BASE_URL = "https://api.studio.nebius.ai/v1"
# Nebius is OpenAI-compatible; 429 and 503 signal quota/overload, same as Cerebras.
RETRY_MARKERS = ("429", "503", "connection error")

# Nebius rate limits are undocumented on the developer tier. A permissive 1M-TPM
# default guard prevents quota storms while adding negligible overhead. Set
# NEBIUS_TPM_BUDGET=0 to disable pacing entirely for uncapped accounts.
_PACE: dict = {
    "window": deque(),  # deque of (timestamp_float, tokens_int) for the last 60 s
    "budget": int(os.getenv("NEBIUS_TPM_BUDGET", "1000000")),
}


def _pace_before_call(estimated_tokens: int) -> None:
    """Sleep if adding estimated_tokens would push the rolling 60-s sum over budget."""
    if _PACE["budget"] <= 0:
        return
    now = time.time()
    window = _PACE["window"]
    while window and window[0][0] < now - 60:
        window.popleft()
    while window and sum(t for _, t in window) + estimated_tokens > _PACE["budget"]:
        sleep_secs = window[0][0] + 60.0 - now
        if sleep_secs > 0:
            time.sleep(sleep_secs)
        now = time.time()
        while window and window[0][0] < now - 60:
            window.popleft()


def _record_tokens(actual_tokens: int) -> None:
    """Append actual token usage to the rolling 60-s window after a call completes."""
    if _PACE["budget"] > 0:
        _PACE["window"].append((time.time(), actual_tokens))


def _retry_after_secs(exc: Exception) -> int | None:
    """Return the Retry-After header value (seconds) from a 429 exception, or None."""
    response = getattr(exc, "response", None)
    if response is None:
        return None
    headers = getattr(response, "headers", None) or {}
    for key in ("retry-after", "Retry-After"):
        val = headers.get(key)
        if val is not None:
            try:
                return int(val)
            except (ValueError, TypeError):
                pass
    return None


def _get_api_key() -> str:
    """Retrieve the Nebius Token Factory API key from the environment."""
    api_key = os.getenv("NEBIUS_TOKEN_FACTORY_KEY")
    if not api_key:
        raise ValueError(
            "NEBIUS_TOKEN_FACTORY_KEY must be set in your environment or .env file "
            "to call Nebius Token Factory models."
        )
    return api_key


def _get_client() -> OpenAI:
    """Create an OpenAI client pointed at the Nebius Token Factory endpoint."""
    return OpenAI(
        base_url=BASE_URL,
        api_key=_get_api_key(),
        timeout=60.0,
        max_retries=0,
    )


def _resolve_api_model(model_name: str) -> str:
    """Map registry short names to Nebius model ids.

    Registry keys are `nebius-{org}/{model}` (e.g. `nebius-deepseek-ai/DeepSeek-V4-Pro-0813`).
    Strip the `nebius-` prefix; the remaining `org/model` id is passed unchanged to the
    Nebius API, which expects the slash-separated format (e.g. `deepseek-ai/DeepSeek-V4-Pro-0813`).
    """
    if model_name in NEBIUS_MODELS:
        return NEBIUS_MODELS[model_name]["model"]
    if model_name.startswith("nebius-"):
        return model_name[len("nebius-"):]
    return model_name


def call_llm(
    model_name: str,
    prompt_template: str,
    extracted_text: str,
    max_ctx_tokens: int | None = None,
) -> dict[str, Any]:
    """Call Nebius Token Factory and return text, timing, token counts, and usage availability.

    Args:
        model_name: Registry key (e.g. nebius-deepseek-ai/DeepSeek-V4-Pro-0813) or raw Nebius model id.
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
    logger.info("[Nebius] Calling {} (api_model={})", model_name, api_model)

    messages = [
        {"role": "system", "content": instructions},
        {"role": "user", "content": prompt},
    ]

    client = _get_client()
    estimated_tokens = len(prompt) // 4

    def _attempt() -> Any:
        _pace_before_call(estimated_tokens)
        return client.chat.completions.create(model=api_model, messages=messages)

    t0 = time.time()
    response = utils.call_with_backoff(
        _attempt,
        label="Nebius",
        model_name=api_model,
        retry_markers=RETRY_MARKERS,
        log=logger,
        get_retry_wait_secs=_retry_after_secs,
    )
    elapsed_secs = round(time.time() - t0, 2)
    prompt_tokens, completion_tokens, usage_available = utils.read_usage(response)
    _record_tokens(prompt_tokens + completion_tokens)

    raw_text = response.choices[0].message.content or ""
    logger.info("[Nebius] Response from {}, len={}", api_model, len(raw_text))

    extracted = utils.extract_from_triple_backticks(raw_text)
    logger.info("[Nebius] Extracted answer from {}:\n{}", api_model, extracted)

    return {
        "text": extracted,
        "elapsed_secs": elapsed_secs,
        "prompt_tokens": prompt_tokens,
        "completion_tokens": completion_tokens,
        "usage_available": usage_available,
    }
