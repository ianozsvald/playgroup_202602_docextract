"""Fetch the live Gemini API model list and manage providers/google/models.py.

Usage:
    python -m providers.google.sync            # dry run: show extraction models not yet in the registry
    python -m providers.google.sync --probe    # print raw generateContent model ids and exit
    python -m providers.google.sync --write    # append stubs for new extraction models (never removes entries)

Needs GOOGLE_API_KEY (or GEMINI_API_KEY) in the environment or .env.
Endpoint: GET https://generativelanguage.googleapis.com/v1beta/models

The live catalog also lists TTS, image-generation, music, robotics, agents, and
aliases already mapped under another registry key. Those are skipped, matching
how other providers keep extraction registries to chat/instruct models.
New stubs copy inputTokenLimit into ctx, with price 0 and tier "unknown" until confirmed.
"""

import argparse
import os
import sys
from pathlib import Path

import httpx
from dotenv import load_dotenv

from providers.google.models import GOOGLE_MODELS
from utils import get_logger

log = get_logger("sync_google")

load_dotenv()

CONFIG_PATH = str(Path(__file__).parent / "models.py")
_API_BASE = "https://generativelanguage.googleapis.com/v1beta"
MODELS_URL = f"{_API_BASE}/models"
_PAGE_SIZE = 100
_MODEL_PREFIX = "models/"
TIMEOUT_SECS = 20

# Specialty ids that support generateContent but are not document-extraction chat models.
# Same idea as excluding embedding-only models from Doubleword / Nebius extraction registries.
_NON_EXTRACTION_MARKERS = (
    "tts",
    "image",
    "nano-banana",
    "lyria",
    "robotics",
    "computer-use",
    "transcribe",
    "antigravity",
    "deep-research",
    "customtools",
    "omni",
)


def _get_api_key() -> str | None:
    # Prefer GOOGLE_API_KEY: a stale GEMINI_API_KEY can 401 while GOOGLE_API_KEY still works.
    return os.getenv("GOOGLE_API_KEY") or os.getenv("GEMINI_API_KEY")


def is_extraction_model(model_id: str) -> bool:
    """True when the id looks like a chat/instruct model this benchmark can score."""
    lowered = model_id.lower()
    return not any(marker in lowered for marker in _NON_EXTRACTION_MARKERS)


def fetch_model_records(api_key: str) -> list[dict]:
    """Return generateContent model records from the Gemini API (all pages)."""
    headers = {"x-goog-api-key": api_key, "Accept": "application/json"}
    records: list[dict] = []
    page_token: str | None = None

    while True:
        url = f"{MODELS_URL}?pageSize={_PAGE_SIZE}"
        if page_token:
            url += f"&pageToken={page_token}"
        resp = httpx.get(url, headers=headers, timeout=TIMEOUT_SECS)
        resp.raise_for_status()
        data = resp.json()

        for item in data.get("models", []):
            if "generateContent" not in item.get("supportedGenerationMethods", []):
                continue
            full_name: str = item.get("name", "")
            if not full_name:
                continue
            ctx = item.get("inputTokenLimit")
            records.append({
                "id": full_name.removeprefix(_MODEL_PREFIX),
                "ctx": int(ctx) if ctx else None,
            })

        page_token = data.get("nextPageToken")
        if not page_token:
            break

    return records


def fetch_model_ids(api_key: str) -> list[str]:
    """Return generateContent model ids from the Gemini API (all pages)."""
    return [record["id"] for record in fetch_model_records(api_key)]


def registry_key(model_id: str) -> str:
    return f"google-{model_id}"


def known_api_ids(registry: dict) -> set[str]:
    """API ids already represented, including aliases stored under a different key."""
    ids: set[str] = set()
    for key, cfg in registry.items():
        model_id = cfg.get("model")
        if model_id:
            ids.add(model_id)
        if key.startswith("google-"):
            ids.add(key[len("google-"):])
    return ids


def make_stub(record: dict | str) -> dict:
    if isinstance(record, str):
        record = {"id": record, "ctx": None}
    ctx = record.get("ctx")
    return {
        "model": record["id"],
        "multimodal": False,
        "modalities": ["text"],
        "tier": "unknown",
        "price_in": 0,
        "price_out": 0,
        "ctx": ctx,
        "thinking_level": None,
        "include_thoughts": False,
        "notes": "Auto-added from Gemini API; pricing/thinking to be confirmed",
    }


def new_model_records(records: list[dict], registry: dict) -> list[dict]:
    """Live extraction models whose API id is not already in the registry."""
    known = known_api_ids(registry)
    fresh = []
    for record in records:
        model_id = record["id"]
        if not is_extraction_model(model_id):
            continue
        if model_id in known or registry_key(model_id) in registry:
            continue
        fresh.append(record)
    return fresh


def new_model_ids(api_ids: list[str], registry: dict) -> list[str]:
    records = [{"id": model_id, "ctx": None} for model_id in api_ids]
    return [record["id"] for record in new_model_records(records, registry)]


def _render_entry(key: str, entry: dict) -> str:
    lines = [f'    "{key}": {{']
    lines += [f'        "{k}": {v!r},' for k, v in entry.items()]
    lines.append("    },")
    return "\n".join(lines)


def append_stubs(path: str, records: list[dict]) -> None:
    """Insert stub entries before the closing brace of GOOGLE_MODELS."""
    with open(path) as f:
        text = f.read()
    body = "\n".join(_render_entry(registry_key(record["id"]), make_stub(record)) for record in records)
    marker = "\n}\n"
    if marker in text:
        idx = text.rindex(marker)
        text = text[:idx] + "\n" + body + text[idx:]
    else:
        raise ValueError(f"{path}: cannot find the end of GOOGLE_MODELS to insert stubs")
    with open(path, "w") as f:
        f.write(text)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--probe", action="store_true", help="print raw model ids from the API and exit")
    parser.add_argument("--write", action="store_true", help="append stubs for new models to the registry")
    args = parser.parse_args(argv)

    api_key = _get_api_key()
    if not api_key:
        log.error("GOOGLE_API_KEY or GEMINI_API_KEY is not set (shell or .env); nothing fetched")
        return 1

    try:
        records = fetch_model_records(api_key)
    except httpx.HTTPError as exc:
        log.error("Gemini model list request failed: {}", exc.__class__.__name__)
        return 1

    if args.probe:
        for record in records:
            print(record["id"])
        return 0

    fresh = new_model_records(records, GOOGLE_MODELS)
    skipped = len(records) - len(fresh) - sum(
        1 for record in records
        if record["id"] in known_api_ids(GOOGLE_MODELS) or registry_key(record["id"]) in GOOGLE_MODELS
    )
    log.info(
        "Gemini API lists {} generateContent models; {} extraction stubs not yet in {} ({} specialty ids skipped)",
        len(records), len(fresh), CONFIG_PATH, skipped,
    )
    for record in fresh:
        log.info("  new: {}", registry_key(record["id"]))

    if args.write and fresh:
        append_stubs(CONFIG_PATH, fresh)
        log.info("Appended {} stub(s) to {}", len(fresh), CONFIG_PATH)
    return 0


if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent.parent))
    sys.exit(main())
