# UK Charity Document Extraction — Multi-Model Benchmark

Extract structured fields from UK charity financial PDFs using LLMs via [OpenRouter](https://openrouter.ai/), the [Doubleword Batch API](https://docs.doubleword.ai/batches/getting-started-with-batched-api), [V7 Go](https://docs.go.v7labs.com/) (agent/entity API), Google DeepMind, Cerebras, Nebius Token Factory, or Fireworks AI, then score and rank the results across every extracted run in `data/` (dozens of models across those backends). V7 is an optional backend for product-style runs (e.g. Doc Risk Auditor).

**Jump to:** [Hosted demos](#hosted-demos) | [Key Findings](#key-findings) | [Setup](#setup) | [Workflow](#end-to-end-workflow) | [V7 Go](#v7-go-optional-backend) | [Results](#results) | [Repo Reference](#whats-in-this-repo) | [Dataset](#dataset) | [V7 doc (short)](docs/v7-go.md)

## Hosted demos

Browse results **without cloning** — mirrors of this repo’s playground on [neomatrix369.github.io](https://neomatrix369.github.io/):

| What | Link |
|------|------|
| **Playground archive** (33 snapshots, embedded viewer) | [Open archive](https://neomatrix369.github.io/demos/playgroup-202602-docextract/) |
| **Hosted latest playground** (209 scored runs) | [Latest snapshot](https://neomatrix369.github.io/demos/playgroup-202602-docextract/latest/) · [Direct (no date)](https://neomatrix369.github.io/demos/playgroup-202602-docextract/which-models-extracted-playground.html) |
| **Project write-up** (findings & methodology) | [Project page](https://neomatrix369.github.io/pages/playgroup-202602-docextract.html) |
| **Doubleword extraction guide** (video + walkthrough) | [Guide](https://neomatrix369.github.io/demos/playgroup-202602-docextract/extractor-all-doubleword.html) |

> **Who is this for?**
>
> - **Playgroup attendees** — start with [QUICKSTART.md](QUICKSTART.md), then follow the [Workflow](#end-to-end-workflow) section below.
> - **Curious explorers** — read the [Key Findings](#key-findings) and open the [interactive playground](which-models-extracted-playground.html) locally, or use the **[hosted playground archive](https://neomatrix369.github.io/demos/playgroup-202602-docextract/)** (no install).
> - **Contributors / extenders** — see [Repo Reference](#whats-in-this-repo) for the full file map and how pieces connect.
> - **Doubleword team** — see [Key Findings](#key-findings) for benchmark results, the [Doubleword Batch API](#doubleword-batch-api-configmodelsdoublewordpy) tier table, and note the [timing and cost](#doubleword-batch-api--timing-and-cost) details. V7 rows show up in the same `score.py` / playground outputs once `data/playgroup_dev_extracted__v7__*.tsv` exist — see [V7 Go — Timing and cost](#v7-go--timing-and-cost) and [pricing](#auto-sync-pricing) below.
> - **V7 Go users** — see [V7 Go (optional backend)](#v7-go-optional-backend), the [V7 registry](#v7-registry) table, and the focused guide [docs/v7-go.md](docs/v7-go.md).

---

## Key Findings

> **Provider aggregates below** match `python score.py` over every `data/*_dev_extracted__*.tsv` file present on **2026-12-21** (**209** scored runs: **46** counted as OpenRouter — 39 under `playgroup_dev_extracted__openrouter__*.tsv` plus **7** legacy paths without a provider segment, which `score.py` treats as OpenRouter — plus **50** Doubleword, **33** V7, **34** Google, **2** Cerebras, **23** Nebius, and **21** Fireworks). **Registries:** 39 OpenRouter keys, 44 Doubleword models (22 confirmed-active in DW API as of 2026-12-17, 21 potentially deprecated, 1 deprecated `dw-flint`; Async prices filled 2026-09-11 and re-checked against the live API `1h` tariff on 2026-12-11; full app-scrape re-sync 2026-12-17 (prices −20–40%, 8 models +vision, 2 +video, 3 price=0 stubs activated); 5 stubs auto-added: `dw-ergo`, `dw-minimax-m3.1-flash`, `dw-flint`, `dw-qwen4-35b`, `dw-deepseek-v4.1-flash-1214`; `dw-ergo` confirmed back in DW API 2026-12-17 after transient absence 2026-12-16), 32 V7 keys, 43 Google registry keys (14 scored active + 2 deprecated + omni/gemma stubs manually added), 2 Cerebras keys, 24 Nebius keys (23 chat + 1 embedding, all stubs), and 22 Fireworks keys (21 scored; `fireworks-rune` skipped — UNSUPPORTED endpoint) — see `providers/*/models.py`. Refresh numbers and [which-models-extracted-playground.html](which-models-extracted-playground.html) after new extractions: `python score.py` (check the printed **Provider summary**), then `python playground.py`.

**V7 Go** is an optional extraction backend. Completed runs write `data/playgroup_dev_extracted__v7__*.tsv`; `python score.py` and the playground score them like the other backends.

**Provider summary** (active = models with F1 > 0; same math as the tail of `python score.py`):

| Provider | Models | Active | Failed | Avg F1 | Best F1 | Best Model | Avg Fields | Avg Time(s) | Avg Cost($) |
|----------|--------|--------|--------|--------|---------|------------|------------|-------------|-------------|
| Fireworks | 21 | 21 | 0 | 0.937 | 0.950 | fireworks-inkling-2-small | 76.7/85 (90%) | 201.9 | — |
| Google | 22 | 22 | 0 | 0.919 | 0.944 | google-gemini-3.8-flash | 74.7/85 (88%) | 124.4 | 0.2620 |
| Nebius | 23 | 23 | 0 | 0.901 | 0.952 | nebius-zai-org__GLM-5.2 | 72.1/85 (85%) | 130.2 | — |
| Doubleword | 50 | 48 | 2 | 0.843 | 0.948 | dw-muse-spark-open | 66.7/85 (79%) | 641.7 | 0.0786 |
| Cerebras | 2 | 2 | 0 | 0.838 | 0.947 | cerebras-qwen-3.8-27b | 64.7/85 (76%) | 129.8 | 0.1943 |
| V7 Go | 33 | 33 | 0 | 0.833 | 0.852 | v7-go-agent-v2__gpt4-1 | 62.8/85 (74%) | 123.8 | — |
| OpenRouter | 46 | 33 | 13 | 0.788 | 0.946 | gemini-3-pro | 59.9/85 (71%) | 614.4 | 0.1584 |

† Mixed `__` prefixes (V7 and Nebius) keep full ids in `score.py` / the playground. **V7 cost** prints as `-` while `price_in` / `price_out` stay 0 in `providers/v7/models.py`; **`batch_id`** in CSV is synthetic — see [V7 Go — Timing and cost](#v7-go--timing-and-cost).

**Fireworks AI** leads provider averages with F1 **0.937** across 21 models (0 failures); `fireworks-inkling-2-small` (F1=0.950) is global #2. The highest **single-model** F1 is Nebius `nebius-zai-org__GLM-5.2` (0.952, global #1). **Google (direct)** benchmarks **29 active models** averaging F1 **0.924** (no failures); `google-gemini-3.8-flash` ranks highest among Google models (F1=0.944). Doubleword’s snapshot **average** F1 (0.843) edges OpenRouter’s (0.788); `dw-muse-spark-open` (0.948, global #3) is Doubleword’s best. **V7** averages **0.833** F1 with **no** failed runs among the 33 scored files. OpenRouter’s average is still reduced by free-tier failures; Doubleword’s average cost per active model (~$0.079) is lower than OpenRouter’s (~$0.158). V7 dollar totals stay at zero until pricing is mirrored into config (see [Auto-Sync Pricing](#auto-sync-pricing)).

**Nebius Token Factory** (23 chat models benchmarked 2026-12-16) ranks `nebius-zai-org__GLM-5.2` global #1 at F1 0.952 — the new top of the leaderboard. Provider average F1 is **0.901** (3rd among the 7 scored providers), with 0 failed runs. Nebius pricing is not yet set in `providers/nebius/models.py`, so cost prints as `-` in `python score.py` (playground shows `—`). Average time is **130.2s** after joining TSV ids (`__`) to `extraction_stats.csv` keys (`/`). `--all-nebius` runs every registry key, including `nebius-Qwen/Qwen3-Embedding-8B` (embedding model at the bottom of the registry; that id has no scored TSV).

**Cerebras** (2 models, one run each) ranks `cerebras-qwen-3.8-27b` 6th overall at F1 0.947, on 11 of 11 rows after a retry filled a blank row. It is one of the more expensive models per run ($0.369 vs the ~$0.079 Doubleword average). `cerebras-gpt-oss-120b` scores F1 0.729 on **8 of 11 rows**: call-log rows 5, 8, and 10 failed with Cerebras token-quota (429) errors and then dropped connections, even after retries, so its F1 is partial-coverage and not comparable with full-coverage models.

Historical `gemini-2.0-flash`, `gemini-2.5-flash`, `gemini-3-flash`, and `gemini-3-pro` rows predate per-call usage capture, so their displayed time/cost values are estimates rather than measured spend.

**Top 5 models by F1 score:**

| Rank | Model | Provider | F1 | Precision | Recall | Fields Found |
|------|-------|----------|----|-----------|--------|-------------|
| 1 | nebius-zai-org__GLM-5.2 | Nebius | 0.952 | 0.975 | 0.929 | 79.0/85 (93%) |
| 2 | nebius-Qwen__Qwen3.8-27B | Nebius | 0.949 | 0.975 | 0.923 | 78.5/85 (92%) |
| 3 | dw-muse-spark-open | Doubleword | 0.948 | 0.975 | 0.922 | 78.4/85 (92%) |
| 3 | nebius-meta-models__muse-spark-open | Nebius | 0.948 | 0.975 | 0.922 | 78.4/85 (92%) |
| 5 | nebius-thinkingmachines__Inkling-2-Small | Nebius | 0.947 | 0.975 | 0.921 | 78.3/85 (92%) |

*(Best Google run: **google-gemini-3.8-flash** at F1 **0.944** (rank 12); best V7 run: **v7-go-agent-v2__gpt4-1** at F1 **0.852**; Nebius pricing not yet set — cost shows as `-`. Run `python score.py` for the full sort.)*

**Takeaways:**

- **Fireworks AI leads provider averages** (F1 **0.937**, 21 models, 0 failures) after the 2026-12-20 Fireworks first-run benchmark. `fireworks-inkling-2-small` (F1=0.950) is global #2; `nebius-zai-org__GLM-5.2` (F1=0.952) remains global #1. `nebius-Qwen__Qwen3.8-27B` is 3rd (0.949); `dw-muse-spark-open` and `nebius-meta-models__muse-spark-open` tie at 4th (0.948). Nebius averages F1 **0.901** across 23 chat models with **0 failures** — ranking 3rd among the 7 scored providers. **Doubleword** still holds the highest single-model Doubleword result (`dw-muse-spark-open`, 0.948). **Google direct** averages F1 0.924 (29 models, 0 failures), best at `google-gemini-3.8-flash` (0.944).
- **48 of 50 Doubleword models produced usable results.** Standard text LLMs score F1 0.820–0.948. Newest additions: `dw-deepseek-v4.1-flash-1214` (F1=0.943, 11/11 rows, 24s) and `dw-qwen4-35b` (F1=0.902, 10/11 rows — row 10 exceeds its 32k ctx limit). `dw-flint` has no result: Doubleword blocks batch access to it with a routing rule (HTTP 403). Three OCR-specialist models were benchmarked: `dw-olmocr-2-7b-1025` (F1=0.090), `dw-lightonocr-2-1b-bbox-soup` (F1=0.000), and `dw-deepseek-ocr-2` (F1=0.335 via the **two-step OCR→extract** pipeline — step 1: OCR images → markdown via DeepSeek-OCR-2; step 2: markdown → JSON via `dw-qwen3-5-4b`). The extractor still supports `two_step_ocr` + `ocr_extract_model`; the current Doubleword registry has no entries with those flags set. Two models returned empty/zero-F1 results on the 2026-10-22 snapshot: `dw-qwen3.5-397b` and `dw-lightonocr-2-1b-bbox-soup`.
- **Free-tier models universally failed** on this task — the 15 zero-score runs are either free-tier or had context/format issues. This includes `llama-3.3-70b-free`, `gemma-3-27b-free`, `gemma-3n-free`, and others.
- **Precision is consistently high across the top of the leaderboard** (about 0.96–0.99 for F1 ≥ 0.90), meaning when models extract a field, they're usually correct. The differentiator is recall — whether they find all fields.
- **The hardest fields** are `income_annually_in_british_pounds` and `spending_annually_in_british_pounds` — even top models miss these on some documents.
- **V7 Go** uses the same field schema and scorer; quality depends on your deployed agent and template. Use `--all-v7` or a single `v7-*` key, then compare F1 side-by-side with OpenRouter and Doubleword in `score.py` and the playground.

For the full interactive breakdown (field heatmaps, per-document analysis, error patterns, provider comparisons), open the **[Model Extraction Playground](which-models-extracted-playground.html)** locally in a browser, or the **[hosted archive](https://neomatrix369.github.io/demos/playgroup-202602-docextract/)** on neomatrix369.github.io. It has 8 tabs: Rankings, Field Heatmap, Document Analysis, Error Breakdown, Deep Dive, Recommendations, Provider Analysis, and Project Evolution.

**Two scoring views in the playground:** Rankings / Provider Analysis use **semantic F1** from `score.py`; Field Heatmap, Document Analysis, Errors, and Deep Dive use **exact-match** vs the expected TSV. F1 can be higher than exact-match when values are close but not identical — that is expected. After regenerating with `python playground.py`, confirm every tab’s numbers match the CSV/TSV sources and that each table stays in sync with its chart (agents: `/docextract-workflow` → Playground Data Integrity Gate).

### Doubleword Batch API — Timing and Cost

Doubleword batch stats (elapsed time, tokens, cost) were backfilled by querying batch metadata via `batches.list()`. The pipeline now uses API-reported `created_at`/`completed_at` timestamps for accurate elapsed time and stores `batch_id` for traceability. Per-request cost is computed from token counts and config pricing. On 2026-09-11, missing DW stub prices were filled from the live catalog **Async** $/M tier (closest match to historical config / default `1h` windows; Batch 24h is cheaper), and `extraction_stats.csv` costs were recomputed from stored tokens. On 2026-12-11, Doubleword costs were recomputed again from stored tokens using the live API **1h** tariff (`GET /v1/models?include=pricing`) for every run on or after that tariff's start date; runs before a price change keep the price recorded at run time, because the API does not publish past prices. Three runs that had recorded $0 (`dw-muse-spark-open`, `dw-deepseek-v4.1-flash-1017`, `dw-kimi-k3.1-pro`) now carry real cost, and two runs had stale prices corrected (`dw-lightonocr-2-1b-bbox-soup`, `dw-qwen3.5-35b-a3b-dottxt`). Runs with no token data keep $0: `dw-qwen3.5-397b` (2026-03-07, empty results). The later `dw-deepseek-ocr-2` run (2026-08-22) has measured time/cost (59s, $0.0156) and F1 0.335. OpenRouter: 15 catalog prices refreshed from the live API; 25 older paid runs still lack token usage so costs stay estimated (`~`) until re-run.

After each batch is submitted and again when it completes (or fails), `extractor.py` logs a direct link to the batch in the DW web UI: `https://app.doubleword.ai/batches/<id>`. This appears in the console output so you can monitor progress without needing the batch ID separately.

<a id="v7-go--timing-and-cost"></a>

### V7 Go — Timing and cost

V7 runs are **async** with **checkpoints** and **resume** (`data/.v7_checkpoints.json`), similar in spirit to Doubleword batch polling. There is no Doubleword-style `batches.list()` backfill: elapsed time is measured around this client’s create → upload (when applicable) → poll loop. **Token counts are not returned** on the entity API path used here, so cost in `extraction_stats.csv` is derived only from optional `price_in` / `price_out` on each `V7_MODELS` entry (often leaving **$0**). The **`batch_id`** column stores a **synthetic** identifier for the run checkpoint map, not a Doubleword batch id. Failed rows and unavailable models are tracked in `data/.v7_failed_rows.json` and `data/.v7_unavailable_models.json` (parallel to Doubleword’s `data/.doubleword_*` files).

<a id="auto-sync-pricing"></a>

### Auto-Sync Pricing (Doubleword) and other registries

**Doubleword** — Two separate mechanisms:

- **New-model auto-add** (always on for DW runs): `extractor.py` queries the DW Batch API `/v1/models` at startup. Any model not yet in `providers/doubleword/models.py` is automatically appended as a minimal stub (`auto_added: True`, `price_in`/`price_out: 0.00`, `tier: standard`). The run proceeds immediately; review pricing and tier in the config afterward.
- **Full docs pricing sync** (`SKIP_DOUBLEWORD_SYNC=1`, **disabled** by default): rewrites `providers/doubleword/models.py` from the docs markdown pricing page. Disabled because Doubleword's docs identifiers don't match their batch API — `providers/doubleword/models.py` has **manual corrections** (e.g. docs show `DeepSeek/DeepSeek-V4-Pro`; API expects `deepseek-ai/DeepSeek-V4-Pro`). To re-enable, remove `SKIP_DOUBLEWORD_SYNC` from `.env` (will overwrite manual edits).

Run `python -m providers.doubleword.sync --diff` for a dry-run report of new/gone models without writing any files.

**OpenRouter** — The 39 models and their per-token pricing live in `providers/openrouter/models.py` and are **maintained manually** in this repo; `extractor.py` does not fetch them from a remote pricing API.

**V7 Go** — Same as OpenRouter: **no auto-sync**. All **32** entries are hand-maintained in `providers/v7/models.py`. Until you set realistic `price_in` / `price_out`, leaderboard **Cost($)** for V7 prints `-` even though V7 may bill you in their product UI.

**Google DeepMind** — Manual trigger, same pattern as Cerebras and Nebius. `python -m providers.google.sync` dry-runs the live Gemini catalog; `--probe` prints raw `generateContent` ids; `--write` appends extraction/chat stubs (`price_in`/`price_out: 0`, `tier: unknown`, `ctx` from the API). Specialty live ids (TTS, image, music, robotics, agents) and API ids already mapped under another key are skipped. Requires `GOOGLE_API_KEY` (or `GEMINI_API_KEY` if `GOOGLE_API_KEY` is unset). New stubs stay unpriced until confirmed; `--all-google` will still attempt them.

**Fireworks AI** — Manual trigger, same pattern as Cerebras, Nebius, and Google. `python -m providers.fireworks.sync` dry-runs the live catalog; `--probe` prints raw ids; `--write` appends chat/instruct stubs. Embeddings, rerankers, routers, image, and audio ids are skipped. Requires `FIREWORKS_API_KEY` (`FIREWORK_API_KEY` is accepted as a fallback). Sync reads the public serverless catalog at `accounts/fireworks`; optional `FIREWORKS_ACCOUNT_ID` (`FIREWORK_ACCOUNT_ID` fallback) also lists that account's own models. Inference-list chat aliases missing from that catalog are kept; catalog ids with `supportsServerless=false` are skipped. New stubs stay unpriced until confirmed. Stubs copy catalog `contextLength` or inference `context_length` when present; otherwise `ctx` falls back to 262144. `--all-fireworks` will still attempt them.

### V7 Go — quick pointers

| Topic | Where |
|--------|--------|
| Env vars, file upload, parent entities | [V7 Go (optional backend)](#v7-go-optional-backend) in the workflow |
| Model short names and families | [V7 registry (`providers/v7/models.py`)](#v7-registry) |
| Refresh `providers/v7/agent_v2_template.json` from your live project | Run `python -m providers.v7.sync` (same API key + workspace + agent as extraction) |
| One-page cheat sheet | [docs/v7-go.md](docs/v7-go.md) |

---

## Results

Results are generated by `score.py` and stored in `data/`. To reproduce or update:

```bash
# Full leaderboard (all extracted models)
python score.py

# Verbose diff for one model (OpenRouter example)
python score.py data/playgroup_dev_extracted__openrouter__gemini-3.8-flash.tsv

# V7: "/" in registry keys becomes "__" in filenames
python score.py data/playgroup_dev_extracted__v7__v7-go-agent-v2__claude-sonnet.tsv
```

The key result files:

| File | What it shows |
|---|---|
| `data/extraction_stats.csv` | One row per model run: `provider` is `OpenRouter`, `Doubleword`, `V7`, `Google`, `Cerebras`, `Nebius`, or `Fireworks`; tier, row counts, per-field hit rates, wall-clock time, cost. TSV filenames use lowercase provider prefixes. Nebius `model_short_name` keys keep `/`; TSV filenames replace `/` with `__`. Doubleword rows include real `batch_id`; V7 rows use a **synthetic** `batch_id` (checkpoint map), not a Doubleword batch. |

**Known stats drift (not fixed).** `python extractor.py --check-stats` reports about 29 mismatches: stats rows whose TSV is missing (failed or unsupported Google/OpenRouter/Fireworks/Nebius attempts, and some older OpenRouter free-tier runs), plus row-count drift on about 11 older Doubleword and OpenRouter runs. Scores and rankings come from the TSVs, so they are unaffected; only the time, cost and row-count columns for those rows can be off. The check reports only and never deletes; history is left as-is on purpose.
| [which-models-extracted-playground.html](which-models-extracted-playground.html) | Interactive playground — open in browser for charts, heatmaps, and recommendations |

The leaderboard printed by `score.py` is ranked by F1 and includes precision, recall, field counts, time, and cost. For readability, the printed **Model** column (and the playground’s tables and chart labels) **shortens** ids when every model name that contains `__` shares the same `agent__` prefix — for example **`gpt4-1`** instead of **`v7-go-agent-v2__gpt4-1`**. Names without `__`, or mixed `__` prefixes, stay full-length so rows stay distinct. **Canonical ids** stay the full registry string. TSV filenames replace `/` with `__`. Nebius `extraction_stats.csv` keys keep `/`; V7 stats keys use `__`. Score and playground join those forms.

```
Provider     Model                     Mod    Docs     F1   Prec  Recall          Fields    Time(s)    Cost($)
--------------------------------------------------------------------------------------------------------------
nebius       nebius-zai-org__GLM-5.2   text     11  0.952  0.975   0.929   79.0/85 (93%)      176.9          -
nebius       nebius-Qwen__Qwen3.8-27B  text     11  0.949  0.975   0.923   78.5/85 (92%)      100.1          -
doubleword   dw-muse-spark-open        text     11  0.948  0.975   0.922   78.4/85 (92%)       41.0     0.2988
nebius       nebius-meta-models__muse-spark-open text     11  0.948  0.975   0.922   78.4/85 (92%)      150.5          -
nebius       nebius-thinkingmachines__Inkling-2-Small text     11  0.947  0.975   0.921   78.3/85 (92%)      191.4          -
cerebras     cerebras-qwen-3.8-27b     MM       11  0.947  0.975   0.921   78.3/85 (92%)      194.7     0.3694
doubleword   dw-deepseek-v4-pro-0813   text     11  0.947  0.975   0.920   78.2/85 (92%)      620.0     0.2090
openrouter   gemini-3-pro              MM       11  0.946  0.975   0.918   78.1/85 (92%)     ~751.1    ~0.3780
nebius       nebius-moonshotai__Kimi-K3.1-Pro text     11  0.945  0.975   0.918   78.0/85 (92%)       78.0          -
openrouter   kimi-k3                   MM       11  0.944  0.975   0.916   77.8/85 (92%)      256.5     0.6384
openrouter   kimi-k2.6                 MM       11  0.944  0.975   0.915   77.8/85 (92%)     1305.5     0.3542
google       google-gemini-3.8-flash   text     11  0.944  0.975   0.915   77.8/85 (92%)      125.2     0.1466
...
```

*(Example `v7` row: F1 / time / cost come from your runs; cost prints as `-` until you set pricing in `providers/v7/models.py` — see [V7 Go — Timing and cost](#v7-go--timing-and-cost).)*

> **To update results:** run `python extractor.py` to extract with any new/missing models, then `python score.py` to regenerate the leaderboard. A full run currently stops in the Google loop if a 404 key such as `google-gemini-2.5-pro` produces no usable rows, so skip those keys before expecting later backends to run. Regenerate the playground HTML with `python playground.py` (or `uv run python playground.py`).

---

## Setup

See [`QUICKSTART.md`](QUICKSTART.md) for the full pre-event setup checklist (Python version, venv, pip install, `.env` with API keys).

---

## End-to-End Workflow

### 1. Smoke test

Verify your setup works before running anything else:

```bash
python providers/openrouter/client.py
```

Expected output — a JSON block with a charity number extracted from canned text:

```json
{"Registered Charity Number": "1132766"}
```

### 2. Try a simple prompt on the dataset

```bash
python extraction_and_prompt_example.py
```

Reads `data/playgroup_dev_in.tsv`, sends each row to `claude-3.5-haiku`, and prints the raw extracted JSON. Good for experimenting with prompts.

### 3. Run extraction across one or more models

Pass one or more model names as arguments, or omit to run all registered models. The backend is **auto-detected from the model registries** in `providers/*/models.py`: keys in `DOUBLEWORD_MODELS` use the Doubleword Batch API (async), keys in `V7_MODELS` use the V7 Go entity API (async), keys in `GOOGLE_MODELS` use the Google DeepMind Gemini API (sync), keys in `CEREBRAS_MODELS` use Cerebras (sync), keys in `NEBIUS_MODELS` use the Nebius Token Factory API (sync), keys in `FIREWORKS_MODELS` use the Fireworks AI API (sync), and keys in `OPENROUTER_MODELS` use OpenRouter (sync). Runs are idempotent — if the output file already exists for a model, that model is skipped. Default `python extractor.py` includes every Google registry key, including the 18 unpriced extraction stubs, and every Fireworks registry key (all 22 currently unpriced).

```bash
# One OpenRouter model
python extractor.py gemini-3.8-flash

# Several OpenRouter models
python extractor.py gemini-3.8-flash deepseek-v3 llama-3.3-70b-free

# All models from all backends (default)
python extractor.py

# All OpenRouter models only
python extractor.py --all-openrouter

# All V7 Go models only (see providers/v7/models.py and providers/v7/client.py)
python extractor.py --all-v7

# All V7 models using a specific Go Agent v2 export JSON for this run (overrides per-model agent_template_json in config)
python extractor.py --all-v7 --v7-agent-template path/to/your_project_export.json

# Same template override when retrying failed V7 rows
python extractor.py --all-v7 --v7-agent-template ./providers/v7/agent_v2_template.json --retry-failed

# One Doubleword model (registry key dw-*)
python extractor.py dw-qwen3-vl-30b

# One V7 model (registry key v7-* — requires agent + env; see README “V7 Go” below)
python extractor.py v7-go-agent-v2/claude-sonnet

# Mix backends in one command
python extractor.py gemini-3.8-flash dw-qwen3-14b v7-go-agent-v2/claude-sonnet

# All Doubleword models with 24h window (cheapest)
python extractor.py --all-doubleword --completion-window 24h

# One Google DeepMind model (registry key google-*)
# Prefer a currently callable key. google-gemini-4-argon now 404s for this project's key.
python extractor.py google-gemini-3.8-flash

# All Google DeepMind models (includes unpriced extraction stubs; skips 6 UNSUPPORTED keys)
# Skip 404 keys first: --all-google currently stops when google-gemini-2.5-pro
# returns no usable rows, so later stubs never run.
python extractor.py --all-google

# Refresh Google registry from the live Gemini API (extraction/chat models only)
python -m providers.google.sync            # dry-run: new extraction ids not yet registered
python -m providers.google.sync --probe    # raw generateContent ids
python -m providers.google.sync --write    # append stubs; never removes entries

# Cerebras models (registry key cerebras-*; populate the registry first with
# `python -m providers.cerebras.sync --write`, which needs CEREBRAS_API_KEY)
python extractor.py --all-cerebras

# Nebius Token Factory models (registry key nebius-*; populate the registry first with
# `python -m providers.nebius.sync --write`, which needs NEBIUS_TOKEN_FACTORY_KEY)
python extractor.py --all-nebius

# Fireworks AI models (registry key fireworks-*; refresh with
# `python -m providers.fireworks.sync --write`, which needs FIREWORKS_API_KEY or FIREWORK_API_KEY)
python extractor.py --all-fireworks

# Re-submit only rows that failed in the previous run (merges back into existing output files).
# Sync providers (OpenRouter, Google, Cerebras, Nebius, Fireworks) re-call error/blank rows only.
python extractor.py --retry-failed

# Retry failed rows for specific Doubleword models only
python extractor.py dw-olmocr-2-7b-1025-fp8 dw-lightonocr-2-1b-bbox-soup --retry-failed

# Retry failed rows for a V7 model (uses data/.v7_failed_rows.json)
python extractor.py v7-go-agent-v2/claude-sonnet --retry-failed
```

**`--v7-agent-template PATH`** — Optional. Path to a Go Agent v2 **project export JSON**. For every V7 model in that run, it sets `agent_template_json` to this file, overriding the value in `providers/v7/models.py`. Use with `--all-v7`, explicit `v7-*` model names, or `--retry-failed` whenever V7 models are included. Relative paths resolve from the **repository root** (same rule as filenames in config). If the run has no V7 models, the flag is ignored with a warning.

Each run prints a per-provider plan (which models will run, skip, or resume) and executes extraction. Ctrl-C during Doubleword or V7 polling triggers a graceful shutdown — checkpoints are preserved and jobs resume on next run. On completion it prints a combined summary with completed/skipped/interrupted/failed counts. When a Doubleword batch completes with partial failures, the DW error file is automatically downloaded and the per-row rejection reasons (e.g. `context_length_exceeded`) are logged to the console and recorded. Use `--retry-failed` on a subsequent run to re-submit only those rows and merge the results back into the existing output file (Doubleword and V7 each maintain their own failed-row manifests; OpenRouter, Google, Cerebras, Nebius, and Fireworks re-call TSV rows that are `error=` or blank).

**Sync retry and pacing.** OpenRouter, Google, Cerebras, Nebius, and Fireworks share `utils.call_with_backoff`: 429/503/timeout/connection errors retry, `Retry-After` is honoured when present, and SDK retries are off (`max_retries=0`). Request timeouts are 600s (OpenRouter/Google), 300s (Nebius/Fireworks), and 180s (Cerebras). TPM pacing is opt-in for Fireworks and always-on (with high defaults) for Cerebras and Nebius: Cerebras uses `CEREBRAS_TPM_BUDGET` (default 60 000; a single oversize request is attempted once, with no 5-retry storm), Nebius uses `NEBIUS_TPM_BUDGET` (default 1 000 000; `0` disables pacing), and Fireworks uses `FIREWORKS_TPM_BUDGET` (default 0 — disabled; set a positive integer such as 600 000 to enable the same rolling 60-second guard). OpenRouter does not pace. Google uses `GOOGLE_TPM_BUDGET` per model (default 15 000 input tokens/min; 0 disables; free-tier quota is 16 000/min). A daily-limit 429 (or a wait over 5 minutes) stops that model instead of sleeping, and the block is recorded in `data/.google_quota_blocks.json` until the limit resets. Google models flagged `api: interactions` (Gemini omni) use the Interactions REST endpoint, because they reject chat completions. After a partial failure, `--retry-failed` re-calls `error=` and blank rows and keeps filled rows. Doubleword and V7 stay on checkpoints and failed-row manifests.

If a model is unavailable (e.g. `PermissionDenied` on submit), it is automatically recorded in the provider-specific unavailable-models file and skipped on future runs. For V7, skips also log a **resolved settings snapshot** (workspace, agent, file-field source, mode) and **actionable hints** derived from the stored failure reason (e.g. file-upload 404, DNS, parent entity mix-ups).

**Output and state files**

| Pattern | Purpose |
|--------|---------|
| `data/playgroup_dev_extracted__openrouter__<model>.tsv` | OpenRouter extraction output |
| `data/playgroup_dev_extracted__doubleword__<model>.tsv` | Doubleword batch output |
| `data/playgroup_dev_extracted__v7__<model>.tsv` | V7 Go entity-run output |
| `data/playgroup_dev_extracted__google__<model>.tsv` | Google DeepMind extraction output |
| `data/playgroup_dev_extracted__cerebras__<model>.tsv` | Cerebras extraction output |
| `data/playgroup_dev_extracted__nebius__<model>.tsv` | Nebius Token Factory output (`/` in model key replaced with `__`) |
| `data/playgroup_dev_extracted__fireworks__<model>.tsv` | Fireworks AI output |
| `data/extraction_stats.csv` | Cumulative run stats: `provider` ∈ {`OpenRouter`, `Doubleword`, `V7`, `Google`, `Cerebras`, `Nebius`, `Fireworks`}, row counts, fields, time, cost; `batch_id` is the Doubleword batch id or a **V7 synthetic** id (see [V7 Go — Timing and cost](#v7-go--timing-and-cost)) |
| `data/extraction_call_log.csv` | Per-row call log |
| `data/.doubleword_checkpoints.json` | Doubleword batch resume state |
| `data/.doubleword_failed_rows.json` | Failed row indices for `--retry-failed` (Doubleword) |
| `data/.doubleword_unavailable_models.json` | Doubleword models that failed on submit |
| `data/.v7_checkpoints.json` | V7 synthetic batch / entity map for resume |
| `data/.v7_failed_rows.json` | Failed row indices for `--retry-failed` (V7) |
| `data/.v7_unavailable_models.json` | V7 models that failed on submit; delete an entry (or the file) to retry after fixing config |

### V7 Go (optional backend)

V7 runs use `providers/v7/client.py`: each input row creates an **entity** on your agent with the combined prompt + OCR text in an input field (single-output agents), or follows the **Go Agent v2** flow (empty entity, PDF upload, then polling tool-backed output fields — see below). Configure the agent in [V7 Go](https://go.v7labs.com); API overview: [Create Entities Programmatically](https://docs.go.v7labs.com/reference/create-entities-programmatically).

**What you need in practice**

1. A V7 Go **workspace** and **agent (project)** with properties that match this repo’s expectations (text/file input, JSON-shaped output — see `agent_template_json` on each registry row).
2. `.env` entries for `V7_GO_API_KEY` (or `V7_API_KEY`), `V7_GO_WORKSPACE_ID`, and `V7_GO_AGENT_ID` (see table below). Optional slugs override defaults for non–v2 agents; for **Go Agent v2**, the bundled `providers/v7/agent_v2_template.json` usually defines the File property — re-sync it from your project with `python -m providers.v7.sync` if you change properties in the UI.
3. A **registry key** from `providers/v7/models.py` (e.g. `v7-go-agent-v2/claude-sonnet` or `v7-claude-4-5-opus`). Output files use `"/"` → `"__"` in the filename (e.g. `data/playgroup_dev_extracted__v7__v7-go-agent-v2__claude-sonnet.tsv`).
4. Run `python extractor.py <v7-key>` or `python extractor.py --all-v7`. Use `--v7-agent-template path/to/export.json` if you want to override the template path for that run without editing the config file.

**Modes**

| Mode | When | Behaviour |
|------|------|-----------|
| **Go Agent v2** | Entry has `agent_template_json` (e.g. `providers/v7/agent_v2_template.json`) and `multimodal: True` | Empty entity, upload PDF per row to the resolved File property, poll tool-backed fields, merge into one JSON object per document. |
| **Single-output (legacy)** | No v2 template; multimodal or text | Create entity with fields filled from prompt + OCR text (or file upload for simple multimodal agents), poll one output property. |

Most rows in `providers/v7/models.py` today are **Go Agent v2** variants that differ only by `v7_property_model` (which model id V7 substitutes into the template tools).

Set in `.env` (or override per model in `providers/v7/models.py`):

| Variable | Purpose |
|----------|---------|
| `V7_GO_API_KEY` or `V7_API_KEY` | API key (`X-API-KEY` header) |
| `V7_GO_WORKSPACE_ID` | Workspace UUID |
| `V7_GO_AGENT_ID` | Agent (project) UUID |
| `V7_GO_INPUT_FIELD_SLUG` | Input property slug (default `document-text`; single-output / non–v2-template agents) |
| `V7_GO_OUTPUT_FIELD_SLUG` | Output property slug to read (default `extracted-json`; single-output agents) |
| `V7_GO_FILE_FIELD_SLUG` | File property **slug or id** for multimodal PDF upload. For **single-output** multimodal agents, default is `document-pdf` if unset. For **Go Agent v2** (`agent_template_json` set), prefer **omitting** this so the File property id from the template export is used — see [File property for Go Agent v2](#file-property-for-go-agent-v2). |
| `V7_GO_PARENT_ENTITY_ID` | For **collection (child)** projects only: parent **entity** UUID from the parent project — **not** the same as `V7_GO_AGENT_ID` (project id). Omit for standalone agents. If env equals the agent id, the client logs a warning and ignores it (avoids broken `POST /entities`). |
| `V7_GO_BASE_URL` | API base (default `https://go.v7labs.com`). Prefer this host; `https://api.go.v7labs.com` often fails DNS — unset a bad `V7_GO_BASE_URL` rather than guessing. |

**Go Agent v2** — Set `agent_template_json` on the model entry (e.g. `providers/v7/agent_v2_template.json`) and `multimodal: True`. The runner creates entities with **no** `fields` key when the payload is empty (matches V7’s empty-entity shape); sending `{"fields": {}}` could return HTTP 500 on some API versions. It uploads each PDF to the resolved File property, then polls output tool fields and merges them into one JSON object (property names mapped in `providers.v7.client._V7_GO_AGENT_V2_PROPERTY_NAME_TO_KEY`).

#### File property for Go Agent v2

Property ids in a template JSON export are **per-project**. If `V7_GO_AGENT_ID` matches the project that produced the export, the File property id embedded in `agent_template_json` is usually correct.

**Precedence** for which File property receives the PDF:

1. Per-model `file_field_slug` in `providers/v7/models.py` (if set).
2. `V7_GO_FILE_FIELD_SLUG` — **unless** it is exactly the legacy default `document-pdf` while the template names a **different** File property id (e.g. `property_…`). In that case the client **ignores** the env value and uses the template id (many `.env` files set `document-pdf` for non-v2 models; applying it blindly to v2 caused `start_file_upload` 404).
3. Otherwise the File property id parsed from `agent_template_json`.

If your agent lives in a **different** project than the JSON export, set `file_field_slug` or `V7_GO_FILE_FIELD_SLUG` to the File property **id** copied from the V7 UI for **that** agent. Do not set `V7_GO_FILE_FIELD_SLUG=document-pdf` for v2 unless that slug actually exists on the agent.

#### Unavailable models and retries

Failed submit paths record the model in `data/.v7_unavailable_models.json` with a reason string. Later runs skip that model and log **resolved settings** (no secrets) plus **hints** (file-upload 404, workspace/agent unset, DNS, parent entity vs project id). To retry after fixing configuration, remove that model’s entry from the file or delete the file, then re-run.

See [V7 Go — Timing and cost](#v7-go--timing-and-cost) in Key Findings for tokens, wall-clock, and `batch_id`; costs in stats stay at zero until you set pricing in `providers/v7/models.py`.

### 4. Score and rank all models

```bash
# Ranked leaderboard across all extracted files
python score.py

# Verbose diff for one model (OpenRouter example)
python score.py data/playgroup_dev_extracted__openrouter__gemini-3.8-flash.tsv

# V7 example (see Results above for filename rule)
python score.py data/playgroup_dev_extracted__v7__v7-go-agent-v2__claude-sonnet.tsv
```

---

## What's in This Repo

### Scripts

| File | Purpose |
|---|---|
| `providers/openrouter/client.py` | LLM client for OpenRouter (synchronous). Run directly for a smoke test. |
| `providers/doubleword/client.py` | LLM client for Doubleword Batch API (async, direct batch management with checkpoint/resume). OCR models receive PDF pages as base64-encoded images via PyMuPDF; reasoning-model `<think>` blocks are stripped before JSON extraction. |
| `providers/v7/client.py` | LLM client for [V7 Go](https://docs.go.v7labs.com/) (async HTTP: create entity per row, poll until output field ready; Go Agent v2: empty entity body, PDF upload, multi-field merge). Resolves file field and parent entity with guardrails; logs diagnostics for unavailable-model skips. Same orchestration hooks as `providers/doubleword/client.py` (`submit_batch`, `poll_batch`, `download_results`, checkpoints). |
| `extraction_and_prompt_example.py` | Simple single-model extraction loop, good for prompt experiments. |
| `extractor.py` | Unified extraction runner. Auto-detects backend from registries (`DOUBLEWORD_MODELS`, `V7_MODELS`, `OPENROUTER_MODELS`, `GOOGLE_MODELS`, `CEREBRAS_MODELS`, `NEBIUS_MODELS`, `FIREWORKS_MODELS`). At startup (for DW runs) auto-adds new DW API models as stubs; full docs pricing sync still disabled (`SKIP_DOUBLEWORD_SYNC=1`). Doubleword and V7 use async polling with checkpoint/resume; OpenRouter, Google, Cerebras, Nebius, and Fireworks are sync per row. Graceful Ctrl-C preserves checkpoints. Truncates OCR text to model context window (conservative 3 chars/token estimate). Doubleword: downloads DW error files for pre-processing rejections. Flags: `--completion-window`, `--all-doubleword`, `--all-openrouter`, `--all-v7`, `--v7-agent-template`, `--all-google`, `--all-cerebras`, `--all-nebius`, `--all-fireworks`, `--retry-failed`. |
| `providers/google/client.py` | LLM client for Google DeepMind Gemini API (synchronous, OpenAI-compatible endpoint). Requires `GOOGLE_API_KEY` (or `GEMINI_API_KEY`). Per-model TPM pacing via `GOOGLE_TPM_BUDGET` (default 15 000 input tokens/min). Handles retries, usage tracking, and `<think>` block stripping for reasoning models. |
| `providers/google/models.py` | Google DeepMind model registry — 43 entries (34 scored runs; 2 deprecated → 3.1-pro / 3.8-flash; 6 `UNSUPPORTED:`; rest unpriced extraction stubs). `thinking_level` field is passed as `reasoning_effort` kwarg to `chat.completions.create` in `providers/google/client.py`. Registry prices were last set from [ai.google.dev/gemini-api/docs/pricing](https://ai.google.dev/gemini-api/docs/pricing) on 2026-10-31. |
| `providers/google/sync.py` | Lists live Gemini `generateContent` models and appends stubs for new extraction/chat ids. Skips TTS, image, music, robotics, agents, and API ids already mapped under another registry key. |
| `providers/doubleword/sync.py` | Syncs Doubleword model data. **New-model auto-add**: called by `extractor.py` at startup with `write=True` — appends stubs for API models not yet in config. **Full docs pricing sync**: disabled by default (`SKIP_DOUBLEWORD_SYNC=1`) because docs identifiers don't match batch API. Run standalone to reset to docs version. Run with `--diff` for dry-run new/gone report (no file writes); `--probe-api` to dump raw API model list. |
| `python -m providers.v7.sync` | Fetches the current V7 Go project + property list from the API and refreshes `providers/v7/agent_v2_template.json` when the normalized JSON differs (stable ordering, tool placeholders for non-manual fields). Uses the same env vars as `providers/v7/client.py`. |
| `score.py` | Scorer with F1/Precision/Recall. No args → ranked leaderboard; pass a filename → verbose field-by-field diff. Leaderboard **Model** column uses the same short display rule as the playground when shared `agent__` prefixes apply (see [Results](#results)). |
| `utils.py` | Shared helpers (`extract_from_triple_backticks` — strips `<think>` blocks from reasoning models before extraction, `sanitize_error_message`, `get_logger`) and sync-client primitives (`truncate_to_ctx`, `call_with_backoff`, `retry_after_secs`, `SYNC_RETRY_MARKERS`, `read_usage`). |
| `providers/openrouter/models.py` | OpenRouter model registry — 39 models organised by tier. |
| `providers/doubleword/models.py` | Doubleword model registry — 44 entries (manually maintained; auto-sync disabled via `SKIP_DOUBLEWORD_SYNC=1`). |
| `providers/v7/models.py` | V7 Go model registry — short names (e.g. `v7-go-agent-v2/claude-sonnet`) mapped to display metadata; agent IDs and field slugs usually come from env (see “V7 Go” above). |
| `providers/google/models.py` | Google DeepMind model registry — 43 entries prefixed `google-*` (34 scored runs including 3 omni via the Interactions API; 2 deprecated; 6 `UNSUPPORTED:`; rest unpriced stubs). Requires `GOOGLE_API_KEY` or `GEMINI_API_KEY`. |
| `providers/cerebras/client.py` | Cerebras API client (sync, OpenAI-compatible). Requires `CEREBRAS_API_KEY`. TPM pacing via `CEREBRAS_TPM_BUDGET`. |
| `providers/cerebras/sync.py` | `--probe` lists live Cerebras model ids; `--write` appends stubs (never removes). |
| `providers/nebius/client.py` | Nebius Token Factory client (sync, OpenAI-compatible). Requires `NEBIUS_TOKEN_FACTORY_KEY`. Optional TPM guard via `NEBIUS_TPM_BUDGET`. |
| `providers/nebius/sync.py` | `--probe` lists live Nebius model ids; `--write` appends stubs (never removes). |
| `providers/fireworks/client.py` | Fireworks AI client (sync, OpenAI-compatible at `https://api.fireworks.ai/inference/v1`). Requires `FIREWORKS_API_KEY` (`FIREWORK_API_KEY` fallback). |
| `providers/fireworks/models.py` | Fireworks registry, `fireworks-*` keys. 22 entries, all currently unpriced: starter `fireworks-glm-5p3-flash` plus 21 live-sync stubs. |
| `providers/fireworks/sync.py` | `--probe` lists live Fireworks ids; `--write` appends chat/instruct stubs. Embeddings, rerankers, routers, image, and audio ids are skipped. Reads the public serverless catalog at `accounts/fireworks` and keeps inference-list chat aliases missing from that catalog. Catalog ids with `supportsServerless=false` are skipped. Requires `FIREWORKS_API_KEY` or `FIREWORK_API_KEY`. Stubs copy catalog `contextLength` or inference `context_length` when present; otherwise `ctx` falls back to 262144. |
| `playground.py` | Generates `which-models-extracted-playground.html` from extraction results. Chart/table **labels** use short model names when safe (shared `agent__` prefix); embedded JSON keys stay full ids. Rankings use F1; heatmaps/errors use exact-match. Tables and charts share one row builder per tab — after regenerate, verify integrity (see `/docextract-workflow`). |

### Model Tiers

#### OpenRouter (`providers/openrouter/models.py`)

Models are grouped into four tiers by cost (per million input tokens):

| Tier | Cost | Examples |
|---|---|---|
| `free` | $0 | `llama-3.3-70b-free`, `gemma-3-27b-free`, `gemma-3n-free` |
| `ultra_cheap` | < $0.30 | `glm-5.3-flash`, `deepseek-v3`, `qwen-2.5-vl-7b` |
| `great_value` | $0.30–$1.00 | `gemini-3.8-flash`, `kimi-k2.6`, `claude-3.5-haiku` |
| `premium` | > $1.00 | `gemini-3.1-pro-preview`, `kimi-k3`, `glm-5.3` |

#### Doubleword Batch API (`providers/doubleword/models.py`)

Prefixed with `dw-`. **44** registry entries (22 confirmed-active in DW API, 21 potentially deprecated, 1 deprecated), maintained manually (auto-sync disabled via `SKIP_DOUBLEWORD_SYNC=1` because Doubleword's docs show model identifiers that don't match their batch API — see [Auto-Sync Pricing](#auto-sync-pricing)). Prices are **Async** $/M from the live catalog (`app.doubleword.ai/models`, last full scrape 2026-12-17); Batch 24h is cheaper. Embedding models are excluded (not used for extraction). OCR models receive PDF pages as base64-encoded images rendered via PyMuPDF.

| Tier | Examples |
|---|---|
| `budget` (16) | `dw-deepseek-ocr-2`, `dw-deepseek-v4-flash-0731`, `dw-deepseek-v4.1-flash`, `dw-deepseek-v4.1-flash-1017`, `dw-deepseek-v4.1-flash-1214`, `dw-gemma-4-26b-a4b-it`, `dw-gemma-4-31b-it`, `dw-glm-5.3-flash`, `dw-minimax-m3.1-flash`, `dw-muse-glimmer-30b`, `dw-olmocr-2-7b-1025`, `dw-qwen3-14b`, `dw-qwen3-5-35b-a3b-dottxt`, `dw-qwen3-6-35b-a3b`, `dw-qwen3-vl-235b-a22b-instruct`, `dw-qwen4-35b` |
| `standard` (14) | `dw-flint`, `dw-glm-5-2`, `dw-gpt-oss-120b`, `dw-gpt-oss-20b`, `dw-hy3-fp8`, `dw-mimo-v2.5-pro`, `dw-nemotron-3-super-120b-a12b`, `dw-nemotron-3-ultra-550b-a55b`, `dw-qwen3-5-35b-a3b`, `dw-qwen3-5-4b`, `dw-qwen3-5-9b`, `dw-qwen3-5-9b-dottxt`, `dw-qwen3-vl-30b-a3b-instruct`, `dw-qwen3.8-27b` |
| `premium` (13) | `dw-deepseek-v4-flash`, `dw-deepseek-v4-pro`, `dw-deepseek-v4-pro-0813`, `dw-ergo`, `dw-glm-5-1`, `dw-glm-5.3`, `dw-inkling`, `dw-kimi-k2-6`, `dw-kimi-k3`, `dw-kimi-k3.1-pro`, `dw-muse-spark-open`, `dw-qwen3-5-397b-a17b`, `dw-qwen3-5-397b-a17b-dottxt` |
| `ocr` (1) | `dw-lightonocr-2-1b-bbox-soup` |

Each model entry includes: model ID (manually corrected from API), `multimodal` flag, supported modalities, context length, `intelligence` score, `quantization` (FP8/FP4/INT4/NVFP4), API modes (`batch`/`async`/`realtime`), `params_total`/`params_active`, `thinking_default` (reasoning on by default?), `dottxt` flag (structured generation variant), `ocr` flag with OCR-specific config (`ocr_prompt`, `ocr_max_image_dim`), optional `two_step_ocr` + `ocr_extract_model` (OCR batch then text JSON extraction for pure-OCR models), `description`, and `usage_notes`.

<a id="v7-registry"></a>

#### V7 Go (`providers/v7/models.py`)

Registry keys start with `v7-`. Many use a **`v7-go-agent-v2/<variant>`** pattern: one shared Go Agent v2 layout (PDF + per-field tools), with `v7_property_model` selecting which provider model or V7 abstraction drives each tool. There is also a standalone key `v7-claude-4-5-opus` (same template style, no slash). In total the file defines **32** runnable short names; all are `multimodal` with PDF modality for this benchmark.

| Family | Example keys | Notes |
|--------|----------------|-------|
| Anthropic | `v7-go-agent-v2/claude-sonnet`, `…/claude-4-5-haiku`, `v7-claude-4-5-opus`, … | Explicit `v7_property_model` ids (`claude_4_6_sonnet`, etc.). |
| Google Gemini | `v7-go-agent-v2/gemini-flash`, `…/gemini-2-5-pro`, … | Same template; different `v7_property_model`. |
| OpenAI | `v7-go-agent-v2/gpt5`, `…/gpt4-1-mini`, `…/o3-mini`, … | Includes GPT-5 and GPT-4.1 families. |
| V7 abstractions | `v7-go-agent-v2/ai-fast`, `…/ai-default`, `…/auto-llm`, `…/hub`, … | V7 routes to an internal model choice; still needs your deployed agent + template. |

Each entry includes `model` (long label), `display` (short label), `tier: v7`, `ctx`, `price_in` / `price_out` (often `0` until you set pricing manually), `agent_template_json`, `input_field_slug`, `output_field_slug`, and optional `notes`. Workspace and agent UUIDs usually come from **environment variables**, not from the dict — see **V7 Go (optional backend)** above.

To list keys from the shell: `python -c "from providers.v7.models import V7_MODELS; print('\n'.join(sorted(V7_MODELS)))"`.

#### Google DeepMind (`providers/google/models.py`)

Prefixed with `google-`. **43** entries accessed directly via the Gemini API (Google AI Studio): 34 scored runs (three omni models run through the Interactions API), 2 deprecated, 6 `UNSUPPORTED:` (computer-use, deep-research, antigravity), and the rest unpriced stubs. Requires `GOOGLE_API_KEY` (or `GEMINI_API_KEY` if `GOOGLE_API_KEY` is unset) in `.env`. Runs are synchronous (one request per row), same as OpenRouter. Registry prices were last set from the [Gemini API pricing page](https://ai.google.dev/gemini-api/docs/pricing) on 2026-10-31, and Omni 1.2 Flash and 3.1 Pro customtools were added from the same page on 2026-12-21; confirm live rates before costing new runs. Omni 1.1, Omni flash preview and Robotics-ER are not on the page and stay at price 0 until confirmed. Specialty live ids (TTS, image generation, music, robotics, agents) are not added. `--all-google` runs every registry key except the six `UNSUPPORTED:` ones (computer-use, deep-research ×2, antigravity ×3; these need a tool or agent API the pipeline does not have), including those stubs. A model that returns no usable rows raises and stops the remaining Google loop, so skip current 404 keys (`google-gemini-2.5-pro`, `google-gemini-2.5-flash`, `google-gemini-2.5-flash-lite`, and `google-gemini-4-argon`) before a full Google sweep. If Google calls return HTTP 401, set a current `GOOGLE_API_KEY`; `GEMINI_API_KEY` is used only when `GOOGLE_API_KEY` is unset.

Each active model has a **baseline** entry (no thinking config) plus **three thinking-level sweep variants** (`-think-low`, `-think-medium`, `-think-high`). The `thinking_level` field is passed as `reasoning_effort="low"|"medium"|"high"` directly to `chat.completions.create` via the OpenAI-compat endpoint; `None` = no thinking config (API default).

| Tier | Key | Notes |
|------|-----|-------|
| `flagship` | `google-gemini-4-argon` | Historical scored runs remain. Launch window ended 2026-11-30. This project's key currently 404s; successor id is `gemini-4-carbon`. |
| `flagship` | `google-gemini-4-argon-think-{low,medium,high}` | Historical thinking-level sweep variants; same 404 as the Argon baseline on this key |
| `pro` | `google-gemini-3.1-pro` | Pro thinking model (`gemini-3.1-pro-preview`), 1M ctx. Registry still stores the 2026-10-31 placeholder `$1.25 / $10.00`. |
| `pro` | `google-gemini-3.1-pro-think-{low,medium,high}` | Thinking-level sweep variants |
| `pro` | `google-gemini-3.1-pro-customtools` | Customtools variant of 3.1 Pro Preview. Priced `$2.00 / $12.00` per 1M tokens from the pricing page (2026-12-21). |
| `unknown` | `google-omni-1.2-flash` | Omni video model run through the Interactions API. Priced `$1.50 / $9.00` per 1M text tokens from the pricing page (2026-12-21). |
| `unknown` | `google-omni-1.1-flash`, `google-omni-flash-preview`, `google-robotics-er-2-preview` | Not on the pricing page; price 0 until confirmed. |
| `flash` | `google-gemini-3.8-flash` | High-speed flash model, 1M ctx. Callable on this key; intro price `$0.75 / $3.75` through 2026-12-31. |
| `flash` | `google-gemini-3.8-flash-think-{low,medium,high}` | Thinking-level sweep variants |
| `pro` | `google-gemini-2.5-pro` | ⚠️ Deprecated (404) — use `google-gemini-3.1-pro` |
| `flash` | `google-gemini-2.5-flash` | ⚠️ Deprecated (404) — use `google-gemini-3.8-flash` |
| `unknown` | Remaining extraction stubs (`google-gemini-3.5-flash`, `google-gemini-4-neon`, `google-gemma-4-31b-it`, …) | Added from live API; price 0 until confirmed. Not scored yet. `google-gemini-2.5-flash-lite` currently 404s on this key. Some aliases route (`gemini-flash-latest` → `gemini-3.8-flash`, `gemini-3.5-flash` → `gemini-3.6-flash`, `gemini-3.7-flash` → `gemini-3.8-flash`). |

#### Cerebras (`providers/cerebras/models.py`)

Prefixed with `cerebras-`. **2 models** served via the Cerebras Inference Cloud OpenAI-compatible API (`https://api.cerebras.ai/v1`). Requires `CEREBRAS_API_KEY`. Runs are synchronous (one request per row), same as OpenRouter and Google. Prices are USD/M from [cerebras.ai/pricing](https://www.cerebras.ai/pricing).

Developer tier (self-serve, pay-as-you-go) exposes exactly two models via `/v1/models`; additional models require a Dedicated (enterprise) contract.

| Tier | Key | price\_in | price\_out | Notes |
|------|-----|-----------|------------|-------|
| `standard` | `cerebras-gpt-oss-120b` | $0.35 | $0.75 | OpenAI OSS 120B; ~3,000 tok/s. Text-only. |
| `premium` | `cerebras-qwen-3.8-27b` | $0.99 | $1.49 | Alibaba Qwen 3.8 27B; ~1,850 tok/s. Vision-capable (image inputs). |

Populate the registry before first use: `python -m providers.cerebras.sync --write` (needs `CEREBRAS_API_KEY`).

**Latest runs:** `cerebras-qwen-3.8-27b` (2026-12-12) — 11 of 11 rows after retry, F1 0.947, $0.369 total. `cerebras-gpt-oss-120b` (2026-12-14) — 8 of 11 rows, F1 0.729, $0.019 total; call-log rows 5, 8, and 10 failed with Cerebras token-quota (429) errors. Those PDFs exceed the Cerebras developer-tier 60k tokens-per-minute cap. These rows **cannot succeed** on this tier regardless of wait time — they are a provider-tier ceiling, not a transient quota hit. Accepted at 8/11; upgrade to a higher Cerebras tier or use a different provider to process those three large PDFs.

#### Nebius Token Factory (`providers/nebius/models.py`)

Prefixed with `nebius-{org}/{model}` (the `/` is preserved in-memory; output filenames replace it with `__`). **24 models** served via the Nebius Token Factory OpenAI-compatible API (`https://api.studio.nebius.ai/v1`). Requires `NEBIUS_TOKEN_FACTORY_KEY`. Runs are synchronous (one request per row), same as OpenRouter, Google, and Cerebras. All 24 entries are stubs with `price_in: 0 / price_out: 0 / tier: "unknown"` — set pricing manually after confirming rates.

Known embedding model (will fail at extraction time — skip or remove): `nebius-Qwen/Qwen3-Embedding-8B`. Known multimodal (image inputs): `nebius-nvidia/Nemotron-3.5-Super-VL`.

Populate/refresh the registry: `python -m providers.nebius.sync --write` (needs `NEBIUS_TOKEN_FACTORY_KEY`). To list live model IDs without writing: `python -m providers.nebius.sync --probe`.

**Smoke test (2026-12-16):** `nebius-deepseek-ai/DeepSeek-V4-Pro-0813` — 11/11 rows, all 8 fields found (cost $0.00 — pricing not yet set in registry).

#### Fireworks AI (`providers/fireworks/models.py`)

Prefixed with `fireworks-`. **22** entries served via the Fireworks OpenAI-compatible API (`https://api.fireworks.ai/inference/v1`): starter `fireworks-glm-5p3-flash` plus 21 live-sync stubs, all currently unpriced. Requires `FIREWORKS_API_KEY` (`FIREWORK_API_KEY` is accepted as a fallback). Runs are synchronous (one request per row), same as OpenRouter, Google, Cerebras, and Nebius. Prices start at 0 / tier `unknown` until confirmed. Stubs copy catalog `contextLength` or inference `context_length` when present; otherwise `ctx` falls back to 262144.

Populate/refresh the registry: `python -m providers.fireworks.sync --write` (needs `FIREWORKS_API_KEY` or `FIREWORK_API_KEY`). Sync reads the public serverless catalog at `accounts/fireworks`. Optional `FIREWORKS_ACCOUNT_ID` (`FIREWORK_ACCOUNT_ID` fallback) also lists that account's own models. Sync also keeps inference-list chat aliases missing from the management catalog. Catalog ids with `supportsServerless=false` are skipped because they 404 without a dedicated deployment. If the management list is empty, sync falls back to `GET https://api.fireworks.ai/inference/v1/models`. Confirm prices at [fireworks.ai/models](https://fireworks.ai/models). To list live model IDs without writing: `python -m providers.fireworks.sync --probe`. `--all-fireworks` runs every registry key, including unpriced stubs. Registry entries whose `notes` starts with `UNSUPPORTED:` are silently skipped (currently: `fireworks-rune`).


### Frontend (Doc Risk Auditor prototype)

| Path | Purpose |
|------|---------|
| `web/src/components/DocRiskResultsPanel.tsx` | React + TypeScript panel: extracted fields, risk flags, approve / review / reject actions (no UI libraries). |
| `web/src/components/DocRiskResultsPanel.css` | Styles (IBM Plex–oriented dark theme). Wire into a Vite app when you scaffold the full UI. |

### Data (`data/`)

| File | Description |
|---|---|
| `playgroup_dev_in.tsv` | Input: 11 PDFs × 6 columns (filename, keys, 3 OCR text variants, combined text) |
| `playgroup_dev_expected.tsv` | Ground truth field values |
| `pdf_names.txt` | PDF filenames in row order |
| `playgroup_dev_extracted__<provider>__<model>.tsv` | Per-model extraction output: `openrouter`, `doubleword`, `v7`, `google`, `cerebras`, `nebius`, or `fireworks` (`v7` and `nebius` filenames use `__` instead of `/` in the model segment) |
| `extraction_stats.csv` | Cumulative run stats: `provider` ∈ {`OpenRouter`, `Doubleword`, `V7`, `Google`, `Cerebras`, `Nebius`, `Fireworks`}, model id, row counts, per-field hit rates, wall-clock time, cost; `batch_id` = Doubleword batch id or **V7 synthetic** id |
| `extraction_call_log.csv` | Per-row call log: provider, model, row, status, elapsed time, tokens, cost (token/cost columns depend on backend; V7 often has no token counts from the API) |
| `.doubleword_checkpoints.json` | Doubleword batch checkpoint: maps model → batch_id for resume on cancel/re-run |
| `.doubleword_failed_rows.json` | Failed-row index (Doubleword); consumed by `--retry-failed` |
| `.doubleword_unavailable_models.json` | Doubleword models that failed to submit; skipped on future runs |
| `.v7_checkpoints.json` | V7 checkpoint: maps model → entity ids / synthetic batch id for resume |
| `.v7_failed_rows.json` | Failed-row index (V7); consumed by `--retry-failed` |
| `.v7_unavailable_models.json` | V7 models that failed to submit; skipped on future runs with expanded log hints |
| `*.pdf` | 11 UK charity financial PDFs (≤ 200 pages each) |

### Visualisations

| File | Description |
|---|---|
| [which-models-extracted-playground.html](which-models-extracted-playground.html) | Interactive leaderboard — open in browser for rankings, field heatmap, document analysis, error breakdown, deep dive, recommendations, provider analysis, and project evolution. Regenerate after scoring with `python playground.py`, then verify tab numbers vs CSV/TSV and table↔chart sync (`/docextract-workflow`). |

### Utility Scripts (`utility/`)

| File | Description |
|---|---|
| `process_pdf.py` | PDF processing helper |
| `render_log_scroll.py` | Render a fixed-viewport `tail -f` style MP4 from a dropped log (see `media/log-scrolls/README.md`) |
| `extract_copy_kleister_charity.sh` | Shell script to copy/prepare data from the full Kleister Charity dataset |

---

## Dataset

A small export from the [Kleister Charity dataset](https://github.com/applicaai/kleister-charity) (`dev-0` folder), using PDFs and pre-extracted OCR text (djvu2hocr, tesseract 4.11, tesseract March 2020, combined).

PDFs are drawn from ~3,000 UK charity financial documents, up to 200 pages each. The 11 in this set start smaller and get longer — a useful proxy for scale testing.

**Fields to extract:**

- `charity_number` — registered charity number
- `charity_name` — full charity name
- `report_date` — period end date (YYYY-MM-DD)
- `income_annually_in_british_pounds` — total annual income
- `spending_annually_in_british_pounds` — total annual expenditure
- `address__postcode` — UK postcode
- `address__post_town` — town/city
- `address__street_line` — street address

---

## License

Data is UK open data — see [Kleister Charity license](https://github.com/applicaai/kleister-charity/issues/2).
