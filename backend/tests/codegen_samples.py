"""Codegen test data (Story 6.1): an Inspection whose targeted Findings all have stored locators,
and a plan that uses all 8 actions, all 10 checks and the untargeted check forms.

tests/samples.py's f_002/f_003 have no locators, so codegen builds its own fixture here.
"""

from contracts import Inspection, TestPlanContent, utc_now


def loc(strategy, args, rank=1, match_count=1, reliability="High") -> dict:
    return {"strategy": strategy, "args": args, "match_count": match_count, "rank": rank, "reliability": reliability}


def finding(finding_id, tag, locators, **kw) -> dict:
    fp = {"tag": tag, **{k: kw[k] for k in ("role", "type", "accessible_name", "label") if k in kw}}
    return {
        "finding_id": finding_id,
        "tag": tag,
        "visibility": "visible",
        "fingerprint": fp,
        "locators": locators,
        **kw,
    }


def codegen_findings() -> list[dict]:
    return [
        finding("f_001", "input", [loc("label", {"text": "Email"})], type="email", label="Email"),
        finding(
            "f_002",
            "input",
            [loc("label", {"text": "Password"}), loc("css", {"selector": "#pw"}, rank=2)],
            type="password",
            label="Password",
            attributes={"id": "pw", "type": "password"},
        ),
        finding(
            "f_003",
            "button",
            [loc("role", {"role": "button", "name": "Sign in"})],
            role="button",
            accessible_name="Sign in",
        ),
        finding(
            "f_004",
            "input",
            [loc("label", {"text": "Remember me"})],
            type="checkbox",
            role="checkbox",
            accessible_name="Remember me",
        ),
        finding("f_005", "select", [loc("label", {"text": "Country"})], role="combobox", label="Country"),
        finding(
            "f_006",
            "a",
            [loc("role", {"role": "link", "name": "Help"}, match_count=2), loc("text", {"text": "Help"}, rank=2)],
            role="link",
            accessible_name="Help",
        ),
        finding("f_007", "div", [loc("test_id", {"test_id": "banner"})], attributes={"data-testid": "banner"}),
    ]


def codegen_inspection(inspection_id: str, session_id: str, findings: list[dict] | None = None) -> Inspection:
    return Inspection(
        inspection_id=inspection_id,
        session_id=session_id,
        requested_url="http://localhost:5000/login",
        final_url="http://localhost:5000/login",
        captured_at=utc_now(),
        status="complete",
        findings=codegen_findings() if findings is None else findings,
    )


def t(inspection_id: str, finding_id: str) -> dict:
    return {"inspection_id": inspection_id, "finding_id": finding_id}


def full_plan(inspection_id: str) -> TestPlanContent:
    """Case 1: every action but goto, every targeted check. Case 2: goto first, untargeted checks."""
    i = inspection_id
    return TestPlanContent.model_validate(
        {
            "inspection_id": i,
            "goal": "test login",
            "cases": [
                {
                    "tc_id": "tc_1",
                    "title": "Sign in with remember me",
                    "purpose": "Stays signed in.",
                    "preconditions": [
                        {"description": "The user alice@example.com exists", "basis": "tester_confirmed"},
                        {
                            "target": t(i, "f_003"),
                            "description": "Sign in button",
                            "check": "enabled",
                            "basis": "observed",
                        },
                    ],
                    "steps": [
                        {"action": "fill", "target": t(i, "f_001"), "value": "alice@example.com"},
                        {"action": "fill", "target": t(i, "f_002"), "value": "s3cret"},
                        {"action": "select", "target": t(i, "f_005"), "value": "Egypt"},
                        {"action": "check", "target": t(i, "f_004")},
                        {"action": "uncheck", "target": t(i, "f_004")},
                        {"action": "hover", "target": t(i, "f_006")},
                        {"action": "press", "target": t(i, "f_002"), "value": "Enter"},
                        {"action": "click", "target": t(i, "f_003")},
                    ],
                    "expected": [
                        {"target": t(i, "f_007"), "description": "banner", "check": "visible", "basis": "observed"},
                        {"target": t(i, "f_002"), "check": "hidden", "basis": "tester_confirmed"},
                        {"target": t(i, "f_003"), "check": "disabled", "basis": "tester_confirmed"},
                        {"target": t(i, "f_004"), "check": "unchecked", "basis": "tester_confirmed"},
                        {"target": t(i, "f_004"), "check": "checked", "basis": "tester_confirmed"},
                        {"target": t(i, "f_003"), "check": "enabled", "basis": "tester_confirmed"},
                        {
                            "target": t(i, "f_007"),
                            "description": "welcome text",
                            "check": "text_contains",
                            "value": "Welcome",
                            "basis": "tester_confirmed",
                        },
                        {
                            "target": t(i, "f_001"),
                            "check": "value_equals",
                            "value": "alice@example.com",
                            "basis": "tester_confirmed",
                        },
                        {
                            "target": t(i, "f_002"),
                            "check": "attribute_equals",
                            "attribute": "type",
                            "value": "password",
                            "basis": "observed",
                        },
                        {"check": "url_contains", "value": "/dashboard?x=1", "basis": "tester_confirmed"},
                    ],
                },
                {
                    "tc_id": "tc_2",
                    "title": "Help page from a direct link",
                    "preconditions": [
                        {"check": "url_contains", "value": "/login", "basis": "tester_confirmed"},
                    ],
                    "steps": [
                        {"action": "goto", "value": "http://localhost:5000/login"},
                        {"action": "click", "target": t(i, "f_006")},
                    ],
                    "expected": [
                        {
                            "description": "help heading",
                            "check": "text_contains",
                            "value": "Help",
                            "basis": "tester_confirmed",
                        },
                        {
                            "description": "contact line",
                            "check": "visible",
                            "value": "Contact us",
                            "basis": "tester_confirmed",
                        },
                        {
                            "description": "error message",
                            "check": "hidden",
                            "value": "Something went wrong",
                            "basis": "tester_confirmed",
                        },
                    ],
                },
            ],
        }
    )
