# Changelog

All notable changes to **video-studio** are documented here
(format: [Keep a Changelog](https://keepachangelog.com/en/1.1.0/), versions: [SemVer](https://semver.org/)).

## [Unreleased]

### Added
- feat(narrate,avatar): add inline multi-voice TTS, word-safe bilingual splits, and transparent frameless avatar overlay (by `@Antigravity`)
- feat(avatar): add `stage-bottom-right` PiP placement in `overlay_avatar_pip` for framed canvas layouts (by `@Antigravity`)
- feat(release): add `output/<job>/releases/<vN>/` final deliverable publishing with hardlink and auto-demotion of previous releases across HTTP API, MCP (`confirm=True`), CLI (`video publish`), and Web UI Step 4 (`TASK-015`, by `@Antigravity`)
- feat(avatar,subtitles): support circular PiP mask, time-based bottom-right to bottom-left `switch_to_left_sec`, and `has_subtitle_band` / `margin_bottom` full-bleed subtitle burning (by `@Antigravity`)

### Changed
- refactor(storage): align `DATA_DIR` to role-based directories (`input/<job>/`, `needs_review/<job>/`, `work/<job>/`, `state/<job>/job.toml`, `output/<job>/vN/`) per ADR-006 and stop copying `templates/` into `input/<job>/templates/` (`TASK-015`, by `@Antigravity`)

### Fixed
- fix(avatar): auto-fill RGBA portraits and pass PyTorch/MPS env with --still to SadTalker (by `@Antigravity`)
- fix(narrate,avatar): refresh takes after generation and burn SRT subtitles after avatar overlay (by `@Antigravity`)
- fix(issues/services): fix issues/services logic (ADR-004, ADR-006, ISSUE-003, ISSUE-004, ISSUE-005, ISSUE-006, TASK-009, TASK-010, TASK-015, TASK-016) (by `@Antigravity`)
- fix(avatar,subtitles): chunk SadTalker >25s audio to prevent MPS OOM (`ISSUE-006`), transcode SadTalker output to H.264, enforce monotonic bilingual cue matching, and protect ASCII tokens in CJK clause splitting (by `@Antigravity`)

### Documentation
- docs(issues): update issues documentation (TASK-015) (by `@antigravity`)

## [0.2.0] - 2026-11-22

### Added
- feat(api): add FastAPI HTTP API, MCP server, Web UI, and tool configs (TASK-008) (`TASK-008`, by `@antigravity`)
- feat(render): integrate edge-tts dual TTS and pnpm HyperFrames HTML rendering (TASK-009) (`TASK-009`, by `@antigravity`)
- feat(web): add notebooklm-batch-studio style Web UI, full settings, and agy chat planner (TASK-010) (`TASK-010`, by `@antigravity`)
- feat(ui): add voice language settings, toast stack, collapsible dock, and WYSIWYG layout guides (by `@Antigravity`)
- feat(studio): add AI script drafting, bilingual subtitles, and dual-engine Avatar presenter (Route A & B) (by `@Antigravity`)
- feat(studio): add 10s Avatar A/B preview, 10s prosody A/B/C preview, and word-level prosody tags (by `@Antigravity`)
- feat(studio): add visual prosody highlight editor, immutable original script preservation, and agy-cli model selection (by `@Antigravity`)
- feat(ui): expose OLLAMA_MODEL and SADTALKER_DIR in Web UI env settings (by `@Antigravity`)
- feat(ai): make agy-cli primary brain for script drafting and bilingual translation with Ollama fallback (by `@Antigravity`)
- feat(ui): support batch multi-file upload to job input/ (by `@Antigravity`)
- feat(ui): add drag-drop multi-file upload queue and prominent input file chips (by `@Antigravity`)
- feat(script): include input/ directory and uploaded files in agy script draft prompt (by `@Antigravity`)
- feat(ui): group job.toml settings into sections with conditional field visibility (by `@Antigravity`)
- feat(planner): preserve poster design option and auto-translate Chinese poster for non-zh voice (by `@Antigravity`)
- feat(planner): enforce poster spotlight highlight, GSAP motion, and progress bar in plan prompt (by `@Antigravity`)
- feat(script): instruct agy-cli to auto-annotate inline prosody tags in drafted scripts (by `@Antigravity`)
- feat(ui): add input draft autosave, Step 1 job hydration, and live Terminal log tail (by `@Antigravity`)
- feat(ui): add quick return buttons in Step 4 to revise script or animation (by `@Antigravity`)
- feat(ui): add real-time percentage progress bar to live Terminal console (by `@Antigravity`)
- feat(ai): add stage-ranked 1/2/3 agy model selectors and stream-json live app.log progress (by `@Antigravity`)
- feat(studio): add active agy plan reconnect endpoint and frontend auto-resume on page reload (by `@antigravity`)
- feat(studio): fit-to-stage review HTML preview and configurable video aspect ratios (by `@antigravity`)
- feat(studio): add review/ version snapshots & rollback plus 3/4-width scroll & hand-drawn agy rules (by `@antigravity`)
- feat(planner): enforce mirrored left/right poster framing and side-margin hand-drawn callouts (by `@antigravity`)
- feat(subtitles): 1-to-1 bilingual clause splitting, anti-flicker gap snap, strict 2-line fit, and dedicated bottom subtitle bar (by `@antigravity`)
- feat(planner): inform agy of burn_in subtitle mode and bottom safe band (by `@antigravity`)
- feat(ui): overhaul studio shell, push drawer, voice sample pre-caching, role uploaders, and emoji-free SVG icons (by `@antigravity`)
- feat(api): allow tailnet .ts.net Host and Origin headers for Tailscale Serve access (by `@antigravity`)
- feat(studio): align DATA_DIR role layout, split routes, harden env/host guards, and expand MCP tools (by `@Antigravity`)

### Changed
- refactor(adapters): migrate and conform openwebui tool and runner (TASK-001) (`TASK-001`, by `@antigravity`)
- refactor(services): conform services layer to architecture and typing standards (TASK-002) (`TASK-002`, by `@antigravity`)
- refactor(templates): move templates and configs, remove legacy directory and starter greeting (TASK-004) (`TASK-004`, by `@antigravity`)
- ci: install ffmpeg in GitHub Actions runner for video workflows (by `@antigravity`)
- refactor(quality): resolve Code Review Guard warnings and ignore graphify-out (TASK-007) (`TASK-007`, by `@antigravity`)
- refactor(ui): consolidate prosody_preset into Step 3A with auto-save (by `@Antigravity`)
- refactor(planner): remove hardcoded layout prompt rules and UI preset button per user preference (by `@antigravity`)
- refactor(studio): split oversized api, mcp, narrate, and frontend modules under 500 lines (by `@Antigravity`)

### Fixed
- fix(overlay): fallback to load_default font and install fonts-noto-cjk in CI (by `@antigravity`)
- fix(studio): ignore empty-workspace hint in job dropdown and return 404 on missing job (by `@Antigravity`)
- fix(ai): grant agy -p --add-dir/--dangerously-skip-permissions and extract PDF/PPTX text into draft prompt (by `@Antigravity`)
- fix(script): split English and Chinese sentences cleanly and preserve 5-8 poster cue sections (by `@Antigravity`)
- fix(narrate): bypass Chinese start/end wraps for edge-tts and add bilingual preview UI (by `@Antigravity`)
- fix(ui): hide layout guide overlay and HUD when layout-guides class is toggled off (by `@Antigravity`)
- fix(ui): hydrate narrateLog and renderLog from persisted output/vN files on refresh (by `@Antigravity`)
- fix(render): prevent duplicate concurrent video renders and stream HyperFrames logs (by `@antigravity`)
- fix(subtitles,narrate): preserve bilingual line breaks in overlay, add configurable lead_in_sec pause, and add edge_rate presets (by `@antigravity`)
- fix(prosody): keep energetic preset punchy volume without rushing tempo (by `@antigravity`)
- fix(subtitles): preserve newlines in read_srt so bilingual captions never merge onto one line (by `@antigravity`)

### Documentation
- docs: migrate design specs and update project architecture documentation (TASK-003) (`TASK-003`, by `@antigravity`)
- docs: update and synchronize all project markdown documentation, adrs, and known issues (TASK-006) (`TASK-006`, by `@antigravity`)
- docs(standards): sync web app and architecture rules from template (by `@antigravity`)

### Testing
- test: add comprehensive end-to-end workflow tests for all services (TASK-005) (`TASK-005`, by `@antigravity`)

### Chore
- chore(migration): finalize migration and complete verification (by `@antigravity`)
- chore: update framework to v3.4.0 (by `@antigravity`)
- chore(framework): sync framework updates and add project-auditor skill (by `@antigravity`)
- chore(framework): sync framework updates and pass agentctl check (by `@antigravity`)

## [0.1.0] - 2026-10-22
### Added
- Initial project scaffold (framework v3.3.0).
