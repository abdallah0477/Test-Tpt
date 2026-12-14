"""Story 8.3: the model explains each flagged member of a repair (fake model_client.call).

The repair is the demo repair of test_maintenance: two `changed` members, one `ambiguous`, two
`unchanged` and one `missing`. The model sees page 1 (old) with its own finding_ids and page 2 (new)
with page-unique ids (f_1003 is the new page's f_003).
"""

import json
import re

import pytest
from contracts import utc_now
from fastapi.testclient import TestClient

from app.main import app
from app.utils import model_client, store
from tests.test_maintenance import API, NEW_LOGIN, OLD_LOGIN, body, demo_code, demo_rescans


def _block(prompt: str, name: str):
    return json.loads(re.search(rf'<data name="{name}">\n(.*?)\n</data>', prompt, re.S).group(1))


def grounded(prompt: str) -> str:
    """A valid explanation citing the old element and the first candidate."""
    member = _block(prompt, "member")
    first = _block(prompt, "candidates")[0]
    old, new = member["old_element"], first["finding_id"]
    fields = ", ".join(d["field"] for d in first["differences"]) or "nothing"
    return json.dumps(
        {
            "observed": [{"text": f"{new} differs from {old} in: {fields}.", "refs": [old, new]}],
            "inferred": [{"text": f"{new} is the same control as {old} after a rename.", "refs": [old, new]}],
        }
    )


class FakeModel:
    """Answers from `script` in order, then with a grounded explanation built from the prompt."""

    def __init__(self):
        self.script: list = []
        self.messages: list[list[dict]] = []
        self.fail: Exception | None = None

    async def call(self, role, messages, schema, *, session_id, feature, inspection_id, response_id, attempt):
        if self.fail:
            raise self.fail
        self.messages.append(messages)
        content = self.script.pop(0) if self.script else grounded(messages[1]["content"])
        if callable(content):
            content = content(messages[1]["content"])
        return model_client.ModelCall(
            call_id=f"call_{len(self.messages):026d}",
            session_id=session_id,
            feature=feature,
            role=role,
            provider="ollama",
            model="qwen3:4b-instruct-2507-q4_K_M",
            setup="test",
            content=content,
            started_at=utc_now(),
            inspection_id=inspection_id,
            response_id=response_id,
            attempt=attempt,
            prompt_tokens=400,
            completion_tokens=100,
            load_ms=5,
            response_ms=1200,
        )


@pytest.fixture
def fake(monkeypatch):
    model = FakeModel()
    monkeypatch.setattr(model_client, "call", model.call)
    return model


@pytest.fixture
def client(fake):
    with TestClient(app) as c:
        yield c


@pytest.fixture
def repair(client) -> dict:
    demo_code()
    demo_rescans()
    response = client.post(f"{API}/rescans", json=body())
    assert response.status_code == 201, response.text
    return response.json()


def explain(client, rep_id, member=None) -> list[dict]:
    """Every event of the explain job."""
    response = client.post(f"{API}/repairs/{rep_id}/explain", json={} if member is None else {"member": member})
    assert response.status_code == 202, response.text
    text = client.get(f"{API}/events/{response.json()['job_id']}").text
    return [json.loads(line[5:]) for line in text.splitlines() if line.startswith("data:")]


def flagged_keys(repair: dict) -> list[str]:
    return [f"{m['page']}.{m['name']}" for m in repair["content"]["members"] if m["status"] in ("changed", "ambiguous")]


def latest(client, rep_id) -> dict:
    return client.get(f"{API}/repairs/{rep_id}").json()


def evidence(rep: dict) -> dict:
    return {k: v for k, v in rep.items() if k != "explanations"}


# ---------------------------------------------------------------- matrix


def test_one_explanation_per_flagged_member(client, fake, repair):
    rep_id = repair["repair_id"]
    before = store.read_bytes(f"artifacts/repair/{rep_id}/v1.json")
    events = explain(client, rep_id)
    assert events[-1]["event"] == "job_done", events[-1]
    assert events[-1]["data"]["result_kind"] == "repair_explanations"
    assert events[-1]["data"]["result_id"] == rep_id
    keys = flagged_keys(repair)
    assert len(keys) == 3
    # results appear one member at a time
    assert [e["data"]["message"] for e in events if e["step"] == "explained"] == keys
    assert len(fake.messages) == 3

    after = latest(client, rep_id)
    assert set(after["explanations"]) == set(keys)
    for explanation in after["explanations"].values():
        assert explanation["status"] == "explained" and explanation["note"] is None
        assert explanation["sections"]["observed"] and explanation["response_id"]
        assert explanation["repair_version"] == 1
    # page-2 ids are mapped back to the new Inspection's Findings
    member = next(m for m in repair["content"]["members"] if m["old_finding"]["finding_id"] == "f_004")
    sign_in = after["explanations"][f"{member['page']}.{member['name']}"]
    assert {(r["inspection_id"], r["finding_id"]) for r in sign_in["sections"]["observed"][0]["refs"]} == {
        (OLD_LOGIN, "f_004"),
        (NEW_LOGIN, "f_005"),
    }
    assert "f_005 (page 2)" in sign_in["sections"]["observed"][0]["text"]

    # the repair itself is untouched: same versions, same bytes, same members/candidates/scores/statuses
    assert store.read_bytes(f"artifacts/repair/{rep_id}/v1.json") == before
    assert after["versions"] == [1] and evidence(after) == evidence(repair)

    # every attempt is a usage record of feature "maintenance", one per explanation (its badge)
    records = store.read_jsonl("usage/model_calls.jsonl")
    assert [r["feature"] for r in records] == ["maintenance"] * 3
    assert {r["response_id"] for r in records} == {e["response_id"] for e in after["explanations"].values()}


def test_the_prompt_names_old_and_new_pages_and_holds_only_the_evidence(client, fake, repair):
    changed = next(m for m in repair["content"]["members"] if m["status"] == "changed")
    explain(client, repair["repair_id"], f"{changed['page']}.{changed['name']}")
    assert len(fake.messages) == 1
    system, user = fake.messages[0][0]["content"], fake.messages[0][1]["content"]
    assert "page 1 is the OLD page" in system and "page 2 is the NEW page" in system
    for block in ("findings", "pages", "member", "candidates"):
        assert f'<data name="{block}">' in user
    findings = _block(user, "findings")
    member = _block(user, "member")
    candidates = _block(user, "candidates")
    assert [f["finding_id"] for f in findings] == [member["old_element"], *(c["finding_id"] for c in candidates)]
    assert [f["page"] for f in findings] == [1] + [2] * len(candidates)
    assert [p["is"] for p in _block(user, "pages")] == ["old", "new"]


def test_ambiguous_member_candidates_keep_code_order(client, fake, repair):
    ambiguous = next(m for m in repair["content"]["members"] if m["status"] == "ambiguous")
    explain(client, repair["repair_id"], ambiguous["name"])
    assert len(fake.messages) == 1
    candidates = _block(fake.messages[0][1]["content"], "candidates")
    assert [c["score"] for c in candidates] == [c["score"] for c in ambiguous["candidates"]]
    assert [c["rank"] for c in candidates] == [1, 2] and not any("chosen_by_code" in c for c in candidates)
    assert _block(fake.messages[0][1]["content"], "member")["status"] == "ambiguous"


def bad_ref(prompt: str) -> str:
    return json.dumps({"observed": [{"text": "The password field is unrelated.", "refs": ["f_002"]}]})


def named_only(prompt: str) -> str:
    return json.dumps(
        {"observed": [{"text": "f_1002 is the same.", "refs": [_block(prompt, "member")["old_element"]]}]}
    )


def wrong_value(prompt: str) -> str:
    new = _block(prompt, "candidates")[0]["finding_id"]
    return json.dumps({"observed": [{"text": f'{new} has the label "Sign in".', "refs": [new]}]})


def one_good_one_bad(prompt: str) -> str:
    good = json.loads(grounded(prompt))["observed"]
    return json.dumps({"observed": [*good, *json.loads(wrong_value(prompt))["observed"]]})


@pytest.mark.parametrize("answer", [bad_ref, named_only, wrong_value], ids=["ref", "named", "value"])
def test_an_ungrounded_explanation_is_retried_then_withheld(client, fake, repair, answer):
    changed = next(m for m in repair["content"]["members"] if m["status"] == "changed")
    key = f"{changed['page']}.{changed['name']}"
    fake.script = [answer] * 3
    before = store.read_bytes(f"artifacts/repair/{repair['repair_id']}/v1.json")
    events = explain(client, repair["repair_id"], key)
    assert events[-1]["event"] == "job_done"
    assert len(fake.messages) == 3 and "validation_errors" in fake.messages[-1][-1]["content"]
    explanation = latest(client, repair["repair_id"])["explanations"][key]
    assert explanation["status"] == "blocked"
    assert explanation["note"].startswith("No explanation")
    assert explanation["withheld_notice"] and explanation["sections"]["observed"] == []
    outcomes = [r["validation_outcome"] for r in store.read_jsonl("usage/model_calls.jsonl")]
    assert outcomes == ["failed_retried", "failed_retried", "blocked"]
    assert store.read_bytes(f"artifacts/repair/{repair['repair_id']}/v1.json") == before


def test_only_the_failing_claim_is_withheld(client, fake, repair):
    changed = next(m for m in repair["content"]["members"] if m["status"] == "changed")
    key = f"{changed['page']}.{changed['name']}"
    fake.script = [one_good_one_bad] * 3
    explain(client, repair["repair_id"], key)
    explanation = latest(client, repair["repair_id"])["explanations"][key]
    assert explanation["status"] == "explained" and len(explanation["sections"]["observed"]) == 1
    assert explanation["withheld_notice"].startswith("1 claim(s) were withheld")


def test_model_down_leaves_the_evidence_and_a_note(client, fake, repair):
    rep_id = repair["repair_id"]
    fake.fail = model_client.ModelUnavailableError("cannot reach Ollama")
    events = explain(client, rep_id)
    assert events[-1]["event"] == "job_done", events[-1]
    after = latest(client, rep_id)
    assert evidence(after) == evidence(repair)
    assert set(after["explanations"]) == set(flagged_keys(repair))
    for explanation in after["explanations"].values():
        assert explanation["status"] == "unavailable" and explanation["note"].startswith("No explanation")
        assert explanation["response_id"] is None
    assert not store.exists("usage/model_calls.jsonl") or store.read_jsonl("usage/model_calls.jsonl") == []

    # once the model is back, asking again explains them
    fake.fail = None
    explain(client, rep_id)
    assert len(fake.messages) == 3
    assert {e["status"] for e in latest(client, rep_id)["explanations"].values()} == {"explained"}


def test_already_explained_is_returned_without_a_new_call(client, fake, repair):
    rep_id = repair["repair_id"]
    explain(client, rep_id)
    first = latest(client, rep_id)["explanations"]
    calls = len(fake.messages)
    events = explain(client, rep_id)
    assert events[-1]["event"] == "job_done" and not [e for e in events if e["step"] == "explained"]
    assert len(fake.messages) == calls
    assert latest(client, rep_id)["explanations"] == first


def test_comparing_again_with_new_evidence_explains_again(client, fake, repair):
    rep_id = repair["repair_id"]
    explain(client, rep_id)
    calls = len(fake.messages)
    # a second compare of the same evidence keeps the explanations
    again = client.post(f"{API}/rescans", json=body()).json()
    assert again["version"] == 2 and set(again["explanations"]) == set(flagged_keys(repair))
    explain(client, rep_id)
    assert len(fake.messages) == calls
    # stored explanations whose evidence no longer fits are not shown
    path = f"artifacts/repair/{rep_id}/explanations.json"
    stored = store.read_json(path)
    key = flagged_keys(repair)[0]
    stored["explanations"][key]["evidence_sha256"] = "0" * 64
    store.update_json(path, lambda _: stored, expected_rev=None)
    assert key not in latest(client, rep_id)["explanations"]
    events = explain(client, rep_id)
    assert [e["data"]["message"] for e in events if e["step"] == "explained"] == [key]
    assert key in latest(client, rep_id)["explanations"]
    # the prompt is the same here, so agent_loop reuses its answer (recorded as reused, no new call)
    assert len(fake.messages) == calls and store.read_jsonl("usage/model_calls.jsonl")[-1]["reused"] is True


def test_member_guards(client, fake, repair):
    rep_id = repair["repair_id"]
    unchanged = next(m for m in repair["content"]["members"] if m["status"] == "unchanged")
    missing = next(m for m in repair["content"]["members"] if m["status"] == "missing")
    for name in (unchanged["name"], missing["name"]):
        response = client.post(f"{API}/repairs/{rep_id}/explain", json={"member": name})
        assert (response.status_code, response.json()["error"]["code"]) == (422, "member_not_flagged")
    for name, code in (("nope", "member_not_found"),):
        response = client.post(f"{API}/repairs/{rep_id}/explain", json={"member": name})
        assert response.json()["error"]["code"] == code
    assert client.post(f"{API}/repairs/rep_01JD0000000000000000000009/explain", json={}).status_code == 404
    assert client.get(f"{API}/events/resp_01JD0000000000000000000009").status_code == 404
    assert fake.messages == []
