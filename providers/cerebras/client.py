"""Cerebras Inference Cloud API client.

Direct caller for Cerebras models via the OpenAI-compatible endpoint. Mirrors
llm_google.py: exponential backoff on rate limits, context truncation, triple-backtick
JSON parsing, and dedicated call logging.
"""

import os
import time
from collections import deque
from typing import Any

from dotenv import load_dotenv
from openai import OpenAI

import utils
from providers.cerebras.models import CEREBRAS_MODELS
from utils import add_file_logger, get_logger

logger = get_logger(__name__)
add_file_logger("logs/llm_cerebras_calls.log", name_filter=__name__)

load_dotenv()

BASE_URL = "https://api.cerebras.ai/v1"
RETRY_MARKERS = utils.SYNC_RETRY_MARKERS
# Cerebras is fast, but one stored qwen row took 130s; 180s leaves headroom
# without copying the long OpenRouter/Google timeout.
REQUEST_TIMEOUT_SECS = 180.0
# Reserve room for the JSON reply so a large completion cannot silently overflow TPM.
COMPLETION_TOKEN_CUSHION = 2000

# Rolling token-per-minute budget. CEREBRAS_TPM_BUDGET defaults to 60 000 — a
# conservative value below the developer-tier cap that avoids quota storms.
_PACE: dict = {
    "window": deque(),  # deque of (timestamp_float, tokens_int) for the last 60 s
    "budget": int(os.getenv("CEREBRAS_TPM_BUDGET", "60000")),
}


def _pace_before_call(estimated_tokens: int) -> None:
    """Sleep if adding estimated_tokens would push the rolling 60-s sum over budget."""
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
    _PACE["window"].append((time.time(), actual_tokens))


def _retry_after_secs(exc: Exception) -> int | None:
    """Return the Retry-After header value (seconds) from a 429 exception, or None."""
    return utils.retry_after_secs(exc)


def _estimate_tokens(prompt: str) -> int:
    """Prompt chars/4 plus a completion cushion, used by the TPM pacer."""
    return len(prompt) // 4 + COMPLETION_TOKEN_CUSHION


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
        timeout=REQUEST_TIMEOUT_SECS,
        max_retries=0,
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
    estimated_tokens = _estimate_tokens(prompt)
    over_budget = estimated_tokens > _PACE["budget"]
    if over_budget:
        logger.warning(
            "[Cerebras] Estimated {} tokens exceeds TPM budget {}; attempting once without a retry storm",
            estimated_tokens, _PACE["budget"],
        )

    def _attempt() -> Any:
        _pace_before_call(estimated_tokens)
        try:
            return client.chat.completions.create(model=api_model, messages=messages)
        except Exception:
            # Count the attempt against the minute window even when the API rejects it.
            _record_tokens(estimated_tokens)
            raise

    t0 = time.time()
    response = utils.call_with_backoff(
        _attempt,
        label="Cerebras",
        model_name=api_model,
        retry_markers=RETRY_MARKERS,
        max_retries=0 if over_budget else 5,
        log=logger,
        get_retry_wait_secs=_retry_after_secs,
    )
    elapsed_secs = round(time.time() - t0, 2)
    prompt_tokens, completion_tokens, usage_available = utils.read_usage(response)
    _record_tokens(prompt_tokens + completion_tokens)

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
