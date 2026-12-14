"""Story 6.4: POST /code/{code_id}/verify against a fake Runner -- the I/O matrix of the spec."""

import json
from pathlib import Path

import httpx
import pytest
from contracts import (
    DoneData,
    Gate,
    JobDoneEvent,
    JobProgressEvent,
    LocatorCheckResult,
    MemberCount,
    ProgressData,
    VerifyLocatorsRequest,
    new_id,
    parse_event,
)
from fastapi.testclient import TestClient

from app.main import app
from app.utils import agent_loop, gates, model_client, runner_client, store
from app.utils.config import get_config
from app.v1.codegen import validate, verify
from tests.test_codegen import Setup, _no_model, generate

URL = "http://localhost:5000/login"


class FakeRunner:
    def __init__(self, exchange: Path):
        self.exchange = exchange
        self.requests: list[VerifyLocatorsRequest] = []
        self.mode = "ok"  # ok | down | http_error | silent | bad_result | missing_counts | other_session
        self.counts: dict[str, int] = {}  # member -> match_count; default 1
        self.status = "ok"
        self.reason: str | None = None
        self.final_url: str | None = URL

    def write(self, req: VerifyLocatorsRequest) -> None:
        out = self.exchange / "out" / req.job_id
        out.mkdir(parents=True)
        counts = [MemberCount(member=x.member, match_count=self.counts.get(x.member, 1)) for x in req.locators]
        result = LocatorCheckResult(
            job_id=req.job_id,
            session_id="ses_other" if self.mode == "other_session" else req.session_id,
            final_url=self.final_url,
            counts=[] if self.status != "ok" or self.mode == "missing_counts" else counts,
            browser_ms=42,
            status=self.status,
            reason=self.reason,
        )
        (out / "result.json").write_text("{broken" if self.mode == "bad_result" else result.model_dump_json())
        (out / "DONE").write_text("")

    def handler(self, request: httpx.Request) -> httpx.Response:
        if self.mode == "down":
            raise httpx.ConnectError("connection refused", request=request)
        if request.url.path == "/verify_locators":
            if self.mode == "http_error":
                return httpx.Response(500)
            req = VerifyLocatorsRequest.model_validate(json.loads(request.content))
            self.requests.append(req)
            if self.mode != "silent":
                self.write(req)
            return httpx.Response(202, json={"job_id": req.job_id, "queue_position": 0})
        if request.url.path == "/events":
            job_id = request.url.params["job_id"]
            events = [
                JobProgressEvent(job_id=job_id, step="load", data=ProgressData(message="Loading")),
                JobDoneEvent(job_id=job_id, step="done", data=DoneData(result_kind="locator_check", result_id=job_id)),
            ]
            text = "".join(f"event: {e.event}\ndata: {e.model_dump_json()}\n\n" for e in events)
            return httpx.Response(200, text=text, headers={"content-type": "text/event-stream"})
        return httpx.Response(404)


@pytest.fixture
def runner(tmp_path, monkeypatch):
    fake = FakeRunner(tmp_path / "exchange")
    monkeypatch.setattr(runner_client, "transport", httpx.MockTransport(fake.handler))
    monkeypatch.setattr(verify, "POLL_INTERVAL_S", 0.01)
    return fake


@pytest.fixture
def client(runner, monkeypatch):
    monkeypatch.setattr(model_client, "call", _no_model)
    monkeypatch.setattr(agent_loop, "run", _no_model)
    with TestClient(app) as c:
        yield c


def generated(client, *, g0: bool = True) -> tuple[Setup, dict]:
    s = Setup()
    if g0:
        gates.record(Gate.G0, s.ses, origin=URL)
    r = generate(client, s.tp, s.plan_version())
    assert r.status_code == 201, r.text
    return s, r.json()


def post_verify(client, code_id: str, version: int = 1):
    return client.post(f"/api/v1/codegen/code/{code_id}/verify", json={"version": version})


def run(client, code_id: str) -> tuple[list, dict]:
    """Verify, read the SSE stream to its end, and return (events, the live record)."""
    r = post_verify(client, code_id)
    assert r.status_code == 202, r.text
    job_id = r.json()["job_id"]
    assert job_id.startswith("vfy_")
    stream = client.get(f"/api/v1/codegen/events/{job_id}")
    assert stream.status_code == 200
    events = [parse_event(line[5:].strip()) for line in stream.text.splitlines() if line.startswith("data:")]
    assert {e.job_id for e in events} == {job_id}
    done = events[-1]
    assert done.event == "job_done", done
    assert (done.data.result_kind, done.data.result_id, done.data.result_version) == ("validation", code_id, 1)
    got = client.get(f"/api/v1/codegen/code/{code_id}/validation", params={"version": 1}).json()
    return events, got["live"]


def lines(code_id: str) -> list[dict]:
    return store.read_jsonl(validate.validation_path(code_id))


def members(body: dict) -> list[str]:
    return [m["name"] for m in body["content"]["page_objects"][0]["members"]]


def test_all_unique_passes(client, runner, tmp_path):
    s, body = generated(client)
    static = client.get(f"/api/v1/codegen/code/{body['code_id']}/validation").json()["static"]
    events, live = run(client, body["code_id"])

    assert [e.step for e in events if e.event == "job_progress"] == ["send", "load"]
    assert live["passed"] is True and live["problems"] == []
    assert live["kind"] == "live" and live["content_sha256"] == body["content_sha256"]
    assert live["counts"] == [{"member": n, "match_count": 1} for n in members(body)]
    assert live["browser_ms"] == 42 and live["final_url"] == URL
    assert [x["kind"] for x in lines(body["code_id"])] == ["static", "live"]
    assert client.get(f"/api/v1/codegen/code/{body['code_id']}/validation").json()["static"] == static

    sent = runner.requests[0]
    assert (sent.session_id, sent.url, sent.allowed_origins) == (s.ses, URL, ["http://localhost:5000"])
    assert sent.load_timeout_ms == get_config().inspection.load_timeout_ms
    assert [x.member for x in sent.locators] == members(body)
    assert not (tmp_path / "exchange" / "out" / sent.job_id).exists()  # cleaned up


def test_duplicate_and_gone_fail_with_member_and_count(client, runner):
    _, body = generated(client)
    first, second = members(body)[:2]
    runner.counts = {first: 2, second: 0}
    _, live = run(client, body["code_id"])
    assert live["passed"] is False
    assert [(p["rule"], p["member"]) for p in live["problems"]] == [("locator_live", first), ("locator_live", second)]
    assert "matched 2 elements" in live["problems"][0]["message"]
    assert "matched 0 elements" in live["problems"][1]["message"]
    assert "redirected" not in live["problems"][0]["message"]
    assert live["problems"][0]["file"].startswith("pages/") and live["problems"][0]["line"] >= 1
    assert live["counts"][0] == {"member": first, "match_count": 2}


def test_redirect_message_asks_for_manual_sign_in(client, runner):
    _, body = generated(client)
    runner.final_url = "http://localhost:5000/signin"
    runner.counts = {name: 0 for name in members(body)}
    _, live = run(client, body["code_id"])
    assert live["passed"] is False and live["final_url"] == "http://localhost:5000/signin"
    message = live["problems"][0]["message"]
    assert "redirected" in message and "sign in by hand" in message and "verify again" in message


@pytest.mark.parametrize("status", ["unreachable", "timeout", "runner_error"])
def test_runner_reported_failures(client, runner, status):
    _, body = generated(client)
    runner.status, runner.reason, runner.final_url = status, f"because {status}", None
    _, live = run(client, body["code_id"])
    assert live["passed"] is False and live["browser_ms"] == 42
    assert [(p["rule"], p["message"]) for p in live["problems"]] == [(status, f"because {status}")]


@pytest.mark.parametrize("mode", ["down", "http_error", "bad_result", "missing_counts", "other_session"])
def test_runner_trouble_is_a_failed_record(client, runner, mode):
    _, body = generated(client)
    runner.mode = mode
    _, live = run(client, body["code_id"])
    assert live["passed"] is False
    assert [p["rule"] for p in live["problems"]] == ["runner_error"]


def test_no_done_in_time_is_a_timeout(client, runner, monkeypatch):
    _, body = generated(client)
    runner.mode = "silent"
    monkeypatch.setattr(get_config().runner, "job_timeout_ms", 50)
    _, live = run(client, body["code_id"])
    assert live["passed"] is False and [p["rule"] for p in live["problems"]] == ["timeout"]


def test_missing_g0_records_a_gate_failure_and_sends_nothing(client, runner):
    _, body = generated(client, g0=False)
    r = post_verify(client, body["code_id"])
    assert r.status_code == 403 and r.json()["error"]["code"] == "gate_not_satisfied"
    assert runner.requests == []
    last = lines(body["code_id"])[-1]
    assert (last["kind"], last["passed"]) == ("live", False)
    assert [p["rule"] for p in last["problems"]] == ["gate"]


def test_unknown_code_version_and_job(client, runner):
    _, body = generated(client)
    r = post_verify(client, new_id("code"))
    assert r.status_code == 404 and r.json()["error"]["code"] == "test_code_not_found"
    r = post_verify(client, body["code_id"], 9)
    assert r.status_code == 404 and r.json()["error"]["code"] == "version_not_found"
    r = client.get(f"/api/v1/codegen/events/{new_id('vfy')}")
    assert r.status_code == 404 and r.json()["error"]["code"] == "job_not_found"
    assert runner.requests == [] and len(lines(body["code_id"])) == 1


def test_read_returns_the_latest_live_record(client, runner):
    _, body = generated(client)
    url = f"/api/v1/codegen/code/{body['code_id']}/validation"
    assert client.get(url).json()["live"] is None
    runner.counts = {members(body)[0]: 2}
    run(client, body["code_id"])
    runner.counts = {}
    _, live = run(client, body["code_id"])
    assert live["passed"] is True
    assert [x["passed"] for x in lines(body["code_id"]) if x["kind"] == "live"] == [False, True]
