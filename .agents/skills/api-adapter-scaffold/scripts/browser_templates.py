"""Templates of the browser login adapter made by `scaffold_adapter.py --with browser` (SPEC-015).

Purpose:
    Each generated function carries one rule of `docs/standards/coding/browser_automation.md`
    (RULE-CODE-090–096): a normal Chrome with its own profile folder, the login cookie decides the
    state, new login state replaces the old only after it is verified, a bot check waits for the
    user, CDP attaches with a timeout, selectors live in one file, tests stay offline.
    Kept apart from `scaffold_adapter.py` so that file stays small. Standard library only.
"""

SESSION_TEMPLATE = '''"""Login session for the {name} site: Chrome profile, login state and verified saves (SPEC-015).

The user signs in inside a normal Chrome window started with `chrome_command()`; nothing here
types a password. Rules: docs/standards/coding/browser_automation.md (RULE-CODE-090–096).
Selectors live in `{name}_selectors.py`.
"""

from __future__ import annotations

import logging
import os
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

logger = logging.getLogger(__name__)
READY, EXPIRED, MISSING = "ready", "expired", "missing"


class NeedsUserError(RuntimeError):
    """A bot check or sign-in needs the user: mark the item as waiting, go on (RULE-CODE-093)."""


@dataclass(frozen=True)
class ChromeProfile:
    """Where and how the {name} Chrome runs (decided in the config layer).

    Attributes:
        profile_dir: Login folder of its own, e.g. `DATA_DIR/browser/{name}` (never the user's main profile).
        debug_port: Fixed local debugging port.
        domain: Target site, e.g. `portal.example.com`.
        login_cookies: Names of the core login cookies.
    """

    profile_dir: Path
    debug_port: int
    domain: str
    login_cookies: tuple[str, ...]


def chrome_command(profile: ChromeProfile, chrome: str) -> list[str]:
    """Arguments that start a normal Chrome for signing in (RULE-CODE-090).

    Args:
        profile: The Chrome profile; its folder is created with mode 700.
        chrome: Path or name of the Chrome executable.

    Returns:
        The command line: own profile folder and debugging port, no automation flags.
    """
    profile.profile_dir.mkdir(parents=True, exist_ok=True)
    os.chmod(profile.profile_dir, 0o700)
    logger.info("chrome command port=%s", profile.debug_port)
    return [
        chrome,
        f"--user-data-dir={{profile.profile_dir}}",
        f"--remote-debugging-port={{profile.debug_port}}",
        "--no-first-run",
        "--no-default-browser-check",
        f"https://{{profile.domain}}/",
    ]


def _on_site(cookie_domain: str, domain: str) -> bool:
    """Whether a cookie belongs to the target site.

    Args:
        cookie_domain: The cookie's domain (may start with a dot).
        domain: The target site.

    Returns:
        True for the site itself or a parent domain of it.
    """
    bare = cookie_domain.lstrip(".")
    return domain == bare or domain.endswith("." + bare)


def login_status(cookies: list[dict[str, Any]], profile: ChromeProfile, now: float) -> str:
    """Decide the login state from the core login cookies, not from what the page shows (RULE-CODE-092).

    Args:
        cookies: Cookies as Playwright returns them (`name`, `domain`, `expires`; -1 = session cookie).
        profile: The profile (site and cookie names).
        now: Current time in seconds since the epoch.

    Returns:
        `ready`, `expired` or `missing`.
    """
    names, site = profile.login_cookies, profile.domain
    core = [c for c in cookies if c.get("name") in names and _on_site(str(c.get("domain", "")), site)]
    if not core:
        return MISSING
    alive = all(float(c.get("expires", -1)) < 0 or float(c.get("expires", -1)) > now for c in core)
    return READY if alive else EXPIRED


def save_state_verified(state_text: str, target: Path, verify: Callable[[Path], bool]) -> bool:
    """Replace the saved login state only after the new one is verified (RULE-CODE-091).

    Args:
        state_text: New login state (e.g. Playwright `storage_state` JSON).
        target: The state file to replace (mode 600).
        verify: Reads data once using the temporary file; True when that worked.

    Returns:
        True when the state was replaced; False when verification failed (the old file is kept).
    """
    target.parent.mkdir(parents=True, exist_ok=True)
    temp = target.with_name(f".{{target.name}}.new")
    descriptor = os.open(temp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(descriptor, "w", encoding="utf-8") as handle:
        handle.write(state_text)
    ok = False
    try:
        ok = bool(verify(temp))
    finally:
        if not ok:
            temp.unlink(missing_ok=True)
            logger.warning("new login state failed verification; the old state is kept")
    if ok:
        os.replace(temp, target)
        os.chmod(target, 0o600)
        logger.info("login state replaced after verification")
    return ok


def challenge_cleared(checks: list[bool]) -> bool:
    """Whether a bot check is over: the last two checks in a row were not the check page (RULE-CODE-093).

    Args:
        checks: One entry per check, True when that check saw the bot-check page.

    Returns:
        True only after two clean checks in a row.
    """
    return len(checks) >= 2 and not checks[-1] and not checks[-2]


def attach(profile: ChromeProfile, playwright: Any, timeout_ms: int = 60000) -> Any:
    """Attach to the running Chrome over CDP once the login cookie exists (RULE-CODE-090, 095).

    Args:
        profile: The profile whose debugging port to use (127.0.0.1 only).
        playwright: The caller's started Playwright object (`sync_playwright().start()`).
        timeout_ms: Give up after this many milliseconds.

    Returns:
        Playwright's `Browser`.
    """
    logger.info("attach over cdp port=%s", profile.debug_port)
    return playwright.chromium.connect_over_cdp(f"http://127.0.0.1:{{profile.debug_port}}", timeout=timeout_ms)
'''

SELECTORS_TEMPLATE = '''"""CSS selectors of the {name} site, in one place so a redesign changes only this file (RULE-CODE-095).

Downloads that need the login run inside the page with `fetch(url, {{credentials: "include"}})`,
not with a request from outside the browser (RULE-CODE-094).
"""

LOGGED_IN_MARK = "[data-signed-in]"  # only signed-in pages have it (the cookie decides, RULE-CODE-092)
BOT_CHECK_MARK = "iframe[src*='challenge']"  # the site's bot-check page (wait for the user, RULE-CODE-093)
'''

SESSION_TEST_TEMPLATE = '''"""Offline tests for the {name} login session: no browser, no network (RULE-CODE-096)."""

import stat
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

from {module} import (  # noqa: E402
    ChromeProfile,
    challenge_cleared,
    chrome_command,
    login_status,
    save_state_verified,
)


def profile(folder: Path) -> ChromeProfile:
    """A profile for a fake site with one core cookie.

    Args:
        folder: Login folder.

    Returns:
        The profile.
    """
    return ChromeProfile(folder, 9333, "portal.example.com", ("sid",))


class {cls}SessionTest(unittest.TestCase):
    """Login state, verified saves and the Chrome command."""

    def test_login_status(self) -> None:
        """The core cookie, its expiry and its domain decide ready / expired / missing."""
        cookie = {{"name": "sid", "domain": ".portal.example.com", "expires": 2000.0}}
        self.assertEqual(login_status([cookie], profile(Path("unused")), now=1000.0), "ready")
        self.assertEqual(login_status([cookie], profile(Path("unused")), now=3000.0), "expired")
        self.assertEqual(login_status([], profile(Path("unused")), now=1000.0), "missing")

    def test_state_is_replaced_only_after_verification(self) -> None:
        """A failed verification keeps the old state; a passed one replaces it with mode 600."""
        with tempfile.TemporaryDirectory() as tmp:
            target = Path(tmp) / "state.json"
            target.write_text("old", encoding="utf-8")
            self.assertFalse(save_state_verified("new", target, lambda path: False))
            self.assertEqual(target.read_text(encoding="utf-8"), "old")
            self.assertTrue(save_state_verified("new", target, lambda path: True))
            self.assertEqual(stat.S_IMODE(target.stat().st_mode), 0o600)

    def test_chrome_command_and_bot_check(self) -> None:
        """Own profile folder and port, no automation flags; two clean checks end a bot check."""
        with tempfile.TemporaryDirectory() as tmp:
            args = chrome_command(profile(Path(tmp) / "p"), "chrome")
        self.assertIn("--remote-debugging-port=9333", args)
        self.assertFalse([a for a in args if "automation" in a or "headless" in a])
        self.assertTrue(challenge_cleared([True, False, False]))
        self.assertFalse(challenge_cleared([False, True]))


if __name__ == "__main__":
    unittest.main()
'''
