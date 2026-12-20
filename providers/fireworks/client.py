"""Fireworks AI API client.

Direct caller for Fireworks models via the OpenAI-compatible endpoint at
https://api.fireworks.ai/inference/v1. Mirrors the Cerebras/Nebius clients:
exponential backoff on rate limits, context truncation, triple-backtick JSON
parsing, dedicated call logging, and an optional rolling TPM safety guard.

Requires FIREWORKS_API_KEY in the environment or .env. FIREWORK_API_KEY is accepted as a fallback.
"""

import os
import sys
import time
from collections import deque
from pathlib import Path
from typing import Any

from dotenv import load_dotenv
from openai import OpenAI

# Allow `python providers/fireworks/client.py` from the repo root.
_REPO_ROOT = str(Path(__file__).resolve().parent.parent.parent)
if _REPO_ROOT not in sys.path:
    sys.path.insert(0, _REPO_ROOT)

import utils  # noqa: E402
from providers.fireworks.models import FIREWORKS_MODELS  # noqa: E402
from utils import add_file_logger, get_logger  # noqa: E402

logger = get_logger(__name__)
add_file_logger("logs/llm_fireworks_calls.log", name_filter=__name__)

load_dotenv()

BASE_URL = "https://api.fireworks.ai/inference/v1"
RETRY_MARKERS = utils.SYNC_RETRY_MARKERS
# Large charity PDFs can take minutes; 300s matches the Nebius sync-client timeout.
REQUEST_TIMEOUT_SECS = 300.0
# Fireworks defaults omitted max_tokens to 2048, which can cut reasoning traces
# before the extraction JSON. One starter-model PDF used 8192 tokens and still
# returned no JSON, so 32768 leaves room for longer thinking plus the payload.
MAX_COMPLETION_TOKENS = 32768
# Completion cushion added to the prompt-length estimate for pacing purposes.
COMPLETION_TOKEN_CUSHION = 2000
_API_PREFIX = "accounts/fireworks/models/"

# Rolling TPM safety guard — mirrors the Nebius client pattern.
# Fireworks serverless rate limits vary per model and are not publicly documented
# in a single place. The default budget=0 disables pacing so first runs finish
# as fast as possible. Set FIREWORKS_TPM_BUDGET to a positive integer to enable:
#   FIREWORKS_TPM_BUDGET=600000  # e.g. if you hit 429s on rapid multi-model runs
_PACE: dict = {
    "window": deque(),  # deque of (timestamp_float, tokens_int) for the last 60 s
    "budget": int(os.getenv("FIREWORKS_TPM_BUDGET", "0")),
}


def _pace_before_call(estimated_tokens: int) -> None:
    """Sleep if adding estimated_tokens would push the rolling 60-s sum over budget.

    No-op when FIREWORKS_TPM_BUDGET=0 (the default).
    """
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


def _get_api_key() -> str:
    """Retrieve the Fireworks API key, preferring FIREWORKS_API_KEY then FIREWORK_API_KEY."""
    api_key = os.getenv("FIREWORKS_API_KEY") or os.getenv("FIREWORK_API_KEY")
    if not api_key:
        raise ValueError(
            "FIREWORKS_API_KEY (or FIREWORK_API_KEY) must be set in your environment or .env file "
            "to call Fireworks AI models."
        )
    return api_key


def _get_client() -> OpenAI:
    """Create an OpenAI client pointed at the Fireworks inference endpoint."""
    return OpenAI(
        base_url=BASE_URL,
        api_key=_get_api_key(),
        timeout=REQUEST_TIMEOUT_SECS,
        max_retries=0,
    )


def _resolve_api_model(model_name: str) -> str:
    """Map registry short names to Fireworks model ids.

    Registry keys are `fireworks-<slug>` (e.g. `fireworks-glm-5p3-flash`).
    The API expects the full resource name `accounts/fireworks/models/<slug>`.
    """
    if model_name in FIREWORKS_MODELS:
        return FIREWORKS_MODELS[model_name]["model"]
    if model_name.startswith("fireworks-"):
        slug = model_name[len("fireworks-"):]
        if slug.startswith("accounts/"):
            return slug
        return f"{_API_PREFIX}{slug}"
    return model_name


def _message_text(response: Any) -> str:
    """Prefer assistant content; fall back to reasoning_content when content is empty."""
    message = response.choices[0].message
    content = getattr(message, "content", None) or ""
    if content:
        return content
    return getattr(message, "reasoning_content", None) or ""


def call_llm(
    model_name: str,
    prompt_template: str,
    extracted_text: str,
    max_ctx_tokens: int | None = None,
) -> dict[str, Any]:
    """Call Fireworks and return text, timing, token counts, and usage availability.

    Args:
        model_name: Registry key (e.g. fireworks-glm-5p3-flash) or raw Fireworks model id.
        prompt_template: Extraction prompt instructions and format example.
        extracted_text: Raw OCR document text to process.
        max_ctx_tokens: Optional token limit for context truncation.

    Returns:
        dict with text, elapsed_secs, prompt_tokens, completion_tokens, usage_available.
    """
    instructions = "Follow the instructions in the prompt template.\n"
    extracted_text = utils.truncate_to_ctx(
        extracted_text, prompt_template, max_ctx_tokens, model_name, log=logger
    )
    prompt = prompt_template + extracted_text
    api_model = _resolve_api_model(model_name)
    logger.info("[Fireworks] Calling {} (api_model={})", model_name, api_model)

    messages = [
        {"role": "system", "content": instructions},
        {"role": "user", "content": prompt},
    ]

    client = _get_client()
    estimated_tokens = len(prompt) // 4 + COMPLETION_TOKEN_CUSHION

    def _attempt() -> Any:
        _pace_before_call(estimated_tokens)
        return client.chat.completions.create(
            model=api_model,
            messages=messages,
            max_tokens=MAX_COMPLETION_TOKENS,
        )

    t0 = time.time()
    response = utils.call_with_backoff(
        _attempt,
        label="Fireworks",
        model_name=api_model,
        retry_markers=RETRY_MARKERS,
        log=logger,
        get_retry_wait_secs=utils.retry_after_secs,
    )
    elapsed_secs = round(time.time() - t0, 2)
    prompt_tokens, completion_tokens, usage_available = utils.read_usage(response)
    _record_tokens(prompt_tokens + completion_tokens)

    raw_text = _message_text(response)
    logger.info("[Fireworks] Response from {}, len={}", api_model, len(raw_text))

    extracted = utils.extract_from_triple_backticks(raw_text)
    logger.info("[Fireworks] Extracted answer from {}:\n{}", api_model, extracted)

    return {
        "text": extracted,
        "elapsed_secs": elapsed_secs,
        "prompt_tokens": prompt_tokens,
        "completion_tokens": completion_tokens,
        "usage_available": usage_available,
    }


if __name__ == "__main__":
    try:
        key = _get_api_key()
        logger.info("Fireworks API key: set ({}...)", key[:4])
    except ValueError as err:
        logger.error("{}", err)
        raise SystemExit(1)

    test_model = "fireworks-glm-5p3-flash"
    logger.info("Smoke testing model: {}", test_model)

    test_template = """You are an expert at extracting information from UK charity financial documents.
Extract the following fields and output them as a JSON block:
- charity_number: registered charity number (digits only)
- charity_name: full name of the charity
- report_date: reporting period end date (YYYY-MM-DD)

Output ONLY the JSON block.
```
{
    "charity_number": "1132766",
    "charity_name": "The Sanata Charitable Trust",
    "report_date": "2015-12-31"
}
```
The raw text follows:
"""

    test_text = """
    THE SANATA CHARITABLE TRUST
    Company Registration Number: 06999163
    Registered Charity Number 1132766
    Trustees' Report and Unaudited Financial Statements
    For the Sixteen Month Period Ended 31 December 2015
    """

    res = call_llm(test_model, test_template, test_text)
    logger.info("Result:\n{}", res["text"])
    logger.info(
        "Time: {}s, Tokens: {} in / {} out",
        res["elapsed_secs"],
        res["prompt_tokens"],
        res["completion_tokens"],
    )
