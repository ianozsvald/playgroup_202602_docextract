"""Google DeepMind Gemini model registry.

Direct provider integration for Google DeepMind models via Google AI Studio / Gemini API.
Model short names use the `google-*` prefix to disambiguate from OpenRouter models.

Pricing is USD per 1,000,000 text tokens ($/M), standard paid tier, as published at
https://ai.google.dev/gemini-api/docs/pricing (checked 2026-10-31). Context limits come from
the native API: GET /v1beta/models/<id> -> inputTokenLimit.

Thinking-level sweep
--------------------
Active models include baseline + three thinking-level variants (low/medium/high).
thinking_level maps to the API's thinking_config.thinking_level enum; None = no thinking_config
passed (API default). thinking_budget (numeric) is deprecated for Gemini 3.x+ — use this enum.

New extraction stubs are appended by `python -m providers.google.sync --write`.
Those stubs start at price 0 / tier unknown until confirmed. Specialty live ids
(TTS, image generation, music, agents) are not added.
"""

_FLAGSHIP_PRICES = {"price_in": 2.00, "price_out": 10.00}
_PRO_PRICES = {"price_in": 1.25, "price_out": 10.00}
_FLASH_PRICES = {"price_in": 0.75, "price_out": 3.75}
_CTX = 1_048_576
_COMMON = {"multimodal": False, "modalities": ["text"], "ctx": _CTX, "include_thoughts": False}


def _sweep(key_prefix: str, model_api_id: str, prices: dict, tier: str, base_notes: str) -> dict:
    """Build the three thinking-level sweep entries for one model.

    key_prefix: the part after 'google-' in the registry key (e.g. 'gemini-3.1-pro')
    model_api_id: the actual API model id (e.g. 'gemini-3.1-pro-preview')
    """
    variants = {}
    for level in ("low", "medium", "high"):
        key = f"google-{key_prefix}-think-{level}"
        variants[key] = {
            **_COMMON,
            **prices,
            "model": model_api_id,
            "tier": tier,
            "thinking_level": level,
            "notes": f"{base_notes}, thinking_level={level}",
        }
    return variants


GOOGLE_MODELS = {
    # ═══════════════════════════════════════════════════════════
    #  FRONTIER / REASONING MODELS
    # ═══════════════════════════════════════════════════════════
    "google-gemini-4-argon": {
        **_COMMON,
        **_FLAGSHIP_PRICES,
        "model": "gemini-4-argon",
        "tier": "flagship",
        "thinking_level": None,
        # Launch pricing until 2026-11-30; rises to $4.00 / $20.00 from 2026-12-01.
        "notes": "Google DeepMind frontier reasoning model (Gemini 4 Argon), 1M ctx, thinking on",
    },
    **_sweep("gemini-4-argon", "gemini-4-argon", _FLAGSHIP_PRICES, "flagship",
             "Google DeepMind frontier reasoning model (Gemini 4 Argon), 1M ctx"),

    # ═══════════════════════════════════════════════════════════
    #  PRO & THINKING MODELS
    # ═══════════════════════════════════════════════════════════
    "google-gemini-3.1-pro": {
        **_COMMON,
        **_PRO_PRICES,
        "model": "gemini-3.1-pro-preview",
        "tier": "pro",
        "thinking_level": None,
        # Pricing TBD — verify at https://ai.google.dev/gemini-api/docs/pricing
        # Using gemini-2.5-pro pricing as placeholder; update after confirmation.
        "notes": "Google DeepMind pro thinking model (successor to 2.5-pro), 1M ctx",
    },
    **_sweep("gemini-3.1-pro", "gemini-3.1-pro-preview", _PRO_PRICES, "pro",
             "Google DeepMind pro thinking model (Gemini 3.1 Pro Preview), 1M ctx"),
    "google-gemini-2.5-pro": {
        **_COMMON,
        **_PRO_PRICES,
        "model": "gemini-2.5-pro",
        "tier": "pro",
        "thinking_level": None,
        # Prompts <= 200k tokens; > 200k is $2.50 / $15.00.
        "notes": "Google DeepMind thinking and reasoning model, 1M ctx",
        "potentially_deprecated": True,
        "deprecation_reason": "API returns 404: 'no longer available to new users'; use google-gemini-3.1-pro (gemini-3.1-pro-preview)",
        "successor": "google-gemini-3.1-pro",
    },

    # ═══════════════════════════════════════════════════════════
    #  FLASH / HIGH EFFICIENCY MODELS
    # ═══════════════════════════════════════════════════════════
    "google-gemini-2.5-flash": {
        **_COMMON,
        "model": "gemini-2.5-flash",
        "tier": "flash",
        "price_in": 0.30,
        "price_out": 2.50,
        "thinking_level": None,
        "notes": "Google DeepMind high-efficiency fast workhorse model, 1M ctx",
        "potentially_deprecated": True,
        "deprecation_reason": "API returns 404: 'no longer available to new users'; use google-gemini-3.8-flash",
        "successor": "google-gemini-3.8-flash",
    },
    "google-gemini-3.8-flash": {
        **_COMMON,
        **_FLASH_PRICES,
        "model": "gemini-3.8-flash",
        "tier": "flash",
        "thinking_level": None,
        # Launch pricing until 2026-12-31; rises to $1.50 / $7.50 from 2027-01-01.
        "notes": "Google DeepMind recent high-speed flash model, 1M ctx",
    },
    **_sweep("gemini-3.8-flash", "gemini-3.8-flash", _FLASH_PRICES, "flash",
             "Google DeepMind recent high-speed flash model, 1M ctx"),
    "google-gemma-4-26b-a4b-it": {
        "model": 'gemma-4-26b-a4b-it',
        "multimodal": False,
        "modalities": ['text'],
        "tier": 'unknown',
        "price_in": 0,
        "price_out": 0,
        "ctx": 262144,
        "thinking_level": None,
        "include_thoughts": False,
        "notes": 'Auto-added from Gemini API; pricing/thinking to be confirmed',
    },
    "google-gemma-4-31b-it": {
        "model": 'gemma-4-31b-it',
        "multimodal": False,
        "modalities": ['text'],
        "tier": 'unknown',
        "price_in": 0,
        "price_out": 0,
        "ctx": 262144,
        "thinking_level": None,
        "include_thoughts": False,
        "notes": 'Auto-added from Gemini API; pricing/thinking to be confirmed',
    },
    "google-gemini-flash-latest": {
        "model": 'gemini-flash-latest',
        "multimodal": False,
        "modalities": ['text'],
        "tier": 'unknown',
        "price_in": 0,
        "price_out": 0,
        "ctx": 1048576,
        "thinking_level": None,
        "include_thoughts": False,
        "notes": 'Auto-added from Gemini API; pricing/thinking to be confirmed',
    },
    "google-gemini-flash-lite-latest": {
        "model": 'gemini-flash-lite-latest',
        "multimodal": False,
        "modalities": ['text'],
        "tier": 'unknown',
        "price_in": 0,
        "price_out": 0,
        "ctx": 1048576,
        "thinking_level": None,
        "include_thoughts": False,
        "notes": 'Auto-added from Gemini API; pricing/thinking to be confirmed',
    },
    "google-gemini-pro-latest": {
        "model": 'gemini-pro-latest',
        "multimodal": False,
        "modalities": ['text'],
        "tier": 'unknown',
        "price_in": 0,
        "price_out": 0,
        "ctx": 1048576,
        "thinking_level": None,
        "include_thoughts": False,
        "notes": 'Auto-added from Gemini API; pricing/thinking to be confirmed',
    },
    "google-gemini-2.5-flash-lite": {
        "model": 'gemini-2.5-flash-lite',
        "multimodal": False,
        "modalities": ['text'],
        "tier": 'unknown',
        "price_in": 0,
        "price_out": 0,
        "ctx": 1048576,
        "thinking_level": None,
        "include_thoughts": False,
        "notes": 'Auto-added from Gemini API; pricing/thinking to be confirmed',
    },
    "google-gemini-3-flash-preview": {
        "model": 'gemini-3-flash-preview',
        "multimodal": False,
        "modalities": ['text'],
        "tier": 'unknown',
        "price_in": 0,
        "price_out": 0,
        "ctx": 1048576,
        "thinking_level": None,
        "include_thoughts": False,
        "notes": 'Auto-added from Gemini API; pricing/thinking to be confirmed',
    },
    "google-gemini-3.1-flash-lite-preview": {
        "model": 'gemini-3.1-flash-lite-preview',
        "multimodal": False,
        "modalities": ['text'],
        "tier": 'unknown',
        "price_in": 0,
        "price_out": 0,
        "ctx": 1048576,
        "thinking_level": None,
        "include_thoughts": False,
        "notes": 'Auto-added from Gemini API; pricing/thinking to be confirmed',
    },
    "google-gemini-3.1-flash-lite": {
        "model": 'gemini-3.1-flash-lite',
        "multimodal": False,
        "modalities": ['text'],
        "tier": 'unknown',
        "price_in": 0,
        "price_out": 0,
        "ctx": 1048576,
        "thinking_level": None,
        "include_thoughts": False,
        "notes": 'Auto-added from Gemini API; pricing/thinking to be confirmed',
    },
    "google-gemini-3.5-flash": {
        "model": 'gemini-3.5-flash',
        "multimodal": False,
        "modalities": ['text'],
        "tier": 'unknown',
        "price_in": 0,
        "price_out": 0,
        "ctx": 1048576,
        "thinking_level": None,
        "include_thoughts": False,
        "notes": 'Auto-added from Gemini API; pricing/thinking to be confirmed',
    },
    "google-gemini-3.5-flash-lite": {
        "model": 'gemini-3.5-flash-lite',
        "multimodal": False,
        "modalities": ['text'],
        "tier": 'unknown',
        "price_in": 0,
        "price_out": 0,
        "ctx": 1048576,
        "thinking_level": None,
        "include_thoughts": False,
        "notes": 'Auto-added from Gemini API; pricing/thinking to be confirmed',
    },
    "google-gemini-3.6-flash": {
        "model": 'gemini-3.6-flash',
        "multimodal": False,
        "modalities": ['text'],
        "tier": 'unknown',
        "price_in": 0,
        "price_out": 0,
        "ctx": 1048576,
        "thinking_level": None,
        "include_thoughts": False,
        "notes": 'Auto-added from Gemini API; pricing/thinking to be confirmed',
    },
    "google-gemini-3.7-flash": {
        "model": 'gemini-3.7-flash',
        "multimodal": False,
        "modalities": ['text'],
        "tier": 'unknown',
        "price_in": 0,
        "price_out": 0,
        "ctx": 1048576,
        "thinking_level": None,
        "include_thoughts": False,
        "notes": 'Auto-added from Gemini API; pricing/thinking to be confirmed',
    },
    "google-gemini-4-carbon": {
        "model": 'gemini-4-carbon',
        "multimodal": False,
        "modalities": ['text'],
        "tier": 'unknown',
        "price_in": 0,
        "price_out": 0,
        "ctx": 1048576,
        "thinking_level": None,
        "include_thoughts": False,
        "notes": 'Auto-added from Gemini API; pricing/thinking to be confirmed',
    },
    "google-gemini-4-hydrogen": {
        "model": 'gemini-4-hydrogen',
        "multimodal": False,
        "modalities": ['text'],
        "tier": 'unknown',
        "price_in": 0,
        "price_out": 0,
        "ctx": 1048576,
        "thinking_level": None,
        "include_thoughts": False,
        "notes": 'Auto-added from Gemini API; pricing/thinking to be confirmed',
    },
    "google-gemini-4-neon": {
        "model": 'gemini-4-neon',
        "multimodal": False,
        "modalities": ['text'],
        "tier": 'unknown',
        "price_in": 0,
        "price_out": 0,
        "ctx": 1048576,
        "thinking_level": None,
        "include_thoughts": False,
        "notes": 'Auto-added from Gemini API; pricing/thinking to be confirmed',
    },
    "google-gemini-helium": {
        "model": 'gemini-helium',
        "multimodal": False,
        "modalities": ['text'],
        "tier": 'unknown',
        "price_in": 0,
        "price_out": 0,
        "ctx": 1048576,
        "thinking_level": None,
        "include_thoughts": False,
        "notes": 'Auto-added from Gemini API; pricing/thinking to be confirmed',
    },
    "google-gemini-4-helium": {
        "model": 'gemini-4-helium',
        "multimodal": False,
        "modalities": ['text'],
        "tier": 'unknown',
        "price_in": 0,
        "price_out": 0,
        "ctx": 1048576,
        "thinking_level": None,
        "include_thoughts": False,
        "notes": 'Auto-added from Gemini API; pricing/thinking to be confirmed',
    },
    "google-omni-flash-preview": {
        "api": "interactions",
        "model": 'gemini-omni-flash-preview',
        "multimodal": False,
        "modalities": ['text'],
        "tier": 'unknown',
        "price_in": 0,
        "price_out": 0,
        "ctx": 131072,
        "thinking_level": None,
        "include_thoughts": False,
        "notes": 'Live Gemini API model not in sync filter; added for full-catalog run, pricing/tier to be confirmed',
    },
    "google-omni-1.1-flash": {
        "api": "interactions",
        "model": 'gemini-omni-1.1-flash',
        "multimodal": False,
        "modalities": ['text'],
        "tier": 'unknown',
        "price_in": 0,
        "price_out": 0,
        "ctx": 131072,
        "thinking_level": None,
        "include_thoughts": False,
        "notes": 'Live Gemini API model not in sync filter; added for full-catalog run, pricing/tier to be confirmed',
    },
    "google-omni-1.2-flash": {
        "api": "interactions",
        "model": 'gemini-omni-1.2-flash',
        "multimodal": False,
        "modalities": ['text'],
        "tier": 'unknown',
        "price_in": 0,
        "price_out": 0,
        "ctx": 131072,
        "thinking_level": None,
        "include_thoughts": False,
        "notes": 'Live Gemini API model not in sync filter; added for full-catalog run, pricing/tier to be confirmed',
    },
    "google-robotics-er-2-preview": {
        "model": 'gemini-robotics-er-2-preview',
        "multimodal": False,
        "modalities": ['text'],
        "tier": 'unknown',
        "price_in": 0,
        "price_out": 0,
        "ctx": 131072,
        "thinking_level": None,
        "include_thoughts": False,
        "notes": 'Live Gemini API model not in sync filter; added for full-catalog run, pricing/tier to be confirmed',
    },
    "google-computer-use-2.5-preview-10-2025": {
        "model": 'gemini-2.5-computer-use-preview-10-2025',
        "multimodal": False,
        "modalities": ['text'],
        "tier": 'unknown',
        "price_in": 0,
        "price_out": 0,
        "ctx": 131072,
        "thinking_level": None,
        "include_thoughts": False,
        "notes": 'Live Gemini API model not in sync filter; added for full-catalog run, pricing/tier to be confirmed',
    },
    "google-deep-research-preview-04-2026": {
        "model": 'deep-research-preview-04-2026',
        "multimodal": False,
        "modalities": ['text'],
        "tier": 'unknown',
        "price_in": 0,
        "price_out": 0,
        "ctx": 131072,
        "thinking_level": None,
        "include_thoughts": False,
        "notes": 'Live Gemini API model not in sync filter; added for full-catalog run, pricing/tier to be confirmed',
    },
    "google-deep-research-max-preview-04-2026": {
        "model": 'deep-research-max-preview-04-2026',
        "multimodal": False,
        "modalities": ['text'],
        "tier": 'unknown',
        "price_in": 0,
        "price_out": 0,
        "ctx": 131072,
        "thinking_level": None,
        "include_thoughts": False,
        "notes": 'Live Gemini API model not in sync filter; added for full-catalog run, pricing/tier to be confirmed',
    },
    "google-antigravity-preview-05-2026": {
        "model": 'antigravity-preview-05-2026',
        "multimodal": False,
        "modalities": ['text'],
        "tier": 'unknown',
        "price_in": 0,
        "price_out": 0,
        "ctx": 131072,
        "thinking_level": None,
        "include_thoughts": False,
        "notes": 'Live Gemini API model not in sync filter; added for full-catalog run, pricing/tier to be confirmed',
    },
    "google-antigravity-preview-09-2026": {
        "model": 'antigravity-preview-09-2026',
        "multimodal": False,
        "modalities": ['text'],
        "tier": 'unknown',
        "price_in": 0,
        "price_out": 0,
        "ctx": 131072,
        "thinking_level": None,
        "include_thoughts": False,
        "notes": 'Live Gemini API model not in sync filter; added for full-catalog run, pricing/tier to be confirmed',
    },
    "google-antigravity-preview-latest": {
        "model": 'antigravity-preview-latest',
        "multimodal": False,
        "modalities": ['text'],
        "tier": 'unknown',
        "price_in": 0,
        "price_out": 0,
        "ctx": 131072,
        "thinking_level": None,
        "include_thoughts": False,
        "notes": 'Live Gemini API model not in sync filter; added for full-catalog run, pricing/tier to be confirmed',
    },
    "google-gemini-3.1-pro-customtools": {
        "model": 'gemini-3.1-pro-preview-customtools',
        "multimodal": False,
        "modalities": ['text'],
        "tier": 'unknown',
        "price_in": 0,
        "price_out": 0,
        "ctx": 131072,
        "thinking_level": None,
        "include_thoughts": False,
        "notes": 'Live Gemini API model not in sync filter; added for full-catalog run, pricing/tier to be confirmed',
    },
}
