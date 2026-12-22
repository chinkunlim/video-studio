#!/usr/bin/env python3
"""`agentctl resource new <name>` — scaffold one resource through every layer at once (SPEC-003 R8.19, S41).

Purpose:
    Boilerplate is generated, the agent only writes business logic. For a `--with api` Python
    project this creates, for `<name>` (e.g. `notes`):
      domain/<name>.py              Item type and the store Protocol
      adapters/<name>_store.py      JSON-file store in DATA_DIR (swap for a database repository later)
      services/<name>.py            list / create / delete with input checks (the business logic)
      entrypoints/http/routes_<name>.py   GET/POST/DELETE, tagged `tools` (Open WebUI OpenAPI)
      entrypoints/mcp_tools_<name>.py     MCP tools; create and delete need `confirm=true`
      web/api_<name>.js             front-end calls through apiJson()
      tests/test_<name>.py          service, HTTP and MCP-confirm tests
    and adds the name to `entrypoints/resources.py`, so the API, MCP and web page get it together.

Usage:
    python3 scripts/agentctl.py resource new notes
    python3 scripts/agentctl.py resource new notes --dry-run
"""
from __future__ import annotations

import argparse
import logging
import os
from pathlib import Path
import re
import subprocess
import sys

FW = Path(__file__).resolve().parents[1]  # the framework's .agents folder: the project's own, or a shared copy (SPEC-009)
ROOT = FW.parent if (FW / "project.toml").is_file() else Path(os.environ.get("AGENTCTL_PROJECT_ROOT") or FW.parent).resolve()  # SPEC-009 R1.1
sys.path.insert(0, str(FW / "lib"))

from project_config import load_config  # noqa: E402

logger = logging.getLogger(__name__)

DOMAIN = '''"""__TITLE__ items and the store they live in (domain types; no I/O)."""

from __future__ import annotations

import logging
from dataclasses import dataclass
from typing import Protocol

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class __CLASS__Item:
    """One __NAME__ item.

    Attributes:
        id: Item id.
        title: Short text.
    """

    id: int
    title: str


class __CLASS__Store(Protocol):
    """Where __NAME__ items are kept (the services depend on this, not on a file or database)."""

    def all(self) -> list[__CLASS__Item]:
        """Every item.

        Returns:
            Items in creation order.
        """
        ...

    def add(self, title: str) -> __CLASS__Item:
        """Store a new item.

        Args:
            title: Its text.

        Returns:
            The stored item.
        """
        ...

    def remove(self, item_id: int) -> bool:
        """Delete an item.

        Args:
            item_id: Item id.

        Returns:
            True when it existed.
        """
        ...
'''

STORE = '''"""JSON-file store for __NAME__ in DATA_DIR (replace with a database repository when needed)."""

from __future__ import annotations

import json
import logging
from pathlib import Path

from __PKG__.domain.__NAME__ import __CLASS__Item

logger = logging.getLogger(__name__)


class Json__CLASS__Store:
    """Keeps __NAME__ items in `<DATA_DIR>/__NAME__.json`."""

    def __init__(self, path: Path) -> None:
        """Use one JSON file.

        Args:
            path: File path (created on first write).
        """
        self.path = path

    def all(self) -> list[__CLASS__Item]:
        """Every item.

        Returns:
            Items in creation order.
        """
        if not self.path.is_file():
            return []
        return [__CLASS__Item(**row) for row in json.loads(self.path.read_text(encoding="utf-8"))]

    def add(self, title: str) -> __CLASS__Item:
        """Store a new item.

        Args:
            title: Its text.

        Returns:
            The stored item.
        """
        items = self.all()
        item = __CLASS__Item(id=max((i.id for i in items), default=0) + 1, title=title)
        self._save([*items, item])
        return item

    def remove(self, item_id: int) -> bool:
        """Delete an item.

        Args:
            item_id: Item id.

        Returns:
            True when it existed.
        """
        items = self.all()
        kept = [i for i in items if i.id != item_id]
        self._save(kept)
        return len(kept) != len(items)

    def _save(self, items: list[__CLASS__Item]) -> None:
        """Write the file atomically (temporary file, then rename).

        Args:
            items: Items to keep.
        """
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps([vars(i) for i in items], ensure_ascii=False, indent=1), encoding="utf-8")
        tmp.replace(self.path)
        logger.debug("saved %d __NAME__ items", len(items))
'''

SERVICE = '''"""__TITLE__ business logic: write the project's rules here (the HTTP, MCP and web layers only call these)."""

from __future__ import annotations

import logging

from __PKG__.domain.__NAME__ import __CLASS__Item, __CLASS__Store
from __PKG__.domain.errors import InvalidInput, NotFound

logger = logging.getLogger(__name__)
MAX_TITLE = 200


def list___NAME__(store: __CLASS__Store) -> list[__CLASS__Item]:
    """Every item.

    Args:
        store: Where items are kept.

    Returns:
        Items in creation order.
    """
    return store.all()


def create___SINGULAR__(store: __CLASS__Store, title: str) -> __CLASS__Item:
    """Create an item after checking its title.

    Args:
        store: Where items are kept.
        title: Item text.

    Returns:
        The new item.

    Raises:
        InvalidInput: When the title is empty or too long.
    """
    clean = title.strip()
    if not clean or len(clean) > MAX_TITLE:
        raise InvalidInput(f"標題要 1～{MAX_TITLE} 個字", "輸入一段簡短的文字")
    item = store.add(clean)
    logger.info("__NAME__ created id=%s", item.id)
    return item


def delete___SINGULAR__(store: __CLASS__Store, item_id: int) -> None:
    """Delete an item.

    Args:
        store: Where items are kept.
        item_id: Item id.

    Raises:
        NotFound: When it does not exist.
    """
    if not store.remove(item_id):
        raise NotFound(f"找不到編號 {item_id}", "先列出項目確認編號")
    logger.info("__NAME__ deleted id=%s", item_id)
'''

ROUTES = '''"""HTTP routes for __NAME__ (tagged `tools`, so they appear in /openapi.tools.json for Open WebUI)."""

from __future__ import annotations

import logging
from collections.abc import Callable

from fastapi import APIRouter
from pydantic import BaseModel

from __PKG__.adapters.__NAME___store import Json__CLASS__Store
from __PKG__.entrypoints.composition import Container
from __PKG__.services.__NAME__ import create___SINGULAR__, delete___SINGULAR__, list___NAME__

logger = logging.getLogger(__name__)


class __CLASS__In(BaseModel):
    """Body of `POST /__NAME__`.

    Attributes:
        title: Item text.
    """

    title: str


class __CLASS__Out(BaseModel):
    """One item in responses.

    Attributes:
        id: Item id.
        title: Item text.
    """

    id: int
    title: str


def build_router(container: Container) -> APIRouter:
    """Routes for listing, creating and deleting __NAME__.

    Args:
        container: Shared objects (settings give the data folder).

    Returns:
        Router mounted by `install_platform()`.
    """
    store = Json__CLASS__Store(container.config.resources_dir / "__NAME__.json")
    router = APIRouter(prefix="/__NAME__", tags=["tools"])
    router.add_api_route("", lister(store), methods=["GET"], response_model=list[__CLASS__Out], name="list___NAME__")
    router.add_api_route("", creator(store), methods=["POST"], response_model=__CLASS__Out, status_code=201,
                         name="create___SINGULAR__")
    router.add_api_route("/{item_id}", deleter(store), methods=["DELETE"], status_code=204, name="delete___SINGULAR__")
    return router


def lister(store: Json__CLASS__Store) -> Callable[[], list[__CLASS__Out]]:
    """Build `GET /__NAME__`.

    Args:
        store: Item store.

    Returns:
        Route function.
    """

    def list_route() -> list[__CLASS__Out]:
        """List every item.

        Returns:
            Items.
        """
        return [__CLASS__Out(id=i.id, title=i.title) for i in list___NAME__(store)]

    return list_route


def creator(store: Json__CLASS__Store) -> Callable[[__CLASS__In], __CLASS__Out]:
    """Build `POST /__NAME__`.

    Args:
        store: Item store.

    Returns:
        Route function.
    """

    def create_route(body: __CLASS__In) -> __CLASS__Out:
        """Create an item.

        Args:
            body: Item text.

        Returns:
            The new item.
        """
        item = create___SINGULAR__(store, body.title)
        return __CLASS__Out(id=item.id, title=item.title)

    return create_route


def deleter(store: Json__CLASS__Store) -> Callable[[int], None]:
    """Build `DELETE /__NAME__/{item_id}`.

    Args:
        store: Item store.

    Returns:
        Route function.
    """

    def delete_route(item_id: int) -> None:
        """Delete an item.

        Args:
            item_id: Item id.
        """
        delete___SINGULAR__(store, item_id)

    return delete_route
'''

MCP_TOOLS = '''"""MCP tools for __NAME__: reading is free, creating and deleting need `confirm=true` (SPEC-003 R5.1)."""

from __future__ import annotations

import logging
from collections.abc import Callable
from typing import Any

from mcp.server import MCPServer

from __PKG__.adapters.__NAME___store import Json__CLASS__Store
from __PKG__.entrypoints.composition import Container
from __PKG__.entrypoints.mcp_confirm import done, needs_confirm
from __PKG__.services.__NAME__ import create___SINGULAR__, delete___SINGULAR__, list___NAME__

logger = logging.getLogger(__name__)


def register(server: MCPServer[Any], container: Container) -> None:
    """Add the __NAME__ tools to the MCP server.

    Args:
        server: The MCP server.
        container: Shared objects (settings give the data folder).
    """
    store = Json__CLASS__Store(container.config.resources_dir / "__NAME__.json")
    server.tool(name="list___NAME__")(lister(store))
    server.tool(name="create___SINGULAR__")(creator(store))
    server.tool(name="delete___SINGULAR__")(deleter(store))
    logger.debug("mcp tools registered for __NAME__")


def lister(store: Json__CLASS__Store) -> Callable[[], list[dict[str, Any]]]:
    """Build the read-only list tool.

    Args:
        store: Item store.

    Returns:
        Tool function.
    """

    def list_tool() -> list[dict[str, Any]]:
        """List every __NAME__ item (read only).

        Returns:
            Items as `{id, title}`.
        """
        return [vars(i) for i in list___NAME__(store)]

    return list_tool


def creator(store: Json__CLASS__Store) -> Callable[[str, bool], dict[str, Any]]:
    """Build the create tool (needs confirm).

    Args:
        store: Item store.

    Returns:
        Tool function.
    """

    def create_tool(title: str, confirm: bool = False) -> dict[str, Any]:
        """Create a __NAME__ item; call with confirm=true only after the user agreed.

        Args:
            title: Item text.
            confirm: The user approved this change.

        Returns:
            `needs_confirm` with a preview, or `done` with the new item.
        """
        if not confirm:
            return needs_confirm(f"create __SINGULAR__ '{title}'", {"title": title})
        return done("create __SINGULAR__", vars(create___SINGULAR__(store, title)))

    return create_tool


def deleter(store: Json__CLASS__Store) -> Callable[[int, bool], dict[str, Any]]:
    """Build the delete tool (needs confirm).

    Args:
        store: Item store.

    Returns:
        Tool function.
    """

    def delete_tool(item_id: int, confirm: bool = False) -> dict[str, Any]:
        """Delete a __NAME__ item; call with confirm=true only after the user agreed.

        Args:
            item_id: Item id.
            confirm: The user approved this change.

        Returns:
            `needs_confirm` with a preview, or `done`.
        """
        if not confirm:
            return needs_confirm(f"delete __SINGULAR__ {item_id}", {"id": item_id})
        delete___SINGULAR__(store, item_id)
        return done(f"delete __SINGULAR__ {item_id}", {"id": item_id})

    return delete_tool
'''

WEB_API = '''// @ts-check
/**
 * @file Front-end calls for __NAME__ (generated by `agentctl resource new __NAME__`).
 */
import { apiJson } from "./api_client.js";

/**
 * List every __NAME__ item.
 * @returns {Promise<Array<{id: number, title: string}>>} Items.
 */
export function list__CLASS__() {
  return apiJson("/__NAME__");
}

/**
 * Create a __NAME__ item.
 * @param {string} title Item text.
 * @returns {Promise<{id: number, title: string}>} The new item.
 */
export function create__CLASS__(title) {
  return apiJson("/__NAME__", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ title }) });
}

/**
 * Delete a __NAME__ item.
 * @param {number} id Item id.
 * @returns {Promise<void>}
 */
export async function delete__CLASS__(id) {
  await apiJson(`/__NAME__/${id}`, { method: "DELETE" });
}
'''

TEST = '''"""Tests for the __NAME__ resource: service rules, HTTP routes and MCP confirm (generated; extend them)."""

from __future__ import annotations

import tempfile
import unittest
from dataclasses import replace
from pathlib import Path
from typing import Any

from fastapi.testclient import TestClient

from __PKG__.adapters.__NAME___store import Json__CLASS__Store
from __PKG__.config.settings import AppConfig
from __PKG__.domain.errors import InvalidInput, NotFound
from __PKG__.entrypoints.composition import Container
from __PKG__.entrypoints.http.app import create_app
from __PKG__.entrypoints.mcp_tools___NAME__ import register
from __PKG__.services.__NAME__ import create___SINGULAR__, delete___SINGULAR__, list___NAME__
__DB_IMPORTS__

class FakeServer:
    """Collects the functions registered with `@server.tool()`."""

    def __init__(self) -> None:
        """Start with no tools."""
        self.tools: dict[str, Any] = {}

    def tool(self, name: str = "") -> Any:
        """Decorator that records a tool.

        Args:
            name: Tool name (the function name when empty).

        Returns:
            The decorator.
        """

        def wrap(func: Any) -> Any:
            """Record `func` under its name.

            Args:
                func: Tool function.

            Returns:
                The same function.
            """
            self.tools[name or func.__name__] = func
            return func

        return wrap


class __CLASS__Test(unittest.TestCase):
    """Behaviour of the __NAME__ resource."""

    def setUp(self) -> None:
        """A temporary data folder."""
        self.tmp = tempfile.TemporaryDirectory()
        self.config = replace(AppConfig(app_env="test"), data_dir=Path(self.tmp.name))
        self.store = Json__CLASS__Store(self.config.resources_dir / "__NAME__.json")

    def tearDown(self) -> None:
        """Delete the folder."""
        self.tmp.cleanup()

    def test_service_rules(self) -> None:
        """Titles are checked; missing ids are reported."""
        create___SINGULAR__(self.store, "first")
        self.assertEqual([i.title for i in list___NAME__(self.store)], ["first"])
        with self.assertRaises(InvalidInput):
            create___SINGULAR__(self.store, "  ")
        with self.assertRaises(NotFound):
            delete___SINGULAR__(self.store, 99)

    def test_http_routes(self) -> None:
        """Create, list and delete over HTTP; errors use the shared format."""
        client = TestClient(create_app(self.config__DB_ARG__), base_url="http://127.0.0.1:8000")
        created = client.post("/__NAME__", json={"title": "x"})
        self.assertEqual(created.status_code, 201)
        self.assertEqual(client.get("/__NAME__").json(), [{"id": 1, "title": "x"}])
        self.assertEqual(client.post("/__NAME__", json={"title": ""}).json()["code"], "invalid_input")
        self.assertEqual(client.delete("/__NAME__/1").status_code, 204)
        self.assertEqual(client.delete("/__NAME__/1").json()["code"], "not_found")

    def test_mcp_changes_need_confirm(self) -> None:
        """Without confirm nothing changes; with confirm the item is created."""
        server = FakeServer()
        register(server, Container(self.config))  # type: ignore[arg-type]
        preview = server.tools["create___SINGULAR__"]("draft")
        self.assertEqual(preview["status"], "needs_confirm")
        self.assertEqual(list___NAME__(self.store), [])
        self.assertEqual(server.tools["create___SINGULAR__"]("draft", confirm=True)["status"], "done")
        self.assertEqual(len(list___NAME__(self.store)), 1)


if __name__ == "__main__":
    unittest.main()
'''


def singular(name: str) -> str:
    """Rough singular of a resource name (`notes` -> `note`).

    Args:
        name: Plural resource name.

    Returns:
        Singular form ("item" when the name does not end in s).
    """
    return name[:-1] if name.endswith("s") and len(name) > 1 else f"{name}_item"


def render(text: str, pkg: str, name: str, with_db: bool) -> str:
    """Fill one template.

    Args:
        text: Template text.
        pkg: Package name.
        name: Resource name.
        with_db: The app factory needs a database.

    Returns:
        Source text.
    """
    db_imports = (f"from {pkg}.adapters.db.base import Base\nfrom {pkg}.adapters.db.session import create_db_engine, "
                  "make_session_factory\n") if with_db else ""
    if with_db:
        text = text.replace("        client = TestClient(create_app(self.config__DB_ARG__)",
                            '        engine = create_db_engine("sqlite://")\n        Base.metadata.create_all(engine)\n'
                            "        client = TestClient(create_app(self.config, make_session_factory(engine))")
    words = name.split("_")
    return (text.replace("__DB_IMPORTS__", db_imports).replace("__DB_ARG__", "")
            .replace("__CLASS__", "".join(w.capitalize() for w in words)).replace("__SINGULAR__", singular(name))
            .replace("__TITLE__", " ".join(words).capitalize()).replace("__PKG__", pkg).replace("__NAME__", name))


def plan(root: Path, pkg: str, name: str) -> dict[Path, str]:
    """Files to create for a resource.

    Args:
        root: Project root.
        pkg: Package name.
        name: Resource name.

    Returns:
        Path -> template.
    """
    src = root / "src" / pkg
    files = {
        src / "domain" / f"{name}.py": DOMAIN, src / "adapters" / f"{name}_store.py": STORE,
        src / "services" / f"{name}.py": SERVICE, src / "entrypoints" / "http" / f"routes_{name}.py": ROUTES,
        src / "entrypoints" / f"mcp_tools_{name}.py": MCP_TOOLS, root / "tests" / f"test_{name}.py": TEST,
    }
    if (root / "web").is_dir():
        files[root / "web" / f"api_{name}.js"] = WEB_API
    return files


def register(root: Path, pkg: str, name: str) -> None:
    """Add the name to `RESOURCE_NAMES` in `entrypoints/resources.py`.

    Args:
        root: Project root.
        pkg: Package name.
        name: Resource name.

    Raises:
        ValueError: When the resources module has no RESOURCE_NAMES list.
    """
    path = root / "src" / pkg / "entrypoints" / "resources.py"
    text = path.read_text(encoding="utf-8")
    match = re.search(r"RESOURCE_NAMES: list\[str\] = \[([^\]]*)\]", text)
    if not match:
        raise ValueError(f"{path} 沒有 RESOURCE_NAMES 清單")
    names = [n.strip().strip("\"'") for n in match.group(1).split(",") if n.strip()]
    listed = ", ".join(f'"{n}"' for n in [*names, name])
    path.write_text(text[:match.start()] + f"RESOURCE_NAMES: list[str] = [{listed}]" + text[match.end():], encoding="utf-8")


def tidy(paths: list[Path]) -> None:
    """Sort imports and format the new Python files with the project's ruff (best effort).

    Args:
        paths: Generated Python files.
    """
    names = [str(p) for p in paths]
    for cmd in (["uv", "run", "ruff", "check", "--select", "I", "--fix", "-q", *names], ["uv", "run", "ruff", "format", "-q", *names]):
        res = subprocess.run(cmd, cwd=ROOT, capture_output=True, text=True, check=False)
        if res.returncode != 0:
            logger.warning("ruff step failed: %s", res.stderr.strip()[:300])
            print("ℹ️ 沒能自動整理 import 與格式：執行 uv run ruff check --fix . 與 uv run ruff format .")
            return


def main(argv: list[str] | None = None) -> int:
    """Command-line entry point.

    Args:
        argv: Arguments; defaults to `sys.argv[1:]`.

    Returns:
        Process exit code.
    """
    parser = argparse.ArgumentParser(description="產生一個資源：HTTP、MCP、網頁、服務、測試一次建立")
    parser.add_argument("action", choices=["new"])
    parser.add_argument("name", help="資源名稱（小寫英文、底線），例如 notes")
    parser.add_argument("--dry-run", action="store_true", help="只列出會建立的檔案")
    args = parser.parse_args(argv)
    config = load_config(ROOT)
    project = config.get("project", {})
    if project.get("stack") != "python" or "api" not in project.get("addons", []):
        print("❌ 只支援 --with api 的 Python 專案")
        return 2
    if not re.fullmatch(r"[a-z][a-z0-9_]{1,30}", args.name):
        print("❌ 名稱要小寫英文開頭，只含小寫英文、數字與底線")
        return 2
    roots = config.get("architecture", {}).get("source_roots", ["src"])
    pkg = Path(roots[0]).name
    files = plan(ROOT, pkg, args.name)
    existing = [p for p in files if p.exists()]
    if existing:
        print(f"❌ 已經存在：{', '.join(str(p.relative_to(ROOT)) for p in existing)}")
        return 1
    for path in files:
        print(f"{'（預覽）' if args.dry_run else '✅'} {path.relative_to(ROOT)}")
    if args.dry_run:
        return 0
    with_db = "db" in project.get("addons", [])
    for path, template in files.items():
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(render(template, pkg, args.name, with_db), encoding="utf-8")
    register(ROOT, pkg, args.name)
    tidy([p for p in files if p.suffix == ".py"])
    logger.info("resource %s generated", args.name)
    print(f"✅ 已登記到 entrypoints/resources.py；下一步：在 services/{args.name}.py 寫業務規則，執行 agentctl check --tests")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
