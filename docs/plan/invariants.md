# Project Invariants
> Self-contained reference — key constraints extracted here at planning time.
> Truth sources linked for updates; update those files and re-extract here when they change.

## Key constraints
- Python 3.13 runtime via uv / venv.
- Direct Google DeepMind Gemini API support via OpenAI-compatible endpoint with existing `openai` client.
- Output format: Tab-separated key-value pairs (`key=value`) per row matching `ALL_FIELDS`.
- Model naming convention: `google-*` prefix for direct provider auto-detection; `fireworks-*` prefix for Fireworks AI auto-detection.
- Live Fireworks catalog refresh is manual: `python -m providers.fireworks.sync` (dry-run / `--probe` / `--write`; `--write` appends chat/instruct stubs only). Sync reads the public serverless catalog, keeps inference-list chat aliases missing from that catalog, and skips catalog ids with `supportsServerless=false`.
- Synchronous per-row extraction over `data/playgroup_dev_in.tsv` matching OpenRouter parity.
- Google client and sync prefer `GOOGLE_API_KEY`, then `GEMINI_API_KEY`.
- Fireworks client and sync prefer `FIREWORKS_API_KEY`, then `FIREWORK_API_KEY`. Optional account listing prefers `FIREWORKS_ACCOUNT_ID`, then `FIREWORK_ACCOUNT_ID`.
- Fireworks stubs copy catalog `contextLength` or inference `context_length` when present; otherwise `ctx` falls back to 262144.
- Live Gemini catalog refresh is manual: `python -m providers.google.sync` (dry-run / `--probe` / `--write`; `--write` appends extraction/chat stubs only). Sync skips specialty ids (TTS, image, music, robotics, agents, and related markers) and API ids already mapped under another registry key.
- This project's Google key currently 404s `gemini-4-argon`, `gemini-2.5-pro`, `gemini-2.5-flash`, and `gemini-2.5-flash-lite`. `--all-google` stops when a model produces no usable rows.
→ Source: docs/plan/interview_summary.md § Constraints; docs/plan/DECISIONS.md (2026-12-20)

## Provider Ideas & Constraints Learned from OpenRouter, Doubleword, and V7 Go
1. **Model Identifier Disambiguation & Safe Naming**:
   - Registry keys use `google-*` prefix (e.g. `google-gemini-4-argon`) mapping to official API model IDs (`gemini-4-argon`).
   - Output TSVs use standard naming: `data/playgroup_dev_extracted__google__<model_short_name>.tsv`.
2. **Context Window Checks & Safe Truncation**:
   - Check model `ctx` limit. For huge context models (1M+ for Argon/Flash), truncation is rarely needed, but context bounding formula `(max_ctx_tokens - 2000) * 4 - len(prompt_template)` is enforced as defense-in-depth.
3. **Robust Rate-Limit Handling (429 & ResourceExhausted)**:
   - Sync clients (OpenRouter, Google, Cerebras, Nebius, Fireworks) share `utils.call_with_backoff`: 5 retries, waits 10/20/40/80/160s or `Retry-After` when present, markers for 429/503/timeout/connection, SDK `max_retries=0`.
   - Timeouts: OpenRouter/Google 600s, Nebius/Fireworks 300s, Cerebras 180s. Cerebras uses `max_retries=0` when estimated tokens exceed `CEREBRAS_TPM_BUDGET`.
   - TPM pacing stays on Cerebras (`CEREBRAS_TPM_BUDGET`) and Nebius (`NEBIUS_TPM_BUDGET`). `--retry-failed` re-calls error/blank sync rows and keeps filled rows. Doubleword and V7 use failed-row manifests.
4. **Extraction Cleaning & Triple-Backtick Extraction**:
   - Models wrap output in ` ```json ... ``` ` or append thoughts.
   - Reuse `utils.extract_from_triple_backticks()` and `_parse_llm_response()` for whitespace, currency stripping, and uppercase address normalization.
5. **Usage Telemetry & Cost Accounting**:
   - Track `prompt_tokens`, `completion_tokens`, and calculate `total_cost_usd` via model `price_in` and `price_out`.
   - Record call telemetry to `data/extraction_call_log.csv` and dedicated `logs/llm_google_calls.log`.
6. **Execution Idempotency & Pre-run Planning**:
   - Extractor inspects existing TSV files before running (`_print_provider_plan`). Existing runs are skipped unless explicitly targeted or retried.
7. **Scoring & Leaderboard Parity**:
   - `score.py` automatically parses `playgroup_dev_extracted__google__*.tsv` and `playgroup_dev_extracted__fireworks__*.tsv`.
   - `playground.py` groups `google` with distinct provider label (`Google DeepMind`) and `fireworks` with label (`Fireworks AI`) across all 8 tabs.
8. **Decision ownership SSOT** → `docs/plan/DECISION-OWNERSHIP.md`.
→ Source: docs/plan/DECISIONS.md

## Tech stack & runtime
- Python 3.13 (.python-version).
- Key packages: `openai`, `httpx`, `python-dotenv`, `loguru`, `pytest`, `pytest-cov`.
- Model split — Planning: claude-opus-5-5 · Execution: claude-sonnet-5-5.
→ Source: docs/plan/TRAIL.md § Original Material

## Project rules
- No direct commits to main or master — always work on a named branch (`slice/<N>-<name>`).
- TDD-first — automated tests and smoke test verification before marking slice passed.
- Reuse first: compose existing public helpers and registries before creating parallel structures.
- Preserve existing comments and docstrings across modified files.
→ Source: CLAUDE.md + ~/.claude/CLAUDE.md
