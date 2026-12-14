"""Line diffs of artifact versions, computed by code only (Story 9.1). Pure: no store, no model.

A plan is one file, `plan.json`: its `content` as canonical JSON pretty-printed with 2-space indents
and sorted keys. Code is the files `render_code(content)` renders; the stored `.py` files are never read.
Every file's text is its lines joined by "\\n", ending with "\\n" when it is not empty, so the lines of
a FileDiff rebuild both sides exactly.
"""

import difflib
import json
from typing import Any

from contracts import TestCodeContent

from app.utils.code_render import render_code
from app.v1.versions.schemas import DiffLine, FileDiff, LineOp

PLAN_FILE = "plan.json"


def plan_text(content: Any) -> str:
    return json.dumps(content, sort_keys=True, indent=2, ensure_ascii=False) + "\n"


def files_of(kind: str, content: dict[str, Any]) -> dict[str, str]:
    """{path: text} of one version's content."""
    if kind == "test_plan":
        return {PLAN_FILE: plan_text(content)}
    if kind == "test_code":
        return render_code(TestCodeContent.model_validate(content))
    raise ValueError(f"no text form for kind {kind!r}")


def lines_of(text: str) -> list[str]:
    """Split on "\\n" only (never on other line breaks a string may hold); one final "\\n" ends the text."""
    return text.removesuffix("\n").split("\n") if text else []


def diff_file(path: str, old: str | None, new: str | None) -> FileDiff:
    """The line ops turning `old` into `new`. None means the file is not in that version."""
    a, b = lines_of(old or ""), lines_of(new or "")
    lines: list[DiffLine] = []
    matcher = difflib.SequenceMatcher(None, a, b, autojunk=False)
    for tag, i1, i2, j1, j2 in matcher.get_opcodes():
        if tag == "equal":
            lines += [
                DiffLine(op=LineOp.same, text=a[i], old_line=i + 1, new_line=j + 1)
                for i, j in zip(range(i1, i2), range(j1, j2), strict=True)
            ]
            continue
        lines += [DiffLine(op=LineOp.removed, text=a[i], old_line=i + 1) for i in range(i1, i2)]
        lines += [DiffLine(op=LineOp.added, text=b[j], new_line=j + 1) for j in range(j1, j2)]
    added = sum(line.op is LineOp.added for line in lines)
    removed = sum(line.op is LineOp.removed for line in lines)
    if old is None:
        status = "added"
    elif new is None:
        status = "removed"
    else:
        status = "modified" if added or removed else "same"
    return FileDiff(path=path, status=status, added=added, removed=removed, lines=lines)


def diff_files(old: dict[str, str], new: dict[str, str]) -> list[FileDiff]:
    """One FileDiff per path of either side: `old`'s order, then paths only `new` has."""
    paths = list(dict.fromkeys([*old, *new]))
    return [diff_file(path, old.get(path), new.get(path)) for path in paths]
