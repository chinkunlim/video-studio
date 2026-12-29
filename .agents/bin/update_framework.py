#!/usr/bin/env python3
"""Update an existing project's framework files from the template, safely.

Purpose:
    The template (`01 project_template`) keeps improving; existing projects should get
    those improvements without losing their own edits. `.agents/framework.lock` stores
    the SHA-256 of every framework file as it was installed, so each file is classified:
      - unchanged in the project      -> overwritten with the new template version
      - modified by the project, or not
        recorded in the lock (old projects) -> NOT overwritten; the template version is saved
                                         next to it as `<file>.template` for manual merging
      - new in the template           -> added
      - removed from the template     -> deleted when unchanged since install, moved to
                                         `.agents/retired/<path>` when the project edited it (ADR-013)
    Skills follow `[skills] enabled` in `.agents/project.toml` (core skills are always kept).
    A project without `[project] scale` gets `scale = "system"` and a baseline: files and
    documents it was already missing are only suggestions afterwards (SPEC-003 R0.1, S2).
    Project-owned files (`.agents/project.toml`, `AGENTS.md`, `README.md`, `src/`, `docs/`
    except `docs/standards/`, tests) are never touched, with one exception: an `AGENTS.md` still in
    the v3.6 format (no RULE-CORE ids) is archived to `.agents/retired/` and rewritten in the new
    format (SPEC-013 R2).

Usage:
    python3 scripts/agentctl.py update --from "/path/to/01 project_template" --dry-run
    python3 scripts/agentctl.py update --from "/path/to/01 project_template"
    # From the template, for a project whose own copy of this script is older (v3.1 and before):
    python3 .agents/bin/update_framework.py --from . --project "/path/to/project"
"""
from __future__ import annotations

import argparse
import json
import logging
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
from typing import Any

logger = logging.getLogger(__name__)
FW = Path(__file__).resolve().parents[1]  # the framework's .agents folder: the project's own, or a shared copy (SPEC-009)
ROOT = FW.parent if (FW / "project.toml").is_file() else Path(os.environ.get("AGENTCTL_PROJECT_ROOT") or FW.parent).resolve()  # SPEC-009; `--project` overrides
sys.path.insert(0, str(FW / "lib"))
# The template's own layout matches a project's; these files exist only in the template.
TEMPLATE_MARKERS = (Path("scripts") / "init_project.py", Path(".agents") / "lib" / "framework_install.py")

from messages import t  # noqa: E402
import action_pins  # noqa: E402  (refresh GitHub action pins in workflows, TASK-030)
from project_config import load_config  # noqa: E402


def load_template_modules(template_dir: Path):
    """Import the template's installer module and framework version.

    Args:
        template_dir: Root of the template folder.

    Returns:
        Tuple of the `framework_install` module and the template's framework version.
    """
    sys.path.insert(0, str(template_dir / ".agents" / "lib"))
    import importlib

    for name in ("framework_install", "project_config"):
        sys.modules.pop(name, None)
    installer = importlib.import_module("framework_install")
    template_config = importlib.import_module("project_config")
    version = template_config.FRAMEWORK_VERSION
    sys.path.pop(0)
    for name in ("framework_install", "project_config"):
        sys.modules.pop(name, None)
    return installer, version


def classify(mapping: dict[str, Path], lock_files: dict[str, str], sha256_of) -> dict[str, list[str]]:
    """Decide what to do with every framework file.

    Args:
        mapping: Destination path -> template source path.
        lock_files: Destination path -> SHA-256 recorded at install time.
        sha256_of: Hash function taking a `Path`.

    Returns:
        Dict with lists `update`, `add`, `same`, `conflict`, `removed`.
    """
    plan: dict[str, list[str]] = {"update": [], "add": [], "same": [], "conflict": [], "removed": []}
    for rel, src in sorted(mapping.items()):
        current = ROOT / rel
        current_hash = sha256_of(current)
        if not current.exists():
            plan["add"].append(rel)
        elif current_hash == sha256_of(src):
            plan["same"].append(rel)
        elif lock_files.get(rel) != current_hash:  # edited by the project, or unknown (no lock entry)
            plan["conflict"].append(rel)
        else:
            plan["update"].append(rel)
    plan["removed"] = sorted(rel for rel in lock_files if rel not in mapping and (ROOT / rel).exists())
    return plan


def print_plan(plan: dict[str, list[str]]) -> None:
    """Print the update plan.

    Args:
        plan: Output of `classify()`.
    """
    labels = {
        "update": "🔄 更新", "add": "➕ 新增", "conflict": "⚠️ 專案已修改（不覆蓋，另存 .template）",
        "removed": "🗑️ 母版已移除（沒改過的刪除，改過的封存到 .agents/retired/）",
    }
    for key, label in labels.items():
        for rel in plan[key]:
            print(f"  {label}: {rel}")
    print(t('update.same', ROOT, same_count=len(plan['same'])))


def apply_plan(plan: dict[str, list[str]], mapping: dict[str, Path], installer) -> list[str]:
    """Copy updated/new files and write `.template` copies for conflicts.

    Args:
        plan: Output of `classify()`.
        mapping: Destination path -> template source path.
        installer: The template's `framework_install` module.

    Returns:
        Destination paths that now match the template (for the new lock).
    """
    installer.install_files(ROOT, {rel: mapping[rel] for rel in plan["update"] + plan["add"]})
    for rel in plan["conflict"]:
        shutil.copy2(mapping[rel], ROOT / f"{rel}.template")
    return plan["update"] + plan["add"] + plan["same"]


def template_base(template_dir: Path, commit: str, rel: str) -> str | None:
    """The template's copy of a file at the commit the project last installed (ADR-012 option C).

    Args:
        template_dir: Template folder (a git repository).
        commit: `template_commit` from `framework.lock` (a `+dirty` suffix is ignored).
        rel: Repo-relative path inside the template.

    Returns:
        The file text, or None when that version cannot be read.
    """
    sha = commit.split("+", 1)[0].strip()
    if not sha or sha == "unversioned":
        return None
    res = subprocess.run(["git", "show", f"{sha}:{rel}"], cwd=template_dir, capture_output=True, text=True, check=False)
    return res.stdout if res.returncode == 0 else None


def merge_text(current: str, base: str, new: str) -> str | None:
    """Three-way merge: the project's edits and the template's changes since `base`.

    Args:
        current: The project's file.
        base: The template's file when it was installed.
        new: The template's file now.

    Returns:
        The merged text, or None when both sides changed the same lines.
    """
    with tempfile.TemporaryDirectory() as tmp:
        paths = []
        for name, text in (("current", current), ("base", base), ("new", new)):
            path = Path(tmp) / name
            path.write_text(text, encoding="utf-8")
            paths.append(str(path))
        res = subprocess.run(["git", "merge-file", "-p", *paths], capture_output=True, text=True, check=False)
    return res.stdout if res.returncode == 0 else None


def merge_conflicts(conflicts: list[str], mapping: dict[str, Path], template_dir: Path, commit: str) -> tuple[list[str], list[str]]:
    """Merge every file the project edited with the template's new version; keep `*.template` only when that fails.

    Args:
        conflicts: Repo-relative files the project changed.
        mapping: Destination path -> template source path.
        template_dir: Template folder.
        commit: `template_commit` recorded in the project's lock.

    Returns:
        `(merged, still_conflicting)` paths.
    """
    merged, still = [], []
    for rel in conflicts:
        base = template_base(template_dir, commit, mapping[rel].relative_to(template_dir).as_posix())
        target = ROOT / rel
        text = merge_text(target.read_text(encoding="utf-8"), base, mapping[rel].read_text(encoding="utf-8")) if base is not None else None
        if text is None:
            still.append(rel)
            continue
        target.write_text(text, encoding="utf-8")
        (ROOT / f"{rel}.template").unlink(missing_ok=True)
        merged.append(rel)
    return merged, still


def retire_skills(root: Path, lock_files: dict[str, str], retired: dict[str, str], sha256_of, dry_run: bool) -> list[str]:
    """Remove skills the template no longer ships; keep what the project changed (SPEC-004 R4.2).

    Files still identical to what was installed are deleted (git history has them); files the
    project edited are moved to `.agents/retired/<skill>/` (RULE-DATA-008). The skill is also taken
    out of `[skills] enabled`.

    Args:
        root: Project root directory.
        lock_files: Destination path -> SHA-256 recorded at install time.
        retired: Skill name -> replacement command (from the template's `framework_install`).
        sha256_of: Hash function taking a `Path`.
        dry_run: Only describe what would happen.

    Returns:
        Messages for the user.
    """
    messages = []
    for name, replacement in retired.items():
        folder = root / ".agents" / "skills" / name
        if not folder.is_dir():
            continue
        kept = []
        for path in sorted(p for p in folder.rglob("*") if p.is_file() and "__pycache__" not in p.parts):
            rel = path.relative_to(root).as_posix()
            if lock_files.get(rel) == sha256_of(path):
                if not dry_run:
                    path.unlink()
            else:
                kept.append(rel)
                if not dry_run:
                    target = root / ".agents" / "retired" / path.relative_to(root / ".agents" / "skills")
                    target.parent.mkdir(parents=True, exist_ok=True)
                    shutil.move(str(path), target)
        if not dry_run:
            shutil.rmtree(folder, ignore_errors=True)  # only caches and empty folders are left
            toml = root / ".agents" / "project.toml"
            if toml.is_file():
                text = toml.read_text(encoding="utf-8")
                toml.write_text(re.sub(rf'"{re.escape(name)}",\s*|,\s*"{re.escape(name)}"', "", text), encoding="utf-8")
        verb = "會移除" if dry_run else "已移除"
        note = f"；你改過的 {len(kept)} 個檔案{'會' if dry_run else '已'}封存到 .agents/retired/{name}/" if kept else ""
        messages.append(f"🧹 {verb} skill {name}（母版已不再提供，改用 {replacement}）{note}")
    return messages


def retire_files(root: Path, lock_files: dict[str, str], removed: list[str], sha256_of, dry_run: bool) -> list[str]:
    """Remove framework files the template no longer ships; archive the ones the project changed (SPEC-013 R1, ADR-013).

    Args:
        root: Project root directory.
        lock_files: Destination path -> SHA-256 recorded at install time.
        removed: Repo-relative files in the lock that the template no longer has (`classify()`'s `removed`).
        sha256_of: Hash function taking a `Path`.
        dry_run: Only describe what would happen.

    Returns:
        One message per file.
    """
    messages = []
    for rel in removed:
        path = root / rel
        if not path.is_file():
            continue
        if lock_files.get(rel) == sha256_of(path):  # untouched: git history keeps it
            if not dry_run:
                path.unlink()
            messages.append(f"🧹 {'會移除' if dry_run else '已移除'} {rel}（母版已不再提供）")
            continue
        target = root / ".agents" / "retired" / rel  # edited by the project: keep the edits (RULE-DATA-008)
        if not dry_run:
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.move(str(path), target)
        messages.append(f"📦 {'會封存' if dry_run else '已封存'} {rel} → .agents/retired/{rel}（母版已不再提供，你改過它）")
    return messages


def load_agents_md(template_dir: Path):
    """Import the template's `agents_md` module without leaving it in `sys.modules`.

    Args:
        template_dir: Template folder.

    Returns:
        The module.
    """
    import importlib.util

    spec = importlib.util.spec_from_file_location("template_agents_md", template_dir / ".agents" / "lib" / "agents_md.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def render_agents_md(root: Path, renderer: Any, old: str) -> str:
    """Render the AGENTS.md the template would create for this project.

    Args:
        root: Project root directory.
        renderer: The template's `agents_md` module.
        old: The project's current AGENTS.md (its description is kept).

    Returns:
        The rendered Markdown.
    """
    project = load_config(root)["project"]
    languages = [project.get("stack", "generic"), *project.get("addons", [])]
    if not (root / "docs" / "INTEGRATIONS.md").is_file():  # the `api` sentence links it; old projects lack it (Refs: ISSUE-038)
        languages = [lang for lang in languages if lang != "api"]
    return renderer.build_agents_md(project.get("name") or root.name, renderer.description_of(old) or project.get("description", ""), languages)


def add_core_rules(root: Path, template_dir: Path, dry_run: bool) -> list[str]:
    """Add core rules the template gained since the project's new-format AGENTS.md was written (ISSUE-053).

    Args:
        root: Project root directory.
        template_dir: Template folder (its `.agents/lib/agents_md.py` renders the rules).
        dry_run: Only describe what would happen.

    Returns:
        Messages for the user ([] when nothing is missing, AGENTS.md is missing or in the old format).
    """
    path = root / "AGENTS.md"
    if not path.is_file() or not (template_dir / ".agents" / "lib" / "agents_md.py").is_file():
        return []
    renderer = load_agents_md(template_dir)
    old = path.read_text(encoding="utf-8")
    if renderer.is_old_format(old) or not hasattr(renderer, "add_missing_core_rules"):
        return []
    text, added = renderer.add_missing_core_rules(old, render_agents_md(root, renderer, old))
    if not added:
        return []
    if not dry_run:
        path.write_text(text, encoding="utf-8")
    return [t("update.core_rules_would_add" if dry_run else "update.core_rules_added", ROOT, rules="、".join(added))]


def migrate_agents_md(root: Path, template_dir: Path, old_version: str, dry_run: bool) -> list[str]:
    """Rewrite an AGENTS.md of the old format (no RULE-CORE ids) in the new one; archive the old file (SPEC-013 R2).

    Args:
        root: Project root directory.
        template_dir: Template folder (its `.agents/lib/agents_md.py` renders the new file).
        old_version: Framework version the project had, used in the archive name.
        dry_run: Only describe what would happen.

    Returns:
        Messages for the user ([] when AGENTS.md is missing or already in the new format).
    """
    path = root / "AGENTS.md"
    if not path.is_file() or not (template_dir / ".agents" / "lib" / "agents_md.py").is_file():
        return []
    renderer = load_agents_md(template_dir)
    old = path.read_text(encoding="utf-8")
    if not renderer.is_old_format(old):
        return []
    new = render_agents_md(root, renderer, old)
    archive = f".agents/retired/AGENTS.v{old_version}.md"
    if not dry_run:
        (root / archive).parent.mkdir(parents=True, exist_ok=True)
        (root / archive).write_text(old, encoding="utf-8")
        path.write_text(new, encoding="utf-8")
    verb = "會" if dry_run else "已"
    messages = [f"📝 AGENTS.md 是舊格式（沒有 RULE-CORE 編號）：{verb}封存到 {archive}，{verb}改用新格式"]
    extra = renderer.extra_sections(old, new)
    if extra:
        messages.append(f"   舊檔有、新格式沒有的章節：{'、'.join(extra)}；專案專屬的內容請搬到 docs/standards/PROJECT_RULES.md")
    return messages


MARKER_RE = re.compile(r"\n# generated-by: project-template (\d+\.\d+\.\d+)[^\n]*")  # the whole marker line


def strict_check_hint(root: Path) -> str:
    """Suggest turning warnings into failures when an existing project has not chosen yet (SPEC-007 R1.2).

    Args:
        root: Project root.

    Returns:
        One hint line, or "" when `[quality] warnings_fail` is already set (either way).
    """
    toml = root / ".agents" / "project.toml"
    if not toml.is_file() or re.search(r"^\s*warnings_fail\s*=", toml.read_text(encoding="utf-8"), re.M):
        return ""
    return ("💡 RULE-CORE-015：在 .agents/project.toml 的 [quality] 加 `warnings_fail = true`，"
            "code-review-guard 的警告也會讓 agentctl check 不通過（先執行 agentctl check --verbose 看有哪些警告）")


def template_ruff_rules(template_dir: Path) -> list[str]:
    """Read `RUFF_RULES` from the template's `project_config.py` (the version being installed).

    Args:
        template_dir: Template folder.

    Returns:
        Rule codes, or [] for a template that predates SPEC-010.
    """
    text = (template_dir / ".agents" / "lib" / "project_config.py").read_text(encoding="utf-8")
    match = re.search(r"^RUFF_RULES\s*=\s*\((.*?)\)", text, re.M | re.S)
    return re.findall(r'"([A-Z]+[0-9]*)"', match.group(1)) if match else []


def ruff_rules_hint(root: Path, rules: list[str]) -> str:
    """Say which tool-checked ruff rules an existing Python project does not enable yet (SPEC-010 R4).

    The project's `pyproject.toml` belongs to the project, so it is never changed here.

    Args:
        root: Project root.
        rules: Codes new projects enable (`template_ruff_rules`).

    Returns:
        One hint line, or "" (no `pyproject.toml`, no ruff table, or nothing missing).
    """
    pyproject = root / "pyproject.toml"
    text = pyproject.read_text(encoding="utf-8") if pyproject.is_file() else ""
    match = re.search(r"^\[tool\.ruff\.lint\]\s*$(.*?)(?=^\[|\Z)", text, re.M | re.S)
    select = re.search(r"^select\s*=\s*\[(.*?)\]", match.group(1), re.M | re.S) if match else None
    if select is None:
        return ""
    have = set(re.findall(r'"([A-Z]+[0-9]*)"', select.group(1)))
    missing = [code for code in rules if code not in have]
    if not missing:
        return ""
    return ("💡 SPEC-010：新專案的 ruff 還多檢查 " + ", ".join(missing) + "（吞掉例外、時區、print、私有成員、注入、log 格式）；"
            "要啟用就加進 pyproject.toml 的 [tool.ruff.lint] select（entrypoints 允許 T20，tests 允許 S、SLF001、T20、DTZ）")


def storage_hints(root: Path, template_dir: Path) -> list[str]:
    """Say when the project's generated storage tools are older than the template's (SPEC-005 R1.3).

    The project owns `src/<pkg>/adapters/storage/{fileio,run_status}.py`: they are never
    overwritten. A copy that differs from the template and carries an older version marker gets a
    hint with the command to compare them; a copy at the current version that differs is the
    project's own change and is left alone.

    Args:
        root: Project root directory.
        template_dir: Template root directory.

    Returns:
        Hint lines (empty when up to date or not a Python project).
    """
    source_dir = template_dir / "src" / "project_template" / "adapters" / "storage"
    copies = sorted(root.glob("src/*/adapters/storage/*.py")) if (root / "src").is_dir() else []
    marked = [(p, MARKER_RE.search(p.read_text(encoding="utf-8"))) for p in copies if (source_dir / p.name).is_file()]
    marked = [(p, m) for p, m in marked if m]
    if not marked:
        return []
    template_version = load_template_modules(template_dir)[1]
    hints = []
    for path, found in marked:
        same = MARKER_RE.sub("", path.read_text(encoding="utf-8")) == (source_dir / path.name).read_text(encoding="utf-8")
        if found.group(1) != template_version and not same:
            rel = path.relative_to(root).as_posix()
            needs = "（新版 run_status.py 需要同一個套件的 config/redaction.py，agentctl update 會放入）" \
                if path.name == "run_status.py" else ""  # ISSUE-078
            hints.append(f"ℹ️ {rel} 是母版 v{found.group(1)} 產生的，母版已有 v{template_version} 的新版（不會自動覆蓋）。"
                         f"比對：diff '{rel}' '{source_dir / path.name}'{needs}")
    return hints


def adopt_scale(root: Path) -> str:
    """Write `scale = "system"` when the project has no scale yet, and record the baseline.

    Args:
        root: Project root (its `.agents/lib` was just updated).

    Returns:
        A message for the user, or "" when the project already had a scale.
    """
    toml = root / ".agents" / "project.toml"
    if not toml.is_file() or re.search(r"(?m)^scale\s*=", toml.read_text(encoding="utf-8")):
        return ""
    sys.path.insert(0, str(root / ".agents" / "lib"))
    import scale as sc

    toml.write_text(sc.set_project_scale(toml.read_text(encoding="utf-8"), sc.DEFAULT_SCALE), encoding="utf-8")
    base = sc.record_baseline(root, load_config(root), sc.DEFAULT_SCALE, "update")
    missing = f"；更新前就缺的 {', '.join(base['missing'])} 先列為建議" if base["missing"] else ""
    return f"📐 已寫入 [project] scale = \"system\" 並記錄基準{missing}（agentctl scale show 查看）"


def main(argv: list[str] | None = None) -> int:
    """Command-line entry point.

    Args:
        argv: Arguments to parse; defaults to `sys.argv[1:]`.

    Returns:
        Process exit code.
    """
    parser = argparse.ArgumentParser(description="從母版安全更新框架檔案（不覆蓋專案修改過的檔案）")
    parser.add_argument("--from", dest="template_dir", required=True, help="母版資料夾 (01 project_template)")
    parser.add_argument("--dry-run", action="store_true", help="只顯示會做什麼")
    parser.add_argument("--project", help="要更新的專案（預設：這個腳本所在的專案）")
    args = parser.parse_args(argv)

    global ROOT
    if args.project:
        ROOT = Path(args.project).expanduser().resolve()
    template_dir = Path(args.template_dir).expanduser().resolve()
    if not all((template_dir / marker).exists() for marker in TEMPLATE_MARKERS):
        print(t('update.bad_template', ROOT, template_dir=template_dir), file=sys.stderr)
        return 1
    if ROOT == template_dir:
        print(t('update.template_itself', ROOT), file=sys.stderr)
        return 1
    installer, version = load_template_modules(template_dir)
    config = load_config(ROOT)
    catalog = installer.load_catalog(template_dir)
    enabled = [s for s in config["skills"].get("enabled", []) if s in catalog]
    languages = [config["project"].get("stack", "generic"), *config["project"].get("addons", [])]
    skills = installer.select_skills(catalog, languages, enabled)
    mapping = installer.framework_file_map(template_dir, skills)
    external = not (ROOT / ".agents" / "bin").is_dir()  # SPEC-009 R2.4: the framework lives in the shared cache
    parts = getattr(installer, "EXTERNAL_PARTS", (".agents/bin/", ".agents/lib/"))
    if external:
        mapping = {rel: src for rel, src in mapping.items() if not rel.startswith(parts)}
    lock = installer.read_lock(ROOT)
    if external:
        lock["files"] = {rel: h for rel, h in lock.get("files", {}).items() if not rel.startswith(parts)}
    plan = classify(mapping, lock.get("files", {}), installer.sha256_of)
    retired = getattr(installer, "RETIRED_SKILLS", {})
    plan["removed"] = [r for r in plan["removed"] if not any(r.startswith(f".agents/skills/{n}/") for n in retired)]

    print(t("update.header", ROOT, old=lock.get("framework_version", "?"), new=version, skills=", ".join(skills),
            external=t("update.external_note", ROOT) if external else ""))
    print_plan(plan)
    drift = installer.detect_framework_drift(ROOT, template_dir)
    if drift:
        print(t('update.drift', ROOT))
        for item in drift:
            print(f"  ⚠️ {item}")
    old_version = str(lock.get("framework_version", "old"))
    if args.dry_run:
        for message in (retire_skills(ROOT, lock.get("files", {}), retired, installer.sha256_of, dry_run=True)
                        + retire_files(ROOT, lock.get("files", {}), plan["removed"], installer.sha256_of, dry_run=True)
                        + migrate_agents_md(ROOT, template_dir, old_version, dry_run=True)
                        + add_core_rules(ROOT, template_dir, dry_run=True)
                        + action_pins.refresh(ROOT, template_dir, dry_run=True)):
            print(message)
        toml = ROOT / ".agents" / "project.toml"
        if toml.is_file() and not re.search(r"(?m)^scale\s*=", toml.read_text(encoding="utf-8")):
            print(t('update.scale', ROOT))
        return 0
    current = apply_plan(plan, mapping, installer)
    merged, still = merge_conflicts(plan["conflict"], mapping, template_dir, str(lock.get("template_commit", "")))
    if merged:  # ADR-012 option C: the project's edits and the template's changes, merged
        print(t("update.merged", ROOT, count=len(merged), files=", ".join(merged[:8]), rest=t("update.merge_rest", ROOT) if still else ""))
    for message in (retire_skills(ROOT, lock.get("files", {}), retired, installer.sha256_of, dry_run=False)
                    + retire_files(ROOT, lock.get("files", {}), plan["removed"], installer.sha256_of, dry_run=False)
                    + migrate_agents_md(ROOT, template_dir, old_version, dry_run=False)  # before `sync` regenerates CLAUDE.md
                    + add_core_rules(ROOT, template_dir, dry_run=False)  # ISSUE-053: new rules reach new-format files too
                    + action_pins.refresh(ROOT, template_dir, dry_run=False)):
        print(message)
    kept = {rel: h for rel, h in lock.get("files", {}).items() if rel in still}
    # a merged file still differs from the template: record the template's hash so the next update merges again
    kept.update({rel: installer.sha256_of(mapping[rel]) for rel in merged})
    try:  # keep the original install hash of conflicts so they stay detectable next time
        installer.write_lock(ROOT, template_dir, version, skills, current, keep=kept)
    except TypeError:  # a template older than SPEC-004 has no `keep`
        installer.write_lock(ROOT, template_dir, version, skills, current)
        if kept:
            lock_path = ROOT / installer.LOCK_RELATIVE_PATH
            data = json.loads(lock_path.read_text(encoding="utf-8"))
            data["files"].update(kept)
            lock_path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    if hasattr(installer, "set_framework_table") and not installer.framework_table(ROOT).get("source"):
        installer.set_framework_table(ROOT, source=installer.template_source(template_dir))  # SPEC-009 R2.1
    strict = strict_check_hint(ROOT)
    if strict:
        print(strict)
    ruff_hint = ruff_rules_hint(ROOT, template_ruff_rules(template_dir))
    if ruff_hint:
        print(ruff_hint)
    for hint in storage_hints(ROOT, template_dir):
        print(hint)
    import log_redaction  # noqa: E402  (ISSUE-078: projects made before log masking)

    placed = log_redaction.place_rules(ROOT, template_dir)
    if placed:
        print(t("update.redaction_placed", ROOT, paths=", ".join(x.relative_to(ROOT).as_posix() for x in placed)))
    refreshed = log_redaction.refresh(ROOT, template_dir)  # ISSUE-079: unchanged earlier copies only
    if refreshed:
        print(t("update.redaction_refreshed", ROOT, paths=", ".join(x.relative_to(ROOT).as_posix() for x in refreshed)))
    edited = [x for x in log_redaction.targets(ROOT) if "modified" in (x.rules_state, x.hook_state)]
    if edited:
        print(t("update.redaction_edited", ROOT,
                paths=", ".join(x.logging_setup.parent.relative_to(ROOT).as_posix() for x in edited)))
    adopted = adopt_scale(ROOT)
    if adopted:
        print(adopted)
    # Run the project's own `agentctl sync` (entry files, deny list, tree): the scripts next to this file
    # belong to the template when called as `--from <template> --project <project>`, and they would
    # regenerate the template instead of the project (ISSUE-051).
    res = subprocess.run([sys.executable, str(ROOT / "scripts" / "agentctl.py"), "sync"], cwd=ROOT, check=False,
                         capture_output=True, text=True)
    if res.returncode != 0:
        logger.warning("project sync failed: %s", res.stderr.strip()[-500:])
        print(t("update.sync_failed", ROOT))
    for line in res.stdout.splitlines():  # cleanups of leftovers from older versions (SPEC-004 R2.3)
        if line.startswith(("🧹", "🛡️", "⚠️")):
            print(line)
    print(t('update.done', ROOT, updated=len(plan['update']) + len(plan['add']), merged_count=len(merged), still_count=len(still)))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
