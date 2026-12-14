"""Test code rendering (AD-12, Story 6.1): shared by v1/codegen, v1/test_design (6.2) and validation.

    unrenderable(plan)       every {tc_id, path} of a check that can't become code
    slug(text) / identifier(text, fallback=..., taken=...)   safe Python names from page/plan text
    render_code(content)     TestCodeContent -> {path: text}, byte-identical for identical content
    case_lines(content)      test_name -> {line of the test file: that step or check in plain words}

Page and plan text reach code only through `contracts.py_literal` (docstrings and expect
messages included, never in `#` comments). Identifiers are built here, never copied from text.
One page class and module per page object; only the start (first) page is opened with `open()`,
and the test file is named after it. One-page content renders as it did before Story 6.8.
The rendered files import only `re`, `playwright.sync_api` (Page, expect) and the page modules,
and use pytest-playwright's `page` fixture: no fixtures or conftest (the Runner owns conftest).
"""

import keyword
import re
import unicodedata

from contracts import (
    CheckKind,
    CodeCase,
    CodeCheck,
    CodeStep,
    PageObject,
    StepAction,
    TestCodeContent,
    TestPlanContent,
    py_literal,
    render_locator,
)

MAX_IDENTIFIER = 40
RESERVED = frozenset({"page", "open", "url"})  # page-object attributes a member must not shadow
_UNTARGETED_NEED_VALUE = (CheckKind.visible, CheckKind.hidden)
_STATE_ASSERTIONS = {
    CheckKind.visible: "to_be_visible()",
    CheckKind.hidden: "to_be_hidden()",
    CheckKind.enabled: "to_be_enabled()",
    CheckKind.disabled: "to_be_disabled()",
    CheckKind.checked: "to_be_checked()",
    CheckKind.unchecked: "not_to_be_checked()",
}
_VALUE_STEPS = (StepAction.fill, StepAction.select, StepAction.press)


# ---------------------------------------------------------------- renderability


def unrenderable(content: TestPlanContent) -> list[dict[str, str]]:
    """Every check that can't be rendered without guessing, as {tc_id, path}.

    An untargeted `visible`/`hidden` check needs the text to look for in `value`;
    without it there is nothing on the page to point at. Free-text preconditions
    (no check) are not checks: they render as docstring notes.
    """
    items = []
    for case in content.cases:
        for field in ("preconditions", "expected"):
            for i, item in enumerate(getattr(case, field)):
                if item.target is None and item.check in _UNTARGETED_NEED_VALUE and item.value is None:
                    items.append({"tc_id": case.tc_id, "path": f"{field}[{i}]"})
    return items


# ---------------------------------------------------------------- identifiers


def slug(text: str | None) -> str:
    """ASCII-folded, lower-case, `[a-z0-9_]` text with single underscores and none at the ends."""
    folded = unicodedata.normalize("NFKD", text or "").encode("ascii", "ignore").decode("ascii").lower()
    return re.sub(r"[^a-z0-9]+", "_", folded).strip("_")


def _cut(name: str, length: int) -> str:
    return name[:length].rstrip("_")


def identifier(text: str | None, *, fallback: str, taken: set[str] | None = None) -> str:
    """A safe, unique Python identifier built from `text`.

    `[a-z0-9_]`, no leading digit, not a keyword or soft keyword, not `page`/`open`/`url`,
    at most 40 characters, `_2`, `_3`, ... when already in `taken` (which is updated).
    `fallback` (itself a safe identifier) is used when `text` has no usable characters.
    """
    name = _cut(slug(text), MAX_IDENTIFIER) or fallback
    if name[0].isdigit():
        name = _cut(f"n_{name}", MAX_IDENTIFIER)
    if keyword.iskeyword(name) or keyword.issoftkeyword(name) or name in RESERVED:
        name = f"{_cut(name, MAX_IDENTIFIER - 1)}_"
    if taken is not None:
        base, n = name, 2
        while name in taken:
            suffix = f"_{n}"
            name = f"{_cut(base, MAX_IDENTIFIER - len(suffix))}{suffix}"
            n += 1
        taken.add(name)
    return name


# ---------------------------------------------------------------- rendering


def _message(description: str | None, prefix: str = "") -> str:
    if description is None or not description.strip():
        return f", {py_literal(prefix.rstrip(': '))}" if prefix else ""
    return f", {py_literal(prefix + description)}"


def _check(check: CodeCheck, owner: dict[str, str], prefix: str = "") -> str:
    msg = _message(check.description, prefix)
    kind, value = check.check, check.value
    if kind is CheckKind.url_contains:
        return f"expect(page{msg}).to_have_url(re.compile(re.escape({py_literal(value)})))"
    if check.member is None:
        if kind is CheckKind.text_contains:
            return f'expect(page.locator("body"){msg}).to_contain_text({py_literal(value)})'
        if value is None:
            raise ValueError(f"untargeted {kind} check has no value to look for")
        if kind is CheckKind.visible:
            return f"expect(page.get_by_text({py_literal(value)}).filter(visible=True).first{msg}).to_be_visible()"
        if kind is CheckKind.hidden:
            return f"expect(page.get_by_text({py_literal(value)}).filter(visible=True){msg}).to_have_count(0)"
        raise ValueError(f"{kind} needs a member")
    target = f"{owner[check.member]}.{check.member}"
    if kind in _STATE_ASSERTIONS:
        return f"expect({target}{msg}).{_STATE_ASSERTIONS[kind]}"
    if kind is CheckKind.text_contains:
        return f"expect({target}{msg}).to_contain_text({py_literal(value)})"
    if kind is CheckKind.value_equals:
        return f"expect({target}{msg}).to_have_value({py_literal(value)})"
    if kind is CheckKind.attribute_equals:
        return f"expect({target}{msg}).to_have_attribute({py_literal(check.attribute)}, {py_literal(value)})"
    raise ValueError(f"unknown check {kind}")


def _step(step: CodeStep, owner: dict[str, str]) -> str:
    if step.action is StepAction.goto:
        return f"page.goto({py_literal(step.value)})"
    method = "select_option" if step.action is StepAction.select else step.action.value
    arg = py_literal(step.value) if step.action in _VALUE_STEPS else ""
    return f"{owner[step.member]}.{step.member}.{method}({arg})"


def _docstring(case: CodeCase) -> str:
    parts = [case.title]
    if case.purpose.strip():
        parts.append(case.purpose)
    parts.extend(f"Precondition (not automated): {note}" for note in case.notes)
    return py_literal("\n\n".join(parts))


def _render_page(po: PageObject, header: str) -> str:
    lines = [
        header,
        "",
        "from playwright.sync_api import Page",
        "",
        "",
        f"class {po.class_name}:",
        f"    {py_literal('Page object for ' + po.url)}",
        "",
        f"    URL = {py_literal(po.url)}",
        "",
        "    def __init__(self, page: Page) -> None:",
        "        self.page = page",
        "",
        "    def open(self) -> None:",
        "        self.page.goto(self.URL)",
    ]
    for member in po.members:
        lines += [
            "",
            "    @property",
            f"    def {member.name}(self):",
            f"        return {render_locator(member, page_var='self.page')}",
        ]
    return "\n".join(lines) + "\n"


def _page_vars(content: TestCodeContent) -> dict[str, str]:
    """module -> the variable a test case holds that page object in."""
    pages = content.page_objects
    return {po.module: "p" if len(pages) == 1 else po.module for po in pages}


def _used_pages(case: CodeCase, content: TestCodeContent) -> list[PageObject]:
    """The page objects a case needs: every page whose members it uses, and the start page when it
    opens it. One-page code always has its page object."""
    pages = content.page_objects
    if len(pages) == 1:
        return pages
    used = {x.member for x in (*case.preconditions, *case.steps, *case.expected)}
    opens = case.steps[0].action is not StepAction.goto
    return [po for i, po in enumerate(pages) if (i == 0 and opens) or any(m.name in used for m in po.members)]


def _quoted(value: str | None) -> str:
    return f"\u201c{value or ''}\u201d"


def _words(name: str) -> str:
    return name.replace("_", " ").strip()


def _check_sentence(check: CodeCheck) -> str:
    """The check in plain words; mirrors frontend features/test_design/checkSentence.ts."""
    kind, value = check.check, check.value
    if check.member is None and kind in _UNTARGETED_NEED_VALUE:
        state = "is visible on the page" if kind is CheckKind.visible else "is not visible on the page"
        return f"the text {_quoted(value)} {state}"
    target = "the page" if check.member is None else _words(check.member)
    sentences = {
        CheckKind.visible: f"{target} is visible",
        CheckKind.hidden: f"{target} is hidden",
        CheckKind.enabled: f"{target} is enabled",
        CheckKind.disabled: f"{target} is disabled",
        CheckKind.checked: f"{target} is checked",
        CheckKind.unchecked: f"{target} is not checked",
        CheckKind.text_contains: f"{target} contains the text {_quoted(value)}",
        CheckKind.value_equals: f"{target} has the value {_quoted(value)}",
        CheckKind.attribute_equals: f"{target} has {check.attribute}={_quoted(value)}",
        CheckKind.url_contains: f"the page URL contains {_quoted(value)}",
    }
    note = (check.description or "").strip()
    return sentences[kind] + (f" ({note})" if note else "")


def _step_sentence(step: CodeStep) -> str:
    if step.action is StepAction.goto:
        return f"open {step.value}"
    target = _words(step.member or "")
    if step.action is StepAction.fill:
        return f"fill {target} with {_quoted(step.value)}"
    if step.action is StepAction.select:
        return f"select {_quoted(step.value)} in {target}"
    if step.action is StepAction.press:
        return f"press {_quoted(step.value)} on {target}"
    return f"{step.action.value} {target}"


def _case_body(case: CodeCase, content: TestCodeContent) -> list[tuple[str, str | None]]:
    """(code line, what it does in plain words) for every statement of one test."""
    var = _page_vars(content)
    owner = {m.name: var[po.module] for po in content.page_objects for m in po.members}
    body: list[tuple[str, str | None]] = [(_docstring(case), None)]
    body += [(f"{var[po.module]} = {po.class_name}(page)", None) for po in _used_pages(case, content)]
    steps = list(enumerate(case.steps, start=1))

    def step(number: int, item: CodeStep) -> tuple[str, str]:
        return _step(item, owner), f"step {number}: {_step_sentence(item)}"

    # Preconditions describe the page the test starts on: check them after it is loaded,
    # i.e. after open(), or after step 1 when step 1 is itself a goto.
    if case.steps[0].action is StepAction.goto:
        body.append(step(*steps.pop(0)))
    else:
        first = content.page_objects[0]
        body.append((f"{var[first.module]}.open()", f"open the start page {first.url}"))
    body += [(_check(c, owner, "precondition: "), f"precondition: {_check_sentence(c)}") for c in case.preconditions]
    body += [step(*s) for s in steps]
    body += [(_check(c, owner), f"expected result {n}: {_check_sentence(c)}") for n, c in enumerate(case.expected, 1)]
    return body


def _render_case(case: CodeCase, content: TestCodeContent) -> list[str]:
    lines = [f"    {line}" for line, _ in _case_body(case, content)]
    return [f"def {case.test_name}(page: Page) -> None:", *lines]


def _uses_re(content: TestCodeContent) -> bool:
    checks = [c for case in content.cases for c in (*case.preconditions, *case.expected)]
    return any(c.check is CheckKind.url_contains for c in checks)


def _import_order(po: PageObject) -> list:
    """Ruff's (natural) order of module names, so the static check accepts the import block."""
    return [(0, int(p), "") if p.isdigit() else (1, 0, p) for p in re.split(r"(\d+)", po.module) if p]


def render_code(content: TestCodeContent) -> dict[str, str]:
    """Each `pages/<module>.py`, then `tests/test_<start module>.py`. Pure and deterministic."""
    header = py_literal(
        f"Generated from test plan {content.tp_id} version {content.plan_version}. Do not edit; regenerate instead."
    )
    imports = ["import re", ""] if _uses_re(content) else []
    used = {po.module for case in content.cases for po in _used_pages(case, content)}
    lines = [
        header,
        "",
        *imports,
        "from playwright.sync_api import Page, expect",
        "",
        *(
            f"from pages.{po.module} import {po.class_name}"
            for po in sorted(content.page_objects, key=_import_order)
            if po.module in used
        ),
    ]
    for case in content.cases:
        lines += ["", "", *_render_case(case, content)]
    files = {f"pages/{po.module}.py": _render_page(po, header) for po in content.page_objects}
    files[f"tests/test_{content.page_objects[0].module}.py"] = "\n".join(lines) + "\n"
    return files


def case_lines(content: TestCodeContent) -> dict[str, dict[int, str]]:
    """test_name -> {line number in the rendered test file: the step or check on that line}."""
    text = render_code(content)[f"tests/test_{content.page_objects[0].module}.py"].split("\n")
    result = {}
    for case in content.cases:
        first = text.index(f"def {case.test_name}(page: Page) -> None:") + 2  # 1-based, after the def
        body = _case_body(case, content)
        result[case.test_name] = {first + i: sentence for i, (_, sentence) in enumerate(body) if sentence}
    return result
