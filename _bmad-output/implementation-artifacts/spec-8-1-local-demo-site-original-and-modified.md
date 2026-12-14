---
title: 'Local demo site with an original and a modified version'
type: 'feature'
created: '2026-12-14'
status: 'done'
route: 'dispatch'
review_loop_iteration: 0
context: []
baseline_commit: 'c89aaef7ab90b50925cef392109631ea91d62208'
---

<frozen-after-approval reason="human-owned intent — do not modify unless human renegotiates">

## Intent

**Problem:** The maintenance stories (8.2–8.6) and the demo need a page that changes, and the sites we test against can't be changed by us.

**Approach:** Add a `demo-site` compose service serving two static versions of a login page and its success page, with a fixed, documented set of differences.

## Boundaries & Constraints

**Always:**
- One service, two folders, at `http://demo-site:8090/original/login.html` and `/modified/login.html` from the Runner, and the same paths on `http://127.0.0.1:8090` from the tester's own browser.
- Published on `127.0.0.1` only. Static files; no server code, no database, no external resources, no new image download beyond `python:3.12-slim` (already used by the backend).
- Login is checked by inline JavaScript against the made-up demo account `student` / `Password123`; nothing is stored or sent. Success navigates to the relative `success.html`; failure shows `Invalid username or password.` on the same page. Both versions behave the same.
- The differences are exactly these:

| Element | Original | Modified | Expected from the assistant |
|---|---|---|---|
| Submit button | text `Sign in`, `data-testid="login-submit"`, `id="login-btn"` | text `Log in`, `data-testid="signin-submit"`, same id | `changed` |
| Success page link | `Log out`, `id="logout"` | `Sign out`, same id | `changed` |
| Checkbox | one: `Remember me`, `id="remember"` | two: `Remember me on this device` (`id="remember-device"`) and `Remember me for 30 days` (`id="remember-30"`), alike in every other way | `ambiguous` |
| Link | `Forgot password?` | gone, nothing replaces it | `missing` |
| Username, Password fields | labelled inputs | identical | `unchanged` |

- Each page has no other interactive elements. The login pages keep one `form#login`; the checkboxes and the forgot link are inside it.

**Never:** Change the backend, Runner code, contracts or frontend. No matching or rescan logic (8.2). Don't name versions or add hints in the page markup that a matcher or the model could read.

</frozen-after-approval>

## Code Map

- `docker-compose.yml` -- add `demo-site`; follow the `runner` service's hardening style (`read_only`, `cap_drop: [ALL]`, `no-new-privileges`). Runner reaches services by name on the default network.
- `runner/app/extract.py` -- `extract_findings(page)` gives Findings with `fingerprint`; reuse in tests, do not change.
- `runner/app/locators.py` -- `verify(page, finding, href)` counts live matches; reuse in tests.
- `runner/tests/conftest.py`, `runner/tests/fixtures/` -- existing fixture pages and server/browser fixtures.
- `README.md` -- "Use it" section and the "Inspecting a page served from your own machine" note.

## Tasks & Acceptance

**Execution:**
- [x] `demo-site/original/{login,success}.html`, `demo-site/modified/{login,success}.html` -- the four pages per the table; success shows a heading `Welcome, student` and the sign-out link.
- [x] `docker-compose.yml` -- `demo-site` service serving `./demo-site` read-only with `python -m http.server` on 8090, hardened, non-root, healthcheck.
- [x] `demo-site/README.md` -- addresses, demo account, the difference table, and a suggested test goal that uses every element so each difference affects a test.
- [x] `README.md` -- short pointer to the demo site and its addresses.
- [x] `runner/tests/test_demo_site.py` -- with the real extraction: element lists per page match the table, unchanged fields have equal fingerprints, the original rank-1 locators of the changed, ambiguous and missing elements match nothing on the modified page. Skip nothing silently if `demo-site/` is absent.

**Acceptance Criteria:**
- Given `docker compose up`, when it is ready, then all four pages load from the host at `127.0.0.1:8090` and from inside the Runner at `demo-site:8090`.
- Given either version, when the demo account is submitted, then the success page of the same version opens; a wrong password shows the error.

## Implementation Notes

- The demo fields and checkboxes have no `name` attribute, so a failed script cannot send the account in a query string.
- The service runs as `${HOST_UID:-1000}:${HOST_GID:-1000}`, like `backend` and `runner`.
- The runner image lacks the dev dependency `httpx`; it was installed inside the throwaway test container. 78 passed.

- Independent check: the service now mounts only `original/` and `modified/`, so the README with the difference table is not served.

- Independent check: Runner suite 78 passed; real containers served both pages (README 404) and both login pages were inspected through the API with the expected elements and locators.

## Spec Change Log

## Review Triage Log

## Verification

**Commands:**
- Runner tests in the Playwright Docker image with the repo root mounted (use `MSYS_NO_PATHCONV=1` and `$(pwd -W)` in Git Bash) -- expected: all pass.
- `docker compose up -d --build`, then `curl` the four pages and fetch one from inside `runner`; `docker compose down` -- expected: 200 each.
