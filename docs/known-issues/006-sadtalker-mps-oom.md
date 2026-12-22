# ISSUE-006：SadTalker fails with MPS out of memory on long audio (>2 min)

- **狀態**：🟢 已根治 (Resolved)
- **發現日期**：2026-11-24
- **Agent**：`Antigravity`
- **任務**：`-`

## 1. 現象

Running SadTalker inference.py on 152s narration audio fails with MPS backend out of memory (17.08 GiB allocated, max 20.13 GiB).

- **錯誤訊息**：`RuntimeError: MPS backend out of memory (MPS allocated: 17.08 GiB, other allocations: 460.03 MiB, max allowed: 20.13 GiB). Tried to allocate 2.79 GiB on private pool.`
- **重現步驟**：在 Apple Silicon MPS 上直接對 > 2 分鐘的完整旁白音檔（如 `descartes-cogito` 的 152s 旁白）執行 `SadTalker/inference.py`。
- **影響範圍**：所有超過約 1 分鐘的 SadTalker 對嘴合成任務。

## 2. 根本原因

make_animation.py line 138 accumulates all rendered frames in GPU memory and calls torch.stack(predictions, dim=1) at the end.

## 3. 修正或規避方式

Chunk long audio into ~20-30s segments before running SadTalker, then concatenate the resulting clips with ffmpeg.（相關程式碼註解加 `Refs: ISSUE-006`）

## 4. 防回歸

Split narration into <=30s segments inside render_sadtalker_avatar when duration exceeds 30s.
