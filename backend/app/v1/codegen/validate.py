"""Static validation of a stored test_code version (Story 6.3).

The version is rendered (utils/code_render) into a temp folder and checked without ever
importing or executing it. Every check runs (no early stop); each finding is a problem:

    1. syntax     ast.parse per file
    2. ruff       `ruff check --isolated --no-cache --output-format json` (default rules); a missing,
                  hung or crashing ruff is one `ruff_unavailable` problem, never a pass
    3. allowlist  imports only re / pytest / playwright.sync_api / pages.<generated page module>; no forbidden
                  names (os, subprocess, eval, ...) and no dunder names or attributes
    4. locator    each member's (strategy, args) is a candidate of its Finding in the source
                  Inspection (its own page's, Story 6.8) with match_count == 1; a broken member
                  (Story 8.5) is skipped with a warning, never a problem

The record is appended to artifacts/test_code/{code_id}/validation.jsonl; v1/codegen is its
only writer (AD-4).
"""

import ast
import json
import subprocess
import tempfile
from pathlib import Path

from contracts import Inspection, TestCodeContent, ValidationProblem, ValidationRecord, VersionEnvelope

from app.utils import store
from app.utils.code_render import render_code
from app.utils.validation import latest_record, validation_path

RUFF_TIMEOUT_S = 30
ALLOWED_IMPORTS = frozenset({"re", "pytest", "playwright.sync_api"})
__all__ = ["broken_warnings", "latest_record", "member_line", "run_checks", "validate", "validation_path"]
FORBIDDEN_NAMES = frozenset(
    {
        "os",
        "subprocess",
        "socket",
        "sys",
        "open",
        "eval",
        "exec",
        "compile",
        "__import__",
        "getattr",
        "globals",
        "locals",
    }
)


def _problem(file: str | None, line: int | None, rule: str, message: str, member: str | None = None):
    return ValidationProblem(
        file=file, line=line if line and line >= 1 else None, rule=rule, message=message, member=member
    )


# ---------------------------------------------------------------- 1. syntax


def check_syntax(path: str, text: str) -> list[ValidationProblem]:
    try:
        ast.parse(text, filename=path)
    except SyntaxError as e:
        return [_problem(path, e.lineno, "syntax", e.msg or "invalid syntax")]
    return []


# ---------------------------------------------------------------- 2. ruff


def ruff_bin() -> str:
    """The ruff binary shipped with the `ruff` package (a runtime dependency)."""
    from ruff import find_ruff_bin

    return str(find_ruff_bin())


def check_ruff(directory: str | Path) -> list[ValidationProblem]:
    """Ruff's default rule set over every file in `directory`, ignoring any config file.

    Ruff runs with `directory` as its working directory, so the project root (and isort's
    first-party detection of `pages`) is the rendered job root, not the backend.
    """
    directory = Path(directory)
    try:
        binary = ruff_bin()
        proc = subprocess.run(
            [binary, "check", "--isolated", "--no-cache", "--output-format", "json", "."],
            cwd=directory,
            capture_output=True,
            text=True,
            encoding="utf-8",
            timeout=RUFF_TIMEOUT_S,
            check=False,
        )
    except subprocess.TimeoutExpired:
        return [_problem(None, None, "ruff_unavailable", f"ruff did not finish within {RUFF_TIMEOUT_S} s")]
    except (ImportError, OSError) as e:  # package missing, binary missing (FileNotFoundError) or not runnable
        return [_problem(None, None, "ruff_unavailable", f"ruff could not be run: {e}")]
    if proc.returncode not in (0, 1):
        detail = (proc.stderr or proc.stdout or "").strip().splitlines()
        return [
            _problem(
                None,
                None,
                "ruff_unavailable",
                f"ruff exited with code {proc.returncode}" + (f": {detail[-1]}" if detail else ""),
            )
        ]
    try:
        items = json.loads(proc.stdout or "[]")
        if not isinstance(items, list):
            raise ValueError("not a list")
    except ValueError as e:
        return [_problem(None, None, "ruff_unavailable", f"ruff output could not be read: {e}")]
    if proc.returncode == 1 and not items:
        return [_problem(None, None, "ruff_unavailable", "ruff reported failure without any finding")]

    root = directory.resolve()
    problems = []
    for item in items:
        filename = Path(item.get("filename") or "")
        try:
            rel = filename.resolve().relative_to(root).as_posix()
        except ValueError:
            rel = filename.name or None
        location = item.get("location") or {}
        problems.append(
            _problem(rel, location.get("row"), item.get("code") or "invalid-syntax", item.get("message") or "")
        )
    return problems


# ---------------------------------------------------------------- 3. allowlist


def _dunder(name: str | None) -> bool:
    return bool(name) and len(name) > 4 and name.startswith("__") and name.endswith("__")


def check_allowlist(path: str, text: str, *page_modules: str) -> list[ValidationProblem]:
    """Imports, names and attributes the generated code may use. A file that doesn't parse is skipped
    here (the syntax check reports it)."""
    try:
        tree = ast.parse(text, filename=path)
    except SyntaxError:
        return []
    allowed = ALLOWED_IMPORTS | {f"pages.{module}" for module in page_modules}
    problems = []

    def bad(node: ast.AST, message: str) -> None:
        problems.append(_problem(path, getattr(node, "lineno", None), "allowlist", message))

    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                if alias.name not in allowed:
                    bad(node, f"import of {alias.name!r} is not allowed")
                if _dunder(alias.asname):
                    bad(node, f"dunder alias {alias.asname!r} is not allowed")
        elif isinstance(node, ast.ImportFrom):
            module = node.module or ""
            if node.level or module not in allowed:
                bad(node, f"import from {'.' * node.level}{module!r} is not allowed")
            for alias in node.names:
                if alias.name == "*" or _dunder(alias.name) or _dunder(alias.asname):
                    bad(node, f"importing {alias.name!r} is not allowed")
        elif isinstance(node, ast.Name):
            if node.id in FORBIDDEN_NAMES:
                bad(node, f"use of {node.id!r} is not allowed")
            elif _dunder(node.id):
                bad(node, f"dunder name {node.id!r} is not allowed")
        elif isinstance(node, ast.Attribute):
            if _dunder(node.attr):
                bad(node, f"dunder attribute {node.attr!r} is not allowed")
    return problems


# ---------------------------------------------------------------- 4. locators


def member_line(page_text: str, name: str) -> int | None:
    for i, line in enumerate(page_text.splitlines(), start=1):
        if line.strip() == f"def {name}(self):":
            return i
    return None


def check_locators(content: TestCodeContent, *inspections: Inspection) -> list[ValidationProblem]:
    """Each member's (strategy, args) must be a stored candidate, with match_count == 1, of its Finding
    (found by the member's own FindingRef), which must be on the member's own page. Broken members are
    left to `broken_warnings`."""
    stored = {(page.inspection_id, f.finding_id): f for page in inspections for f in page.findings}
    files = render_code(content)
    problems = []
    for po in content.page_objects:
        path = f"pages/{po.module}.py"
        page_text = files.get(path, "")
        inspection_id = content.inspection_id_of(po)
        for m in po.members:
            if m.broken:
                continue
            fid = m.finding.finding_id
            line = member_line(page_text, m.name)
            own = m.finding.inspection_id == inspection_id
            finding = stored.get((m.finding.inspection_id, fid)) if own else None
            if finding is None:
                message = f"Finding {fid} is not in Inspection {inspection_id}"
            else:
                identity = (m.strategy.value, tuple(sorted(m.args.items())))
                match = next((c for c in finding.locators if c.identity() == identity), None)
                if match is None:
                    message = f"locator {m.strategy.value} {m.args} was not observed for {fid}"
                elif match.match_count != 1:
                    message = f"locator {match.expr} of {fid} matched {match.match_count} elements, not exactly 1"
                else:
                    continue
            problems.append(_problem(path, line, "locator", message, member=m.name))
    return problems


def broken_warnings(content: TestCodeContent, check: str) -> list[ValidationProblem]:
    """One `broken_member` warning per member an applied repair found no replacement for (Story 8.5)."""
    files = render_code(content)
    return [
        _problem(
            f"pages/{po.module}.py",
            member_line(files.get(f"pages/{po.module}.py", ""), m.name),
            "broken_member",
            f"{m.name} was not found on the changed page, so the {check} check skipped it; the tests using it "
            "fail until the plan is edited",
            member=m.name,
        )
        for po in content.page_objects
        for m in po.members
        if m.broken
    ]


# ---------------------------------------------------------------- the record


def run_checks(content: TestCodeContent, *inspections: Inspection) -> list[ValidationProblem]:
    """All four checks over the rendered files, in a temp folder that is removed afterwards."""
    files = render_code(content)
    modules = [po.module for po in content.page_objects]
    problems: list[ValidationProblem] = []
    for path, text in files.items():
        problems += check_syntax(path, text)
    with tempfile.TemporaryDirectory(prefix="code_validate_") as tmp:
        for path, text in files.items():
            target = Path(tmp, path)
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(text, encoding="utf-8", newline="\n")
        problems += check_ruff(tmp)
    for path, text in files.items():
        problems += check_allowlist(path, text, *modules)
    problems += check_locators(content, *inspections)
    return problems


def validate(code_id: str, envelope: VersionEnvelope, *inspections: Inspection) -> ValidationRecord:
    """Statically validate one stored version and append the record to its validation.jsonl."""
    content = TestCodeContent.model_validate(envelope.content)
    problems = run_checks(content, *inspections)
    record = ValidationRecord(
        code_id=code_id,
        version=envelope.version,
        content_sha256=envelope.content_sha256,
        kind="static",
        passed=not problems,
        problems=problems,
        warnings=broken_warnings(content, "static"),
    )
    store.append_jsonl(validation_path(code_id), record.model_dump(mode="json"))
    return record
