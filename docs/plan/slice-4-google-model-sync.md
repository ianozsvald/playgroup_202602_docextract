# Slice 4: Google Provider Integration — Model Sync

> Scenario: Small requirement | MoSCoW: Should
> Source conversation: Claude Code session "Google provider integration"
> Branch work: `feat/google-model-sync`

## Session bootstrap
> Re-read CLAUDE.md before starting — use values there, not hardcoded commands here.
- **Runtime source**: → CLAUDE.md § Environment
- **Test source**: → CLAUDE.md § Testing
- **Load first**: CLAUDE.md → docs/plan/invariants.md → this stub

## Context
> Read before any implementation. Do not rely on conversation history alone.
- **Stage objective**: A maintainer can list live Gemini models and register extraction-capable Google chat/instruct models into the existing `google-*` registry, without running any extraction jobs.
- **Depends on**:
  - Slice 3 (Scoring, Playground and Documentation): Google provider already scores and documents; `test -f providers/google/models.py` and `test -f providers/google/client.py`
- **Global invariants**: → `docs/plan/invariants.md`
- **Session facts to preserve**:
  - Direct Google provider already exists; this increment adds Cerebras/Nebius-style sync.
  - Dry-run first; user asked not to run models.
  - Prefer `GOOGLE_API_KEY`; a stale `GEMINI_API_KEY` returned HTTP 401.
  - Live catalog listed 54 `generateContent` ids; only extraction/chat models belong in this benchmark.
  - Already-mapped API ids such as `gemini-3.1-pro-preview` stay under existing keys.

## Non-goals
> Out of scope for this slice — do not implement here.
- Running Google extractions (`python extractor.py --all-google` or any single Google model).
- Filling stub prices/tiers or regenerating the playground/leaderboard.
- Registering TTS, image-generation, music, robotics, transcription, computer-use, Omni, custom-tools, or agent models.
- Multimodal PDF upload or Gemini batch APIs.

## Output contract
> Observable shape of completion (shape only — not exact file paths).
- **Baseline**: `python -c "from providers.google.models import GOOGLE_MODELS; print(len(GOOGLE_MODELS))"` reports the pre-sync registry size; `python -m providers.google.sync` reports live ids not yet registered.
- Dry-run names only extraction/chat candidates; specialty ids are absent from the "new" list.
- After `--write`, a second dry-run reports **0** new extraction stubs.
- Registry entries for new stubs expose a positive integer context window copied from the live API.
- `pytest tests/test_google_sync.py tests/test_llm_google.py tests/test_extractor_google.py` exits 0.
- No new `data/playgroup_dev_extracted__google__*.tsv` files appear as a result of this slice.
- Docs name the sync commands and both accepted API-key env vars.

## Slice Workflow Bundle
- Slice name: slice-4-google-model-sync
- Files: `providers/google/sync.py`, `providers/google/models.py`, `providers/google/client.py`, `tests/test_google_sync.py`, `CLAUDE.md`, `README.md`, `QUICKSTART.md`, `.env.example`
- Exit criteria: extraction-only sync works; stubs written; tests pass; docs updated; extractions not run; gate evidence rewritten from PENDING_VERIFICATION before PASSED.
- Commit pattern: `feat(slice-4): add google model sync and extraction stubs`

## Branch
`feat/google-model-sync` (EFP default would be `slice/4-google-model-sync`; keep the existing branch unless the user asks to rename)

## Spec (GWT / User Story)
**Given** a working Google AI Studio key in `.env` as `GOOGLE_API_KEY` (fallback `GEMINI_API_KEY`) and an existing Google registry  
**When** the maintainer dry-runs sync, then writes stubs, without invoking the extractor  
**Then** the registry gains only extraction-capable chat/instruct models, already-mapped API ids are not duplicated, specialty live ids are skipped, docs describe the new commands, and no Google extraction TSV is produced.

## Executable Public Oracle (DISTILL)
- **Probe Oracle**: `python -m providers.google.sync --probe` exits 0 and prints live `generateContent` ids, including at least one already-registered id such as `gemini-4-argon`.
- **Dry-run Oracle**: `python -m providers.google.sync` exits 0; the "new" list contains chat/instruct ids (for example Gemma instruct or Gemini Flash) and does **not** contain `tts`, `image`, `lyria`, `robotics`, `transcribe`, `antigravity`, or `deep-research`.
- **Alias Oracle**: dry-run does not propose `google-gemini-3.1-pro-preview` as new while `google-gemini-3.1-pro` already maps to `gemini-3.1-pro-preview`.
- **Write Oracle**: after `--write`, `python -c "from providers.google.models import GOOGLE_MODELS; assert all(isinstance(v['ctx'], int) and v['ctx']>0 for v in GOOGLE_MODELS.values())"` exits 0, and a follow-up dry-run reports 0 new extraction stubs.
- **No-extraction Oracle**: `ls data/playgroup_dev_extracted__google__*.tsv` is unchanged versus the pre-slice baseline (no new Google extraction files).
- **Key Oracle**: with only `GOOGLE_API_KEY` set, sync can list models; docs mention `GOOGLE_API_KEY` and `GEMINI_API_KEY`.
- **Unit Oracle**: `python -m pytest tests/test_google_sync.py tests/test_llm_google.py tests/test_extractor_google.py` exits 0.

`[requires stress analysis during design — nw-stress-analysis trigger: external/nondeterministic dependency]` — live Gemini model-list API.

## Before-Checks [GATE]
- [x] Branch created: `feat/google-model-sync`
- [x] Slice 3 outputs exist (`providers/google/client.py`, `providers/google/models.py`)
- [x] Dry-run executed before `--write`
- [ ] All prior tests passing on this branch

## TDD Execution
Execution sequence: RED → GREEN → REFACTOR PROD → REFACTOR TESTS → VERIFY+COVERAGE
1. Write failing tests for extraction filter, alias skip, and stub `ctx`.
2. Implement `providers/google/sync.py` following Cerebras/Nebius sync shape, with Google pagination from the scout adapter.
3. Dry-run, then `--write` extraction stubs only.
4. Prefer `GOOGLE_API_KEY` in client + sync.
5. Update docs; do not run extractor.

## After-Checks [GATE]
- [ ] Code committed with `feat(slice-4): ...` message
- [ ] Automated tests pass
- [ ] Specification coverage: every GWT clause has ≥1 test (BDD/GWT-first, §2); essential error paths covered (90–100% of clauses)
- [ ] Branch coverage: 100% target; tool configured with fail_under=100; exclusions documented (§12 — test-writing-craft-quality.mdc)
- [ ] Mutation testing run if slice is feature-complete: survival budget met (§23)
- [ ] Complexity evidence: policy is `reporting` until a repo-native tool is confirmed; tool/threshold `TBD — verify from existing quality tooling`; local report and reviewer-summary locations recorded; any CI PR update replaces a stable marker idempotently
- [ ] Coverage threshold: project currently has no `fail_under` config — T0 is to add one before PASSED (Planning Quality Lens #15)
- [ ] Dry-run / write / no-extraction oracles pass
- [ ] Doc audit completed

### Closing Gates
- [ ] `nw-at-completeness-check` — AT completeness audit (slice close gate #8)
- [ ] `nw-software-crafter-reviewer` — code quality + TDD discipline review (slice close gate #9)
- [ ] `nw-solution-architect-reviewer` + `nw-system-designer-reviewer` — data flow review (gate #9)
- [ ] `nw-gate-evidence-validator` — all 9 gate-evidence conditions pass
- [ ] `/verify-slice` — holistic evidence verdict COMPLETE (final closing gate)

## Doc Audit (14-row checklist)
| # | Item | Check |
|---|------|-------|
| 1 | README updated | sync commands + registry count |
| 2 | Inline comments added where non-obvious | key preference / specialty skip |
| 3 | Function signatures documented | sync helpers |
| 4 | Error paths documented | missing key / HTTP failure |
| 5 | CHANGELOG entry written | N/A — repo has no slice CHANGELOG workflow |
| 6 | Architecture doc updated | CLAUDE.md registries + sync commands |
| 7 | API doc updated | N/A — no public HTTP API |
| 8 | Config/env vars documented (`GOOGLE_API_KEY`, `GEMINI_API_KEY`) | |
| 9 | Examples added (`python -m providers.google.sync [--write]`) | |
| 10 | Deprecated features marked | N/A |
| 11 | Migration guide written | N/A |
| 12 | Troubleshooting section added | stale `GEMINI_API_KEY` 401 |
| 13 | Related links cross-referenced | |
| 14 | No orphaned file references | |

## Gate Status
On main — implementation (`ae1a1d1`) is present on current `main`; EFP closing gates and real gate-evidence not yet run. Previous ✅ PASSED mark was premature. Do not treat this slice as PASSED until those gates run.

## What Changed
| File | Type | Reason |
|------|------|--------|
| `providers/google/sync.py` | Create | Probe / dry-run / write extraction stubs from live Gemini API |
| `providers/google/models.py` | Modify | Append extraction/chat stubs with live `ctx` |
| `providers/google/client.py` | Modify | Prefer `GOOGLE_API_KEY` over stale `GEMINI_API_KEY` |
| `tests/test_google_sync.py` | Create | Filter, alias, and ctx stub behaviour |
| `tests/test_llm_google.py` | Modify | Client key fixture still resolves a test key |
| `CLAUDE.md`, `README.md`, `QUICKSTART.md`, `.env.example` | Update | Document sync, counts, and key names |

## Session Metrics
| Metric | Value |
|--------|-------|
| Estimated Pomos | 1 (~25 min) after plan rewrite; implementation already on branch |
| Execution time | setup completed 2026-12-20; closing gates pending |
| Blockers encountered | stale `GEMINI_API_KEY`; live catalog includes non-extraction ids |
| Next-session notes | confirm stub prices before any extraction run |
