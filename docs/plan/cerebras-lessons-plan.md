# Cerebras lessons: follow-up slices

**Status:** Not started. Decision: gpt-oss-120b is accepted at 8 of 11 rows for now. Rows 5, 8, 10 can be finished later with `python extractor.py cerebras-gpt-oss-120b --retry-failed`, which keeps the 8 good rows. Execute the slices after that decision.
**Branch:** all slices go on `feat/cerebras-provider`. Never commit to `main`.
**Why:** The Cerebras runs showed four gaps. Each slice below closes one gap. They are ordered by value. Each slice is small and can ship on its own.

## Slice order

| # | Slice | Gap it closes | Size |
|---|-------|---------------|------|
| 1 | Quota-aware pacing for Cerebras | Per-minute token limit (429) blocks full coverage | Medium |
| 2 | Guard against orphan stats rows | Stats row written with no matching TSV | Small |
| 3 | Verify and fix stale `.tmp` reruns | 0-byte `.tmp` may block a rerun (unverified) | Small |
| 4 | Cerebras lessons in the workflow skill and docs | Lessons only live in notes | Small |

---

## Slice 1: Quota-aware pacing for Cerebras

**Problem:** `llm_cerebras.py` retries 429 `token_quota_exceeded` with 10–160 s backoff, 5 tries. The per-minute token budget is not respected up front, so every attempt in a run hits the wall again. gpt-oss rows 5, 8 and 10 failed on all 8 retry attempts.

**Scope:**
- Add a token-per-minute budget to `llm_cerebras.py` (configurable, default below the developer-tier cap). Track tokens sent in a rolling 60 s window and sleep before a call that would exceed it.
- Parse the `Retry-After` header on 429 when present; use it in preference to the fixed backoff.
- Keep the existing `call_with_backoff` path for 503 and connection errors. Do not duplicate it: compose a pacing step in front of it.
- Make the budget an env var (`CEREBRAS_TPM_BUDGET`) with a documented default.

**Files:** `llm_cerebras.py`, `utils.py` only if a shared pacing primitive is needed (reuse before adding), `tests/test_cerebras.py`, `CLAUDE.md` (env var list), `README.md` (env var list).

**Exit criteria:**
- Unit tests: pacing sleeps when the window would be exceeded; `Retry-After` is honoured; 503/connection paths unchanged.
- `pytest tests/test_cerebras.py tests/test_extractor_cerebras_retry.py -q` passes.
- Live check (manual, optional): gpt-oss `--retry-failed` completes rows 5, 8, 10 without a 429 storm, or the log shows the pacing sleeps.

**Out of scope:** changing other providers' backoff.

---

## Slice 2: Guard against orphan stats rows

**Problem:** A stats row with 11/11 existed with no matching TSV. The rows were deleted by hand, which was risky. Nothing in code prevents an orphan row.

**Scope:**
- Add a check (script or extractor step) that every `extraction_stats.csv` row has a matching `data/playgroup_dev_extracted__<provider>__<model>.tsv` and that `rows_with_values` matches the TSV count.
- Run it before stats are written in `_atomic_upsert_rows` callers, or as a standalone `--check-stats` command. Pick the smaller option once the code is read (default: standalone check, to keep the write path unchanged).
- Report mismatches; do not auto-delete.

**Files:** `extractor.py` (or a small new check module, if composition calls for it), `tests/`, `CLAUDE.md` (command list).

**Exit criteria:**
- A test builds a stats row with no TSV and the check reports it.
- A test with matching TSV and count passes.
- Current repo state passes the check (or lists the known gpt-oss row count as expected).

---

## Slice 3: Verify and fix stale `.tmp` reruns

**Problem:** A 0-byte `*.tmp` file once blocked a rerun. The fix was a manual `rm`. Whether the code handles a leftover `.tmp` is **not yet verified**.

**Scope:**
1. Reproduce: create a 0-byte `data/playgroup_dev_extracted__cerebras__<model>.tsv.tmp`, run `python extractor.py <model>`, record the result.
2. If it blocks: make the extractor treat a `.tmp` older than the current run (or with 0 bytes) as stale and remove it before writing. Keep `os.replace` atomic writes as they are.
3. If it does not block: record that in the plan and close the slice with no code change.

**Files:** `extractor.py` (only if reproduction fails).

**Reproduction result (2026-12-12):** NOT BLOCKED.
`open(tmp_filename, "w")` is called unconditionally at the start of every write path
(lines 191, 293, 409, 553, 791, 899, 1040 in extractor.py). A 0-byte (or partial)
`.tmp` is silently truncated and overwritten. The skip guard only checks
`os.path.exists(out_filename)` (the final TSV), never the `.tmp`.

The original incident was likely caused by a different mechanism (possibly a
permissions issue or a crash on a filesystem that does not support `open("w")` on
existing files). No code change is required.

**Exit criteria:** ✅ Closed — no code change. Finding recorded above.

---

## Slice 4: Cerebras lessons in the workflow skill and docs

**Problem:** The lessons are in the README results section and in notes. The next agent running `/docextract-workflow` would not see them.

**Scope:**
- Add a short "Provider gotchas" section to `.claude/skills/docextract-workflow/SKILL.md`:
  - Cerebras 429 `token_quota_exceeded` is per-minute; use `--retry-failed` later, not in a tight loop.
  - `--retry-failed` re-calls only error and blank rows for Cerebras.
  - Never delete stats or call-log rows without checking the matching TSV first.
  - Run `SKIP_DOUBLEWORD_SYNC=1` for any extractor run to avoid DW stub noise.
- Keep `CLAUDE.md` for architecture only (one line pointing to the skill section, no duplicate text).

**Files:** `.claude/skills/docextract-workflow/SKILL.md`, `CLAUDE.md` (one line).

**Exit criteria:**
- Skill section exists and matches the behaviour verified in slices 1–3.
- No duplicated lesson text in `CLAUDE.md`.

---

## Execution rules

- One slice per commit group; tests run before every commit (`conventional commits`, no `Co-authored-by` trailers).
- Each slice updates `PROGRESS.md` with its status when done.
- Do not start Slice 1 until the Cerebras runs are finished and the user has confirmed.
