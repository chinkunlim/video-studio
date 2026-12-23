"""Framework messages in one catalog, in Traditional Chinese or English (SPEC-017, ROADMAP R-10).

Purpose:
    Framework scripts print `t("key", **values)` instead of hard-coded text, so another team can set
    `[project] language = "en"` (or `AGENTCTL_LANG=en` for one shell) and read English. Without a
    setting the text is the Chinese it always was. A message missing in English falls back to Chinese;
    an unknown key prints the key itself, so a missing message never stops a command.
    Messages move here in batches; `tests/test_spec017.py` caps the hard-coded Chinese prints left.
    Standard library only (framework file).
"""
from __future__ import annotations

import functools
import logging
import os
from pathlib import Path

logger = logging.getLogger(__name__)
DEFAULT = "zh-TW"
LANGUAGES = ("zh-TW", "en")

CATALOG: dict[str, dict[str, str]] = {
    "zh-TW": {
        "agentctl.script_missing": "❌ 找不到 {script}（此專案可能未安裝該 skill / 腳本）",
        "agentctl.unknown_command": "❌ 未知的子指令：{command}",
        "check.summary_ok": "✅ 全部通過（{count} 項檢查）",
        "check.summary_failed": "❌ {failed} 項未通過（{count} 項檢查）",
        "commit.done": "✅ 已完成本機 Git Commit: [{sha}] {summary}",
        "commit.blocked": "❌ 沒有 commit：{problems}。",
        "commit.refreshed": "🔄 已自動更新產生的檔案並一起提交：{files}",
        "commit.push_reminder": "\n💡 [GITHUB PUSH REMINDER] 本機已累積 {count} 個未推送 Commit (閾值: {threshold})，請詢問使用者是否要 `git push`。",
        'status.no_board': '（尚無交接看板 .agents/handoff/LATEST.md）',
        'status.last_handoff': '\n### 🕘 上一次的交接紀錄（目標、下一步）\n',
        'status.recent_sessions': '\n### 🗂️ 最近的對話摘要（本機）',
        'status.latest_next': '\n最新摘要的「下一步」：\n{steps}',
        'status.no_sessions': '- (這台電腦尚無；其他電腦的進度請看上方交接看板)',
        'status.git_line': '\n### 🌿 Git：分支 `{branch}`，最新 `{head}`，未提交檔案 {changed} 個',
        'status.brief_git': '分支 `{branch}`（最新 `{head}`），未提交 {changed} 個檔案',
        'status.brief_tasks': '進行中／待處理任務 {count} 張',
        'status.brief_tasks_colon': '：',
        'status.waiting_user': '等你驗收：{count} 張',
        'status.next_step': '上次的下一步：{step}',
        'status.more': '完整狀態：agentctl status；說法對照：agentctl help',
        'status.claim_hint': '\n👉 接手：agentctl task claim TASK-NNN --agent <名字>；新工作：agentctl task create "標題" --agent <名字>',
        'pause.not_committed': '⏸️ 未完成的程式還沒通過檢查，所以這次沒有 commit；改動與交接看板的紀錄都保留在工作區。回來後 `agentctl status` 會列出未提交的檔案，補齊後再 commit。',
        'closeout.no_graphify': 'ℹ️ 未安裝 graphify CLI，略過知識圖譜更新（可執行 uv tool install graphifyy）。',
        'closeout.graphify_failed': '⚠️ Graphify 同步更新失敗（不阻斷收尾）：{error}',
        'closeout.graphify_ok': '   ✅ Graphify 知識圖譜已同步更新（graphify-out/）',
        'closeout.graphify_code': '⚠️ Graphify 同步更新返回碼 {code}（不阻斷收尾）：{tail}',
        'closeout.docs_updated': '   本次修改 {code} 個非文件檔案；已更新 {docs} 份文件：',
        'closeout.docs_untouched': '   以下文件本次沒有修改，請確認內容仍然正確（不正確就先更新再收尾）：',
        'closeout.issue_missing': '⚠️ [文件防呆] 本次收尾填寫了錯誤根因 (--issues)，但 docs/known-issues/ 本次未新增/更新紀錄！',
        'closeout.issue_hint': '      可執行：python3 scripts/agentctl.py issue new <slug> --symptom "..." --test "..."',
        'closeout.adr_missing': '⚠️ [文件防呆] 本次涉及架構變更或重要決策，但 docs/adr/ 本次未新增/更新 ADR 紀錄！',
        'closeout.adr_hint': '      可執行：python3 scripts/agentctl.py adr new <slug> --title "..."',
        'closeout.changelog_missing': '⚠️ [文件防呆] 本次修改了程式碼，但沒有 CHANGELOG 片段（changelog.d/）！',
        'closeout.changelog_hint': '   ⚠️ [文件防呆] 本次修改了程式碼，但沒有新的 CHANGELOG 片段（請改用 `agentctl commit`，它會寫進 changelog.d/）。',
        'closeout.no_upstream': '⚠️ 這個分支沒有遠端分支（upstream），沒有推送。請先請使用者確認要推送到哪個 GitHub repo，再執行 `ALLOW_PUSH=1 git push -u origin <分支>`。',
        'closeout.up_to_date': '✅ 沒有未推送的 commit（{upstream} 已是最新）。',
        'closeout.push_failed': '❌ 推送到 {upstream} 失敗（commit 已保留在本機）：\n{output}',
        'closeout.pushed': '🚀 已推送 {count} 個 commit 到 {upstream}：',
        'closeout.foreign_files': '❌ 偵測到工作區內有屬於其他 Agent 進行中任務的檔案，已中止收尾以避免互相覆寫：',
        'closeout.foreign_hint': '💡 請使用 `--paths <你的檔案...>` 只收尾自己的修改，或確認已接手後加 `--force-all`。',
        'closeout.habits': '\n   🧭 習慣分類：',
        'closeout.habit_ask': '   ❓ 請使用者決定：{text}（{reason}）',
        'closeout.docs_must_fix': '❌ 文件聯動有「必須修」的項目，已中止收尾：先修正上面列出的問題（agentctl docs check）。',
        'closeout.step1': '\n[1/7] 🧪 執行測試與 Code Review Guard...',
        'closeout.tests_failed': '❌ 測試未通過，已中止收尾。請先修復失敗的測試。',
        'closeout.guard_failed': '❌ Code Review Guard 偵測到 CRITICAL 違規，已中止收尾。',
        'closeout.step2': '\n[2/7] 🌳 更新入口檔、目錄樹與知識圖譜...',
        'closeout.step3': '\n[3/7] 📚 檢查 Markdown 文件...',
        'closeout.strict_docs': '❌ --strict-docs 已啟用，文件檢查未通過，中止收尾。',
        'closeout.step4': '\n[4/7] 📝 寫入本機對話紀錄（逐字稿 + 摘要，不進 git）...',
        'closeout.fill_todo': '   （摘要中的 TODO 請補完）',
        'closeout.history_path': '   → {path}（進 git，接手的人看得到）',
        'closeout.step5': '\n[5/7] 🤝 更新交接看板 .agents/handoff/LATEST.md...',
        'closeout.step6': '\n[6/7] 🔒 本機 Commit...',
        'closeout.commit_failed': '❌ Commit 失敗，沒有推送。',
        'closeout.no_push': '\n[7/7] ⏸️ 使用 --no-push：commit 保留在本機，沒有推送。',
        'closeout.step7': '\n[7/7] 🚀 推送到 GitHub...',
        'commit.issue_hint': '   補紀錄：agentctl issue new <slug> --title "…" --symptom … --cause … --fix … --test …，再在訊息加 ISSUE-NNN（或一起提交）',
        'commit.no_issue_hint': '   真的不需要（錯字、措辭、只改測試）：加 --no-issue "原因"（會留在 commit 的 No-Issue: 欄位）',
        'commit.adr_hint': '   補紀錄：agentctl adr new <slug> --title "…"，再在訊息加 ADR-NNN；或加 --no-adr "原因"（例如安全性小版本升級）',
        'commit.foreign_files': '❌ 這些未提交的檔案屬於其他 Agent 進行中的任務，沒有 commit（避免提交別人做到一半的修改）：',
        'commit.foreign_hint': '💡 只提交自己的檔案：agentctl commit --paths <檔案…>（或 --task TASK-NNN）；確認已接手才加 --force-all。',
        'commit.secret_block': '🚨 [SECURITY BLOCK] 偵測到疑似敏感金鑰，已中止 Commit：\n  - {hits}',
        'commit.failed_restored': '❌ Commit 未完成，已還原本工具修改的檔案。\n{output}',
        'commit.english': '⚠️ Commit 訊息請使用英文（例如 `feat(services): add pricing module`）；文件內容可以用中文。',
        'commit.pushed': '🚀 已推送至遠端儲存庫 (git push)。',
        'commit.closeout_title': '🏁 【結束對話收尾報告 (Session Closeout Report)】',
        'commit.closeout_version': '📌 目前版本       : v{version}',
        'commit.closeout_remote': '🌐 遠端儲存庫     : {remote}',
        'commit.closeout_no_remote': '🌐 遠端儲存庫     : 尚未設定 (git remote add origin <URL>)',
        'commit.closeout_unpushed': '📦 未推送 Commit  : 共 {count} 個',
        'commit.closeout_no_upstream': ' (尚未綁定遠端分支)',
        'commit.closeout_ask_push': '💡 [AI AGENT 行動指令] 請詢問使用者：目前累積 {count} 個未推送 Commit，是否要推送到 GitHub？',
        'commit.nothing': 'ℹ️ 指定範圍內沒有未提交的變更。',
        'commit.no_upstream': '⚠️ 這個分支沒有遠端分支（upstream），無法推送。',
        'commit.push_existing': '📦 推送 {count} 個既有的本機 Commit。',
        'commit.up_to_date': '✅ 遠端分支已是最新，無須推送。',
        'commit.plan_agent': '🤖 執行 Agent : {agent}',
        'commit.plan_version': '📦 目前版本  : v{version}（CHANGELOG: changelog.d 片段）',
        'commit.plan_version_skip': '📦 目前版本  : v{version}（CHANGELOG: 略過）',
        'commit.plan_title': '📝 Commit 標題: {summary}',
        'commit.plan_files': '📂 提交檔案  : {count} 個',
        'scale.relaxed': '  從「錯誤」改為「建議」：{files}',
        'scale.unmaintained': '  不再由工具維護（加上過時提醒）：{files}',
        'scale.kept_protections': '\n🛡️ 依事實繼續生效的保護：',
        'scale.no_delete': '📁 不刪除任何檔案；CI workflow 照常執行。',
        'scale.active_tasks': '📋 進行中的任務卡（維持建立時的級別驗收）：',
        'scale.task_line': '  - {id} {title}（建立時 {scale} 級）',
        'scale.added': '✅ 已補上：{files}；ROADMAP 新增：{items}',
        'scale.current': '📐 專案規模：{scale}（可用：{choices}）',
        'scale.higher_only': '  💡 更高級別才需要：{files}',
        'scale.protections': '🛡️ 依事實生效的保護：{names}',
        'scale.already': 'ℹ️ 專案規模已經是 {scale}，必要檔案也都齊全。',
        'scale.reason_required': '❌ 降級必須寫原因：agentctl scale set {target} --reason "<原因>"（R0.6）',
        'scale.add_templates': '  補上範本（不覆蓋既有檔案）：{files}',
        'scale.architecture_sections': '  ARCHITECTURE.md 缺少時加上 OWASP Top 10 與 Twelve-Factor 對照兩節（只加不改）',
        'scale.roadmap_core': '  ROADMAP 新增（核心）：{items}',
        'scale.existing_docs': '  既有文件的缺漏只列為「建議補」；升級後新增或修改的文件才是「必須修」。',
        'scale.maintained_again': '  重新由工具維護（移除過時提醒，降級期間的建議請再檢查）：{files}',
        'scale.confirm': '\n確認後執行：{command}',
        'scale.changed': '✅ 專案規模已改為 {target}。',
        'scale.check_ok': '✅ 專案規模 {scale}：必要檔案齊全，任務卡的工作規模相符',
        'common.none': '（無）',
        'framework.exec_usage': '❌ 用法：agentctl framework exec <腳本名稱> [參數…]',
        'framework.no_script': '❌ 框架裡沒有 {name}（在 {bin} 與 {lib} 找過）',
        'framework.no_source': '❌ 沒有 source：加上 --source <母版 repo 的網址或路徑>',
        'framework.to_external': '🔀 vendored → external：框架 v{version}，來源 {source}',
        'framework.to_external_detail': '  從 git 移除 .agents/bin、.agents/lib；之後由 scripts/agentctl.py 使用 ~/.cache/agentctl/<版本>/',
        'framework.local_source': '  ⚠️ source 是本機路徑：CI（GitHub Actions）讀不到，CI 會失敗；要用 CI 請改成 GitHub 網址',
        'framework.direct_refs': '  ⚠️ 這些地方直接指向 .agents/bin 或 .agents/lib，切換後會找不到；請改用 `agentctl framework path` 取得框架位置：',
        'framework.local_changes': '❌ 這些框架檔案和安裝紀錄不同（本機修改或專案自己加的），切換會遺失，已停止：{files}',
        'framework.confirm_external': '\n確認後執行：agentctl framework mode external{source} --yes',
        'framework.fetch_failed': '❌ 取不到框架 v{version}：{error}；專案沒有任何改變。',
        'framework.external_done': '✅ 已切到 external（框架 v{version} 在 {path}）。請 `agentctl commit` 提交這次改動。',
        'framework.to_vendored': '🔀 external → vendored：把 {bin}、{lib} 複製回專案的 .agents/',
        'framework.confirm_vendored': '\n確認後執行：agentctl framework mode vendored --yes',
        'framework.vendored_done': '✅ 已切回 vendored。請 `agentctl commit` 提交這次改動。',
        'framework.template_refuses': '❌ 母版就是框架的來源，不能切換模式。',
        'framework.already': 'ℹ️ 已經是 {mode}。',
        'release.will_run': '🚀 將執行：{command}',
        'release.push_preview': '（預覽）使用者同意後執行：python3 scripts/agentctl.py release push --yes',
        'release.push_failed': '❌ 推送失敗，遠端沒有任何變更（--atomic）',
        'release.ci_pending': '⚠️ {tag} 已推送；CI 狀態{state}，不是失敗。稍後執行 `python3 scripts/agentctl.py ci --wait` 確認。',
        'release.ci_failed': '❌ CI 沒有通過。{hint}',
        'release.pushed_ok': '✅ {tag} 已推送且 CI 通過；要建立 GitHub Release：python3 scripts/agentctl.py release {tag}',
        'release.ship_plan': '🚢 release ship 會依序執行（任何一步失敗就停）：\n{steps}',
        'release.ship_preview': '（預覽）使用者同意推送與發布後執行：python3 scripts/agentctl.py release ship --yes',
        'release.no_tag': '❌ 沒有版本標籤：先執行 agentctl finish --tag',
        'release.no_section': '❌ CHANGELOG.md 沒有 ## [{version}] 段落',
        'release.notes': '📝 {tag} 的發布說明：\n\n{notes}\n',
        'release.publish_preview': '（預覽）使用者同意後執行：agentctl release {tag} --yes',
        'release.need_gh': '❌ 需要 GitHub CLI：brew install gh，再 gh auth login',
        'release.tag_not_pushed': '❌ 遠端還沒有 {tag}：使用者同意推送後先 git push origin {tag}',
        'release.not_latest': 'ℹ️ {tag} 不是最高版本，不會標成 Latest',
        'task.not_found': '❌ 找不到任務 `{task}`',
        'task.device_checklist': '📋 已建立實機驗收清單 ({path})',
        'task.created': '✅ 已建立任務卡 `{task}` ({path}){scope}',
        'task.scope_suffix': '，工作規模 {scope}',
        'task.scope_changed': '✅ {task} 工作規模：{old} → {scope}{reason}',
        'task.scope_unset': '未標',
        'task.reason_suffix': '（理由：{reason}）',
        'task.checklist': '📋 已產生驗收清單：{path}',
        'task.claim_blocked': '❌ `{task}` 目前狀態為 `{status}` (Agent: {owner})；確認要接手請加 --force',
        'task.claimed': '✅ `{task}` 已由 Agent `{agent}` 認領',
        'task.handed_off': '🤝 已登錄 `{task}` 交接 [handed_off] (`{source}` ➔ `{target}`)',
        'task.done': '✅ 已完成 `{task}` (Agent: `{agent}`)',
        'task.need_reason': '❌ 請用 --reason 寫明原因',
        'task.none': 'ℹ️ 目前沒有任務卡（可用 `python3 scripts/agentctl.py task create "標題"` 建立）。',
        'task.card_not_found': '❌ 找不到任務卡 {task}',
        'task.recorded': '✅ 已記錄到 {task}',
        'release.ci_running': '還在執行',
        'release.ci_unreadable': '讀不到',
    },
    "en": {
        "agentctl.script_missing": "❌ {script} not found (this project may not have that skill / script installed)",
        "agentctl.unknown_command": "❌ Unknown sub-command: {command}",
        "check.summary_ok": "✅ All passed ({count} checks)",
        "check.summary_failed": "❌ {failed} failed ({count} checks)",
        "commit.done": "✅ Local git commit done: [{sha}] {summary}",
        "commit.blocked": "❌ Not committed: {problems}.",
        "commit.refreshed": "🔄 Generated files were refreshed and committed too: {files}",
        "commit.push_reminder": "\n💡 [GITHUB PUSH REMINDER] {count} local commits are not pushed (threshold: {threshold}); ask the user before `git push`.",
        'status.no_board': '(no handoff board yet: .agents/handoff/LATEST.md)',
        'status.last_handoff': '\n### 🕘 Last handoff (goal, next step)\n',
        'status.recent_sessions': '\n### 🗂️ Recent session summaries (this computer)',
        'status.latest_next': '\nNext step in the latest summary:\n{steps}',
        'status.no_sessions': '- (none on this computer; see the handoff board above for other computers)',
        'status.git_line': '\n### 🌿 Git: branch `{branch}`, latest `{head}`, {changed} uncommitted files',
        'status.brief_git': 'Branch `{branch}` (latest `{head}`), {changed} uncommitted files',
        'status.brief_tasks': '{count} tasks in progress or waiting',
        'status.brief_tasks_colon': ':',
        'status.waiting_user': 'Waiting for your acceptance: {count}',
        'status.next_step': 'Last next step: {step}',
        'status.more': 'Full status: agentctl status; phrase lookup: agentctl help',
        'status.claim_hint': '\n👉 Take over: agentctl task claim TASK-NNN --agent <name>; new work: agentctl task create "title" --agent <name>',
        'pause.not_committed': '⏸️ The unfinished code does not pass the checks yet, so nothing was committed; the changes and the board note stay in the working tree. When you are back, `agentctl status` lists the uncommitted files; commit once they are complete.',
        'closeout.no_graphify': 'ℹ️ graphify CLI is not installed; skipping the knowledge graph update (run uv tool install graphifyy).',
        'closeout.graphify_failed': '⚠️ Graphify update failed (closeout continues): {error}',
        'closeout.graphify_ok': '   ✅ Graphify knowledge graph updated (graphify-out/)',
        'closeout.graphify_code': '⚠️ Graphify update returned {code} (closeout continues): {tail}',
        'closeout.docs_updated': '   This session changed {code} non-document files and updated {docs} documents:',
        'closeout.docs_untouched': '   These documents were not changed this session; confirm they are still correct (update them before closing out if not):',
        'closeout.issue_missing': '⚠️ [docs guard] This closeout names a root cause (--issues), but docs/known-issues/ got no new or updated record!',
        'closeout.issue_hint': '      Run: python3 scripts/agentctl.py issue new <slug> --symptom "..." --test "..."',
        'closeout.adr_missing': '⚠️ [docs guard] This session made an architecture change or key decision, but docs/adr/ got no new or updated ADR!',
        'closeout.adr_hint': '      Run: python3 scripts/agentctl.py adr new <slug> --title "..."',
        'closeout.changelog_missing': '⚠️ [docs guard] This session changed code but wrote no CHANGELOG fragment (changelog.d/)!',
        'closeout.changelog_hint': '   ⚠️ [docs guard] This session changed code but has no new CHANGELOG fragment (use `agentctl commit`, which writes changelog.d/).',
        'closeout.no_upstream': '⚠️ This branch has no upstream, so nothing was pushed. Ask the user which GitHub repo to push to, then run `ALLOW_PUSH=1 git push -u origin <branch>`.',
        'closeout.up_to_date': '✅ No unpushed commits ({upstream} is up to date).',
        'closeout.push_failed': '❌ Push to {upstream} failed (the commits stay local):\n{output}',
        'closeout.pushed': '🚀 Pushed {count} commits to {upstream}:',
        'closeout.foreign_files': "❌ The working tree has files of another agent's in-progress task; closeout stopped so neither overwrites the other:",
        'closeout.foreign_hint': '💡 Use `--paths <your files...>` to close out only your changes, or add `--force-all` once you have taken the task over.',
        'closeout.habits': '\n   🧭 Working habits:',
        'closeout.habit_ask': '   ❓ For the user to decide: {text} ({reason})',
        'closeout.docs_must_fix': '❌ Document links have must-fix items; closeout stopped: fix the problems listed above first (agentctl docs check).',
        'closeout.step1': '\n[1/7] 🧪 Running tests and Code Review Guard...',
        'closeout.tests_failed': '❌ Tests failed; closeout stopped. Fix the failing tests first.',
        'closeout.guard_failed': '❌ Code Review Guard found CRITICAL violations; closeout stopped.',
        'closeout.step2': '\n[2/7] 🌳 Updating entry files, the directory tree and the knowledge graph...',
        'closeout.step3': '\n[3/7] 📚 Checking Markdown documents...',
        'closeout.strict_docs': '❌ --strict-docs is on and the document check failed; closeout stopped.',
        'closeout.step4': '\n[4/7] 📝 Writing the local conversation record (transcript + summary, not in git)...',
        'closeout.fill_todo': '   (fill in the TODOs in the summary)',
        'closeout.history_path': '   → {path} (in git, so whoever takes over can read it)',
        'closeout.step5': '\n[5/7] 🤝 Updating the handoff board .agents/handoff/LATEST.md...',
        'closeout.step6': '\n[6/7] 🔒 Local commit...',
        'closeout.commit_failed': '❌ Commit failed; nothing was pushed.',
        'closeout.no_push': '\n[7/7] ⏸️ --no-push: the commit stays local and was not pushed.',
        'closeout.step7': '\n[7/7] 🚀 Pushing to GitHub...',
        'commit.issue_hint': '   Record it: agentctl issue new <slug> --title "…" --symptom … --cause … --fix … --test …, then add ISSUE-NNN to the message (or commit it along)',
        'commit.no_issue_hint': '   Really not needed (typo, wording, tests only): add --no-issue "reason" (kept in the commit\'s No-Issue: field)',
        'commit.adr_hint': '   Record it: agentctl adr new <slug> --title "…", then add ADR-NNN to the message; or add --no-adr "reason" (for example a security patch upgrade)',
        'commit.foreign_files': "❌ These uncommitted files belong to another agent's in-progress task; nothing was committed (so half-done work of others is not committed):",
        'commit.foreign_hint': '💡 Commit only your files: agentctl commit --paths <files…> (or --task TASK-NNN); add --force-all only once you have taken the task over.',
        'commit.secret_block': '🚨 [SECURITY BLOCK] Something that looks like a secret key was found; the commit was stopped:\n  - {hits}',
        'commit.failed_restored': '❌ The commit did not complete; the files this tool changed were restored.\n{output}',
        'commit.english': '⚠️ Write commit messages in English (for example `feat(services): add pricing module`); documents may be in another language.',
        'commit.pushed': '🚀 Pushed to the remote repository (git push).',
        'commit.closeout_title': '🏁 Session Closeout Report',
        'commit.closeout_version': '📌 Version        : v{version}',
        'commit.closeout_remote': '🌐 Remote         : {remote}',
        'commit.closeout_no_remote': '🌐 Remote         : not set (git remote add origin <URL>)',
        'commit.closeout_unpushed': '📦 Unpushed      : {count} commits',
        'commit.closeout_no_upstream': ' (no upstream branch yet)',
        'commit.closeout_ask_push': '💡 [AI AGENT ACTION] Ask the user: {count} commits are not pushed yet; push them to GitHub?',
        'commit.nothing': 'ℹ️ No uncommitted changes in the given scope.',
        'commit.no_upstream': '⚠️ This branch has no upstream, so it cannot be pushed.',
        'commit.push_existing': '📦 Pushing {count} existing local commits.',
        'commit.up_to_date': '✅ The remote branch is up to date; nothing to push.',
        'commit.plan_agent': '🤖 Agent       : {agent}',
        'commit.plan_version': '📦 Version     : v{version} (CHANGELOG: changelog.d fragment)',
        'commit.plan_version_skip': '📦 Version     : v{version} (CHANGELOG: skipped)',
        'commit.plan_title': '📝 Commit title: {summary}',
        'commit.plan_files': '📂 Files       : {count}',
        'scale.relaxed': '  From error to suggestion: {files}',
        'scale.unmaintained': '  No longer maintained by the tools (marked as outdated): {files}',
        'scale.kept_protections': '\n🛡️ Protections that stay on because of facts:',
        'scale.no_delete': '📁 No file is deleted; the CI workflow runs as before.',
        'scale.active_tasks': '📋 Task cards in progress (accepted at the scale they were created with):',
        'scale.task_line': '  - {id} {title} (created at {scale} scale)',
        'scale.added': '✅ Added: {files}; new ROADMAP items: {items}',
        'scale.current': '📐 Project scale: {scale} (choices: {choices})',
        'scale.higher_only': '  💡 Needed only at a higher scale: {files}',
        'scale.protections': '🛡️ Protections on because of facts: {names}',
        'scale.already': 'ℹ️ The project scale is already {scale} and every required file exists.',
        'scale.reason_required': '❌ A downgrade needs a reason: agentctl scale set {target} --reason "<reason>" (R0.6)',
        'scale.add_templates': '  Add templates (existing files are not overwritten): {files}',
        'scale.architecture_sections': '  When missing, add the OWASP Top 10 and Twelve-Factor sections to ARCHITECTURE.md (added, never changed)',
        'scale.roadmap_core': '  New ROADMAP items (core): {items}',
        'scale.existing_docs': '  Gaps in existing documents are only suggestions; documents added or changed after the upgrade must be fixed.',
        'scale.maintained_again': '  Maintained by the tools again (outdated marks removed; recheck the suggestions made while downgraded): {files}',
        'scale.confirm': '\nAfter confirming, run: {command}',
        'scale.changed': '✅ The project scale is now {target}.',
        'scale.check_ok': "✅ Project scale {scale}: every required file exists and the task cards' work scopes match",
        'common.none': '(none)',
        'framework.exec_usage': '❌ Usage: agentctl framework exec <script name> [args…]',
        'framework.no_script': '❌ The framework has no {name} (looked in {bin} and {lib})',
        'framework.no_source': '❌ No source: add --source <template repo URL or path>',
        'framework.to_external': '🔀 vendored → external: framework v{version}, source {source}',
        'framework.to_external_detail': '  Removes .agents/bin and .agents/lib from git; scripts/agentctl.py then uses ~/.cache/agentctl/<version>/',
        'framework.local_source': '  ⚠️ source is a local path: CI (GitHub Actions) cannot read it and will fail; use a GitHub URL for CI',
        'framework.direct_refs': '  ⚠️ These lines point straight at .agents/bin or .agents/lib and will break after the switch; use `agentctl framework path` instead:',
        'framework.local_changes': "❌ These framework files differ from the install record (local edits or the project's own) and would be lost; stopped: {files}",
        'framework.confirm_external': '\nTo apply: agentctl framework mode external{source} --yes',
        'framework.fetch_failed': '❌ Cannot get framework v{version}: {error}; the project was not changed.',
        'framework.external_done': '✅ Switched to external (framework v{version} at {path}). Run `agentctl commit` to commit the change.',
        'framework.to_vendored': "🔀 external → vendored: copy {bin} and {lib} back into the project's .agents/",
        'framework.confirm_vendored': '\nTo apply: agentctl framework mode vendored --yes',
        'framework.vendored_done': '✅ Switched back to vendored. Run `agentctl commit` to commit the change.',
        'framework.template_refuses': "❌ The template is the framework's source; it cannot switch modes.",
        'framework.already': 'ℹ️ Already {mode}.',
        'release.will_run': '🚀 Will run: {command}',
        'release.push_preview': '(preview) After the user agrees, run: python3 scripts/agentctl.py release push --yes',
        'release.push_failed': '❌ Push failed; nothing changed on the remote (--atomic)',
        'release.ci_pending': '⚠️ {tag} is pushed; CI is {state}, which is not a failure. Check later with `python3 scripts/agentctl.py ci --wait`.',
        'release.ci_failed': '❌ CI did not pass. {hint}',
        'release.pushed_ok': '✅ {tag} is pushed and CI passed; to create the GitHub Release: python3 scripts/agentctl.py release {tag}',
        'release.ship_plan': '🚢 release ship runs these in order (stops at the first failure):\n{steps}',
        'release.ship_preview': '(preview) After the user agrees to push and publish, run: python3 scripts/agentctl.py release ship --yes',
        'release.no_tag': '❌ No version tag: run agentctl finish --tag first',
        'release.no_section': '❌ CHANGELOG.md has no ## [{version}] section',
        'release.notes': '📝 Release notes for {tag}:\n\n{notes}\n',
        'release.publish_preview': '(preview) After the user agrees, run: agentctl release {tag} --yes',
        'release.need_gh': '❌ Needs the GitHub CLI: brew install gh, then gh auth login',
        'release.tag_not_pushed': '❌ The remote has no {tag} yet: after the user agrees, run git push origin {tag} first',
        'release.not_latest': 'ℹ️ {tag} is not the highest version, so it is not marked Latest',
        'task.not_found': '❌ Task `{task}` not found',
        'task.device_checklist': '📋 Created the on-device acceptance checklist ({path})',
        'task.created': '✅ Created task card `{task}` ({path}){scope}',
        'task.scope_suffix': ', scope {scope}',
        'task.scope_changed': '✅ {task} scope: {old} → {scope}{reason}',
        'task.scope_unset': 'not set',
        'task.reason_suffix': ' (reason: {reason})',
        'task.checklist': '📋 Created the acceptance checklist: {path}',
        'task.claim_blocked': '❌ `{task}` is `{status}` (agent: {owner}); add --force to take it over',
        'task.claimed': '✅ `{task}` claimed by agent `{agent}`',
        'task.handed_off': '🤝 Recorded the handoff of `{task}` [handed_off] (`{source}` ➔ `{target}`)',
        'task.done': '✅ Finished `{task}` (agent: `{agent}`)',
        'task.need_reason': '❌ Give the reason with --reason',
        'task.none': 'ℹ️ No task cards yet (create one with `python3 scripts/agentctl.py task create "title"`).',
        'task.card_not_found': '❌ Task card {task} not found',
        'task.recorded': '✅ Recorded in {task}',
        'release.ci_running': 'still running',
        'release.ci_unreadable': 'unreadable',
    },
}


def _project_root(start: Path) -> Path | None:
    """Find the project root (the folder with `.agents/project.toml`) at or above `start`.

    Args:
        start: Folder to start from.

    Returns:
        The project root, or None outside a project.
    """
    for folder in (start, *start.parents):
        if (folder / ".agents" / "project.toml").is_file():
            return folder
    return None


@functools.lru_cache(maxsize=8)
def language(root: Path | None = None) -> str:
    """The message language: `AGENTCTL_LANG`, else `[project] language`, else zh-TW.

    Args:
        root: Project root; None finds it from the current folder.

    Returns:
        `zh-TW` or `en` (anything else counts as zh-TW).
    """
    chosen = os.environ.get("AGENTCTL_LANG", "")
    project = root or _project_root(Path.cwd())
    if not chosen and project is not None:
        import project_config  # noqa: E402  (same .agents/lib folder)

        chosen = str(project_config.load_config(project).get("project", {}).get("language", ""))
    return chosen if chosen in LANGUAGES else DEFAULT


def t(key: str, root: Path | None = None, **values: object) -> str:
    """Look up a message in the current language and fill in its `{fields}`.

    Args:
        key: Message key such as `check.summary_ok`.
        root: Project root deciding the language (None: from the current folder).
        **values: Values for the message's `{fields}`.

    Returns:
        The message; Chinese when the language lacks it; the key itself when no language has it.
    """
    text = CATALOG.get(language(root), {}).get(key) or CATALOG[DEFAULT].get(key)
    if text is None:
        logger.warning("message key missing key=%s", key)
        return key
    return text.format(**values)
