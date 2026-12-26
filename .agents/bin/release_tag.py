#!/usr/bin/env python3
"""GitHub Release from the CHANGELOG section of a version (SPEC-003 R3.5, B13).

Purpose:
    `agentctl finish --tag` creates the local tag `vX.Y.Z`. After the user agrees to push and the
    tag is on GitHub, this turns the matching `## [X.Y.Z]` CHANGELOG section into the release
    notes. Without `--yes` it only prints the notes (dry-run). Publishing is an outward action:
    run it with `--yes` only when the user said so. It refuses when the tag is not on the remote.

Usage:
    python3 scripts/agentctl.py release             # latest tag, print notes only
    python3 scripts/agentctl.py release v1.2.0
    python3 scripts/agentctl.py release v1.2.0 --yes  # create the GitHub Release (after consent)
    python3 scripts/agentctl.py release push          # preview the atomic push of the branch + release tag
    python3 scripts/agentctl.py release push --yes    # push both, then wait for CI (after consent; SPEC-004 R1.4)

Verbs (SPEC-007 R2.7; the commands above keep working):
    release preflight            quick checks only: no tests, no version bump (`finish --preflight`)
    release prepare [--bump X]   full release check, bump, commit, local tag (`finish --tag`)
    release push [--yes]         push branch + tag together, wait for CI
    release publish vX.Y.Z [--yes]  create the GitHub Release (`release vX.Y.Z`)
    release ship [--bump X] [--yes]  prepare → push → publish, stopping at the first failure; preview without --yes
"""
from __future__ import annotations

import argparse
import logging
import os
import re
import shutil
import subprocess
import time
import sys
import tempfile
from collections.abc import Callable
from pathlib import Path

FW = Path(__file__).resolve().parents[1]  # the framework's .agents folder: the project's own, or a shared copy (SPEC-009)
ROOT = FW.parent if (FW / "project.toml").is_file() else Path(os.environ.get("AGENTCTL_PROJECT_ROOT") or FW.parent).resolve()  # SPEC-009 R1.1
sys.path.insert(0, str(FW / "lib"))

from messages import t  # noqa: E402
logger = logging.getLogger(__name__)


# A release waits up to 30 minutes for CI so `release ship` can publish without a manual step (ISSUE-077)
RELEASE_CI_TIMEOUT = 1800


def git(*args: str) -> str:
    """Run git quietly in the project.

    Args:
        *args: Arguments after `git`.

    Returns:
        Trimmed standard output ("" on failure).
    """
    import gitrun  # noqa: E402  (framework library: the one git runner)

    return gitrun.out(ROOT, *args)


def section_for(changelog: str, version: str) -> str:
    """The body of `## [version]` in a Keep-a-Changelog file.

    Args:
        changelog: CHANGELOG text.
        version: Version without the leading `v`.

    Returns:
        Section text without its heading ("" when missing).
    """
    match = re.search(rf"^## \[{re.escape(version)}\][^\n]*\n(.*?)(?=^## \[|\Z)", changelog, re.M | re.S)
    return match.group(1).strip() if match else ""


def unpublished_before(tag: str, tags: list[str], published: set[str]) -> list[str]:
    """Release tags just below `tag` that never got a GitHub Release (ISSUE-077: v3.26.0 failed CI).

    Args:
        tag: The tag being published.
        tags: All local tags.
        published: Tags that already have a GitHub Release.

    Returns:
        The unpublished tags below `tag`, newest first, up to the last published one.
    """
    current = _version(tag)
    older = sorted((t for t in tags if (v := _version(t)) and current and v < current), key=_version, reverse=True)
    found = []
    for item in older:
        if item in published:
            break
        found.append(item)
    return found


def published_tags() -> set[str] | None:
    """Tags that have a GitHub Release (read-only `gh release list`).

    Returns:
        The tag names, or None when gh is missing or fails.
    """
    if not shutil.which("gh"):
        return None
    import netcheck  # noqa: E402  (gh with a time limit, ISSUE-078)

    res = netcheck.run_gh(["release", "list", "--limit", "100", "--json", "tagName", "-q", ".[].tagName"], ROOT)
    return set(res.stdout.split()) if res.returncode == 0 else None


def release_notes(changelog: str, tag: str, tags: list[str], published: set[str] | None) -> str:
    """The Release notes: this version's section plus those of earlier versions that were never published.

    Args:
        changelog: CHANGELOG text.
        tag: The tag being published.
        tags: All local tags.
        published: Tags with a GitHub Release (None: unknown, only this version's section).

    Returns:
        Notes text ("" when this version has no section).
    """
    notes = section_for(changelog, tag.lstrip("v"))
    if not notes or published is None:
        return notes
    for older in unpublished_before(tag, tags, published):
        body = section_for(changelog, older.lstrip("v"))
        if body:
            notes += "\n\n" + t("release.unpublished_section", ROOT, tag=older) + "\n\n" + body
    return notes


def _version(tag: str) -> tuple[int, int, int] | None:
    """Numeric version of a release tag.

    Args:
        tag: Tag such as `v3.9.1`.

    Returns:
        `(major, minor, patch)`, or None for tags that are not plain `vX.Y.Z` releases.
    """
    match = re.fullmatch(r"v(\d+)\.(\d+)\.(\d+)", tag)
    return (int(match.group(1)), int(match.group(2)), int(match.group(3))) if match else None


def latest_flag(tag: str, tags: list[str]) -> str:
    """The `gh release create` flag that keeps GitHub's Latest label on the highest version (ISSUE-019).

    Args:
        tag: The tag whose Release is being created.
        tags: All tags in the repository.

    Returns:
        `--latest` when `tag` is the highest `vX.Y.Z`, otherwise `--latest=false`.
    """
    mine = _version(tag)
    versions = [v for v in (_version(t) for t in tags) if v is not None]
    highest = mine is not None and all(v <= mine for v in versions)
    return "--latest" if highest else "--latest=false"


def push_main(argv: list[str]) -> int:
    """`release push`: push the branch and the release tag together, then wait for CI (SPEC-004 R1.4, R1.5).

    Args:
        argv: Arguments after `push`.

    Returns:
        0 when pushed and CI passed (or not waited for), otherwise 1.
    """
    sys.path.insert(0, str(FW / "lib"))
    import release_tools  # noqa: E402

    parser = argparse.ArgumentParser(description="一次推送分支與發版 tag，再等 CI（預設只預覽）")
    parser.add_argument("--yes", action="store_true", help="真的推送（需使用者同意）")
    parser.add_argument("--no-wait", action="store_true", help="推送後不等 CI")
    args = parser.parse_args(argv)
    try:
        plan = release_tools.push_plan(ROOT)
    except release_tools.ReleaseError as exc:
        print(f"❌ {exc}")
        return 1
    print(t("release.will_run", ROOT, command=" ".join(plan["command"])))
    if not args.yes:
        print(t("release.push_preview", ROOT))
        return 0
    code, output = release_tools.push_release(ROOT, plan, env={"ALLOW_PUSH": "1"})
    print(output.strip())
    if code != 0:
        print(t("release.push_failed", ROOT))
        return 1
    if args.no_wait:
        return 0
    ci = subprocess.run([sys.executable, str(FW / "bin" / "ci_status.py"), "--wait", "--timeout", str(RELEASE_CI_TIMEOUT)],
                        cwd=ROOT, check=False)
    if ci.returncode in (3, 4):  # still running, or the status could not be read: not a failure (ISSUE-025)
        state = t("release.ci_running", ROOT) if ci.returncode == 3 else t("release.ci_unreadable", ROOT)
        print(t("release.ci_pending", ROOT, tag=plan["tag"], state=state))
        return ci.returncode
    if ci.returncode != 0:
        print(t("release.ci_failed", ROOT, hint=release_tools.fix_forward_hint(plan["version"])))
        return 1
    print(t("release.pushed_ok", ROOT, tag=plan["tag"]))
    return 0


def finish(args: list[str]) -> int:
    """Run `finish.py` with the given options.

    Args:
        args: Options such as `--tag --bump patch` or `--preflight`.

    Returns:
        Its exit code.
    """
    return subprocess.run([sys.executable, str(FW / "bin" / "finish.py"), *args], cwd=ROOT, check=False).returncode


def ship(argv: list[str]) -> int:
    """`release ship`: prepare, push and publish in one consented command (SPEC-007 R2.7).

    Without `--yes` it only prints the three steps. With `--yes` (the user agreed to push and
    publish) it stops at the first step that fails.

    Args:
        argv: Arguments after `ship` (`--bump X`, `--yes`).

    Returns:
        0 when every step succeeded (or for the preview), otherwise the failing step's code.
    """
    parser = argparse.ArgumentParser(prog="agentctl release ship", description="發版、推送並建立 GitHub Release（預設只預覽）")
    parser.add_argument("--bump", choices=["auto", "patch", "minor", "major"], default="auto")
    parser.add_argument("--yes", action="store_true", help="真的推送與發布（需使用者同意）")
    args = parser.parse_args(argv)
    steps = [f"1. release prepare --bump {args.bump}（finish --tag：快速檢查、測試、升版、本機 tag）",
             "2. release push --yes（分支與 tag 一起推送，等 CI）", "3. release publish vX.Y.Z --yes（建立 GitHub Release）"]
    if not args.yes:
        print(t("release.ship_plan", ROOT, steps="\n".join(f"   {s}" for s in steps)))
        print(t("release.ship_preview", ROOT))
        return 0
    code = finish(["--tag", "--bump", args.bump]) or push_main(["--yes"])
    if code:
        return code
    tag = git("describe", "--tags", "--abbrev=0")
    return main([tag, "--yes"])


URGENT_RE = re.compile(r"^###\s*Security|\bsecurity\b|\bbreaking\b|\bCVE-\d", re.I | re.M)
CODE_SUFFIXES = (".py", ".js", ".ts", ".tsx", ".go", ".rs", ".gs", ".sh")
CADENCE_DAYS = 7


def cadence_note(root: Path, now: float | None = None) -> str:
    """Suggest waiting for the weekly release when nothing urgent is queued (ADR-023; a hint, never a block).

    Args:
        root: Project root.
        now: Current time as a Unix timestamp (tests pass one).

    Returns:
        The hint, or "" when the last release is a week old, there is no tag yet, or a fragment is urgent
        (a `### Security` section, or the words security / breaking / CVE-…).
    """
    tag = git("describe", "--tags", "--abbrev=0")
    stamp = git("log", "-1", "--format=%ct", tag) if tag else ""
    if not stamp.isdigit():
        return ""
    days = ((now or time.time()) - int(stamp)) / 86400
    fragments = "\n".join(p.read_text(encoding="utf-8") for p in sorted((root / "changelog.d").glob("*.md"))
                          if p.name != "_TEMPLATE.md")
    if days >= CADENCE_DAYS or URGENT_RE.search(fragments):
        return ""
    return t("release.cadence_hint", ROOT, tag=tag, days=int(days), weekly=CADENCE_DAYS)


def growth_note(root: Path) -> str:
    """How much code was added since the last release, for the weekly review (fourth review: long-term cost).

    Args:
        root: Project root.

    Returns:
        One line with added / removed lines and new files in code files, or "" without a tag or changes.
    """
    tag = git("describe", "--tags", "--abbrev=0")
    if not tag:
        return ""
    stat = git("diff", "--numstat", f"{tag}..HEAD", "--", *[f"*{s}" for s in CODE_SUFFIXES])
    rows = [line.split("\t") for line in stat.splitlines() if line.count("\t") == 2 and line.split("\t")[0].isdigit()]
    added, removed = sum(int(r[0]) for r in rows), sum(int(r[1]) for r in rows)
    new_files = len(git("diff", "--name-only", "--diff-filter=A", f"{tag}..HEAD", "--", *[f"*{s}" for s in CODE_SUFFIXES]).split())
    return t("release.growth", ROOT, tag=tag, added=added, removed=removed, files=new_files) if rows else ""


def with_cadence(run: Callable[[list[str]], int]) -> Callable[[list[str]], int]:
    """Print the release-cadence hint before a release verb runs (ADR-023).

    Args:
        run: The verb.

    Returns:
        The same verb, printing the hint first.
    """
    def wrapped(rest: list[str]) -> int:
        """Print the hint, then run the verb.

        Args:
            rest: The verb's arguments.

        Returns:
            The verb's exit code.
        """
        for note in (cadence_note(ROOT), growth_note(ROOT)):
            if note:
                print(note, flush=True)  # before the verb's own subprocess output
        return run(rest)

    return wrapped


VERBS = {"preflight": with_cadence(lambda rest: finish(["--preflight", *rest])),
         "prepare": with_cadence(lambda rest: finish(["--tag", *rest])),
         "push": lambda rest: push_main(rest), "publish": lambda rest: main(rest), "ship": with_cadence(ship)}


def main(argv: list[str] | None = None) -> int:
    """Command-line entry point.

    Args:
        argv: Arguments; defaults to `sys.argv[1:]`.

    Returns:
        Process exit code.
    """
    argv = sys.argv[1:] if argv is None else argv
    if argv[:1] and argv[0] in VERBS:
        return VERBS[argv[0]](argv[1:])
    parser = argparse.ArgumentParser(description="用 CHANGELOG 該版內容建立 GitHub Release（預設只預覽）")
    parser.add_argument("tag", nargs="?", default="", help="版本標籤（預設最新的 v*）")
    parser.add_argument("--yes", action="store_true", help="真的建立 GitHub Release（需使用者同意）")
    args = parser.parse_args(argv)
    tag = args.tag or git("tag", "--list", "v*", "--sort=-v:refname").split("\n")[0]
    if not tag:
        print(t("release.no_tag", ROOT))
        return 1
    changelog = ROOT / "CHANGELOG.md"
    text = changelog.read_text(encoding="utf-8") if changelog.is_file() else ""
    notes = release_notes(text, tag, git("tag", "--list", "v*").split("\n"), published_tags())
    if not notes:
        print(t("release.no_section", ROOT, version=tag.lstrip("v")))
        return 1
    print(t("release.notes", ROOT, tag=tag, notes=notes))
    if not args.yes:
        print(t("release.publish_preview", ROOT, tag=tag))
        return 0
    if not shutil.which("gh"):
        print(t("release.need_gh", ROOT))
        return 1
    if not git("ls-remote", "--tags", "origin", f"refs/tags/{tag}"):
        print(t("release.tag_not_pushed", ROOT, tag=tag))
        return 1
    with tempfile.NamedTemporaryFile("w", suffix=".md", delete=False, encoding="utf-8") as fh:
        fh.write(notes)
    flag = latest_flag(tag, git("tag", "--list", "v*").split("\n"))
    cmd = ["gh", "release", "create", tag, "--title", tag, "--notes-file", fh.name, flag]
    try:
        res = subprocess.run(cmd, cwd=ROOT, check=False, timeout=300)  # ISSUE-078: never hang on the network
    except subprocess.TimeoutExpired:
        print(t("release.publish_timeout", ROOT, tag=tag))
        Path(fh.name).unlink(missing_ok=True)
        return 1
    Path(fh.name).unlink(missing_ok=True)
    logger.info("gh release create %s %s -> %s", tag, flag, res.returncode)
    if flag == "--latest=false":
        print(t("release.not_latest", ROOT, tag=tag))
    return res.returncode


if __name__ == "__main__":
    raise SystemExit(main())
