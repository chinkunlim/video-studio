#!/usr/bin/env python3
"""Document linkage check: links, back-links, orphans, numbering and status (SPEC-003 R4.4, S11, S12).

Purpose:
    Records only help when they point at each other. This checks the project's documents:
      - broken references: `ADR-NNN` / `ISSUE-NNN` / `SPEC-NNN` that do not exist, and relative
        Markdown links to missing files (always "must fix", S11);
      - missing back-links: ADR-7 names ISSUE-3 but ISSUE-3 never names ADR-7 (S12) —
        a suggestion at `module` scale, "must fix" at `system`;
      - orphans: a record not listed in its index (DECISIONS.md / KNOWN_ISSUES.md / SPECS.md);
      - numbering conflicts: two files with the same number in one folder (always "must fix");
      - status contradictions: an index status that differs from the record, `Superseded by`
        a record that does not exist, a resolved issue without a regression test.
    References inside inline code (`ISSUE-099`) are examples, not links, and are ignored.
    Findings on documents recorded in the scale baseline and unchanged since are only
    suggestions (R0.5). At `feature` scale back-links and orphans are not checked.
    `agentctl closeout` refuses to run while anything is "must fix".

Usage:
    python3 scripts/agentctl.py docs check
    python3 scripts/agentctl.py docs check --json
"""
from __future__ import annotations

import argparse
import json
import logging
import os
import re
import sys
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any
from urllib.parse import unquote

FW = Path(__file__).resolve().parents[1]  # the framework's .agents folder: the project's own, or a shared copy (SPEC-009)
ROOT = FW.parent if (FW / "project.toml").is_file() else Path(os.environ.get("AGENTCTL_PROJECT_ROOT") or FW.parent).resolve()  # SPEC-009 R1.1
sys.path.insert(0, str(FW / "lib"))
from messages import t  # noqa: E402

import records_audit  # noqa: E402
import scale as sc  # noqa: E402
from project_config import load_config  # noqa: E402

logger = logging.getLogger(__name__)
KINDS = {"ADR": ("docs/adr", "DECISIONS.md"), "ISSUE": ("docs/known-issues", "KNOWN_ISSUES.md"), "SPEC": ("docs/specs", "SPECS.md")}
REF_RE = re.compile(r"\b(ADR|ISSUE|SPEC)-(\d{3})\b")
LINK_RE = re.compile(r"\[[^\]]*\]\(([^)\s]+)\)")
CODE_RE = re.compile(r"```.*?```|`[^`\n]*`", re.S)
STATUS_RE = re.compile(r"\*\*狀態\*\*[：:]\s*([^<\n]+)")
EXTRA_DOCS = ("docs/ROADMAP.md", "docs/architecture/ARCHITECTURE.md", "docs/architecture/GLOSSARY.md")


@dataclass
class Finding:
    """One problem found in the documents.

    Attributes:
        level: `must` (must fix) or `suggest` (suggested).
        kind: Short category, e.g. `斷鏈`, `缺反向連結`.
        path: Repo-relative document.
        message: What is wrong and how to fix it.
        source: For a missing back-link, the document that makes the reference ("" otherwise).
    """

    level: str
    kind: str
    path: str
    message: str
    source: str = ""


def records(root: Path) -> dict[str, list[Path]]:
    """Numbered records by id (a list, so duplicates show up).

    Args:
        root: Project root.

    Returns:
        `ADR-007` -> files with that number.
    """
    found: dict[str, list[Path]] = {}
    for kind, (folder, _index) in KINDS.items():
        for path in sorted((root / folder).glob("[0-9][0-9][0-9]-*.md")):
            found.setdefault(f"{kind}-{path.name[:3]}", []).append(path)
    return found


def prose(text: str) -> str:
    """Text without code spans and blocks (examples there are not references).

    Args:
        text: Markdown.

    Returns:
        Markdown with code replaced by spaces.
    """
    return CODE_RE.sub(" ", text)


def scanned_docs(root: Path) -> list[Path]:
    """Documents whose references are checked.

    Args:
        root: Project root.

    Returns:
        Records, their indexes, ROADMAP, architecture docs and plans.
    """
    docs = [p for paths in records(root).values() for p in paths]
    docs += [root / folder / index for folder, index in KINDS.values()]
    docs += [root / rel for rel in EXTRA_DOCS]
    docs += sorted((root / "docs" / "plans").glob("*.md")) if (root / "docs" / "plans").is_dir() else []
    return [p for p in docs if p.is_file() and not p.name.startswith("_")]


def link_findings(root: Path, path: Path, text: str, known: dict[str, list[Path]]) -> list[Finding]:
    """Broken id references and broken relative links in one document.

    Args:
        root: Project root.
        path: Document.
        text: Its prose (code removed).
        known: Output of `records()`.

    Returns:
        `must` findings.
    """
    rel = path.relative_to(root).as_posix()
    out = []
    for ref in sorted({f"{k}-{n}" for k, n in REF_RE.findall(text)} - set(known)):
        out.append(Finding("must", "斷鏈", rel, f"引用了不存在的 {ref}：建立它或改正編號"))
    for target in LINK_RE.findall(text):
        if re.match(r"^(https?:|mailto:|#)", target):
            continue
        local = unquote(target.split("#", 1)[0])
        if not local:
            continue
        if local.startswith("file://") or Path(local).is_absolute():  # exists only on the computer that wrote it (ISSUE-037)
            out.append(Finding("must", "斷鏈", rel, f"連結用了本機的絕對路徑，別的電腦與 CI 讀不到：{target}；改成相對路徑"))
            continue
        dest = path.parent / local
        if not dest.exists():
            out.append(Finding("must", "斷鏈", rel, f"連結的檔案不存在：{target}"))
    return out


def backlink_findings(root: Path, known: dict[str, list[Path]], level: str) -> list[Finding]:
    """Records that are referenced by another record but do not refer back.

    Args:
        root: Project root.
        known: Output of `records()`.
        level: Severity to use (`must` at system scale, `suggest` at module).

    Returns:
        Findings, one per missing back-link.
    """
    refs = {rid: {f"{k}-{n}" for k, n in REF_RE.findall(prose(paths[0].read_text(encoding="utf-8")))} - {rid}
            for rid, paths in known.items()}
    out = []
    for source, targets in sorted(refs.items()):
        for target in sorted(targets):
            if target in refs and source not in refs[target]:
                rel = known[target][0].relative_to(root).as_posix()
                src = known[source][0].relative_to(root).as_posix()
                out.append(Finding(level, "缺反向連結", rel, f"{source} 提到 {target}，但 {target} 沒有提到 {source}：在 {target} 加上連結", src))
    return out


def index_findings(root: Path, known: dict[str, list[Path]], level: str) -> list[Finding]:
    """Orphans and index rows whose status differs from the record.

    Args:
        root: Project root.
        known: Output of `records()`.
        level: Severity for orphans (`must` at system scale, `suggest` at module).

    Returns:
        Findings.
    """
    out = []
    for kind, (folder, index_name) in KINDS.items():
        index = root / folder / index_name
        rows = index.read_text(encoding="utf-8").splitlines() if index.is_file() else []
        for rid, paths in sorted(known.items()):
            if not rid.startswith(kind + "-"):
                continue
            rel = paths[0].relative_to(root).as_posix()
            row = next((r for r in rows if paths[0].name in r or f"{rid}]" in r or f"| {rid} " in r), "")
            if not row:
                out.append(Finding(level, "孤兒文件", rel, f"{rid} 沒有列在 {folder}/{index_name}：補一列索引"))
                continue
            status = STATUS_RE.search(paths[0].read_text(encoding="utf-8"))
            word = status.group(1).strip().split()[0] if status else ""
            if word and word not in row:
                out.append(Finding("suggest", "狀態不一致", rel, f"{rid} 的狀態是「{status.group(1).strip() if status else ''}」，索引寫的不同：更新索引"))
    return out


def record_findings(root: Path, known: dict[str, list[Path]]) -> list[Finding]:
    """Numbering conflicts and contradictions inside records.

    Args:
        root: Project root.
        known: Output of `records()`.

    Returns:
        `must` findings.
    """
    out = []
    for rid, paths in sorted(known.items()):
        rel = paths[0].relative_to(root).as_posix()
        if len(paths) > 1:
            out.append(Finding("must", "編號衝突", rel, f"{rid} 有 {len(paths)} 個檔案：{', '.join(p.name for p in paths)}；改號其中一個"))
        text = paths[0].read_text(encoding="utf-8")
        superseded = re.search(r"Superseded by (ADR-\d{3})", STATUS_RE.search(text).group(1) if STATUS_RE.search(text) else "")
        if superseded and superseded.group(1) not in known:
            out.append(Finding("must", "狀態矛盾", rel, f"標為被 {superseded.group(1)} 取代，但它不存在"))
        status_line = STATUS_RE.search(text)  # the status line only: the template's hint text also says 已根治 (ISSUE-026)
        if rid.startswith("ISSUE-") and status_line and "已根治" in status_line.group(1):
            section = records_audit.regression_section(text)
            problem = "「防回歸」還是 TODO" if "TODO" in section else records_audit.regression_problem(root, text)
            if problem:  # the named test must exist, not just be written down (records_audit)
                out.append(Finding("must", "狀態矛盾", rel, f"標「已根治」但{problem}：補上真的存在的測試，或改回「已規避」"))
    for issue in records_audit.issue_index_problems(root):  # an index row that says nothing about the code
        out.append(Finding("suggest", "未填寫", "docs/known-issues/KNOWN_ISSUES.md", f"{issue} 的「相關程式」還是 TODO：寫上根因所在的檔案"))
    for rid in records_audit.untitled_rows(root):  # ISSUE-061: `adr new` / `issue new` without --title
        out.append(Finding("suggest", "未填寫", "docs/adr/DECISIONS.md" if rid.startswith("ADR") else
                           "docs/known-issues/KNOWN_ISSUES.md", f"{rid} 的標題還是「未命名紀錄」：寫上標題"))
    for adr, pattern in records_audit.adr_code_problems(root):  # 相關程式 must point at real files
        if pattern in ("TODO", "（空白）", "（沒有路徑）"):  # a new ADR may not have code yet: a reminder, not a failure
            out.append(Finding("suggest", "未填寫", "docs/adr/DECISIONS.md", f"{adr} 的「相關程式」還沒填：寫上這個決策影響的檔案"))
        else:
            out.append(Finding("must", "斷鏈", "docs/adr/DECISIONS.md", f"{adr} 的「相關程式」寫了 `{pattern}`，但找不到這個檔案：改成實際的路徑"))
    return out


def run(root: Path) -> list[Finding]:
    """Every finding for the project, with baseline documents downgraded to suggestions.

    Args:
        root: Project root.

    Returns:
        Findings, "must fix" first.
    """
    scale = sc.project_scale(load_config(root))
    known = records(root)
    findings = record_findings(root, known)
    for path in scanned_docs(root):
        findings += link_findings(root, path, prose(path.read_text(encoding="utf-8")), known)
    if scale != "feature":
        level = "must" if scale == "system" else "suggest"
        findings += backlink_findings(root, known, level) + index_findings(root, known, level)
    for f in findings:
        old = sc.is_pre_baseline(root, f.path) and (not f.source or sc.is_pre_baseline(root, f.source))
        if f.level == "must" and f.kind != "編號衝突" and old:
            f.level, f.message = "suggest", f.message + "（基準前的文件）"
    logger.info("docs check: %d findings", len(findings))
    return sorted(findings, key=lambda f: (f.level != "must", f.path, f.kind))


RELATED_HEADING = "## 相關文件"


def fix_backlinks(root: Path) -> list[str]:
    """Add every missing back-link (SPEC-007 R2.6, RULE-DOCS-010).

    For each record that another record mentions without being mentioned back, one line
    `- [SOURCE](relative link)` is added under a `## 相關文件` section at the end of the target
    (created when missing). Running it again adds nothing.

    Args:
        root: Project root.

    Returns:
        Repo-relative paths of the files that were changed.
    """
    known = records(root)
    changed: list[str] = []
    for finding in backlink_findings(root, known, "must"):
        target = root / finding.path
        source = root / finding.source
        source_id = next(rid for rid, paths in known.items() if paths[0] == source)
        text = target.read_text(encoding="utf-8")
        if source_id in prose(text):
            continue
        link = Path(os.path.relpath(source, target.parent)).as_posix()
        line = f"- [{source_id}]({link})"
        if RELATED_HEADING in text:
            text = text.rstrip("\n") + f"\n{line}\n"
        else:
            text = text.rstrip("\n") + f"\n\n{RELATED_HEADING}\n\n{line}\n"
        target.write_text(text, encoding="utf-8")
        if finding.path not in changed:
            changed.append(finding.path)
    logger.info("docs fix: %d files", len(changed))
    return changed


def main(argv: list[str] | None = None) -> int:
    """Command-line entry point.

    Args:
        argv: Arguments; defaults to `sys.argv[1:]`.

    Returns:
        1 when something must be fixed, else 0.
    """
    parser = argparse.ArgumentParser(description="文件聯動檢查（斷鏈、反向連結、孤兒文件、編號、狀態）")
    parser.add_argument("--json", action="store_true", help="輸出 JSON")
    parser.add_argument("--fix", action="store_true", help="補上缺少的反向連結後再檢查（agentctl docs fix）")
    args = parser.parse_args(argv)
    if args.fix:
        fixed = fix_backlinks(ROOT)
        if fixed:
            print(t('docs_check.backlinks', ROOT, files=', '.join(fixed)))
    findings = run(ROOT)
    must = [f for f in findings if f.level == "must"]
    if args.json:
        payload: dict[str, Any] = {"passed": not must, "findings": [asdict(f) for f in findings]}
        print(json.dumps(payload, ensure_ascii=False, indent=2))
        return 1 if must else 0
    for f in findings:
        print(t('docs_check.finding', ROOT, level=t('docs_check.must', ROOT) if f.level == 'must' else t('docs_check.suggest', ROOT), kind=f.kind, path=f.path, message=f.message))
    print(t('docs_check.summary', ROOT, mark='✅' if not must else '❌', must_count=len(must), suggest_count=len(findings) - len(must)))
    return 1 if must else 0


if __name__ == "__main__":
    raise SystemExit(main())
