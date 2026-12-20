# Planning & Architecture Decisions

| Date | Category | Decision | Context / Rationale |
|---|---|---|---|
| 2026-10-31 | routing | Small requirement / Flow C | Bounded integration of direct Google DeepMind Gemini API into existing docextract provider framework. |
| 2026-10-31 | architecture | Use `google-*` prefix | Distinguishes native Google DeepMind provider from OpenRouter's `gemini-*` entries in `extractor.py`. |
| 2026-10-31 | protocol | Google OpenAI-compatible endpoint | Maximizes reuse of existing `openai` client without adding new external package dependencies. |
| 2026-10-31 | config | `GEMINI_API_KEY` (fallback `GOOGLE_API_KEY`) | Standard environment variables for Gemini API authentication. |
| 2026-10-31 | scope | Simplest shape: text OCR prompt | Native multimodal and async batching deferred as non-goals for Phase 1 to guarantee fair baseline comparisons. |
| 2026-10-31 | ownership | Decision ownership matrix established | Logged in `docs/plan/DECISION-OWNERSHIP.md`. |
| 2026-10-31 | quality-lens | 18/18 checks passed | confirmed |
| 2026-10-31 | skill-proposer | model-split confirmed | Planning: claude-opus-5-5 / Antigravity · Execution: claude-sonnet-5-5 / Antigravity |
| 2026-10-31 | skill-proposer | proposed skills | /tdd, /clean-commit, /verify-slice, /security-review, /project-hygiene |
| 2026-12-20 | config | Prefer `GOOGLE_API_KEY`, fall back to `GEMINI_API_KEY` | Live check: `GOOGLE_API_KEY` lists models; a stale `GEMINI_API_KEY` returned 401. |
| 2026-12-20 | scope | Sync writes extraction/chat models only | Live Gemini catalog includes TTS, image, music, robotics, and agent ids that cannot score this PDF extraction task. Already-mapped API ids are not duplicated. |
| 2026-12-20 | health-check | Gap 2: missing routing fingerprint | Appended `Routing: Small requirement · Chosen: 2026-12-20 · Source: health-check-inferred` | AUTO-FIXED |
| 2026-12-20 | health-check | Gap 5: missing gate-evidence for PASSED rows | Created PENDING_VERIFICATION placeholders for slices 1–4 — not valid PASSED evidence | AUTO-FIXED |
| 2026-12-20 | health-check | Graphiti unavailable | MCP discovery failed; proceeded with local TRAIL/DECISIONS only | FALLBACK |
| 2026-12-20 | health-check | Gap 8: missing coverage gates | Coverage gates inserted in 4 slice stubs | USER-CONFIRMED |
| 2026-12-20 | health-check | Gap 9: missing complexity-evidence policy | Complexity-evidence After-Check added; tool/threshold TBD — no repo-native complexity config found | USER-CONFIRMED |
| 2026-12-20 | planning | Revised slice 4 into EFP stub | Google Provider Integration — Model Sync | User asked to create an EFP slice from branch work + "Google provider integration" session; existing slice-4 file rewritten rather than adding a duplicate slice 5 |
| 2026-12-20 | planning | Slice 4 status ON BRANCH not PASSED | Closing gates and real gate-evidence still pending | Premature PASSED from earlier setup pass reverted |
| 2026-12-20 | quality-lens | 18/20 checks passed | confirmed; T0 coverage/complexity config deferred to execution; pricing and model runs stay out of slice 4 | USER-CONFIRMED |
