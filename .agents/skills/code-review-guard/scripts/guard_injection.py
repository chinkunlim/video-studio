"""Prompt injection checks for code-review-guard (SPEC-019 R6–R9).

Purpose:
    Text a model reads or writes can carry instructions, so it is treated as untrusted data
    (docs/standards/security/prompt_injection.md). These checks look at how code is written, not at
    where the data comes from (no taint tracking), so any dynamic value is reported:
      - [UntrustedHtml] RULE-SEC-040: dynamic content written as HTML (`innerHTML`, `outerHTML`,
        `insertAdjacentHTML`, `document.write`) in JS/TS files and in `<script>` of HTML pages; templates
        whose `${…}` all call `esc()`/`escHtml()` count as escaped (checked one line at a time).
      - [UnsafeExec] RULE-SEC-042: dynamic `eval`/`exec`/`compile`, `os.system`/`os.popen`,
        `subprocess` with `shell=True`, and SQL built with f-strings, `%`, `.format` or `+`.
      - [PromptMix] RULE-SEC-044: dynamic text in a system prompt of an LLM call.
    `apply_allow()` honours `# guard: allow[Tag] <reason>` (or `//`) on the reported line; an allow
    comment without a reason keeps the finding. Each check returns `(severity, line, message)`.
"""

from __future__ import annotations

import ast
import logging
import re

logger = logging.getLogger(__name__)

SCRIPT_EXTS = (".js", ".mjs", ".cjs", ".ts", ".tsx", ".jsx")
SAFE_HELPER = "safe.js"  # the escaping helper itself writes innerHTML on purpose
HTML_SINK_RE = re.compile(
    r"\.(?:innerHTML|outerHTML)\s*=(?!=)\s*(?P<assign>[^;\n]*)"
    r"|(?:insertAdjacentHTML\s*\(\s*(?:'[^']*'|\"[^\"]*\"|`[^`]*`)\s*,|document\.write(?:ln)?\s*\()\s*(?P<arg>[^;\n]*)")
TEMPLATE_RE = re.compile(r"`(?:[^`$\\]|\\.|\$\{[^}]*\}|\$(?!\{))*`")
INTERP_RE = re.compile(r"\$\{([^}]*)\}")
ESCAPED_RE = re.compile(r"(?:esc|escHtml)\(.*\)")
STRING_RE = re.compile(r"'(?:[^'\\]|\\.)*'|\"(?:[^\"\\]|\\.)*\"")
MAP_RE = re.compile(r"[\w$.]+\.map\(\s*\(?[\w$, ]*\)?\s*=>")
SCRIPT_BLOCK_RE = re.compile(r"<script\b[^>]*>(.*?)</script>", re.S | re.I)
ALLOW_RE = re.compile(r"(?:#|//)\s*guard:\s*allow\[(?P<tag>\w+)\](?P<reason>[^\n]*)")
EXEC_CALLS = {"eval", "exec", "compile"}
OS_CALLS = {"os.system", "os.popen"}
SUBPROCESS_CALLS = {"run", "call", "check_call", "check_output", "Popen"}
SQL_METHODS = {"execute", "executemany", "executescript"}
LLM_CALL_SUFFIXES = ("messages.create", "messages.stream", "chat.completions.create", "responses.create",
                     "generate_content", "ollama.chat")


def _escaped_template(match: re.Match[str]) -> str:
    """Replace a template literal by nothing when every `${…}` in it is escaped, else keep a marker.

    Args:
        match: A `TEMPLATE_RE` match.

    Returns:
        An empty string for a safe template, `UNSAFE` otherwise.
    """
    parts = INTERP_RE.findall(match.group(0))
    return "" if all(ESCAPED_RE.fullmatch(p.strip()) for p in parts) else "UNSAFE"


def _is_literal_js(expr: str) -> bool:
    """Tell whether a JS expression only produces literal text or escaped values.

    Quoted strings and templates whose `${…}` all call `esc(...)`/`escHtml(...)` are removed; what is
    left may only be the scaffolding of `list.map((x) => …).join("")` and `||`/`?`/`:`. A bare variable
    (`el.innerHTML = reply`) or string concatenation with a variable stays and makes it unsafe.

    Args:
        expr: The text right of `=` or the HTML argument, up to `;` or the line end.

    Returns:
        True when the HTML can only contain literal or escaped text.
    """
    value = expr.strip()
    if value.startswith(("esc(", "escHtml(")) and value.endswith(")"):
        return True
    rest = STRING_RE.sub("", TEMPLATE_RE.sub(_escaped_template, value))
    rest = MAP_RE.sub("", rest).replace(".join()", "")
    return re.fullmatch(r"[\s()|?:]*", rest) is not None


def _js_lines(text: str, rel: str) -> list[tuple[int, str]]:
    """The script lines of a file with their 1-based numbers.

    Args:
        text: File contents.
        rel: Repo-relative path; its suffix decides whether the whole file or only `<script>` is code.

    Returns:
        `(line number, line)` pairs; empty for other file types.
    """
    lines = text.splitlines()
    if rel.endswith(SCRIPT_EXTS):
        return list(enumerate(lines, 1))
    if not rel.lower().endswith((".html", ".htm")):
        return []
    picked: list[tuple[int, str]] = []
    for block in SCRIPT_BLOCK_RE.finditer(text):
        first = text.count("\n", 0, block.start(1)) + 1
        picked += list(enumerate(block.group(1).splitlines(), first))
    return picked


def untrusted_html_issues(text: str, rel: str) -> list[tuple[str, int, str]]:
    """Find dynamic content written as HTML (RULE-SEC-040).

    Args:
        text: File contents.
        rel: Repo-relative path (`safe.js` and non-script files are skipped).

    Returns:
        Findings.
    """
    if rel.rsplit("/", 1)[-1] == SAFE_HELPER:
        return []
    found = []
    for number, line in _js_lines(text, rel):
        for match in HTML_SINK_RE.finditer(line):
            expr = match.group("assign") if match.group("assign") is not None else match.group("arg")
            if not _is_literal_js(expr):
                found.append(("IMPORTANT", number, "[UntrustedHtml] 不可信內容寫進 HTML；文字用 textContent，HTML 用 "
                              "safe.js 的 escHtml／renderUntrusted（RULE-SEC-040）"))
    return found


def _dotted(node: ast.AST) -> str:
    """Render a call target such as `client.messages.create`.

    Args:
        node: The `func` of an `ast.Call`.

    Returns:
        The dotted name, or an empty string when it is not a plain name chain.
    """
    parts = []
    while isinstance(node, ast.Attribute):
        parts.append(node.attr)
        node = node.value
    if isinstance(node, ast.Name):
        parts.append(node.id)
        return ".".join(reversed(parts))
    if isinstance(node, ast.Call):  # e.g. get_client().messages.create
        return ".".join(reversed(parts))
    return ""


def _is_dynamic_text(node: ast.AST | None) -> bool:
    """Tell whether an expression builds a string from values (f-string, `%`, `.format`, `+`).

    Args:
        node: The expression.

    Returns:
        True when the string is built at run time from something that is not a constant.
    """
    if isinstance(node, ast.JoinedStr):
        return any(isinstance(v, ast.FormattedValue) for v in node.values)
    if isinstance(node, ast.BinOp) and isinstance(node.op, (ast.Mod, ast.Add)):
        return not (isinstance(node.left, ast.Constant) and isinstance(node.right, ast.Constant))
    if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr == "format":
        return bool(node.args or node.keywords)
    return False


def _keyword(call: ast.Call, name: str) -> ast.AST | None:
    """The value of a keyword argument.

    Args:
        call: The call.
        name: The keyword name.

    Returns:
        The value node, or None when it is not passed.
    """
    return next((kw.value for kw in call.keywords if kw.arg == name), None)


def _is_constant(node: ast.AST | None) -> bool:
    """Tell whether an argument is a constant (or missing).

    Args:
        node: The argument.

    Returns:
        True for None (not passed) or an `ast.Constant`.
    """
    return node is None or isinstance(node, ast.Constant)


def _exec_reason(call: ast.Call) -> str:
    """Say why a call runs dynamic code, a shell command or SQL.

    Args:
        call: A call node.

    Returns:
        A short reason, or an empty string when the call is fine.
    """
    name = _dotted(call.func)
    first = call.args[0] if call.args else None
    short = name.rsplit(".", 1)[-1]
    if name in EXEC_CALLS and not _is_constant(first):
        return f"`{name}()` 執行動態內容；改用明確的解析（json、ast.literal_eval）或對照表"
    if name in OS_CALLS and not _is_constant(first):
        return f"`{name}()` 的指令是動態字串；改用 subprocess 加參數串列"
    if short in SUBPROCESS_CALLS and name.startswith("subprocess."):
        shell = _keyword(call, "shell")
        if isinstance(shell, ast.Constant) and shell.value is True and not _is_constant(first):
            return "subprocess 帶 shell=True 且指令是動態字串；改用參數串列、不要 shell"
    if isinstance(call.func, ast.Attribute) and call.func.attr in SQL_METHODS and _is_dynamic_text(first):
        return f"`{call.func.attr}()` 的 SQL 用字串組出來；改用參數化查詢（?／%s 加參數）"
    return ""


def unsafe_exec_issues(tree: ast.Module) -> list[tuple[str, int, str]]:
    """Find dynamic code, shell commands and SQL built from strings (RULE-SEC-042).

    Args:
        tree: Parsed module.

    Returns:
        Findings.
    """
    found = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Call):
            reason = _exec_reason(node)
            if reason:
                found.append(("IMPORTANT", node.lineno, f"[UnsafeExec] {reason}（RULE-SEC-042）"))
    return sorted(found, key=lambda item: item[1])


def _system_messages(call: ast.Call) -> list[ast.AST]:
    """The `content` values of `{"role": "system", ...}` dicts in a literal `messages=[...]`.

    Args:
        call: An LLM call.

    Returns:
        The content nodes.
    """
    messages = _keyword(call, "messages")
    if not isinstance(messages, (ast.List, ast.Tuple)):
        return []
    contents = []
    for item in messages.elts:
        if not isinstance(item, ast.Dict):
            continue
        pairs = {k.value: v for k, v in zip(item.keys, item.values, strict=True) if isinstance(k, ast.Constant)}
        role = pairs.get("role")
        if isinstance(role, ast.Constant) and role.value == "system" and "content" in pairs:
            contents.append(pairs["content"])
    return contents


def prompt_mix_issues(tree: ast.Module) -> list[tuple[str, int, str]]:
    """Find dynamic text in the system prompt of an LLM call (RULE-SEC-044).

    Args:
        tree: Parsed module.

    Returns:
        Findings.
    """
    found = []
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue
        name = _dotted(node.func)
        if not name.endswith(LLM_CALL_SUFFIXES):
            continue
        if _is_dynamic_text(_keyword(node, "system")) or any(_is_dynamic_text(c) for c in _system_messages(node)):
            found.append(("IMPORTANT", node.lineno, "[PromptMix] system prompt 含動態內容；system 只放固定指令，外部內容放 "
                          "user 訊息並用標記（例如 <document>…</document>）包住（RULE-SEC-044）"))
    return found


def apply_allow(issues: list[tuple[str, int, str]], text: str) -> list[tuple[str, int, str]]:
    """Drop findings whose line carries `guard: allow[<Tag>] <reason>` for their own tag (SPEC-019 R9).

    Args:
        issues: Findings from the checks above.
        text: File contents (to read each reported line).

    Returns:
        The remaining findings; an allow comment without a reason keeps the finding and says a reason is needed.
    """
    lines = text.splitlines()
    kept = []
    for sev, number, msg in issues:
        tag = msg[1:msg.index("]")] if msg.startswith("[") else ""
        line = lines[number - 1] if 0 < number <= len(lines) else ""
        allow = next((m for m in ALLOW_RE.finditer(line) if m.group("tag") == tag), None)
        if allow and allow.group("reason").strip():
            logger.info("allowed %s on line %d", tag, number)
            continue
        kept.append((sev, number, msg + ("；行內例外要寫理由：guard: allow[" + tag + "] <理由>" if allow else "")))
    return kept
