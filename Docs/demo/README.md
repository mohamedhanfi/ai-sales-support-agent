# Customer Demo Video

A short, polished, customer-facing demo of the real system for a store
owner. It shows the website chat widget on the demo store page and the real
staff dashboard. No code, terminal, model/provider names, tool calls,
tokens, latency, JSON, or developer panels appear in the video.

## Scenario

`Docs/demo/demo_scenario.md` is the source of truth: chapters, exact
customer lines, expected behavior, captions, and quality gates.

## Honesty note

Replies are **not edited, shortened, or invented**. The live pass records
real provider responses; the video replay replays those exact recorded
responses at the provider boundary while rules, catalog, queue, worker, and
UI all run for real. Only the recording browser's waits/typing are paced for
the video. The video itself carries only the small **عرض تجريبي** tag.

If a live reply fails a quality gate, the step is skipped using the scenario
fallback and recorded as a defect in the out report — never hidden.

## Regenerate

Requirements: the project's normal backend/frontend setup, `ffmpeg` on
`PATH`, and a Node.js runtime for the temporary recording browser. No
playwright/puppeteer dependency is added to the project; the recorder
installs `playwright-core` in a temporary directory outside the repo and
drives the system Edge/Chrome when present.

```bash
# Set DEMO_STAFF_PASSWORD in your shell to a throwaway password first
# (never commit it; the demo staff account lives only in the temp DB).

# 1) Live pass — record provider responses + transcripts, print gate results.
#    Uses quota: estimate first, and the script stops at an estimated-call
#    limit (default 36, under the daily cap of 40). Review the printed
#    transcripts/gates before continuing; retake one chapter with --only.
python -m backend.scripts.record_demo --live --limit 36

# 2) Replay pass — fresh temporary database, demo staff account, recorded
#    browser video, then ffmpeg outputs.
python -m backend.scripts.record_demo --replay
```

Outputs (all under `Data/work/demo/out/`, gitignored):

- `demo_full.mp4` — full video (H.264, 30 fps)
- `demo_short.gif` — short palette-optimized GIF (≤ 5 MB)
- `demo_thumbnail.png`
- `demo_report.md` — shown/skipped coverage, live calls used, video length

Recordings and transcripts from the live pass live in
`Data/work/demo/recordings/` (gitignored).

## What is ignored

- `Data/work/demo/` — recordings, transcripts, frames, and all video outputs.
- Temporary demo databases and the throwaway demo staff account
  (`demo@e2e.local` in a temp copy) never touch the working database or real
  credentials.

## Notes

- Customer surface: the real website chat widget (demo-store page, then the
  same widget full-page for readability). The developer playground is never
  shown.
- Dashboard: only the inbox/conversation views are shown. Products and
  analytics pages still use demo data and are not featured.
- The dashboard segment is cropped so the internal "AI sources" context
  panel (tool names/ids) is not visible; the UI itself is not altered.
