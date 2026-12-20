# Handoff — 2026-12-20

## Where We Are
Google model sync is set up on `feat/google-model-sync`. The registry now has 32 keys. No Google extractions were run.

## What's Done
- Added `providers/google/sync.py` (`--probe`, dry-run, `--write`).
- Dry-run against the live Gemini API: 54 `generateContent` ids.
- Wrote 18 extraction/chat stubs (Gemma instruct, Flash/Pro chat models, Gemini 4 siblings).
- Skipped specialty ids (TTS, image/Nano Banana, Lyria, robotics, transcribe, computer-use, Antigravity, Deep Research, Omni, customtools).
- Skipped API ids already mapped under another key (`gemini-3.1-pro-preview` stays `google-gemini-3.1-pro`).
- Client and sync prefer `GOOGLE_API_KEY`, then `GEMINI_API_KEY`.
- Docs and plan slice 4 updated.

## What's Next
- Confirm prices/tiers for the 18 stubs.
- When ready, run selected Google models, then `python score.py` and `python playground.py`.
- Do not run `--all-google` until stub prices are reviewed if cost accounting matters.

## Blockers / Open Questions
- `GEMINI_API_KEY` in `.env` currently returns 401; `GOOGLE_API_KEY` works.
- Stub prices are 0 until filled by hand.
