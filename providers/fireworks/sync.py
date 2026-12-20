"""Fetch the live Fireworks AI model list and manage providers/fireworks/models.py.

Usage:
    python -m providers.fireworks.sync            # dry run: show extraction models not yet in the registry
    python -m providers.fireworks.sync --probe    # print live model ids and exit
    python -m providers.fireworks.sync --write    # append stubs for new extraction models (never removes entries)

Needs FIREWORKS_API_KEY (or FIREWORK_API_KEY) in the environment or .env.
The public serverless catalog is
GET https://api.fireworks.ai/v1/accounts/fireworks/models?filter=supports_serverless=true
A user FIREWORKS_ACCOUNT_ID (or legacy FIREWORK_ACCOUNT_ID) lists that account's own
models, which is often empty. Sync also reads GET https://api.fireworks.ai/inference/v1/models
and keeps chat ids that are absent from the management catalog (dated aliases such as
minimax-m4-1209). Catalog ids marked supportsServerless=false are skipped: they 404
unless a dedicated deployment exists. If the management list is unavailable, sync
falls back to the inference list alone.

The live catalog also lists embeddings, rerankers, routers, image, and audio ids.
Those are skipped, matching how other providers keep extraction registries to
chat/instruct models.
New stubs copy context length and prices when the management API provides them;
otherwise price 0 and tier "unknown" until confirmed.
"""

import argparse
import os
import sys
from pathlib import Path

import httpx
from dotenv import load_dotenv

from providers.fireworks.models import FIREWORKS_MODELS
from utils import get_logger

log = get_logger("sync_fireworks")

load_dotenv()

CONFIG_PATH = str(Path(__file__).parent / "models.py")
INFERENCE_MODELS_URL = "https://api.fireworks.ai/inference/v1/models"
MANAGEMENT_MODELS_URL = "https://api.fireworks.ai/v1/accounts/{account_id}/models"
TIMEOUT_SECS = 20
_PAGE_SIZE = 200
_API_PREFIX = "accounts/fireworks/models/"
PUBLIC_CATALOG_ACCOUNT = "fireworks"

# Specialty ids that are not document-extraction chat models.
_NON_EXTRACTION_MARKERS = (
    "embed",
    "embedding",
    "rerank",
    "whisper",
    "tts",
    "image",
    "flux",
    "stable-diffusion",
    "sdxl",
    "audio",
    "moderation",
    "firerouter",
)


def _get_api_key() -> str | None:
    return os.getenv("FIREWORKS_API_KEY") or os.getenv("FIREWORK_API_KEY")


def get_account_id() -> str | None:
    """Prefer FIREWORKS_ACCOUNT_ID; accept the legacy FIREWORK_ACCOUNT_ID name."""
    return os.getenv("FIREWORKS_ACCOUNT_ID") or os.getenv("FIREWORK_ACCOUNT_ID")


def is_extraction_model(model_id: str) -> bool:
    """True when the id looks like a chat/instruct model this benchmark can score."""
    if not model_id:
        return False
    lowered = model_id.lower()
    if lowered in {"auto"} or "/routers/" in lowered:
        return False
    return not any(marker in lowered for marker in _NON_EXTRACTION_MARKERS)


def registry_key(model_id: str) -> str:
    """Registry short name, e.g. accounts/fireworks/models/X -> fireworks-X."""
    slug = model_id.rsplit("/", 1)[-1]
    return f"fireworks-{slug}"


def _headers(api_key: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {api_key}", "Accept": "application/json"}


def _sku_amount(sku: dict) -> float:
    amount = sku.get("amount") or {}
    try:
        units = float(amount.get("units") or 0)
    except (TypeError, ValueError):
        units = 0.0
    try:
        nanos = float(amount.get("nanos") or 0) / 1_000_000_000
    except (TypeError, ValueError):
        nanos = 0.0
    return units + nanos


def _prices_from_management(item: dict) -> tuple[float, float]:
    """Best-effort input/output USD per 1M tokens from serverlessModes skuInfos."""
    price_in = 0.0
    price_out = 0.0
    for mode in item.get("serverlessModes") or []:
        tier = str(mode.get("serviceTier") or mode.get("name") or "").lower()
        if tier and "standard" not in tier and tier not in {"", "unspecified"}:
            continue
        for sku in mode.get("skuInfos") or []:
            label = f"{sku.get('sku', '')} {sku.get('unit', '')}".lower()
            amount = _sku_amount(sku)
            if amount <= 0:
                continue
            if "output" in label or "generated" in label or "completion" in label:
                price_out = amount
            elif "input" in label or "prompt" in label:
                price_in = amount
    return price_in, price_out


def _record_from_management(item: dict) -> dict | None:
    model_id = item.get("name") or item.get("id")
    if not model_id:
        return None
    ctx = item.get("contextLength")
    price_in, price_out = _prices_from_management(item)
    multimodal = bool(item.get("supportsImageInput"))
    return {
        "id": model_id,
        "ctx": int(ctx) if ctx else None,
        "price_in": price_in,
        "price_out": price_out,
        "multimodal": multimodal,
        "supports_serverless": bool(item.get("supportsServerless")),
    }


def fetch_management_records(
    api_key: str, account_id: str, serverless_only: bool = True
) -> list[dict]:
    """Return model records from the Fireworks management API."""
    records: list[dict] = []
    page_token: str | None = None
    url = MANAGEMENT_MODELS_URL.format(account_id=account_id)
    while True:
        params = {
            "pageSize": _PAGE_SIZE,
        }
        if serverless_only:
            params["filter"] = "supports_serverless=true"
        if page_token:
            params["pageToken"] = page_token
        resp = httpx.get(url, headers=_headers(api_key), params=params, timeout=TIMEOUT_SECS)
        resp.raise_for_status()
        data = resp.json()
        for item in data.get("models", []):
            record = _record_from_management(item)
            if record:
                records.append(record)
        page_token = data.get("nextPageToken")
        if not page_token:
            break
    return records


def fetch_inference_records(api_key: str) -> list[dict]:
    """Return model records from the OpenAI-compatible /inference/v1/models list."""
    resp = httpx.get(INFERENCE_MODELS_URL, headers=_headers(api_key), timeout=TIMEOUT_SECS)
    resp.raise_for_status()
    records = []
    for item in resp.json().get("data", []):
        model_id = item.get("id")
        if not model_id:
            continue
        ctx = item.get("context_length")
        records.append({
            "id": model_id,
            "ctx": int(ctx) if ctx else None,
            "price_in": 0,
            "price_out": 0,
            "multimodal": bool(item.get("supports_image_input")),
        })
    return records


def fetch_model_records(api_key: str) -> list[dict]:
    """Load serverless catalog models, plus inference-only chat aliases."""
    records: list[dict] = []
    seen: set[str] = set()

    def _extend(batch: list[dict]) -> None:
        for record in batch:
            model_id = record["id"]
            if model_id not in seen:
                seen.add(model_id)
                records.append(record)

    try:
        _extend(fetch_management_records(api_key, PUBLIC_CATALOG_ACCOUNT))
    except httpx.HTTPError as exc:
        log.warning(
            "Fireworks public serverless list failed ({})",
            exc.__class__.__name__,
        )

    user_account = get_account_id()
    if user_account and user_account != PUBLIC_CATALOG_ACCOUNT:
        try:
            _extend(fetch_management_records(api_key, user_account))
        except httpx.HTTPError as exc:
            log.warning(
                "Fireworks account model list failed ({})",
                exc.__class__.__name__,
            )

    if not records:
        log.warning("Fireworks management model list was empty; falling back to /inference/v1/models")
        return fetch_inference_records(api_key)

    non_serverless_ids: set[str] = set()
    try:
        for record in fetch_management_records(
            api_key, PUBLIC_CATALOG_ACCOUNT, serverless_only=False
        ):
            if not record.get("supports_serverless"):
                non_serverless_ids.add(record["id"])
    except httpx.HTTPError as exc:
        log.warning(
            "Fireworks full catalog list failed ({}); skipping inference-only aliases",
            exc.__class__.__name__,
        )
        return records

    try:
        extras = []
        for record in fetch_inference_records(api_key):
            model_id = record["id"]
            if model_id in seen or model_id in non_serverless_ids:
                continue
            if not is_extraction_model(model_id):
                continue
            extras.append(record)
        _extend(extras)
    except httpx.HTTPError as exc:
        log.warning(
            "Fireworks inference model list failed ({})",
            exc.__class__.__name__,
        )
    return records


def known_api_ids(registry: dict) -> set[str]:
    """API ids already represented, including slug aliases."""
    ids: set[str] = set()
    for key, cfg in registry.items():
        model_id = cfg.get("model")
        if model_id:
            ids.add(model_id)
            ids.add(model_id.rsplit("/", 1)[-1])
        if key.startswith("fireworks-"):
            ids.add(key[len("fireworks-"):])
    return ids


def make_stub(record: dict | str) -> dict:
    if isinstance(record, str):
        record = {"id": record, "ctx": None, "price_in": 0, "price_out": 0, "multimodal": False}
    multimodal = bool(record.get("multimodal"))
    modalities = ["text", "image"] if multimodal else ["text"]
    price_in = record.get("price_in") or 0
    price_out = record.get("price_out") or 0
    priced = price_in > 0 or price_out > 0
    ctx = record.get("ctx") or 262144
    return {
        "model": record["id"],
        "multimodal": multimodal,
        "modalities": modalities,
        "tier": "unknown",
        "price_in": price_in,
        "price_out": price_out,
        "ctx": ctx,
        "thinking_level": None,
        "notes": (
            "Auto-added from Fireworks API; pricing copied from serverlessModes"
            if priced
            else "Auto-added from Fireworks API; pricing and context to be confirmed"
        ),
    }


def new_model_records(records: list[dict], registry: dict) -> list[dict]:
    """Live extraction models whose API id is not already in the registry."""
    known = known_api_ids(registry)
    fresh = []
    for record in records:
        model_id = record["id"]
        slug = model_id.rsplit("/", 1)[-1]
        if not is_extraction_model(model_id):
            continue
        if model_id in known or slug in known or registry_key(model_id) in registry:
            continue
        fresh.append(record)
    return fresh


def _render_entry(key: str, entry: dict) -> str:
    lines = [f'    "{key}": {{']
    lines += [f'        "{k}": {v!r},' for k, v in entry.items()]
    lines.append("    },")
    return "\n".join(lines)


def append_stubs(path: str, records: list[dict]) -> None:
    """Insert stub entries before the closing brace of FIREWORKS_MODELS."""
    with open(path) as f:
        text = f.read()
    body = "\n".join(_render_entry(registry_key(record["id"]), make_stub(record)) for record in records)
    empty_literal = "FIREWORKS_MODELS: dict[str, dict] = {}"
    marker = "\n}\n"
    if empty_literal in text:
        text = text.replace(empty_literal, "FIREWORKS_MODELS: dict[str, dict] = {\n" + body + "\n}", 1)
    elif marker in text:
        idx = text.rindex(marker)
        text = text[:idx] + "\n" + body + text[idx:]
    else:
        raise ValueError(f"{path}: cannot find the end of FIREWORKS_MODELS to insert stubs")
    with open(path, "w") as f:
        f.write(text)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--probe", action="store_true", help="print live model ids from the API and exit")
    parser.add_argument("--write", action="store_true", help="append stubs for new models to the registry")
    args = parser.parse_args(argv)

    api_key = _get_api_key()
    if not api_key:
        log.error("FIREWORKS_API_KEY or FIREWORK_API_KEY is not set (shell or .env); nothing fetched")
        return 1

    try:
        records = fetch_model_records(api_key)
    except httpx.HTTPError as exc:
        log.error("Fireworks model list request failed: {}", exc.__class__.__name__)
        return 1

    if args.probe:
        for record in records:
            print(record["id"])
        return 0

    fresh = new_model_records(records, FIREWORKS_MODELS)
    skipped = sum(1 for record in records if not is_extraction_model(record["id"]))
    log.info(
        "Fireworks API lists {} models; {} extraction stubs not yet in {} ({} specialty ids skipped)",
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
