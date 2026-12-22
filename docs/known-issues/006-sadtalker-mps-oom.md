# ISSUE-006：SadTalker fails with MPS out of memory on long audio (>2 min)

- **狀態**：🟢 已根治 (Resolved)
- **發現日期**：2026-11-24
- **Agent**：`Antigravity`
- **任務**：`-`

## 1. 現象

Running SadTalker inference.py on 152s narration audio fails with MPS backend out of memory (17.08 GiB allocated, max 20.13 GiB).

- **錯誤訊息**：TODO（貼上完整訊息或 log 片段）
- **重現步驟**：TODO
- **影響範圍**：TODO

## 2. 根本原因

make_animation.py line 138 accumulates all rendered frames in GPU memory and calls torch.stack(predictions, dim=1) at the end.

## 3. 修正或規避方式

Chunk long audio into ~20-30s segments before running SadTalker, then concatenate the resulting clips with ffmpeg.（相關程式碼註解加 `Refs: ISSUE-006`）

## 4. 防回歸

Split narration into <=30s segments inside render_sadtalker_avatar when duration exceeds 30s.
