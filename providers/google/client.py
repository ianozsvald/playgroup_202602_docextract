"""Google DeepMind Gemini API client.

Direct caller for Google DeepMind models using the Google AI Studio / Gemini API
via its OpenAI-compatible endpoint. Incorporates exponential backoff on 429 /
ResourceExhausted errors, context truncation, triple-backtick JSON parsing,
and dedicated call logging.
"""

import json
import os
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

import httpx
from dotenv import load_dotenv
from openai import OpenAI

import utils
from providers.google.models import GOOGLE_MODELS
from utils import add_file_logger, get_logger

logger = get_logger(__name__)
add_file_logger("logs/llm_google_calls.log", name_filter=__name__)

load_dotenv()

BASE_URL = "https://generativelanguage.googleapis.com/v1beta/openai/"
RETRY_MARKERS = utils.SYNC_RETRY_MARKERS
# Thinking-level rows have taken up to ~253s; 600s matches the OpenAI SDK default.
REQUEST_TIMEOUT_SECS = 600.0
# Google's free/paid quotas are per model, e.g. 16 000 input tokens/min for gemma.
# GOOGLE_TPM_BUDGET sits under that cap so the pacer holds calls back before a 429.
DEFAULT_TPM_BUDGET = 15000
_PACERS: dict[str, utils.RollingTokenPacer] = {}


QUOTA_STATE_PATH = Path("data/.google_quota_blocks.json")
PACIFIC = ZoneInfo("America/Los_Angeles")


def _next_pacific_midnight(now: datetime) -> float:
    """Epoch seconds of the next midnight Pacific, when Gemini daily quotas reset."""
    local = now.astimezone(PACIFIC)
    midnight = (local + timedelta(days=1)).replace(hour=0, minute=0, second=0, microsecond=0)
    return midnight.timestamp()


def _load_quota_blocks() -> dict[str, dict[str, Any]]:
    """Read the per-model quota block ledger; missing or unreadable file means no blocks."""
    try:
        return json.loads(QUOTA_STATE_PATH.read_text())
    except (OSError, json.JSONDecodeError):
        return {}


def _blocked_until(model_name: str) -> float | None:
    """Return when a model's recorded block expires, or None if it is not blocked now."""
    entry = _load_quota_blocks().get(model_name)
    if entry and entry["until"] > time.time():
        return entry["until"]
    return None


def _record_quota_block(model_name: str, message: str) -> float:
    """Remember a model is over quota until the limit resets, so later runs skip it."""
    now = datetime.now(timezone.utc)
    wait, is_daily = utils.parse_retry_hint(message)
    until = _next_pacific_midnight(now) if is_daily or wait is None else now.timestamp() + wait
    blocks = _load_quota_blocks()
    blocks[model_name] = {"until": until, "reason": message[:300]}
    QUOTA_STATE_PATH.parent.mkdir(parents=True, exist_ok=True)
    QUOTA_STATE_PATH.write_text(json.dumps(blocks, indent=2))
    return until


def _pacer_for(api_model: str) -> utils.RollingTokenPacer:
    """Return the input-token pacer for one API model, creating it on first use."""
    if api_model not in _PACERS:
        budget = int(os.getenv("GOOGLE_TPM_BUDGET", str(DEFAULT_TPM_BUDGET)))
        _PACERS[api_model] = utils.RollingTokenPacer(budget=budget)
    return _PACERS[api_model]


def _get_api_key() -> str:
    """Retrieve Google Gemini API key from environment, checking GOOGLE_API_KEY then GEMINI_API_KEY."""
    # Prefer GOOGLE_API_KEY: a stale GEMINI_API_KEY can 401 while GOOGLE_API_KEY still works.
    api_key = os.getenv("GOOGLE_API_KEY") or os.getenv("GEMINI_API_KEY")
    if not api_key:
        raise ValueError(
            "GEMINI_API_KEY or GOOGLE_API_KEY must be set in your environment or .env file "
            "to call Google DeepMind Gemini models."
        )
    return api_key


def _get_client() -> OpenAI:
    """Create or return OpenAI client configured for Google Gemini endpoint."""
    return OpenAI(
        base_url=BASE_URL,
        api_key=_get_api_key(),
        timeout=REQUEST_TIMEOUT_SECS,
        max_retries=0,
    )


INTERACTIONS_URL = "https://generativelanguage.googleapis.com/v1beta/interactions"


def _interaction_text(payload: dict[str, Any]) -> str:
    """Join the text of every model_output step in an Interactions API response."""
    texts = [
        item.get("text", "")
        for step in payload.get("steps", [])
        if step.get("type") == "model_output"
        for item in step.get("content", [])
        if item.get("type") == "text"
    ]
    return "".join(texts)


def _call_interactions(api_model: str, prompt: str, thinking_level: str | None) -> str:
    """POST one prompt to the Interactions API and return the model's text output.

    Used for models that reject chat completions (e.g. gemini-omni-*: 'only supports
    Interactions API'). On 4xx/5xx it raises RuntimeError with the response body, so
    call_with_backoff can read the 429 retry hint (and daily-limit wording) from it.
    """
    body: dict[str, Any] = {"model": api_model, "input": prompt}
    if thinking_level:
        body["generation_config"] = {"thinking_level": thinking_level}
    response = httpx.post(
        INTERACTIONS_URL,
        headers={"x-goog-api-key": _get_api_key(), "Content-Type": "application/json"},
        json=body,
        timeout=REQUEST_TIMEOUT_SECS,
    )
    if response.status_code >= 400:
        raise RuntimeError(f"HTTP {response.status_code} from Interactions API: {response.text[:500]}")
    return _interaction_text(response.json())


def _resolve_api_model(model_name: str) -> str:
    """Map registry short names (e.g. google-gemini-4-argon) to API model identifiers."""
    if model_name in GOOGLE_MODELS:
        return GOOGLE_MODELS[model_name]["model"]
    if model_name.startswith("google-"):
        stripped = model_name[len("google-"):]
        return stripped
    return model_name


def call_llm(
    model_name: str,
    prompt_template: str,
    extracted_text: str,
    max_ctx_tokens: int | None = None,
) -> dict[str, Any]:
    """Call a Google model, skipping it while a recorded quota block is active.

    A new daily-limit or over-cap 429 is written to data/.google_quota_blocks.json
    so later runs fail fast until the limit resets. See _call_llm for the request.
    """
    blocked = _blocked_until(model_name)
    if blocked is not None:
        resets = datetime.fromtimestamp(blocked, PACIFIC).strftime("%Y-%m-%d %H:%M %Z")
        raise utils.QuotaExceeded(f"{model_name} is over quota; recorded block lasts until {resets}")
    try:
        return _call_llm(model_name, prompt_template, extracted_text, max_ctx_tokens)
    except utils.QuotaExceeded as err:
        _record_quota_block(model_name, str(err))
        raise


def _call_llm(
    model_name: str,
    prompt_template: str,
    extracted_text: str,
    max_ctx_tokens: int | None = None,
) -> dict[str, Any]:
    """Call Google DeepMind Gemini API and return text, timing, token counts, and usage availability.

    Args:
        model_name: Registry key (e.g. google-gemini-4-argon) or API ID (e.g. gemini-4-argon).
        prompt_template: Extraction prompt instructions and format example.
        extracted_text: Raw OCR document text to process.
        max_ctx_tokens: Optional token limit for context truncation defense.

    Returns:
        dict with text, elapsed_secs, prompt_tokens, completion_tokens, usage_available.
    """
    instructions = "Follow the instructions in the prompt template.\n"
    extracted_text = utils.truncate_to_ctx(extracted_text, prompt_template, max_ctx_tokens,
                                           model_name, log=logger)
    prompt = prompt_template + extracted_text
    api_model = _resolve_api_model(model_name)
    logger.info("[Google] Calling {} (api_model={})", model_name, api_model)

    messages = [
        {"role": "system", "content": instructions},
        {"role": "user", "content": prompt},
    ]

    config = GOOGLE_MODELS.get(model_name, {})
    thinking_level = config.get("thinking_level")
    if thinking_level:
        logger.info("[Google] reasoning_effort={} for {}", thinking_level, model_name)

    pacer = _pacer_for(api_model)
    estimated_input_tokens = len(prompt) // 4
    pacer.pace(estimated_input_tokens)
    t0 = time.time()
    if config.get("api") == "interactions":
        raw_text = utils.call_with_backoff(
            lambda: _call_interactions(api_model, instructions + prompt, thinking_level),
            label="Google",
            model_name=api_model,
            retry_markers=RETRY_MARKERS,
            log=logger,
            get_retry_wait_secs=utils.retry_after_secs,
        )
        elapsed_secs = round(time.time() - t0, 2)
        # Interactions responses carry no usage block here, so count the estimate.
        prompt_tokens, completion_tokens, usage_available = estimated_input_tokens, 0, False
    else:
        client = _get_client()
        response = utils.call_with_backoff(
            lambda: client.chat.completions.create(
                model=api_model,
                messages=messages,
                # reasoning_effort is the OpenAI-compat param for Gemini thinking config;
                # extra_body={"google": {"thinking_config": {...}}} also works but is wordier.
                **({"reasoning_effort": thinking_level} if thinking_level else {}),
            ),
            label="Google",
            model_name=api_model,
            retry_markers=RETRY_MARKERS,
            log=logger,
            get_retry_wait_secs=utils.retry_after_secs,
        )
        elapsed_secs = round(time.time() - t0, 2)
        prompt_tokens, completion_tokens, usage_available = utils.read_usage(response)
        raw_text = response.choices[0].message.content or ""
    pacer.record(prompt_tokens if usage_available else estimated_input_tokens)

    logger.info("[Google] Response from {}, len={}", api_model, len(raw_text))

    extracted = utils.extract_from_triple_backticks(raw_text)
    logger.info("[Google] Extracted answer from {}:\n{}", api_model, extracted)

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
        logger.info("Google API key: set ({}...)", key[:4])
    except ValueError as err:
        logger.error("{}", err)
        exit(1)

    test_model = "google-gemini-4-argon"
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
    logger.info("Time: {}s, Tokens: {} in / {} out", res["elapsed_secs"], res["prompt_tokens"], res["completion_tokens"])

