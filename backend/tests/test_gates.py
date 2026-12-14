import pytest
from contracts import Gate, VersionRef

from app.utils import gates, store


def test_record_g0_appends_approval_and_origin_is_listed(data_dir):
    approval = gates.record(Gate.G0, "ses_1", origin="http://LocalHost:3000/login?x=1")
    assert approval.target.origin == "http://localhost:3000"
    lines = store.read_jsonl("sessions/ses_1/approvals.jsonl")
    assert len(lines) == 1 and lines[0]["gate"] == "G0"
    assert gates.approved_origins("ses_1") == ["http://localhost:3000"]


def test_approved_origins_are_distinct_and_per_session():
    gates.record("G0", "ses_1", origin="https://example.com/a")
    gates.record("G0", "ses_1", origin="https://example.com:443/b")
    gates.record("G0", "ses_1", origin="http://127.0.0.1:8080")
    gates.record("G0", "ses_2", origin="https://other.test")
    assert gates.approved_origins("ses_1") == ["https://example.com", "http://127.0.0.1:8080"]
    assert gates.approved_origins("ses_2") == ["https://other.test"]
    assert gates.approved_origins("ses_none") == []


def test_require_load_url_allows_approved_origin_only():
    gates.record("G0", "ses_1", origin="http://localhost:3000")
    gates.require("runner.load_url", "ses_1", "http://localhost:3000/dashboard")
    with pytest.raises(gates.GateError):
        gates.require("runner.load_url", "ses_1", "http://localhost:4000/")
    with pytest.raises(gates.GateError):
        gates.require("runner.load_url", "ses_1", "https://localhost:3000/")
    with pytest.raises(gates.GateError):
        gates.require("runner.load_url", "ses_2", "http://localhost:3000/")
    with pytest.raises(gates.GateError):
        gates.require("runner.load_url", "ses_1", "file:///etc/passwd")


def test_record_version_gate():
    target = VersionRef(kind="test_plan", id="tp_1", version=1)
    approval = gates.record("G1", "ses_1", target=target, content_sha256="ab" * 32)
    assert approval.target == target
    assert gates.approved_origins("ses_1") == []
    assert [a.gate for a in gates.approvals("ses_1")] == [Gate.G1]


def test_record_rejects_wrong_target():
    with pytest.raises(ValueError):
        gates.record("G0", "ses_1")
    with pytest.raises(ValueError):
        gates.record("G1", "ses_1", origin="http://localhost")
    with pytest.raises(ValueError):
        gates.record("G0", "ses_1", origin="not a url")


REP = "rep_01JD0000000000000000000001"


def test_maintenance_apply_needs_g5_on_that_exact_repair_version():
    first = store.append_version("repair", REP, {"n": 1}, session_id="ses_1", created_by="maintenance")
    second = store.append_version("repair", REP, {"n": 2}, session_id="ses_1", created_by="tester")

    def target(envelope):
        return VersionRef(kind="repair", id=REP, version=envelope.version)

    with pytest.raises(gates.GateError) as exc:  # no approval at all
        gates.require("maintenance.apply", "ses_1", REP, 2)
    assert not isinstance(exc.value, gates.GateNotImplementedError)
    gates.record("G5", "ses_1", target=target(first), content_sha256=first.content_sha256)
    with pytest.raises(gates.GateError):  # only another version is approved
        gates.require("maintenance.apply", "ses_1", REP, 2)
    gates.record("G5", "ses_1", target=target(second), content_sha256=first.content_sha256)
    with pytest.raises(gates.GateError):  # the right version, another hash
        gates.require("maintenance.apply", "ses_1", REP, 2)
    gates.record("G2", "ses_1", target=target(second), content_sha256=second.content_sha256)
    with pytest.raises(gates.GateError):  # another gate
        gates.require("maintenance.apply", "ses_1", REP, 2)
    gates.record("G5", "ses_1", target=target(second), content_sha256=second.content_sha256)
    gates.require("maintenance.apply", "ses_1", REP, 2)
    gates.require("maintenance.apply", "ses_1", REP, 1)
    with pytest.raises(gates.GateError):  # another session
        gates.require("maintenance.apply", "ses_2", REP, 2)
    with pytest.raises(gates.GateError):  # an unknown version
        gates.require("maintenance.apply", "ses_1", REP, 3)


def test_unknown_action_fails_closed():
    with pytest.raises(gates.GateError):
        gates.require("runner.anything", "ses_1")


def test_codegen_generate_passes_with_matching_g1_approval():
    gates.record("G1", "ses_1", target=VersionRef(kind="test_plan", id="tp_1", version=2), content_sha256="ab" * 32)
    gates.require("codegen.generate", "ses_1", "tp_1", 2)


def test_codegen_generate_raises_without_or_with_older_approval():
    # no approval at all
    with pytest.raises(gates.GateError) as exc:
        gates.require("codegen.generate", "ses_1", "tp_1", 1)
    assert not isinstance(exc.value, gates.GateNotImplementedError)

    # only an earlier version is approved
    gates.record("G1", "ses_1", target=VersionRef(kind="test_plan", id="tp_1", version=1), content_sha256="ab" * 32)
    with pytest.raises(gates.GateError) as exc:
        gates.require("codegen.generate", "ses_1", "tp_1", 2)
    assert not isinstance(exc.value, gates.GateNotImplementedError)

    # a different session's approval does not count
    with pytest.raises(gates.GateError):
        gates.require("codegen.generate", "ses_2", "tp_1", 1)
