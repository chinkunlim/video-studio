# 🤝 Agent 狀態看板與交接紀錄 (`LATEST.md`)

> **AI Agent 開工必讀**：進入對話時請先閱讀下方「即時狀態看板」，確認上一位 Agent 的完成進度、待接手任務 (`handed_off`) 與注意事項；詳細過程請看本機的 `.agents/conversations/`。

<!-- LIVE_STATE_START -->
## 📊 即時狀態看板 (Live Snapshot)

- **最後更新時間**: `2026-12-22 17:59 UTC`
- **最近操作 Agent**: `Antigravity`
- **目前 Git 分支**: `main`
- **最新 Git Commit**: `5676a6d docs(issues): update issues documentation (TASK-015) [agent:antigravity]`

### 🎯 進行中 / 待接手任務 (Active & Handed-Off Tasks)

| 任務 | 狀態 | 目前/上一位 Agent | 建議接手 | 相關範圍 | 已完成 | 待辦與卡點 |
|---|---|---|---|---|---|---|
| **TASK-016**<br/>Refactor 45 pre-existing Code Review Guard IMPORTANT warnings | 🟠 `handed_off` (待接手) | `antigravity` | `any` | `src/video_studio/adapters/openwebui_tool.py`, `src/video_studio/entrypoints/api.py`, `src/video_studio/entrypoints/mcp_server.py`, `src/video_studio/services/video` | Completed v3.6.0 framework update and compliance audit (scan 92/100; 0 CRITICAL, 45 pre-existing IMPORTANT warnings) | **TODO**: Run review_guard.py and refactor the 45 pre-existing [IMPORTANT] size/params warnings (api.py route registrars, mcp_server.py tool registrars, services/video/engine/{media,overlay}.py, release.py; evaluate openwebui_tool.py signatures carefully to preserve Open WebUI tool contract). Re-verify agentctl check, agentctl scan (target 100/100), and full unittest suite. |

<!-- LIVE_STATE_END -->

## 📜 交接與活動時間軸 (Handoff & Activity Timeline)

### [2026-12-22 17:59 UTC] Session Closeout (結束對話收尾) (by `Antigravity`)
- **檢查結果**: 測試與 Code Review Guard 通過
- **目標**: Complete descartes-cogito v6 educational video with unified male TTS, synced animations, framed canvas, custom 51-cue bilingual subtitles, and chunked transpare
- **錯誤與根因**: ISSUE-006: SadTalker MPS OOM on >2min audio (make_animation.py torch.stack) -> resolved via <=25s chunking and ffmpeg concat; HyperFrames overrides outer .stage
- **下一步**: User can review descartes-cogito v6 in Web Studio (http://127.0.0.1:8772) and optionally publish final release or backup to iCloud
- **交接備註**: descartes-cogito v6 lip-synced video, framed layout, 51-cue subtitles, and 64 unit tests all verified passing
- **本機對話紀錄**: `.agents/conversations/2026-12-23-0159-Antigravity-summary.md`（只在這台電腦）

### [2026-12-22 17:58 UTC] Session Closeout (結束對話收尾) (by `antigravity`)
- **檢查結果**: 測試與 Code Review Guard 通過
- **目標**: Update lecture (BART poster) video to 3:00 with circular SadTalker lip-sync, fixed callout layout, end-card credits, and publish v6 release
- **錯誤與根因**: ISSUE-006 (SadTalker MPS OOM on >2min audio) -> chunked <=25s; repeated bilingual phrase mismatch -> monotonic cursor; BART split mid-word -> ASCII token guard;
- **下一步**: Continue TASK-016 (refactor remaining pre-existing Code Review Guard IMPORTANT warnings) or start next video job
- **交接備註**: lecture v6 published as official 3:00 release with circular SadTalker avatar and clean bilingual subtitles; 64/64 tests pass
- **本機對話紀錄**: `.agents/conversations/2026-12-23-0158-antigravity-3-summary.md`（只在這台電腦）

### [2026-12-22 17:58 UTC] Session Closeout (結束對話收尾) (by `antigravity`)
- **檢查結果**: 測試與 Code Review Guard 通過
- **目標**: Wrap up bilingual subtitle/avatar/UI improvements and verify full test suite
- **錯誤與根因**: SadTalker MPS OOM and RGBA portrait fill documented in docs/known-issues/006-sadtalker-mps-oom.md; SRT subtitle burn order fixed after avatar overlay
- **下一步**: Continue lecture video refinement or publish final release via Step 4 / video publish
- **交接備註**: All 64 tests and agentctl check pass; docs and known issues synced before closeout
- **本機對話紀錄**: `.agents/conversations/2026-12-23-0158-antigravity-2-summary.md`（只在這台電腦）

### [2026-12-22 17:58 UTC] Session Closeout (結束對話收尾) (by `Antigravity`)
- **檢查結果**: 測試與 Code Review Guard 通過
- **目標**: Align DATA_DIR to role-based directories and implement output/<job>/releases/ publishing
- **錯誤與根因**: timing.latest_version required narration.wav so publish_release resolves version directories directly; Job and OpenWebUI adapters updated for state/<job>/job.to
- **下一步**: Continue video production in Web UI (Tailscale https://lims-macbook-pro.tail7c4181.ts.net:8772) or add new jobs using the role-based DATA_DIR layout
- **交接備註**: Aligned DATA_DIR role layout, published lecture v2 to releases/, verified 56 tests and Tailscale Web UI
- **本機對話紀錄**: `.agents/conversations/2026-12-23-0158-Antigravity-summary.md`（只在這台電腦）

### [2026-12-22 17:58 UTC] 完成任務 `TASK-015` — Align DATA_DIR role layout and add output releases publishing (by `Antigravity`)
- **狀態**: ✅ 已完成 (`done`)
- **完成摘要**: (無)

### [2026-11-22 13:26 UTC] 任務交接 `TASK-016` — Refactor 45 pre-existing Code Review Guard IMPORTANT warnings (by `antigravity`)
- **交接狀態**: 🟠 `handed_off` (`antigravity` ➔ `any`)
- **已完成進度 (Done)**: Completed v3.6.0 framework update and compliance audit (scan 92/100; 0 CRITICAL, 45 pre-existing IMPORTANT warnings)
- **待接手事項 (TODO)**: Run review_guard.py and refactor the 45 pre-existing [IMPORTANT] size/params warnings (api.py route registrars, mcp_server.py tool registrars, services/video/engine/{media,overlay}.py, release.py; evaluate openwebui_tool.py signatures carefully to preserve Open WebUI tool contract). Re-verify agentctl check, agentctl scan (target 100/100), and full unittest suite.

### [2026-11-22 13:26 UTC] 建立任務 `TASK-016`: Refactor 45 pre-existing Code Review Guard IMPORTANT warnings (by `antigravity`)
- **狀態**: `in_progress`
- **相關範圍**: `src/video_studio/adapters/openwebui_tool.py, src/video_studio/entrypoints/api.py, src/video_studio/entrypoints/mcp_server.py, src/video_studio/services/video`

### [2026-11-22 03:31 UTC] 完成任務 `TASK-015` — Align DATA_DIR role layout and add output releases publishing (by `Antigravity`)
- **狀態**: ✅ 已完成 (`done`)
- **完成摘要**: Aligned DATA_DIR role layout with releases publishing, split studio_routes, hardened host/env guards, added MCP tool parity, and resolved doc TODOs

### [2026-11-19 17:01 UTC] 建立任務 `TASK-015`: Align DATA_DIR role layout and add output releases publishing (by `Antigravity`)
- **狀態**: `in_progress`
- **相關範圍**: `-`

### [2026-11-16 04:21 UTC] 完成任務 `TASK-014` — Add visual prosody highlight editor, immutable original script preservation, and agy-cli model selection (by `Antigravity`)
- **狀態**: ✅ 已完成 (`done`)
- **完成摘要**: (無)

### [2026-11-16 04:18 UTC] 認領任務 `TASK-014` (Add visual prosody highlight editor, immutable original script preservation, and agy-cli model selection) (by `Antigravity`)
- **相關範圍**: `-`
- **接棒自**: `Antigravity`

### [2026-11-16 04:18 UTC] 建立任務 `TASK-014`: Add visual prosody highlight editor, immutable original script preservation, and agy-cli model selection (by `Antigravity`)
- **狀態**: `in_progress`
- **相關範圍**: `-`

### [2026-11-16 04:15 UTC] 完成任務 `TASK-013` — Add 10s Avatar A/B preview, 10s Voice Prosody A/B/C preview, inline word-level prosody tags, and SadTalker checkpoints (by `Antigravity`)
- **狀態**: ✅ 已完成 (`done`)
- **完成摘要**: (無)

### [2026-11-16 04:09 UTC] 認領任務 `TASK-013` (Add 10s Avatar A/B preview, 10s Voice Prosody A/B/C preview, inline word-level prosody tags, and SadTalker checkpoints) (by `Antigravity`)
- **相關範圍**: `-`
- **接棒自**: `Antigravity`

### [2026-11-16 04:09 UTC] 建立任務 `TASK-013`: Add 10s Avatar A/B preview, 10s Voice Prosody A/B/C preview, inline word-level prosody tags, and SadTalker checkpoints (by `Antigravity`)
- **狀態**: `in_progress`
- **相關範圍**: `-`

### [2026-11-16 04:02 UTC] 完成任務 `TASK-012` — Implement AI script drafting, bilingual subtitles, and dual-engine Avatar presenter (Route A & B) (by `Antigravity`)
- **狀態**: ✅ 已完成 (`done`)
- **完成摘要**: (無)

### [2026-11-16 03:56 UTC] 認領任務 `TASK-012` (Implement AI script drafting, bilingual subtitles, and dual-engine Avatar presenter (Route A & B)) (by `Antigravity`)
- **相關範圍**: `-`
- **接棒自**: `Antigravity`

### [2026-11-16 03:56 UTC] 建立任務 `TASK-012`: Implement AI script drafting, bilingual subtitles, and dual-engine Avatar presenter (Route A & B) (by `Antigravity`)
- **狀態**: `in_progress`
- **相關範圍**: `-`

### [2026-11-16 03:53 UTC] 完成任務 `TASK-011` — Upgrade Web UI with full voice/language settings, notebooklm-batch-studio layout polish, toast notifications, and WYSIWYG layout tune guides (by `Antigravity`)
- **狀態**: ✅ 已完成 (`done`)
- **完成摘要**: (無)

### [2026-11-16 03:48 UTC] 認領任務 `TASK-011` (Upgrade Web UI with full voice/language settings, notebooklm-batch-studio layout polish, toast notifications, and WYSIWYG layout tune guides) (by `Antigravity`)
- **相關範圍**: `-`
- **接棒自**: `Antigravity`
