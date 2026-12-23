#!/usr/bin/env python3
"""Scaffold a throwaway project to see what the template generates (SPEC-007 R3.3; template only).

Purpose:
    Checking what a new project gets (files, settings, tests) used to mean writing a one-off
    script around `scaffold_project`. This command does it in one step: it creates the project in
    the system temporary folder (never inside a real project, nothing is registered), lists its
    project-specific files and deletes it again unless `--keep` is given.

Usage:
    agentctl probe --with api,db,web
    agentctl probe --stack node --keep        # print the path and leave it for inspection
    agentctl probe --with api --all           # include the framework files in the list
"""

from __future__ import annotations

import argparse
import logging
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "lib"))  # framework library (messages)
from messages import t  # noqa: E402

FW = Path(__file__).resolve().parents[1]  # the framework's .agents folder: the project's own, or a shared copy (SPEC-009)
ROOT = FW.parent if (FW / "project.toml").is_file() else Path(os.environ.get("AGENTCTL_PROJECT_ROOT") or FW.parent).resolve()  # SPEC-009 R1.1
logger = logging.getLogger(__name__)
FRAMEWORK_PREFIXES = (".agents/skills/", ".agents/bin/", ".agents/lib/", ".agents/hooks/", ".agents/retired/",
                      "docs/standards/", ".claude/skills/")


def project_files(target: Path, include_framework: bool) -> list[str]:
    """Files git tracks in the generated project.

    Args:
        target: Generated project folder.
        include_framework: Also list the framework files copied into every project.

    Returns:
        Sorted repo-relative paths.
    """
    res = subprocess.run(["git", "ls-files"], cwd=target, capture_output=True, text=True, check=False)
    files = [line for line in res.stdout.splitlines() if line.strip()]
    return sorted(f for f in files if include_framework or not f.startswith(FRAMEWORK_PREFIXES))


def scaffold(target: Path, stack: str, addons: list[str]) -> None:
    """Generate the project without registering it anywhere.

    Args:
        target: Folder to create.
        stack: Main stack, e.g. `python`.
        addons: Add-ons such as `api`, `db`, `web`.
    """
    sys.path.insert(0, str(ROOT / "src"))
    os.environ.setdefault("TEMPLATE_NO_REGISTRY", "1")
    os.environ.setdefault("TEMPLATE_SKIP_UV_LOCK", "1")
    from project_template.services.scaffold import scaffold_project  # noqa: E402

    scaffold_project(target, "probe", stack=stack, addons=addons)


def main(argv: list[str] | None = None) -> int:
    """Command-line entry point.

    Args:
        argv: Arguments; defaults to `sys.argv[1:]`.

    Returns:
        0 on success, 1 outside the template.
    """
    parser = argparse.ArgumentParser(prog="agentctl probe", description="母版專用：產生暫時的專案並列出它的檔案")
    parser.add_argument("--stack", default="python", help="主要語言（預設 python）")
    parser.add_argument("--with", dest="addons", default="", help="附加功能，逗號分隔，例：api,db,web")
    parser.add_argument("--keep", action="store_true", help="保留產生的專案並印出路徑")
    parser.add_argument("--all", action="store_true", help="也列出每個專案都有的框架檔案")
    args = parser.parse_args(argv)
    if not (ROOT / "src" / "project_template" / "services" / "scaffold.py").is_file():
        print(t('probe.template_only', ROOT), file=sys.stderr)
        return 1
    base = Path(tempfile.mkdtemp(prefix="agentctl-probe-"))
    target = base / "probe"
    addons = [a.strip() for a in args.addons.split(",") if a.strip()]
    try:
        scaffold(target, args.stack, addons)
        files = project_files(target, args.all)
        print("\n".join(files))
        kept = t("probe.kept", ROOT, target=target) if args.keep else t("probe.deleted", ROOT)
        print(t("probe.summary", ROOT, stack=args.stack + (" + " + ", ".join(addons) if addons else ""), count=len(files), kept=kept))
    finally:
        if not args.keep:
            shutil.rmtree(base, ignore_errors=True)
    logger.info("probe %s %s keep=%s", args.stack, addons, args.keep)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
