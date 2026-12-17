"""Fetch the live Nebius Token Factory model list and manage config_models_nebius.py.

Usage:
    python sync_nebius_models.py            # dry run: show models not yet in the registry
    python sync_nebius_models.py --probe    # print the raw model ids from the API and exit
    python sync_nebius_models.py --write    # append stubs for new models (never removes entries)

Needs NEBIUS_TOKEN_FACTORY_KEY in the environment or .env.
Endpoint: GET https://api.studio.nebius.ai/v1/models

New stubs get price 0 and tier "unknown" until pricing is confirmed by hand.
"""

import argparse
import os
import sys

import httpx
from dotenv import load_dotenv

from providers.nebius.models import NEBIUS_MODELS
from utils import get_logger

log = get_logger("sync_nebius")

load_dotenv()

CONFIG_PATH = str(__import__("pathlib").Path(__file__).parent / "models.py")
MODELS_URL = "https://api.studio.nebius.ai/v1/models"
TIMEOUT_SECS = 20


def fetch_model_ids(api_key: str) -> list[str]:
    """Return the model ids the Nebius Token Factory API lists for this key."""
    resp = httpx.get(
        MODELS_URL,
        headers={"Authorization": f"Bearer {api_key}", "Accept": "application/json"},
        timeout=TIMEOUT_SECS,
    )
    resp.raise_for_status()
    return [item["id"] for item in resp.json().get("data", []) if item.get("id")]


def registry_key(model_id: str) -> str:
    """Registry short name for a Nebius model id, e.g. deepseek-ai/X -> nebius-deepseek-ai/X."""
    return f"nebius-{model_id}"


def make_stub(model_id: str) -> dict:
    """Registry entry for a model with no confirmed pricing yet."""
    return {
        "model": model_id,
        "multimodal": False,
        "modalities": ["text"],
        "tier": "unknown",
        "price_in": 0,
        "price_out": 0,
        "ctx": None,
        "thinking_level": None,
        "notes": "Auto-added from Nebius /v1/models; pricing and context to be confirmed",
    }


def new_model_ids(api_ids: list[str], registry: dict) -> list[str]:
    """Ids the API lists that the registry does not yet contain."""
    return [m for m in api_ids if registry_key(m) not in registry]


def _render_entry(key: str, entry: dict) -> str:
    lines = [f'    "{key}": {{']
    lines += [f'        "{k}": {v!r},' for k, v in entry.items()]
    lines.append("    },")
    return "\n".join(lines)


def append_stubs(path: str, model_ids: list[str]) -> None:
    """Insert stub entries before the closing brace of NEBIUS_MODELS. Existing text is untouched."""
    with open(path) as f:
        text = f.read()
    body = "\n".join(_render_entry(registry_key(m), make_stub(m)) for m in model_ids)
    empty_literal = "NEBIUS_MODELS: dict[str, dict] = {}"
    marker = "\n}\n"
    if empty_literal in text:
        text = text.replace(empty_literal, "NEBIUS_MODELS: dict[str, dict] = {\n" + body + "\n}", 1)
    elif marker in text:
        idx = text.rindex(marker)
        text = text[:idx] + "\n" + body + text[idx:]
    else:
        raise ValueError(f"{path}: cannot find the end of NEBIUS_MODELS to insert stubs")
    with open(path, "w") as f:
        f.write(text)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--probe", action="store_true", help="print raw model ids from the API and exit")
    parser.add_argument("--write", action="store_true", help="append stubs for new models to the registry")
    args = parser.parse_args(argv)

    api_key = os.getenv("NEBIUS_TOKEN_FACTORY_KEY")
    if not api_key:
        log.error("NEBIUS_TOKEN_FACTORY_KEY is not set (shell or .env); nothing fetched")
        return 1

    try:
        api_ids = fetch_model_ids(api_key)
    except httpx.HTTPError as exc:
        log.error("Nebius model list request failed: {}", exc.__class__.__name__)
        return 1

    if args.probe:
        for model_id in api_ids:
            print(model_id)
        return 0

    fresh = new_model_ids(api_ids, NEBIUS_MODELS)
    log.info("Nebius API lists {} models; {} not yet in {}", len(api_ids), len(fresh), CONFIG_PATH)
    for model_id in fresh:
        log.info("  new: {}", registry_key(model_id))

    if args.write and fresh:
        append_stubs(CONFIG_PATH, fresh)
        log.info("Appended {} stub(s) to {}", len(fresh), CONFIG_PATH)
    return 0


if __name__ == "__main__":
    import sys as _sys
    from pathlib import Path as _Path
    _sys.path.insert(0, str(_Path(__file__).resolve().parent.parent.parent))
    sys.exit(main())
