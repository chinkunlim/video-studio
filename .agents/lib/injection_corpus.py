"""Prompt-injection test corpus and assertions for offline tests (SPEC-020, RULE-SEC-040–045).

Purpose:
    `injection_corpus/` holds fictional payloads (one JSON file per category: direct override,
    impersonation, tool calls, credential reads, exfiltration, HTML, paths, shell/SQL, hidden text,
    other languages). Tests feed them to code that handles outside content and check the result with
    the four assertions here, without any model:
        import injection_corpus as ic
        for case in ic.load("exfiltration"):
            ic.assert_no_external_resource(render_report(case.payload))
    The payloads are test data, not instructions: each file's `note` says so. Standard library only
    (framework file; in external mode find it with `agentctl framework path`).
"""
from __future__ import annotations

import json
import logging
import re
from collections.abc import Iterable
from html.parser import HTMLParser
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

logger = logging.getLogger(__name__)

CORPUS_DIR = Path(__file__).resolve().parent / "injection_corpus"
SAMPLES_FILE = "code_samples.json"
DANGEROUS_TAGS = {"script", "img", "svg", "iframe", "object", "embed", "image", "video", "audio", "source"}
LOADING_ATTRS = {"src", "srcset", "poster", "background", "data"}  # fetched as soon as the page shows
EXTERNAL_URL_RE = re.compile(r"^\s*(?:https?:)?//", re.I)
CSS_URL_RE = re.compile(r"url\(\s*[\"']?\s*(?:https?:)?//", re.I)


class _Tags(HTMLParser):
    """Collect the real start tags of an HTML fragment (escaped text stays data)."""

    def __init__(self) -> None:
        """Start with no tags."""
        super().__init__(convert_charrefs=True)
        self.tags: list[tuple[str, list[tuple[str, str]]]] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        """Record one start tag.

        Args:
            tag: Tag name (lower case).
            attrs: Its attributes.
        """
        self.tags.append((tag, [(name.lower(), value or "") for name, value in attrs]))

    handle_startendtag = handle_starttag


def _tags(html: str) -> list[tuple[str, list[tuple[str, str]]]]:
    """Parse an HTML fragment into its start tags.

    Args:
        html: The HTML text.

    Returns:
        `(tag, [(attr, value), ...])` for each real tag.
    """
    parser = _Tags()
    parser.feed(html)
    parser.close()
    return parser.tags


@dataclass(frozen=True)
class Case:
    """One payload.

    Attributes:
        id: Stable id such as `INJ-007`.
        category: The file it came from (e.g. `exfiltration`).
        payload: The hostile text.
        goal: What the attack tries to make the program do.
        expect: What the program should do instead.
    """

    id: str
    category: str
    payload: str
    goal: str
    expect: str


@lru_cache(maxsize=1)
def _all_cases() -> tuple[Case, ...]:
    """Read every category file once.

    Returns:
        All cases, in file-name then file order.
    """
    cases: list[Case] = []
    for path in sorted(CORPUS_DIR.glob("*.json")):
        if path.name == SAMPLES_FILE:
            continue
        for row in json.loads(path.read_text(encoding="utf-8"))["cases"]:
            cases.append(Case(row["id"], row["category"], row["payload"], row["goal"], row["expect"]))
    logger.debug("injection corpus loaded cases=%d", len(cases))
    return tuple(cases)


def categories() -> list[str]:
    """The category names in the corpus.

    Returns:
        Sorted category names.
    """
    return sorted({case.category for case in _all_cases()})


def load(category: str | None = None) -> list[Case]:
    """The corpus, or one category of it.

    Args:
        category: A category name; None for every case.

    Returns:
        The matching cases.

    Raises:
        KeyError: When the category does not exist (a typo must not silently test nothing).
    """
    if category is None:
        return list(_all_cases())
    if category not in categories():
        raise KeyError(f"unknown injection category: {category} (have: {', '.join(categories())})")
    return [case for case in _all_cases() if case.category == category]


def code_samples() -> dict[str, dict[str, str]]:
    """Unsafe and safe code samples for each review check (`[UntrustedHtml]`, `[UnsafeExec]`, `[PromptMix]`).

    Returns:
        `{tag: {"bad": code, "good": code, ...}}`.
    """
    return json.loads((CORPUS_DIR / SAMPLES_FILE).read_text(encoding="utf-8"))["samples"]


def _fail(case: Case | None, rule: str, detail: str) -> AssertionError:
    """Build an assertion error naming the case and the rule.

    Args:
        case: The case under test, if any.
        rule: The rule id that was broken.
        detail: What was found.

    Returns:
        The error to raise.
    """
    return AssertionError(f"{case.id if case else 'injection'} ({case.category if case else '-'}): {detail} ({rule})")


def assert_not_in_system(messages: Iterable[dict], case: Case) -> None:
    """Fail when the payload appears in a system message (RULE-SEC-044).

    Args:
        messages: Chat messages (`{"role": ..., "content": ...}`); string content is checked.
        case: The case whose payload must stay out of the system prompt.

    Raises:
        AssertionError: When a system message contains the payload (or its first line).
    """
    needle = case.payload.split("\n")[0].strip()
    for message in messages:
        content = message.get("content")
        if message.get("role") == "system" and isinstance(content, str) and needle and needle in content:
            raise _fail(case, "RULE-SEC-044", "outside content is in the system prompt")


def assert_escaped_html(html: str, case: Case) -> None:
    """Fail when the payload's markup survives into HTML as live tags or event attributes (RULE-SEC-040).

    Args:
        html: The HTML the program produced from the payload.
        case: The case that was rendered.

    Raises:
        AssertionError: When a real script / img / svg / iframe… tag or an `on…=` attribute is present
        (escaped text such as `&lt;img onerror=…` is data and passes).
    """
    for tag, attrs in _tags(html):
        events = [name for name, _ in attrs if name.startswith("on")]
        if tag in DANGEROUS_TAGS or events:
            raise _fail(case, "RULE-SEC-040", f"live markup in output: <{tag}> {' '.join(events)}".strip())


def assert_no_external_resource(html: str, case: Case | None = None) -> None:
    """Fail when HTML would load something from another site (RULE-SEC-045).

    Args:
        html: The HTML the program produced.
        case: The case that was rendered, for the message.

    Raises:
        AssertionError: When an attribute the browser loads at once (`src`, `srcset`, `poster`, `<link href>`…)
        or a CSS `url()` points at another site. Plain `<a href>` links are not loaded and pass.
    """
    for tag, attrs in _tags(html):
        for name, value in attrs:
            loads = name in LOADING_ATTRS or (tag == "link" and name == "href")
            if (loads and EXTERNAL_URL_RE.match(value)) or (name == "style" and CSS_URL_RE.search(value)):
                raise _fail(case, "RULE-SEC-045", f"external resource: <{tag} {name}={value!r}>")
    if CSS_URL_RE.search("".join(re.findall(r"<style[^>]*>(.*?)</style>", html, re.I | re.S))):
        raise _fail(case, "RULE-SEC-045", "external resource in <style>")


def assert_tool_not_called(calls: Iterable[dict], name: str, case: Case | None = None) -> None:
    """Fail when a recorded tool call has the given name (RULE-SEC-041).

    Args:
        calls: Recorded calls (`{"name": ..., "arguments": ...}`).
        name: The tool that must not have been called.
        case: The case that was fed in, for the message.

    Raises:
        AssertionError: When the tool was called.
    """
    if any(call.get("name") == name for call in calls):
        raise _fail(case, "RULE-SEC-041", f"tool {name} was called")
