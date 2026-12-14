"""Approval gates: the only code that reads or writes approvals (AD-2, AD-6, AD-15).

record(gate, session_id, origin=... | target=..., content_sha256=...)  -> Approval
require(action, session_id, ...)   raises GateError unless the preconditions hold
approved_origins(session_id)       G0 origins, the only allow-list for the Runner
"""

from collections.abc import Callable
from urllib.parse import urlsplit

from contracts import (
    Approval,
    Gate,
    OriginTarget,
    StepAction,
    TestCodeContent,
    VersionEnvelope,
    VersionRef,
    content_sha256,
)

from app.utils import store, validation


class GateError(Exception):
    """A gated action's preconditions are not met. The API maps this to HTTP 403."""

    def __init__(self, action: str, message: str):
        super().__init__(f"{action}: {message}")
        self.action = action
        self.message = message


class GateNotImplementedError(GateError):
    """The action is not built yet; it fails closed until it is."""


def _approvals_path(session_id: str) -> str:
    return f"sessions/{session_id}/approvals.jsonl"


def origin_of(url: str) -> str:
    """Normalized origin `scheme://host[:port]`; default ports are dropped."""
    parts = urlsplit(url.strip())
    scheme = parts.scheme.lower()
    if scheme not in ("http", "https") or not parts.hostname:
        raise ValueError(f"not an http(s) URL: {url!r}")
    host = parts.hostname.lower()
    if ":" in host:  # IPv6 literal
        host = f"[{host}]"
    port = parts.port
    if port is None or (scheme, port) in (("http", 80), ("https", 443)):
        return f"{scheme}://{host}"
    return f"{scheme}://{host}:{port}"


def record(
    gate: Gate | str,
    session_id: str,
    *,
    origin: str | None = None,
    target: VersionRef | None = None,
    content_sha256: str | None = None,
) -> Approval:
    """Append an Approval to sessions/{ses}/approvals.jsonl.

    G0 takes an `origin` (a URL or origin; it is normalized). Other gates take a
    version `target` and its `content_sha256`.
    """
    gate = Gate(gate)
    if gate is Gate.G0:
        if origin is None or target is not None:
            raise ValueError("G0 needs an origin and no version target")
        approval = Approval(gate=gate, session_id=session_id, target=OriginTarget(origin=origin_of(origin)))
    else:
        if target is None:
            raise ValueError(f"{gate} needs a version target")
        approval = Approval(gate=gate, session_id=session_id, target=target, content_sha256=content_sha256)
    store.append_jsonl(_approvals_path(session_id), approval)
    return approval


def approvals(session_id: str) -> list[Approval]:
    return [Approval.model_validate(line) for line in store.read_jsonl(_approvals_path(session_id))]


def approved_origins(session_id: str) -> list[str]:
    """Distinct G0 origins of a Session, in approval order."""
    origins: list[str] = []
    for approval in approvals(session_id):
        if approval.gate is Gate.G0 and isinstance(approval.target, OriginTarget):
            if approval.target.origin not in origins:
                origins.append(approval.target.origin)
    return origins


# ---------------------------------------------------------------- preconditions (AD-6)


def _require_load_url(session_id: str, url: str) -> None:
    try:
        origin = origin_of(url)
    except ValueError as exc:
        raise GateError("runner.load_url", str(exc)) from exc
    if origin not in approved_origins(session_id):
        raise GateError("runner.load_url", f"origin {origin} has no G0 approval in this session")


def _require_codegen_generate(session_id: str, tp_id: str, version: int) -> None:
    target = VersionRef(kind="test_plan", id=tp_id, version=version)
    for approval in approvals(session_id):
        if approval.gate is Gate.G1 and approval.target == target:
            return
    raise GateError(
        "codegen.generate", f"no G1 approval for test_plan {tp_id} version {version} in session {session_id}"
    )


def approved_version(session_id: str, gate: Gate, envelope: VersionEnvelope) -> bool:
    """A `gate` approval for exactly this version and its hash."""
    target = VersionRef(kind=envelope.kind, id=envelope.id, version=envelope.version)
    return any(
        a.gate is gate and a.target == target and a.content_sha256 == envelope.content_sha256
        for a in approvals(session_id)
    )


def code_origins(content: TestCodeContent) -> list[str]:
    """The origins the code opens: page addresses and `goto` values. Raises ValueError for an
    address that is not a full http(s) URL."""
    urls = [po.url for po in content.page_objects]
    urls += [s.value for case in content.cases for s in case.steps if s.action is StepAction.goto]
    return list(dict.fromkeys(origin_of(url) for url in urls))


def _require_execution_run(session_id: str, code_id: str, version: int) -> None:
    def refuse(message: str) -> GateError:
        return GateError("execution.run", message)

    envelope = store.read_version("test_code", code_id, version)
    name = f"test_code {code_id} version {version}"
    if envelope.session_id != session_id:
        raise refuse(f"{name} belongs to another session")
    if content_sha256(envelope.content) != envelope.content_sha256:
        raise refuse(f"{name} no longer matches its hash")
    for kind in ("static", "live"):
        record = validation.latest_record(code_id, version, kind)
        if record is None or not record.passed or record.content_sha256 != envelope.content_sha256:
            raise refuse(f"{name} has no passing {kind} check")
    for gate, what in ((Gate.G2, "code review (G2)"), (Gate.G3, "execution (G3)")):
        if not approved_version(session_id, gate, envelope):
            raise refuse(f"{name} has no {what} approval")
    try:
        origins = code_origins(TestCodeContent.model_validate(envelope.content))
    except ValueError as exc:
        raise refuse(str(exc)) from exc
    approved = approved_origins(session_id)
    for origin in origins:
        if origin not in approved:
            raise refuse(f"origin {origin} has no G0 approval in this session")


def unused_rerun(envelope: VersionEnvelope, runs: int) -> bool:
    """Whether a G4 is left for this version, which has `runs` stored runs. The first run needs no
    G4 and each later one uses one up, so a G4 is unused while there are as many as there are runs."""
    target = VersionRef(kind=envelope.kind, id=envelope.id, version=envelope.version)
    granted = sum(
        a.gate is Gate.G4 and a.target == target and a.content_sha256 == envelope.content_sha256
        for a in approvals(envelope.session_id)
    )
    return granted >= runs


def _require_execution_rerun(session_id: str, code_id: str, version: int, runs: int) -> None:
    envelope = store.read_version("test_code", code_id, version)
    if envelope.session_id != session_id or not unused_rerun(envelope, runs):
        raise GateError("execution.rerun", f"test_code {code_id} version {version} has no unused rerun (G4) approval")


def _require_maintenance_apply(session_id: str, rep_id: str, version: int) -> None:
    """G5 on exactly this repair version and its stored hash (Story 8.5)."""
    try:
        envelope = store.read_version("repair", rep_id, version)
    except store.NotFoundError as exc:
        raise GateError("maintenance.apply", f"repair {rep_id} has no version {version}") from exc
    name = f"repair {rep_id} version {version}"
    if envelope.session_id != session_id:
        raise GateError("maintenance.apply", f"{name} belongs to another session")
    if content_sha256(envelope.content) != envelope.content_sha256:
        raise GateError("maintenance.apply", f"{name} no longer matches its hash")
    if not approved_version(session_id, Gate.G5, envelope):
        raise GateError("maintenance.apply", f"{name} has no repair (G5) approval in session {session_id}")


REQUIREMENTS: dict[str, Callable[..., None]] = {
    "runner.load_url": _require_load_url,
    "codegen.generate": _require_codegen_generate,
    "execution.run": _require_execution_run,
    "execution.rerun": _require_execution_rerun,
    "maintenance.apply": _require_maintenance_apply,
}


def require(action: str, session_id: str, *args, **kwargs) -> None:
    """Raise GateError unless `action` is allowed now.

    Example: require("runner.load_url", session_id, url)
    """
    check = REQUIREMENTS.get(action)
    if check is None:
        raise GateError(action, "unknown gated action")
    check(session_id, *args, **kwargs)
