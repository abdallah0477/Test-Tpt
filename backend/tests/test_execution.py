"""Stories 7.1 and 7.4: /execution/approve (G3), /approve-rerun (G4) and /runs against a fake Runner.

Codes are generated, verified and reviewed through the API (the helpers of the Story 6 tests).
What the Runner itself does with a job is tested in runner/tests/test_run_tests.py.
"""

import asyncio
import hashlib
import json
import time

import httpx
import pytest
from contracts import Gate, RunCase, RunManifest, RunResult, RunTestsRequest, Session, new_id, utc_now

from app.utils import gates, run_state, runner_client, store
from app.utils.code_render import case_lines, render_code
from app.utils.config import get_config
from app.v1.codegen import validate
from app.v1.execution import runs
from tests import test_codegen_verify as live
from tests.test_codegen_review import approve as approve_g2
from tests.test_codegen_review import error, swap
from tests.test_codegen_verify import generated
from tests.test_codegen_verify import run as verify

runner = live.runner  # fixture: its class is replaced below by one that also runs tests
ORIGIN = "http://localhost:5000"


class TestRunner(live.FakeRunner):
    """Also answers /run_tests: reads tests/{id}/ and writes out/{id}/ as the Runner would."""

    __test__ = False

    def __init__(self, exchange):
        super().__init__(exchange)
        self.run_mode = "pass"  # pass | wrong | hung | tampered | redirect | hold | down | lost
        self.run_requests: list[RunTestsRequest] = []
        self.active: set[str] = set()
        self.signed_in = False  # what /has_login answers
        self.login_checks: list[dict] = []

    def manifest(self, run_id: str) -> RunManifest:
        return RunManifest.model_validate_json((self.exchange / "tests" / run_id / "manifest.json").read_bytes())

    def finish(self, req: RunTestsRequest, mode: str = "pass") -> None:
        manifest = self.manifest(req.job_id)
        out = self.exchange / "out" / req.job_id
        (out / "cases").mkdir(parents=True)
        cases = []
        for i, case in enumerate(manifest.cases):
            fields = {"status": "passed", "duration_ms": 120}
            bad = i == 0 and mode in ("wrong", "hung", "redirect")
            if bad:
                line = max(case.lines)
                fields = {
                    "status": "timeout" if mode == "hung" else "failed",
                    "duration_ms": 120,
                    "failed_at": case.lines[line],
                    "message": "the page is on an unapproved origin" if mode == "redirect" else "did not hold",
                    "stack": "Traceback ...",
                }
            if not (bad and mode == "hung"):
                kinds = [("screenshot", "png")] + ([] if manifest.reuse_login else [("trace", "zip")])
                if manifest.reuse_login:
                    fields["note"] = "No trace."
                for name, suffix in kinds:
                    (out / "cases" / f"{case.tc_id}.{suffix}").write_bytes(f"{name} {case.tc_id}".encode())
                    fields[name] = f"cases/{case.tc_id}.{suffix}"
            else:
                fields["note"] = "The test did not finish normally."
            cases.append(RunCase(tc_id=case.tc_id, test_name=case.test_name, **fields))
        reason = None
        if mode == "tampered":
            cases, reason = [], "The Runner refused the job and ran nothing: tests/x.py does not match its hash."
        result = RunResult(
            run_id=req.job_id,
            code_id=req.code_id,
            version=req.version,
            content_sha256=req.content_sha256,
            status="passed" if mode == "pass" else "failed",
            reason=reason,
            cases=cases,
            browser_ms=900,
            started_at=utc_now(),
            login_reused=manifest.reuse_login and bool(cases),
        )
        (out / "result.json").write_text(result.model_dump_json())
        (out / "DONE").write_text("")

    def handler(self, request: httpx.Request) -> httpx.Response:
        path = request.url.path
        if self.run_mode == "down" and path in ("/run_tests", "/events") or self.mode == "down":
            raise httpx.ConnectError("connection refused", request=request)
        if path == "/has_login":
            body = json.loads(request.content)
            self.login_checks.append(body)
            return httpx.Response(200, json={"session_id": body["session_id"], "available": self.signed_in})
        if path == "/run_tests":
            req = RunTestsRequest.model_validate(json.loads(request.content))
            self.run_requests.append(req)
            if self.run_mode == "hold":
                self.active.add(req.job_id)
            elif self.run_mode != "lost":
                self.finish(req, self.run_mode)
            return httpx.Response(202, json={"job_id": req.job_id, "queue_position": 0})
        if path.startswith("/runs/"):
            job_id = path.removeprefix("/runs/")
            return httpx.Response(200, json={"job_id": job_id, "active": job_id in self.active})
        return super().handler(request)


@pytest.fixture(autouse=True)
def _runner_class(monkeypatch):
    monkeypatch.setattr(live, "FakeRunner", TestRunner)
    monkeypatch.setattr(runs, "POLL_INTERVAL_S", 0.01)
    monkeypatch.setattr(runs, "STATE_CHECK_S", 0.02)
    monkeypatch.setattr(runs, "RELAY_DRAIN_S", 0.2)


@pytest.fixture
def client(runner, monkeypatch):
    with next(live.client.__wrapped__(runner, monkeypatch)) as started:  # one event loop, so jobs keep running
        yield started


def reviewed(client) -> tuple:
    """A version that passed both checks and G2."""
    s, v1 = generated(client)
    verify(client, v1["code_id"])
    assert approve_g2(client, v1).status_code == 200
    return s, v1


def approve_run(client, code: dict, **changes):
    payload = {"code_id": code["code_id"], "version": code["version"], "content_sha256": code["content_sha256"]}
    return client.post("/api/v1/execution/approve", json={**payload, **changes})


def start(client, code: dict, **options):
    payload = {"code_id": code["code_id"], "version": code["version"], **options}
    return client.post("/api/v1/execution/runs", json=payload)


def approved(client) -> tuple:
    s, v1 = reviewed(client)
    assert approve_run(client, v1).status_code == 200
    return s, v1


def finished(client, run_id: str) -> dict:
    deadline = time.monotonic() + 10
    while True:
        body = client.get(f"/api/v1/execution/runs/{run_id}").json()
        if body["state"] == "finished":
            return body["result"]
        assert time.monotonic() < deadline, "the run was not stored"
        time.sleep(0.02)


def completed(client, code: dict, **options) -> dict:
    response = start(client, code, **options)
    assert response.status_code == 202, response.text
    return finished(client, response.json()["run_id"])


def approve_rerun(client, code: dict, **changes):
    payload = {"code_id": code["code_id"], "version": code["version"], "content_sha256": code["content_sha256"]}
    return client.post("/api/v1/execution/approve-rerun", json={**payload, **changes})


def recorded(s, gate: Gate) -> list:
    return [a for a in gates.approvals(s.ses) if a.gate is gate]


def stored_run(run_id: str) -> tuple[bytes, bytes]:
    return store.read_bytes(f"runs/{run_id}/request.json"), store.read_bytes(f"runs/{run_id}/run.json")


def refused(response, contains: str) -> None:
    error(response, 403, "gate_not_satisfied")
    assert contains in response.json()["error"]["message"], response.text


def no_job(runner) -> bool:
    return not runner.run_requests and store.list_dir("runs") == [] and run_state.active() is None


# ---------------------------------------------------------------- G3


def test_approve_records_g3_for_the_exact_version(client):
    s, v1 = reviewed(client)
    response = approve_run(client, v1)
    assert response.status_code == 200, response.text
    body = response.json()
    assert (body["gate"], body["session_id"], body["content_sha256"]) == ("G3", s.ses, v1["content_sha256"])
    assert body["target"] == {"kind": "test_code", "id": v1["code_id"], "version": 1}


def test_approve_bad_hash_unknown_version_or_no_g2_records_nothing(client):
    s, v1 = generated(client)
    verify(client, v1["code_id"])
    error(approve_run(client, v1), 409, "code_not_approved")
    assert approve_g2(client, v1).status_code == 200
    error(approve_run(client, v1, content_sha256="0" * 64), 409, "content_mismatch")
    error(approve_run(client, v1, code_id=new_id("code")), 404, "test_code_not_found")
    error(approve_run(client, v1, version=7), 404, "version_not_found")
    assert recorded(s, Gate.G3) == []


def test_an_older_version_can_be_approved_run_and_rerun(client, runner):
    s, v1 = reviewed(client)
    response = swap(client, v1["code_id"], 1)
    assert response.status_code == 200, response.text
    v2 = response.json()
    assert v2["version"] == 2
    error(approve_run(client, v2), 409, "code_not_approved")  # v2 has no G2
    error(approve_rerun(client, v2), 409, "code_not_approved")

    assert approve_run(client, v1).json()["target"]["version"] == 1
    assert completed(client, v1)["version"] == 1
    assert approve_rerun(client, v1).status_code == 200
    again = completed(client, v1)
    assert (again["version"], again["status"]) == (1, "passed")


# ---------------------------------------------------------------- a passing run


def test_passing_run_is_stored_with_its_evidence(client, runner):
    s, v1 = approved(client)
    response = start(client, v1)
    assert response.status_code == 202, response.text
    run_id = response.json()["run_id"]
    assert response.json()["job_id"] == run_id
    result = finished(client, run_id)

    assert (result["status"], result["reason"], result["browser_ms"]) == ("passed", None, 900)
    assert (result["code_id"], result["version"]) == (v1["code_id"], 1)
    assert result["content_sha256"] == v1["content_sha256"]
    assert [c["status"] for c in result["cases"]] == ["passed", "passed"]
    for case in result["cases"]:
        assert case["screenshot"] == f"runs/{run_id}/screenshots/{case['tc_id']}.png"
        assert case["trace"] == f"runs/{run_id}/traces/{case['tc_id']}.zip"
        base = f"/api/v1/execution/runs/{run_id}/cases/{case['tc_id']}"
        assert client.get(f"{base}/screenshot").content == f"screenshot {case['tc_id']}".encode()
        trace = client.get(f"{base}/trace")
        assert trace.content == f"trace {case['tc_id']}".encode()
        assert "attachment" in trace.headers["content-disposition"]
    assert not (runner.exchange / "out" / run_id).exists() and run_state.active() is None

    listed = client.get("/api/v1/execution/runs", params={"code_id": v1["code_id"], "version": 1}).json()
    assert [(r["run_id"], r["state"]) for r in listed] == [(run_id, "finished")]
    events = client.get(f"/api/v1/execution/events/{run_id}").text
    assert '"result_kind":"run"' in events and "job_done" in events


def test_the_job_folder_holds_the_rendered_files_and_their_manifest(client, runner):
    s, v1 = approved(client)
    completed(client, v1)
    request = runner.run_requests[0]
    folder = runner.exchange / "tests" / request.job_id
    payload = (folder / "manifest.json").read_bytes()
    assert hashlib.sha256(payload).hexdigest() == request.manifest_sha256
    manifest = runner.manifest(request.job_id)
    assert manifest.content_sha256 == v1["content_sha256"] and manifest.session_id == s.ses
    assert manifest.allowed_origins == gates.approved_origins(s.ses)
    on_disk = {p.relative_to(folder).as_posix(): p.read_bytes() for p in folder.rglob("*.py")}
    assert on_disk == {f["path"]: f["text"].encode() for f in v1["files"]}
    assert manifest.files == {path: hashlib.sha256(data).hexdigest() for path, data in on_disk.items()}
    config = get_config()
    assert manifest.test_timeout_ms == config.execution.test_timeout_ms
    per_test = manifest.test_timeout_ms + runs.TEST_OVERHEAD_MS
    assert manifest.run_timeout_ms == config.runner.job_timeout_ms + 2 * per_test


def test_line_map_names_the_statement_on_each_line(client):
    _, v1 = generated(client)
    content = runs.TestCodeContent.model_validate(v1["content"])
    text = next(t for p, t in render_code(content).items() if p.startswith("tests/")).split("\n")
    for case in content.cases:
        lines = case_lines(content)[case.test_name]
        sentences = [lines[n] for n in sorted(lines)]
        assert len([s for s in sentences if s.startswith("step ")]) == len(case.steps)
        assert len([s for s in sentences if s.startswith("expected result ")]) == len(case.expected)
        for number, sentence in lines.items():
            line = text[number - 1].strip()
            if sentence.startswith("expected result "):
                assert line.startswith("expect("), (line, sentence)
            elif sentence.startswith("step "):
                assert not line.startswith("expect("), (line, sentence)


# ---------------------------------------------------------------- failing and missing


@pytest.mark.parametrize(("mode", "status"), [("wrong", "failed"), ("hung", "timeout"), ("redirect", "failed")])
def test_a_failing_test_is_stored_and_the_others_still_count(client, runner, mode, status):
    _, v1 = approved(client)
    runner.run_mode = mode
    result = completed(client, v1)
    first, second = result["cases"]
    assert (result["status"], first["status"], second["status"]) == ("failed", status, "passed")
    assert first["failed_at"].startswith("expected result ") and first["message"] and first["stack"]
    if mode == "hung":
        assert first["screenshot"] is None and first["trace"] is None and first["note"]
        response = client.get(f"/api/v1/execution/runs/{result['run_id']}/cases/{first['tc_id']}/trace")
        error(response, 404, "trace_not_found")


def test_tampered_files_give_a_failed_run_naming_every_test(client, runner):
    _, v1 = approved(client)
    runner.run_mode = "tampered"
    result = completed(client, v1)
    assert result["status"] == "failed" and "does not match its hash" in result["reason"]
    assert [c["status"] for c in result["cases"]] == ["error", "error"]


@pytest.mark.parametrize("broken", ["{broken", "other_run"])
def test_an_unusable_result_gives_a_failed_run(client, runner, broken):
    _, v1 = approved(client)
    runner.run_mode = "hold"
    run_id = start(client, v1).json()["run_id"]
    out = runner.exchange / "out" / run_id
    runner.finish(runner.run_requests[0])
    if broken == "other_run":
        broken = (out / "result.json").read_text().replace(run_id, new_id("run"))
    (out / "DONE").unlink()
    (out / "result.json").write_text(broken)
    (out / "DONE").write_text("")
    result = finished(client, run_id)
    assert result["status"] == "failed" and "could not be used" in result["reason"]
    assert len(result["cases"]) == 2


def test_a_run_the_runner_lost_or_never_finishes_is_stored_as_failed(client, runner, monkeypatch):
    _, v1 = approved(client)
    runner.run_mode = "lost"
    result = completed(client, v1)
    assert result["status"] == "failed" and "stopped or restarted" in result["reason"]
    assert run_state.active() is None


def test_a_run_past_its_limit_is_stored_as_failed(client, runner, monkeypatch):
    _, v1 = approved(client)
    runner.run_mode = "hold"
    monkeypatch.setenv("TPT__RUNNER__JOB_TIMEOUT_MS", "1000")
    monkeypatch.setenv("TPT__EXECUTION__TEST_TIMEOUT_MS", "1000")
    monkeypatch.setattr(runs, "TEST_OVERHEAD_MS", -990)
    get_config.cache_clear()
    result = completed(client, v1)
    assert result["status"] == "failed" and "did not finish" in result["reason"]


# ---------------------------------------------------------------- gates


def test_without_g3_or_g2_no_job_is_sent(client, runner):
    s, v1 = generated(client)
    verify(client, v1["code_id"])
    refused(start(client, v1), "G2")
    assert approve_g2(client, v1).status_code == 200
    refused(start(client, v1), "G3")
    assert no_job(runner)


@pytest.mark.parametrize("kind", ["static", "live"])
def test_a_failing_latest_check_refuses_the_run(client, runner, kind):
    _, v1 = approved(client)
    record = validate.latest_record(v1["code_id"], 1, kind).model_dump(mode="json")
    failed = {**record, "passed": False, "problems": [{"rule": "syntax", "message": "broken"}]}
    store.append_jsonl(validate.validation_path(v1["code_id"]), failed)
    refused(start(client, v1), kind)
    assert no_job(runner)


def test_an_origin_without_g0_refuses_the_run(client, runner, monkeypatch):
    _, v1 = approved(client)
    monkeypatch.setattr(gates, "approved_origins", lambda _session: ["http://other.test"])
    refused(start(client, v1), f"origin {ORIGIN} has no G0")
    assert no_job(runner)


def test_goto_addresses_count_as_origins(client):
    _, v1 = generated(client)
    content = runs.TestCodeContent.model_validate(v1["content"])
    assert gates.code_origins(content) == [ORIGIN]
    goto = next(s for case in content.cases for s in case.steps if s.action == "goto")
    goto.value = "https://elsewhere.test/x"
    assert gates.code_origins(content) == [ORIGIN, "https://elsewhere.test"]


def test_a_second_run_of_a_version_needs_g4(client, runner):
    _, v1 = approved(client)
    completed(client, v1)
    assert approve_run(client, v1).status_code == 200  # a new G3 is not a G4
    response = start(client, v1)
    refused(response, "G4")
    assert response.json()["error"]["details"] == {"action": "execution.rerun"}
    assert len(runner.run_requests) == 1


# ---------------------------------------------------------------- reruns (G4)


def test_a_g4_allows_one_rerun_of_all_tests(client, runner):
    s, v1 = approved(client)
    first = completed(client, v1)
    before = stored_run(first["run_id"])
    response = approve_rerun(client, v1)
    assert response.status_code == 200, response.text
    body = response.json()
    assert (body["gate"], body["session_id"], body["content_sha256"]) == ("G4", s.ses, v1["content_sha256"])
    assert body["target"] == {"kind": "test_code", "id": v1["code_id"], "version": 1}

    second = completed(client, v1)
    assert [c["tc_id"] for c in second["cases"]] == [c["tc_id"] for c in first["cases"]]
    assert second["run_id"] != first["run_id"] and stored_run(first["run_id"]) == before
    refused(start(client, v1), "G4")  # used up
    assert len(runner.run_requests) == 2

    assert approve_rerun(client, v1).status_code == 200  # and another one for a third run
    assert completed(client, v1)["status"] == "passed"
    assert len(recorded(s, Gate.G4)) == 2


def test_a_rerun_of_a_chosen_test_runs_only_that_one(client, runner):
    _, v1 = approved(client)
    first = completed(client, v1)
    before = stored_run(first["run_id"])
    tc_id = first["cases"][1]["tc_id"]
    assert approve_rerun(client, v1).status_code == 200
    second = completed(client, v1, tc_ids=[tc_id, tc_id])

    assert (second["status"], [c["tc_id"] for c in second["cases"]]) == ("passed", [tc_id])
    manifest = runner.manifest(second["run_id"])
    assert [c.tc_id for c in manifest.cases] == [tc_id]
    per_test = manifest.test_timeout_ms + runs.TEST_OVERHEAD_MS
    assert manifest.run_timeout_ms == get_config().runner.job_timeout_ms + per_test
    listed = client.get("/api/v1/execution/runs", params={"code_id": v1["code_id"], "version": 1}).json()
    assert sorted(len(r["result"]["cases"]) for r in listed) == [1, 2]
    assert stored_run(first["run_id"]) == before


def test_rerun_approval_too_early_twice_or_for_other_content_records_nothing(client, runner):
    s, v1 = approved(client)
    error(approve_rerun(client, v1), 409, "not_run_yet")
    completed(client, v1)
    error(approve_rerun(client, v1, content_sha256="0" * 64), 409, "content_mismatch")
    error(approve_rerun(client, v1, version=7), 404, "version_not_found")
    assert recorded(s, Gate.G4) == []
    assert approve_rerun(client, v1).status_code == 200
    error(approve_rerun(client, v1), 409, "rerun_already_approved")
    assert len(recorded(s, Gate.G4)) == 1


def test_a_bad_choice_of_tests_sends_no_job(client, runner):
    _, v1 = approved(client)
    one = v1["content"]["cases"][0]["tc_id"]
    for tc_ids in ([], ["tc_nope"], [one]):  # the last: a partial first run
        error(start(client, v1, tc_ids=tc_ids), 422, "invalid_tc_ids")
    assert no_job(runner)

    every = [c["tc_id"] for c in v1["content"]["cases"]]
    assert len(completed(client, v1, tc_ids=every)["cases"]) == 2  # naming all of them is a full run
    assert approve_rerun(client, v1).status_code == 200
    for tc_ids in ([], [one, "tc_nope"]):
        error(start(client, v1, tc_ids=tc_ids), 422, "invalid_tc_ids")
    assert len(runner.run_requests) == 1
    assert len(completed(client, v1, tc_ids=[one])["cases"]) == 1  # the G4 was kept


def test_a_refused_rerun_keeps_its_g4(client, runner):
    _, v1 = approved(client)
    completed(client, v1)
    assert approve_rerun(client, v1).status_code == 200
    error(start(client, v1, reuse_login=True), 409, "no_login")
    runner.run_mode = "down"
    error(start(client, v1), 503, "runner_unavailable")
    runner.run_mode = "pass"
    runner.signed_in = True  # the login is chosen per run
    assert completed(client, v1, reuse_login=True)["login_reused"] is True
    refused(start(client, v1), "G4")


def test_unknown_code_and_run(client):
    error(start(client, {"code_id": new_id("code"), "version": 1}), 404, "test_code_not_found")
    error(client.get(f"/api/v1/execution/runs/{new_id('run')}"), 404, "run_not_found")
    error(client.get(f"/api/v1/execution/events/{new_id('run')}"), 404, "job_not_found")


def test_an_unreachable_runner_stores_nothing_and_the_run_can_be_started_later(client, runner):
    _, v1 = approved(client)
    runner.run_mode = "down"
    error(start(client, v1), 503, "runner_unavailable")
    assert store.list_dir("runs") == [] and run_state.active() is None
    runner.run_mode = "pass"
    assert completed(client, v1)["status"] == "passed"


# ---------------------------------------------------------------- while a run is active


def test_inspect_verify_and_run_are_refused_while_a_run_is_active(client, runner):
    s, v1 = approved(client)
    store.write_once(f"sessions/{s.ses}/session.json", Session(session_id=s.ses))
    runner.run_mode = "hold"
    run_id = start(client, v1).json()["run_id"]
    assert client.get(f"/api/v1/execution/runs/{run_id}").json() == {
        "run_id": run_id,
        "code_id": v1["code_id"],
        "version": 1,
        "state": "running",
        "result": None,
    }
    sent = len(runner.requests)
    for response in (
        client.post("/api/v1/inspection", json={"session_id": s.ses, "url": ORIGIN}),
        client.post(f"/api/v1/inspection/{s.ins}/retry"),
        client.post("/api/v1/inspection/reinspect", json={"session_id": s.ses}),
        client.post("/api/v1/inspection/inspect-current", json={"session_id": s.ses}),
        client.post(f"/api/v1/codegen/code/{v1['code_id']}/verify", json={"version": 1}),
        start(client, v1),
    ):
        # a second run of this version is refused as a rerun only once this one is over
        assert error(response, 409, "run_in_progress") == {"run_id": run_id}
    assert len(runner.requests) == sent

    runner.finish(runner.run_requests[0])
    assert finished(client, run_id)["status"] == "passed"
    response = client.post(f"/api/v1/codegen/code/{v1['code_id']}/verify", json={"version": 1})
    assert response.status_code == 202, response.text


# ---------------------------------------------------------------- reusing the manual login (7.2)


def test_a_run_that_reuses_the_login_records_only_that(client, runner):
    s, v1 = approved(client)
    runner.signed_in = True
    result = completed(client, v1, reuse_login=True)

    assert (result["status"], result["login_reused"]) == ("passed", True)
    assert runner.login_checks == [{"session_id": s.ses, "origins": [ORIGIN]}]
    request = runner.run_requests[0]
    manifest = runner.manifest(request.job_id)
    assert request.reuse_login and manifest.reuse_login and manifest.login_origins == [ORIGIN]
    for case in result["cases"]:
        assert case["trace"] is None and case["screenshot"] and case["note"]
    stored = json.loads(store.read_bytes(f"runs/{result['run_id']}/run.json"))
    assert stored["login_reused"] is True


def test_without_the_opt_in_nothing_is_asked_or_recorded(client, runner):
    _, v1 = approved(client)
    runner.signed_in = True
    result = completed(client, v1)
    assert "login_reused" not in result and all(c["trace"] for c in result["cases"])
    assert runner.login_checks == [] and not runner.run_requests[0].reuse_login
    assert runner.manifest(result["run_id"]).login_origins == []


def test_nothing_to_copy_refuses_the_run_and_stores_nothing(client, runner):
    _, v1 = approved(client)
    response = start(client, v1, reuse_login=True)
    error(response, 409, "no_login")
    assert response.json()["error"]["message"] == "sign in by hand in the browser first"
    assert no_job(runner) and not (runner.exchange / "tests").exists()
    runner.signed_in = True  # the version's one run is not used up
    assert completed(client, v1, reuse_login=True)["status"] == "passed"


def test_an_unreachable_runner_cannot_be_asked_for_the_login(client, runner):
    _, v1 = approved(client)
    runner.mode = "down"
    error(start(client, v1, reuse_login=True), 503, "runner_unavailable")
    assert no_job(runner)


@pytest.mark.parametrize("mode", ["tampered", "lost"])
def test_a_failed_run_still_records_the_reused_login(client, runner, mode):
    _, v1 = approved(client)
    runner.signed_in = True
    runner.run_mode = mode  # the Runner refused the job (as when the login vanished), or lost it
    result = completed(client, v1, reuse_login=True)
    assert result["status"] == "failed" and result["login_reused"] is True


# ---------------------------------------------------------------- restart


def interrupted(client, runner) -> str:
    """A run the backend accepted and was stopped before storing."""
    _, v1 = approved(client)
    runner.run_mode = "hold"
    run_id = start(client, v1).json()["run_id"]
    client.__exit__(None, None, None)  # shutdown cancels the watcher
    run_state.reset()
    assert runs.load_result(run_id) is None
    return run_id


def test_restart_imports_a_result_that_arrived_meanwhile(client, runner):
    run_id = interrupted(client, runner)
    runner.finish(runner.run_requests[0])
    with client:
        assert finished(client, run_id)["status"] == "passed"


def test_restart_stores_an_interrupted_run_as_failed(client, runner):
    run_id = interrupted(client, runner)
    runner.active.clear()
    with client:
        result = finished(client, run_id)
    assert result["status"] == "failed" and "interrupted by a restart" in result["reason"]
    assert [c["status"] for c in result["cases"]] == ["error", "error"]


def test_restart_follows_a_run_the_runner_is_still_doing(client, runner):
    run_id = interrupted(client, runner)
    with client:
        assert run_state.active() == run_id
        runner.finish(runner.run_requests[0])
        assert finished(client, run_id)["status"] == "passed"


def test_recover_ignores_stored_runs(client, runner):
    _, v1 = approved(client)
    result = completed(client, v1)
    before = store.read_bytes(f"runs/{result['run_id']}/run.json")
    asyncio.run(runs.recover())
    assert store.read_bytes(f"runs/{result['run_id']}/run.json") == before


def test_run_tests_is_gated_in_the_client_too():
    manifest = RunManifest(
        run_id=new_id("run"),
        session_id="ses_x",
        code_id=new_id("code"),
        version=1,
        content_sha256="0" * 64,
        files={},
        allowed_origins=[],
        test_timeout_ms=1000,
        run_timeout_ms=1000,
        cases=[{"tc_id": "tc_1", "test_name": "test_a", "file": "tests/test_a.py"}],
    )
    with pytest.raises(store.NotFoundError):
        asyncio.run(runner_client.run_tests(manifest, {}))


# ---------------------------------------------------------------- what is approved (Story 7.5)


def approvals_of(client, code: dict, **changes):
    params = {"code_id": code["code_id"], "version": code["version"], **changes}
    return client.get("/api/v1/execution/approvals", params=params)


def test_approvals_report_g3_and_an_unused_g4(client):
    s, v1 = reviewed(client)
    assert approvals_of(client, v1).json() == {"approved": False, "rerun_approved": False}
    assert approve_run(client, v1).status_code == 200
    assert approvals_of(client, v1).json() == {"approved": True, "rerun_approved": False}
    completed(client, v1)
    assert approvals_of(client, v1).json() == {"approved": True, "rerun_approved": False}
    assert approve_rerun(client, v1).status_code == 200
    assert approvals_of(client, v1).json() == {"approved": True, "rerun_approved": True}
    completed(client, v1)  # uses it up
    assert approvals_of(client, v1).json() == {"approved": True, "rerun_approved": False}
    assert len(recorded(s, Gate.G3)) == 1 and len(recorded(s, Gate.G4)) == 1  # reading records nothing


def test_approvals_are_per_version_and_404_when_unknown(client):
    _, v1 = approved(client)
    v2 = swap(client, v1["code_id"], 1).json()
    assert approvals_of(client, v2).json() == {"approved": False, "rerun_approved": False}
    assert approvals_of(client, v1).json()["approved"] is True
    error(approvals_of(client, v1, version=7), 404, "version_not_found")
    error(approvals_of(client, v1, code_id=new_id("code")), 404, "test_code_not_found")
