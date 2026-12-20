"""Fireworks AI model registry.

OpenAI-compatible inference API at https://api.fireworks.ai/inference/v1.
Registry keys use the `fireworks-<slug>` prefix, e.g. `fireworks-glm-5p3-flash`,
where the slug is the last path segment of the Fireworks model id
(`accounts/fireworks/models/glm-5p3-flash`). The full API id is stored in `model`.

New stubs are appended by `python -m providers.fireworks.sync --write`.
Existing entries are never overwritten or removed by the sync; edit pricing and
tier by hand once confirmed at https://fireworks.ai/models. Pricing is USD per 1M tokens.

Requires FIREWORKS_API_KEY in the environment or .env.
"""

FIREWORKS_MODELS: dict[str, dict] = {
    "fireworks-glm-5p3-flash": {
        "model": "accounts/fireworks/models/glm-5p3-flash",
        "multimodal": False,
        "modalities": ["text"],
        "tier": "unknown",
        "price_in": 0,
        "price_out": 0,
        "ctx": 1_048_576,
        "thinking_level": None,
        "notes": "GLM 5.3 Flash on Fireworks serverless. Starter smoke model from the Fireworks quickstart. Pricing to be confirmed.",
    },
}
