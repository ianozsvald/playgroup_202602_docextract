# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## Project Overview

This is a **multi-model LLM benchmark** that extracts structured fields from UK charity financial PDFs. It compares dozens of models across seven backends:
- **OpenRouter** (39 models, sync)
- **Doubleword Batch API** (44 registry entries, 22 confirmed-active as of 2026-12-17, async with checkpoints)
- **V7 Go** (32 models, async entity API with checkpoints)
- **Google DeepMind** (43 registry keys: 34 scored runs incl. 3 omni, 2 deprecated, 6 UNSUPPORTED; sync)
- **Cerebras** (2 models, sync)
- **Nebius Token Factory** (24 registry entries, sync)
- **Fireworks AI** (22 registry keys, all currently unpriced: starter `fireworks-glm-5p3-flash` plus 21 live-sync stubs; sync)

The benchmark scores each model using F1/Precision/Recall and generates an interactive HTML playground for analysis.

## Development Commands

### Setup
```bash
# Python 3.13 required (pinned in .python-version)
python -m venv .venv
. .venv/bin/activate
pip install -r requirements.txt

# Or use uv (faster):
uv venv
. .venv/bin/activate
uv pip install -r requirements.txt
```

### Smoke test
```bash
python providers/openrouter/client.py  # Should output JSON with charity_number
```

### Running extractions
```bash
# Single model (backend auto-detected from registry)
python extractor.py gemini-2.0-flash

# Multiple models
python extractor.py gemini-2.0-flash dw-qwen3.5-9b v7-go-agent-v2/claude-sonnet

# All models from all backends (idempotent)
python extractor.py

# Provider-specific runs
python extractor.py --all-openrouter
python extractor.py --all-doubleword
python extractor.py --all-v7
python extractor.py --all-google   # includes unpriced extraction stubs, skips 6 UNSUPPORTED keys; skip current 404 keys or the loop stops on the first all-error model
python extractor.py --all-cerebras
python extractor.py --all-nebius
python extractor.py --all-fireworks   # includes all 22 currently unpriced Fireworks keys

# Retry failed rows from previous run (DW/V7 resubmit; OpenRouter/Google/Cerebras/Nebius/Fireworks re-call error/blank rows only)
python extractor.py --retry-failed

# V7: override template JSON for a run
python extractor.py --all-v7 --v7-agent-template path/to/export.json
```

### Scoring and analysis
```bash
# Ranked leaderboard across all models
python score.py

# Verbose field-by-field diff for one model
python score.py data/playgroup_dev_extracted__openrouter__gemini-2.0-flash.tsv
python score.py data/playgroup_dev_extracted__v7__v7-go-agent-v2__claude-sonnet.tsv

# Regenerate interactive playground HTML
python playground.py

# After regenerate: verify tab numbers vs CSV/TSV and table↔chart sync
# (mandatory for agents — see /docextract-workflow → Playground Data Integrity Gate)
# Detailed checklist: .claude/skills/docextract-workflow/playground-integrity.md

# Check that every stats row has a matching TSV and rows_with_values matches TSV content
# Reports mismatches (missing TSV or count drift); never deletes anything; exits 1 on any mismatch
python extractor.py --check-stats
```

### Project workflow skill
```bash
# Session orientation + cadence (extract → score → playground → integrity gate → docs)
# Invoke in Claude Code / Cursor as: /docextract-workflow
```

Provider-specific gotchas (Cerebras quota pacing, retry-failed discipline, orphan stats,
stale .tmp behaviour): `.claude/skills/docextract-workflow/SKILL.md` → "Provider Gotchas".

### Log-scroll capture (optional)
```bash
# Drop a .output / log into media/log-scrolls/inputs/, then render a tail -f style MP4
python utility/render_log_scroll.py media/log-scrolls/inputs/run.output
python utility/render_log_scroll.py media/log-scrolls/inputs/run.output --duration 60 --visible-lines 18
# Outputs land in media/log-scrolls/outputs/ (gitignored)
```

### Syncing configs
```bash
# Dry-run: show models added/removed from DW Batch API vs local config (read-only, no file changes)
# Note: extractor.py auto-adds new models as stubs at startup — --diff is for manual inspection only
python -m providers.doubleword.sync --diff
# or: python providers/doubleword/sync.py --diff

# Show all models returned by the DW Batch API (raw list, no comparison)
python -m providers.doubleword.sync --probe-api

# Manual Doubleword sync (auto-sync DISABLED via SKIP_DOUBLEWORD_SYNC=1)
# providers/doubleword/models.py contains manual corrections for API model identifiers
# Doubleword's docs are out of sync with their API — model names corrected manually
python -m providers.doubleword.sync  # Only run if you want to reset to docs version

# Refresh V7 Go Agent v2 template from API
python -m providers.v7.sync

# Dry-run: show extraction models from the Gemini API not yet in the registry
python -m providers.google.sync
# Print raw generateContent model ids (no comparison, no file changes)
python -m providers.google.sync --probe
# Append stubs for new *extraction* models (chat/instruct only; never removes entries)
python -m providers.google.sync --write

# Fireworks AI: dry-run / probe / append extraction stubs (never removes entries)
python -m providers.fireworks.sync
python -m providers.fireworks.sync --probe
python -m providers.fireworks.sync --write
```

## Architecture

### Backend Auto-Detection

`extractor.py` merges seven model registries and auto-detects the backend:
- `dw-*` keys → Doubleword Batch API (`providers/doubleword/client.py`)
- `v7-*` keys → V7 Go entity API (`providers/v7/client.py`)
- `google-*` keys → Google DeepMind Gemini API (`providers/google/client.py`)
- `cerebras-*` keys → Cerebras Inference Cloud, OpenAI-compatible (`providers/cerebras/client.py`)
- `nebius-*` keys → Nebius Token Factory, OpenAI-compatible (`providers/nebius/client.py`)
- `fireworks-*` keys → Fireworks AI, OpenAI-compatible (`providers/fireworks/client.py`)
- Everything else → OpenRouter (`providers/openrouter/client.py`)

All backends share a common interface in `extractor.py` but have different execution patterns:
- **OpenRouter**: Synchronous per-row requests
- **Doubleword**: Async batch submission → poll completion → download results
- **V7 Go**: Async entity creation per row (or Go Agent v2 flow: empty entity + PDF upload) → poll output fields
- **Google**: Synchronous per-row requests via the OpenAI-compatible Gemini endpoint; requires `GOOGLE_API_KEY` (or `GEMINI_API_KEY` if `GOOGLE_API_KEY` is unset)
- **Cerebras**: Synchronous per-row requests via OpenAI-compatible API; requires `CEREBRAS_API_KEY`
- **Nebius**: Synchronous per-row requests via OpenAI-compatible API; requires `NEBIUS_TOKEN_FACTORY_KEY`
- **Fireworks**: Synchronous per-row requests via OpenAI-compatible API at `https://api.fireworks.ai/inference/v1`; requires `FIREWORKS_API_KEY` (or `FIREWORK_API_KEY` if `FIREWORKS_API_KEY` is unset)

### Model Registries

| File | Backend | Auto-sync? | Model Count |
|------|---------|------------|-------------|
| `providers/openrouter/models.py` | OpenRouter | ❌ Manual | 39 |
| `providers/doubleword/models.py` | Doubleword | ⚠️ **Partial** (new-model stubs auto-added; pricing manual) | 44 |
| `providers/v7/models.py` | V7 Go | ❌ Manual | 32 |
| `providers/google/models.py` | Google DeepMind | ⚠️ Manual trigger (`python -m providers.google.sync --write` appends extraction stubs; never removes) | 43 (34 scored runs incl. 3 omni + 2 deprecated + 6 UNSUPPORTED + stubs) |
| `providers/cerebras/models.py` | Cerebras | ⚠️ Manual trigger (`python -m providers.cerebras.sync --write` appends stubs; never removes) | 2 (populated from live `/v1/models`) |
| `providers/nebius/models.py` | Nebius Token Factory | ⚠️ Manual trigger (`python -m providers.nebius.sync --write` appends stubs; never removes) | 24 (all stubs; prices 0 until set manually) |
| `providers/fireworks/models.py` | Fireworks AI | ⚠️ Manual trigger (`python -m providers.fireworks.sync --write` appends stubs; never removes) | 22 (all currently unpriced: starter `fireworks-glm-5p3-flash` + 21 live-sync stubs) |

**Doubleword sync — two independent mechanisms:**
- **New-model detection** (always on for DW runs): `extractor.py` queries the DW Batch API `/v1/models` at startup. Any model not yet in `providers/doubleword/models.py` is auto-appended as a stub (`auto_added: True`, price `0.00`, tier `standard`). Review price/tier/ctx after the run.
- **Full docs pricing sync** (`SKIP_DOUBLEWORD_SYNC=1`, **disabled** by default): rewrites `providers/doubleword/models.py` from the docs markdown endpoint — disabled because docs identifiers don't match the batch API. `providers/doubleword/models.py` contains **manual corrections** (e.g. docs show `DeepSeek/DeepSeek-V4-Pro`; API expects `deepseek-ai/DeepSeek-V4-Pro`). To re-enable, remove `SKIP_DOUBLEWORD_SYNC` from `.env` (will overwrite manual edits).

**V7 Go pricing** (`price_in`/`price_out`) is manual — costs often show as `$0` in stats until set.

### Model Name Normalization

V7 and Nebius registry keys can contain `/` (e.g., `v7-go-agent-v2/claude-sonnet`, `nebius-zai-org/GLM-5.2`), but TSV filenames use `__`:
- Registry key: `v7-go-agent-v2/claude-sonnet`
- Output file: `data/playgroup_dev_extracted__v7__v7-go-agent-v2__claude-sonnet.tsv`
- Registry key: `nebius-zai-org/GLM-5.2`
- Output file: `data/playgroup_dev_extracted__nebius__nebius-zai-org__GLM-5.2.tsv`

`score.py` and `playground.py` join those TSV names back to stats/CSV keys that still use `/`. The scorer and playground **shorten** display names only when every model name that contains `__` shares the same `agent__` prefix (e.g., `gpt4-1` instead of `v7-go-agent-v2__gpt4-1`). Mixed `__` prefixes, including current Nebius ids, stay full-length. TSV filenames replace `/` with `__`. Nebius `extraction_stats.csv` keys keep `/`; V7 stats keys use `__`.

### Data Flow

```
data/playgroup_dev_in.tsv  (input: 11 charity PDFs with ground truth)
    ↓
extractor.py  (auto-detects backend, runs extraction)
    ↓
data/playgroup_dev_extracted__<provider>__<model>.tsv  (one per model)
data/extraction_stats.csv  (cumulative: provider, tier, F1, time, cost, batch_id)
data/extraction_call_log.csv  (per-row call log)
    ↓
score.py  (computes F1/Precision/Recall)
    ↓
playground.py  (generates interactive HTML)
    ↓
which-models-extracted-playground.html  (8 tabs)
    ↓
/docextract-workflow Playground Data Integrity Gate
  (numbers match CSV/TSV; tables ↔ charts in sync — then docs/commit)
```

### Scoring views in the playground

The playground embeds **two** views (do not equate them):

| View | Source | Tabs |
|------|--------|------|
| **Semantic F1** | `score.py` (exact IDs/dates, 0.5% numeric tolerance, fuzzy text) | Rankings, Provider Analysis |
| **Exact-match** | Strict string equality vs `playgroup_dev_expected.tsv` | Field Heatmap, Document Analysis, Errors, Deep Dive |

Time/cost come from `data/extraction_stats.csv`. Shared row builders (`rankRows`, `errorBreakdownRows`, `providerAggRows`, …) keep each tab’s table and chart on the same data. After `python playground.py`, run the integrity gate in `/docextract-workflow` (checklist: `.claude/skills/docextract-workflow/playground-integrity.md`).

### Checkpoint and Resume

**Doubleword** and **V7 Go** use async polling with graceful Ctrl-C handling. State files under `data/`:

| File | Purpose |
|------|---------|
| `.doubleword_checkpoints.json` | Batch resume state |
| `.doubleword_failed_rows.json` | Failed row indices for `--retry-failed` |
| `.doubleword_unavailable_models.json` | Models that failed on submit |
| `.v7_checkpoints.json` | V7 entity/run map for resume |
| `.v7_failed_rows.json` | V7 failed row indices for `--retry-failed` |
| `.google_quota_blocks.json` | Google models blocked by a daily or long quota 429, with the reset time; delete an entry to retry early |
| `.v7_unavailable_models.json` | V7 submit failures (delete entry to retry) |

When a Doubleword batch has partial failures, `extractor.py` downloads the error file and logs rejection reasons (e.g., `context_length_exceeded`). Use `--retry-failed` to re-submit those rows and merge results back.

V7 unavailable-model skips log **resolved settings** and **actionable hints** (e.g., file-upload 404, DNS issues, parent entity confusion).

### V7 Go Modes

V7 runs have two modes based on registry config:

| Mode | When | Behavior |
|------|------|----------|
| **Go Agent v2** | Entry has `agent_template_json` and `multimodal: True` | Empty entity → upload PDF to File property → poll tool-backed fields → merge into one JSON |
| **Single-output (legacy)** | No v2 template | Create entity with prompt+OCR text (or simple file upload) → poll one output property |

Most `providers/v7/models.py` entries are Go Agent v2 variants sharing `providers/v7/agent_v2_template.json`, differing only by `v7_property_model` (which model id drives the template tools).

**File property precedence** (Go Agent v2):
1. Per-model `file_field_slug` in config
2. `V7_GO_FILE_FIELD_SLUG` env var (ignored if it's the legacy default `document-pdf` while template names a different property)
3. File property id parsed from `agent_template_json`

If your agent lives in a different V7 project than the JSON export, set `file_field_slug` or `V7_GO_FILE_FIELD_SLUG` to the actual File property **id** from the V7 UI.

### Scoring Methodology

`score.py` uses field-level similarity scoring:

| Field Type | Scoring |
|------------|---------|
| **Exact** (`charity_number`, `report_date`) | 1.0 if equal, 0.0 otherwise |
| **Numeric** (`income_annually_in_british_pounds`, `spending_annually_in_british_pounds`) | 1.0 if within 0.5% tolerance, 0.0 otherwise |
| **Text** (address fields) | `SequenceMatcher` ratio on normalized strings (lowercase, collapse underscores/spaces) |

Per-document F1 is computed from field-level TP/FP/FN, then averaged across all documents.

**Provider aggregates** in `python score.py` tail output and README come from averaging F1/time/cost across **active** models only (F1 > 0). Doubleword `batch_id` is the real batch id; V7 `batch_id` is **synthetic** (checkpoint map key), not a Doubleword-style batch.

## Key Files

| File | Purpose |
|------|---------|
| `extractor.py` | Unified orchestrator: auto-detects backend, handles checkpoints. Auto-adds new DW models as stubs at startup; full docs pricing sync still disabled by default. |
| `providers/openrouter/client.py` | OpenRouter HTTP client (sync per-row) |
| `providers/doubleword/client.py` | Doubleword Batch API client (async batch: submit → poll → download) |
| `providers/v7/client.py` | V7 Go entity API client (async: create entity per row or Go Agent v2 flow with PDF upload) |
| `providers/google/client.py` | Google DeepMind Gemini API client (sync per-row via OpenAI-compatible endpoint; models flagged `api: interactions` use the Interactions REST endpoint instead; quota blocks are recorded in `data/.google_quota_blocks.json`; requires `GOOGLE_API_KEY` or `GEMINI_API_KEY`). Per-model TPM pacing via `GOOGLE_TPM_BUDGET` (default 15 000 input tokens/min; 0 disables). |
| `providers/google/models.py` | Google DeepMind model registry — 43 entries prefixed `google-*` (34 scored runs incl. 3 omni + 2 deprecated + 6 UNSUPPORTED + stubs). `thinking_level` field is passed as `reasoning_effort` kwarg to `chat.completions.create` in `providers/google/client.py`; `None` = no thinking config passed. |
| `providers/google/sync.py` | `--probe` lists live generateContent ids; default dry-run shows extraction models not yet in the registry; `--write` appends stubs (never removes). Skips TTS/image/music/robotics/agent and other specialty ids (`nano-banana`, `lyria`, `computer-use`, `transcribe`, `antigravity`, `deep-research`, `customtools`, `omni`) and API ids already mapped under another key. |
| `providers/cerebras/client.py` | Cerebras API client (sync per-row, OpenAI-compatible at `https://api.cerebras.ai/v1`); requires `CEREBRAS_API_KEY` |
| `providers/cerebras/models.py` | Cerebras model registry, `cerebras-*` keys. Developer tier exposes 2 models: `gpt-oss-120b` (text, $0.35/$0.75/M, standard) and `qwen-3.8-27b` (vision+text, $0.99/$1.49/M, premium). New stubs added by `python -m providers.cerebras.sync --write` start at price 0 / tier unknown until confirmed. |
| `providers/cerebras/sync.py` | `--probe` lists live Cerebras model ids; `--write` appends stubs for new ids (never removes entries) |
| `providers/nebius/client.py` | Nebius Token Factory client (sync per-row, OpenAI-compatible at `https://api.studio.nebius.ai/v1`); requires `NEBIUS_TOKEN_FACTORY_KEY`. Registry key prefix `nebius-{org}/{model}`; filenames use `__` for `/`. |
| `providers/nebius/models.py` | Nebius model registry, `nebius-{org}/{model}` keys. 24 models, all stubs with price 0/tier unknown until set manually. |
| `providers/nebius/sync.py` | `--probe` lists live Nebius model ids from `/v1/models`; `--write` appends stubs for new ids (never removes entries) |
| `providers/fireworks/client.py` | Fireworks AI client (sync per-row, OpenAI-compatible at `https://api.fireworks.ai/inference/v1`); requires `FIREWORKS_API_KEY` (`FIREWORK_API_KEY` fallback). Registry keys are `fireworks-<slug>`; the API id is `accounts/fireworks/models/<slug>`. Requests set `max_tokens=32768` because Fireworks defaults omitted values to 2048 and some PDFs exhaust smaller caps before JSON appears. Output files: `data/playgroup_dev_extracted__fireworks__<model>.tsv`. |
| `providers/fireworks/models.py` | Fireworks model registry, `fireworks-*` keys. 22 entries, all currently unpriced: starter `fireworks-glm-5p3-flash` plus 21 live-sync stubs. |
| `providers/fireworks/sync.py` | `--probe` lists live Fireworks model ids; `--write` appends stubs for new chat/instruct ids (never removes entries). Reads the public serverless catalog at `accounts/fireworks`; optional `FIREWORKS_ACCOUNT_ID` (`FIREWORK_ACCOUNT_ID` fallback) also lists that account's models. Also keeps inference-list chat aliases missing from the management catalog. Catalog ids with `supportsServerless=false` are skipped because they 404 without a dedicated deployment. If the management list is empty, sync falls back to `GET https://api.fireworks.ai/inference/v1/models`. Stubs copy catalog `contextLength` or inference `context_length` when present; otherwise `ctx` falls back to 262144. Confirm prices at https://fireworks.ai/models. |
| `score.py` | F1/Precision/Recall scorer with field-level similarity. No args → leaderboard; pass filename → verbose diff |
| `playground.py` | Generates `which-models-extracted-playground.html` from `data/`. Paired table/chart views per tab; F1 + exact-match dual scoring. After regenerate, agents must run `/docextract-workflow` Playground Data Integrity Gate. |
| `.claude/skills/docextract-workflow/` | Project workflow skill (`/docextract-workflow`): stage detection, cadence, and playground integrity checklist (`playground-integrity.md`). |
| `providers/*/models.py` | Model registries (OpenRouter manual, Doubleword manually corrected, V7 manual) |
| `providers/doubleword/sync.py` | Sync Doubleword pricing from docs endpoint (disabled by default via `SKIP_DOUBLEWORD_SYNC=1`; the old `model-pricing.md` URL 404s — live catalog is `/inference-api/models`). At extractor startup, `sync_from_api(write=True)` auto-appends stubs for new API models. Run with `--diff` for a dry-run report; `--probe-api` to dump the raw API model list. |
| `providers/v7/sync.py` | Refresh `providers/v7/agent_v2_template.json` from V7 API after UI property changes |
| `utils.py` | Shared helpers: `get_logger`, `extract_from_triple_backticks` (strips `<think>` blocks from reasoning models), `sanitize_error_message`; sync-client primitives `truncate_to_ctx`, `call_with_backoff`, `retry_after_secs`, `parse_retry_hint` (reads server retry hints and daily-limit wording), `QuotaExceeded` (raised instead of sleeping on daily or >300s waits), `RollingTokenPacer` (rolling token budget), `SYNC_RETRY_MARKERS`, `read_usage` (shared by OpenRouter, Google, Cerebras, Nebius, and Fireworks) |
| `providers/v7/ensure.py` | V7 Go configuration validation utilities |
| `utility/render_log_scroll.py` | Render fixed-viewport `tail -f` style log scroll MP4s; drop logs in `media/log-scrolls/inputs/` → outputs in `media/log-scrolls/outputs/` |

## Environment Variables

### Required for OpenRouter
```bash
OPENROUTER_API_KEY=sk-or-v1-...
```

### Required for Google DeepMind
```bash
GOOGLE_API_KEY=your-google-ai-studio-key  # https://aistudio.google.com/app/apikey
# GEMINI_API_KEY is accepted as a fallback if GOOGLE_API_KEY is unset
```

### Optional Google overrides
```bash
GOOGLE_TPM_BUDGET=15000  # per-model input-token/min cap; default 15000 (below free-tier 16k limit); 0 disables pacing
```

### Required for Doubleword
```bash
DOUBLEWORD_API_KEY=your-doubleword-api-key
```

### Required for V7 Go
```bash
V7_GO_API_KEY=your-v7-api-key  # or V7_API_KEY
V7_GO_WORKSPACE_ID=workspace-uuid
V7_GO_AGENT_ID=agent-project-uuid
```

### Required for Cerebras
```bash
CEREBRAS_API_KEY=your-cerebras-api-key
```

### Optional Cerebras overrides
```bash
CEREBRAS_TPM_BUDGET=60000  # per-minute token budget; default 60000 (below developer-tier cap)
```

### Required for Nebius Token Factory
```bash
NEBIUS_TOKEN_FACTORY_KEY=your-nebius-token-factory-key
```

### Optional Nebius overrides
```bash
NEBIUS_TPM_BUDGET=1000000  # per-minute token budget; default 1 000 000 (conservative safety guard)
```

### Required for Fireworks AI
```bash
FIREWORKS_API_KEY=your-fireworks-api-key  # preferred
FIREWORK_API_KEY=your-fireworks-api-key   # accepted alternate if FIREWORKS_API_KEY is unset
```

### Optional Fireworks overrides
```bash
FIREWORKS_ACCOUNT_ID=your-fireworks-account-id  # preferred; optional, lists this account's own models
FIREWORK_ACCOUNT_ID=your-fireworks-account-id   # accepted alternate
FIREWORKS_TPM_BUDGET=600000  # optional; default 0 (disabled); enable rolling 60s TPM guard when hitting 429s
```

### Optional V7 Go overrides
```bash
V7_GO_BASE_URL=https://go.v7labs.com  # default; avoid api.go.v7labs.com (DNS issues)
V7_GO_INPUT_FIELD_SLUG=document-text  # single-output agents
V7_GO_OUTPUT_FIELD_SLUG=extracted-json  # single-output agents
V7_GO_FILE_FIELD_SLUG=...  # File property for PDFs; for Go Agent v2 often omit
V7_GO_PARENT_ENTITY_ID=...  # Only for collection (child) projects — parent *entity* id (not project id)
V7_GO_PDF_DIR=data  # directory containing PDF files for multimodal upload
V7_GO_AUTO_ENSURE_PROPERTIES=1  # auto-create missing properties on the V7 agent
```

### Optional Doubleword overrides
```bash
SKIP_DOUBLEWORD_SYNC=1  # disable auto-sync of model registry (preserves manual identifier corrections)
```

See `docs/v7-go.md` for V7-specific setup details and `QUICKSTART.md` for full environment setup.

## Notes

- **Rate limits inflate time**: retry waits after HTTP 429 / token-quota errors happen inside the timed call, so a model's `total_elapsed_secs` and avg time include them. The playground flags these models ("rate-limited ×N", "incl. rate-limit waits") from `extraction_call_log.csv`; compare latency only for models without that flag.
- **Sync retry policy**: OpenRouter, Google, Cerebras, Nebius, and Fireworks share `call_with_backoff` (429/503/timeout/connection), honour `Retry-After`, and disable SDK retries (`max_retries=0`). A daily-limit 429 or a wait over `MAX_RETRY_WAIT_SECS` (300s) raises `QuotaExceeded` immediately instead of sleeping. Google records that block in `data/.google_quota_blocks.json` until the limit resets (midnight Pacific for daily limits) and skips the model until then. Timeouts are 600s (OpenRouter/Google), 300s (Nebius/Fireworks), and 180s (Cerebras). TPM pacing is on for Cerebras and Nebius, and per model for Google (`GOOGLE_TPM_BUDGET`). After a partial failure, `--retry-failed` re-calls error/blank rows and keeps filled rows.
- **Cerebras TPM ceiling — large docs permanently fail**: `cerebras-gpt-oss-120b` rows 5, 8, 10 (PDFs with ~93k, ~122k, ~251k prompt tokens) exceeded the Cerebras developer-tier 60k TPM cap and cannot be recovered without an upgraded plan. The model therefore scores on 8/11 documents (F1=0.73). This is a provider-tier constraint, not a code bug.
- **Runs are idempotent**: `extractor.py` skips models whose output files already exist under `data/`. Pass `--retry-failed` to re-call only error/blank sync-provider rows while keeping filled rows.
- **Graceful shutdown**: Ctrl-C during Doubleword or V7 polling preserves checkpoints and resumes on next run
- **All providers scored together**: `score.py` and `playground.py` automatically include any `data/playgroup_dev_extracted__*.tsv` files regardless of backend
- **Playground integrity**: After `python playground.py`, numbers in every tab must match `score.py` / `extraction_stats.csv` / TSVs, and tables must stay in sync with charts — enforce via `/docextract-workflow` (do not hand-edit the HTML)
- **Short labels in UI**: When every `__`-suffixed model shares the same `agent__` prefix, leaderboards and playground show shortened names (e.g., `gpt4-1`). Mixed prefixes, including current Nebius ids, stay full-length. TSV filenames replace `/` with `__`. Nebius stats CSV keys keep `/`.
- **OpenRouter tiers** (in `providers/openrouter/models.py`): `free`, `ultra_cheap` (<$0.30/M), `great_value` ($0.30–$1.00/M), `premium` (>$1.00/M)
- **Doubleword tiers** (in `providers/doubleword/models.py`): `budget`, `standard`, `premium`, `ocr`; prices are **Async (`1h` tariff)** $/M, last synced from app.doubleword.ai/models 2026-12-17, checked against the live API `GET https://api.doubleword.ai/v1/models?include=pricing` (needs `DOUBLEWORD_API_KEY`; the docs catalog at `docs.doubleword.ai/inference-api/models` is a cross-check only). Batch 24h is cheaper; default extractor window remains `1h`. Costs for stored runs are recomputed from tokens with the tariff in effect on the run date; runs before a price change keep the price recorded at the time.
- **Doubleword config metadata**: Each entry has `intelligence` score, `quantization`, `apis` (batch/async/realtime), `params_total`/`params_active`, `thinking_default`, `dottxt` flag (structured gen), `ocr` flag with `ocr_prompt`/`ocr_max_image_dim`, optional `two_step_ocr` + `ocr_extract_model`, `description`, and `usage_notes`
- **Reasoning model handling**: `<think>` blocks from reasoning models (GLM-5.1, Qwen3.5 family) are stripped by `utils.extract_from_triple_backticks` before JSON extraction
- **OCR models**: Receive PDF pages as base64-encoded JPEG images via PyMuPDF (not OCR text); configured with `ocr: True` and model-specific prompts in the registry
- **Two-step OCR→extract** (`two_step_ocr: True`): Pure-OCR models (e.g. `dw-deepseek-ocr-2`) that ignore JSON instructions run step 1 as OCR-only, then step 2 as a text extraction batch via `ocr_extract_model` (see `providers.doubleword.client.submit_text_extraction_batch`). Re-run the model after enabling to refresh scored TSV/F1.
- **Hardest fields** (even top models struggle): `income_annually_in_british_pounds`, `spending_annually_in_british_pounds`
- **Google key preference**: client and sync read `GOOGLE_API_KEY` first, then `GEMINI_API_KEY`. A stale fallback key can 401 while a current `GOOGLE_API_KEY` still works.
- **Google stubs**: `--all-google` and default `python extractor.py` include the unpriced extraction stubs (skipping the 6 UNSUPPORTED keys). Omni 1.2 Flash and 3.1 Pro customtools are priced from the pricing page (2026-12-21); omni 1.1, omni flash preview and robotics-er are not on that page and stay at $0. Fill prices/tiers before treating the other stubs as costed.
- **Google 404 / abort**: this project's key currently 404s `gemini-4-argon`, `gemini-2.5-pro`, `gemini-2.5-flash`, and `gemini-2.5-flash-lite`. `_run_google` raises when a model produces no usable rows, and `main()` does not catch that error, so `--all-google` and default `python extractor.py` stop before later Google stubs and later backends. Existing Argon TSVs remain scored historical runs. Prefer `google-gemini-3.8-flash` for a live smoke extraction.
- **Fireworks stubs**: `--all-fireworks` and default `python extractor.py` include all 22 currently unpriced Fireworks keys. Fill prices/tiers before treating those runs as costed. Stubs copy catalog `contextLength` or inference `context_length` when present; otherwise `ctx` falls back to 262144.
- **Fireworks unsupported models**: registry entries whose `notes` starts with `UNSUPPORTED:` are silently skipped by `--all-fireworks`. Currently: `fireworks-rune` (System One decision model; rejects `/v1/chat/completions` with 400).
- **Google unsupported models**: the same `UNSUPPORTED:` rule skips 6 keys in `--all-google`: `google-computer-use-2.5-preview-10-2025` (needs the Computer Use tool, which this pipeline lacks) and the agent-only `google-deep-research-*` (×2) and `google-antigravity-*` (×3) keys (400 "refers to an agent"). Omni keys stay enabled; they use the Interactions API.
- **Fireworks TPM pacing**: disabled by default (`FIREWORKS_TPM_BUDGET=0`). Set a positive integer (e.g. `FIREWORKS_TPM_BUDGET=600000`) to enable the same rolling 60-second token guard used by Cerebras and Nebius. Use when hitting 429s on rapid multi-model runs.
- **fireworks-minimax-m3p1-flash**: 9/10 rows extracted. Row 2 (`34646877…pdf`) returns empty after a full 32768-token retry — the model exhausts the completion budget on reasoning before JSON output. Accepted as a known blank; not counted against the model's F1 average.
