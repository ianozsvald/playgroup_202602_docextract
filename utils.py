import json
import os
from collections import deque
import re
import sys
import time
from datetime import datetime, timezone

from loguru import logger

# ── Shared loguru logging ─────────────────────────────────────────
# Uses default loguru level colors (matching autobatcher):
#   DEBUG=blue, INFO=bold, WARNING=yellow, ERROR=red, CRITICAL=bold red

# Remove default handler; add our own with module name from extra["name"]
logger.remove()
logger.add(
    sys.stderr,
    format="<level>{level: <7}</level> | <cyan>{extra[name]: >12}</cyan> | {message}",
    level="DEBUG",
    colorize=True,
)


def get_logger(name):
    """Create a loguru logger bound with a module name."""
    return logger.bind(name=name)


def filename_safe_model_name(name: str) -> str:
    """Return the TSV-safe model id (`/` becomes `__`)."""
    return name.replace("/", "__")


def alias_slash_model_keys(mapping: dict, *, drop_slash_keys: bool = False) -> dict:
    """Copy slash registry keys onto the TSV `__` names used by score/playground.

    Extractor writes stats and call-log rows with the registry key, while TSV
    filenames sanitise `/` to `__`. Lookups by TSV name need the alias.
    """
    for name, value in list(mapping.items()):
        if "/" not in name:
            continue
        mapping.setdefault(filename_safe_model_name(name), value)
        if drop_slash_keys:
            mapping.pop(name, None)
    return mapping


def add_file_logger(filename, name_filter=None):
    """Add a file sink, optionally filtered to a specific logger name."""
    logger.add(
        filename,
        format="{time:YYYY-MM-DD HH:mm:ss} {level: <7} {message}",
        filter=lambda record: name_filter is None or record["extra"].get("name") == name_filter,
        level="DEBUG",
    )


def sanitize_error_message(msg):
    """Strip sensitive fields (user_id, api keys) from API error messages."""
    msg = re.sub(r"'user_id':\s*'[^']*'", "'user_id': '<redacted>'", msg)
    msg = re.sub(r"\"user_id\":\s*\"[^\"]*\"", '"user_id": "<redacted>"', msg)
    msg = re.sub(r"(?i)(api[_-]?key|authorization|x-api-key)(['\"\s:=]+)[^'\"\s,}]+", r"\1\2<redacted>", msg)
    msg = re.sub(r"(/keys/)[A-Fa-f0-9]{32,}", r"\1<redacted>", msg)
    return msg


# ── Shared helpers for sync chat-completion clients ──
# OpenRouter, Google, Cerebras, Nebius, and Fireworks all use these primitives.

# Markers matched against lower-cased exception text. 400/404 stay non-retryable.
SYNC_RETRY_MARKERS = (
    "429",
    "503",
    "rate limit",
    "resourceexhausted",
    "resource_exhausted",
    "timed out",
    "timeout",
    "connection error",
    "connection reset",
)

def truncate_to_ctx(text: str, prompt_template: str, max_ctx_tokens: int | None,
                    model_name: str, log=logger) -> str:
    """Cut text so template + text + ~2000-token reply fit in max_ctx_tokens (≈4 chars/token)."""
    if not max_ctx_tokens:
        return text
    max_text_chars = (max_ctx_tokens - 2000) * 4 - len(prompt_template)
    if len(text) > max_text_chars:
        log.warning("Truncating text from {} to {} chars for {} (ctx={})",
                    len(text), max_text_chars, model_name, max_ctx_tokens)
        return text[:max_text_chars]
    return text


def retry_after_secs(exc: Exception) -> int | None:
    """Return the Retry-After header value in seconds, or None if absent/unusable."""
    response = getattr(exc, "response", None)
    if response is None:
        return None
    headers = getattr(response, "headers", None) or {}
    for key in ("retry-after", "Retry-After"):
        val = headers.get(key) if hasattr(headers, "get") else None
        if val is None:
            continue
        try:
            return int(val)
        except (ValueError, TypeError):
            pass
    return None


MAX_RETRY_WAIT_SECS = 300

_RETRY_IN_RE = re.compile(r"retry in (?:(\d+)h)?(?:(\d+)m)?(?:(\d+)s)?", re.IGNORECASE)
_RETRY_DELAY_RE = re.compile(r"retryDelay['\"]?\s*:\s*['\"](\d+)s", re.IGNORECASE)
_DAILY_RE = re.compile(r"per day|perday", re.IGNORECASE)


class QuotaExceeded(RuntimeError):
    """Raised instead of sleeping when a 429 means waiting is pointless or too long.

    Covers daily limits (reset at midnight Pacific) and any retry hint over
    MAX_RETRY_WAIT_SECS. The caller should stop that model for now, not retry.
    """


def parse_retry_hint(message: str) -> tuple[int | None, bool]:
    """Read the server's retry hint from an error message.

    Returns (wait_secs or None, is_daily_limit). Understands "Please retry in 5h49m57s"
    and "retryDelay': '32s'" forms, and flags messages that name a per-day limit.
    """
    is_daily = bool(_DAILY_RE.search(message))
    match = _RETRY_IN_RE.search(message)
    if match and any(match.groups()):
        hours, minutes, seconds = (int(g) if g else 0 for g in match.groups())
        return hours * 3600 + minutes * 60 + seconds, is_daily
    match = _RETRY_DELAY_RE.search(message)
    if match:
        return int(match.group(1)), is_daily
    return None, is_daily


def call_with_backoff(call, label: str, model_name: str,
                      retry_markers: tuple[str, ...] = SYNC_RETRY_MARKERS,
                      max_retries: int = 5, log=logger,
                      get_retry_wait_secs=None):
    """Run call() and retry on transient errors with 10s, 20s, 40s, 80s, 160s waits.

    An exception is retried when its lower-cased text contains any of retry_markers.
    A JSONDecodeError (garbled body) is retried at once without waiting.
    If the server's hint says a daily limit or asks for more than MAX_RETRY_WAIT_SECS,
    raises QuotaExceeded at once instead of sleeping. Any other error is re-raised.
    Raises RuntimeError if every attempt fails.

    get_retry_wait_secs: optional callable(exc) -> int|None. Defaults to
    retry_after_secs so a 429 Retry-After header overrides the exponential wait.
    """
    wait_fn = retry_after_secs if get_retry_wait_secs is None else get_retry_wait_secs
    for attempt in range(max_retries + 1):
        try:
            return call()
        except json.JSONDecodeError:
            log.warning("[{}] JSONDecodeError after calling {}", label, model_name)
        except Exception as e:
            error_str = str(e).lower()
            if any(m in error_str for m in retry_markers) and attempt < max_retries:
                custom = wait_fn(e) if wait_fn else None
                hint, is_daily = parse_retry_hint(str(e))
                if custom is not None:
                    wait = custom
                elif hint is not None:
                    wait = hint
                else:
                    wait = 2 ** attempt * 10
                if is_daily or wait > MAX_RETRY_WAIT_SECS:
                    kind = "daily limit" if is_daily else f"{wait}s wait"
                    log.error("[{}] {} hit {}; stopping instead of sleeping: {}",
                              label, model_name, kind, e)
                    raise QuotaExceeded(f"{model_name}: {kind}: {e}") from e
                log.warning("[{}] Transient error for {}, waiting {}s before retry {}/{}: {}",
                            label, model_name, wait, attempt + 1, max_retries, e)
                time.sleep(wait)
            else:
                log.error("[{}] Error calling {}: {}", label, model_name, e)
                raise
    raise RuntimeError(f"No valid response from {model_name} after {max_retries + 1} attempts")


class RollingTokenPacer:
    """Hold calls back so tokens sent in any rolling window stay under budget.

    Proactive counterpart to call_with_backoff: pace() sleeps before a call when
    the window is full; record() adds the tokens a finished call actually used.
    """

    def __init__(self, budget: int, window_secs: float = 60.0,
                 clock=time.time, sleep=time.sleep) -> None:
        self.budget = budget
        self.window_secs = window_secs
        self._clock = clock
        self._sleep = sleep
        self._window: deque[tuple[float, int]] = deque()

    def _expire(self, now: float) -> None:
        while self._window and self._window[0][0] <= now - self.window_secs:
            self._window.popleft()

    def pace(self, estimated_tokens: int) -> None:
        """Sleep until adding estimated_tokens keeps the rolling sum within budget."""
        now = self._clock()
        self._expire(now)
        while self._window and sum(t for _, t in self._window) + estimated_tokens > self.budget:
            wait = self._window[0][0] + self.window_secs - now
            if wait > 0:
                self._sleep(wait)
            now = self._clock()
            self._expire(now)

    def record(self, tokens: int) -> None:
        """Add the tokens a completed call used to the rolling window."""
        self._window.append((self._clock(), tokens))


def read_usage(response) -> tuple[int, int, bool]:
    """Return (prompt_tokens, completion_tokens, usage_available) from a chat-completion response."""
    usage = getattr(response, "usage", None)
    prompt = getattr(usage, "prompt_tokens", None)
    completion = getattr(usage, "completion_tokens", None)
    available = usage is not None and prompt is not None and completion is not None
    return prompt or 0, completion or 0, available

def extract_from_triple_backticks(text):
    """Extract content enclosed in triple backticks from multiline text.

    Expects the text to end with lines containing triple backticks surrounding content.
    Returns the extracted content, or None if no triple backticks found.

    Also strips <think>...</think> blocks emitted by reasoning models (GLM-5.1,
    Qwen3.5 family, etc.) before attempting extraction.
    """
    import re

    # Strip thinking blocks from reasoning models before extraction
    text = re.sub(r"<think>.*?</think>", "", text, flags=re.DOTALL).strip()

    # Find all occurrences of triple backticks with content between them
    # This handles both single-line (```content```) and multi-line formats
    # Group 1 captures optional language/first-word, Group 2 captures remaining content
    pattern = r"```(\w*)\n?(.*?)```"
    matches = re.findall(pattern, text, re.DOTALL)

    if not matches:
        # Fallback: try to extract raw JSON object from the text
        json_match = re.search(r"\{[^{}]*\}", text, re.DOTALL)
        return json_match.group(0).strip() if json_match else None

    # Get the last match
    lang_or_content, content = matches[-1]

    # If content is empty, the first group was actually the content (not a language)
    if not content.strip() and lang_or_content:
        result = lang_or_content.strip()
    else:
        result = content.strip()

    # Strip leading comment markers (e.g., "/// " or "// " from GPT 5.2 outputs)
    if result.startswith("///"):
        result = result[3:].strip()
    elif result.startswith("//"):
        result = result[2:].strip()

    return result


def create_timestamped_folder():
    """Create a folder named with current UTC datetime and return the folder name."""
    folder_name = datetime.now(timezone.utc).strftime("%Y%m%dT%H_%M_%S")
    os.makedirs("expts/" + folder_name, exist_ok=False)
    return folder_name
