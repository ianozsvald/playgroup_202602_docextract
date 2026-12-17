"""Cerebras model registry.

Direct provider integration for Cerebras Inference Cloud (OpenAI-compatible API at
https://api.cerebras.ai/v1). Model short names use the `cerebras-*` prefix, e.g.
`cerebras-llama3.1-8b`, where the suffix is the Cerebras model id.

Entries are generated from the live model list by `sync_cerebras_models.py --write`.
Existing entries are never overwritten or removed by the sync; edit pricing and tier
by hand once confirmed on https://www.cerebras.ai/pricing. Pricing is USD per 1M tokens.

Developer tier (self-serve, pay-as-you-go) exposes exactly two models via /v1/models.
All other models in Cerebras's catalog require a Dedicated (enterprise) contract.
"""

CEREBRAS_MODELS: dict[str, dict] = {
    "cerebras-gpt-oss-120b": {
        "model": 'gpt-oss-120b',
        "multimodal": False,
        "modalities": ['text'],
        "tier": 'standard',
        "price_in": 0.35,
        "price_out": 0.75,
        "ctx": None,
        "thinking_level": None,
        "notes": 'OpenAI OSS 120B on Cerebras shared tier; ~3,000 tok/s. Text-only. Developer tier API.',
    },
    "cerebras-qwen-3.8-27b": {
        "model": 'qwen-3.8-27b',
        "multimodal": True,
        "modalities": ['text', 'image'],
        "tier": 'premium',
        "price_in": 0.99,
        "price_out": 1.49,
        "ctx": None,
        "thinking_level": None,
        "notes": 'Alibaba Qwen 3.8 27B on Cerebras shared tier; ~1,850 tok/s. Vision-capable (image inputs). Developer tier API.',
    },
}
