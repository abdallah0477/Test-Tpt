# Full demo script: every epic, two pages, original → modified site (about 20 minutes)

One continuous session on the bundled demo site that walks through Epics 1–9: inspect, goal and Scope, grounded assistant, a two-page test plan, Page Object code, runs with feedback and rerun, repair after the site changes, and history and cost.

Rehearsed end to end on 18 Dec 2026. Every step below worked. The model's wording changes from run to run; where its output can go wrong, the script says what to fix and how.

Demo account (made up, checked by inline JavaScript on the demo page): **student / Password123**.

## Before the demo (not shown)

1. Start Docker Desktop and Ollama, then run `docker compose up -d --build`. Wait until `docker compose ps` shows backend, runner and demo-site **healthy**.
2. Open http://127.0.0.1:5173. The header must show **Backend connected** and **Model ready (qwen3:4b-instruct-2507-q4_K_M …)**.
3. If the app still shows an earlier session, click **New session** (next to Start inspection). The old session stays stored.
4. Open http://127.0.0.1:6080/vnc.html?autoconnect=1&resize=scale in a second tab. This is the same live browser as the app's **Live browser** panel, at a size you can click in. You type into the demo site there.
5. Test actions are slowed to 0.8 s each (`RUNNER_SLOW_MO_MS`, default 800 in `docker-compose.yml`), so the TA can watch every fill and click.

---

## Epic 1: Inspect a page (≈2 min)

1. In **Page URL**, enter `http://demo-site:8090/original/login.html` and click **Start inspection**.
   - **Say:** "This records approval G0 for the origin. The Runner is an isolated container, and its browser can only reach approved origins."
2. Result: **Inspection complete, 5 elements found**: Username, Password, Remember me, Sign in, Forgot password?
3. Click **Password** in the Findings table. The detail panel shows the DOM attributes, a crop, and **Locator candidates** with live match counts (`get_by_label("Password")` = 1 match).
   - **Say:** "Locators are verified on the live page. XPath is never suggested."
4. Click **Export JSON** to show the structured output.

## Epic 2: Goal and Scope (≈1 min)

1. Click **Set goal**, type `test this page`, then click **Save goal**. Use the vague goal on purpose.
2. Tick the **Scope** box of all 5 Findings. Each row gets a colour that matches its box on the screenshot and its card in the Scope panel.
   - Optional: show the **Filters** (for example Role = checkbox), then **Apply to Scope**.

## Epic 3: Grounded assistant and usage (≈2 min)

1. Click **Summarize Scope**. Confidence is below the threshold (about 50–65% against 70%), so the assistant **asks a question** instead of answering.
   - Open **Why?**: "the goal refers to observed elements: no".
   - **Say:** "Confidence is computed by code from observable signals, not from the model."
2. In **Your answer**, type `The login flow: sign in with student / Password123, then the success page and logging out.` and click **Answer**. The assistant then gives the **Scope summary**.
3. Click **Edit goal** and replace the goal with:
   > Check that a "Forgot password?" link is offered on the login page. Enter username student and password Password123, tick "Remember me" and sign in. Confirm that "Welcome, student" is shown, then log out and confirm that the login page is shown again.

   Click **Save goal**. **Goal history (1 earlier)** keeps the old one.
4. Show the **Scope summary**:
   - **Observed** facts cite Findings (`#1 Username` and so on). Click one and it highlights on the screenshot.
   - **Unverified** says what the page doesn't show, such as the success page.
5. Expand the **Model usage** badge: calls, tokens, time, and "Validated after 1 retry" when a retry happened.

## Multi-page plan: add both pages (≈2 min)

1. In **Pages of the plan**, click **Add page to plan**. You get "1. …/original/login.html, start page, 5 elements".
2. In the noVNC tab, sign in on the demo page as **student / Password123** (tick nothing). The browser shows **Welcome, student** with a **Log out** link.
3. Back in the app, click **Inspect current page**. It reads the live tab as it is, without reloading, and finds 1 element: **Log out**.
4. Tick **Log out** into the Scope. A new Scope for this inspection starts, and page 1 keeps its own.
5. Click **Add page to plan**. You get "2. …/original/success.html, 1 element".
   - **Say:** "Only the start page is opened by address. Later pages are reached through the test's own steps."

## Epic 5: Test plan (≈3 min)

1. Click **Generate test plan**. It takes about 30–60 s and usually shows "Retry 1". Code checks every draft for multi-page mistakes and sends them back to the model:
   - a test that uses page 2 without first doing the page-1 steps that lead there;
   - a check on an element of a page the test has already left. The app learns where a click leads from the other test cases and from link addresses (Log out → `login.html`).
   - a page address checked as text (`success.html`) instead of with url_contains.

   A static check of the start page ("Forgot password? is visible") that the model put after signing in is moved into the **preconditions** automatically.
   - **Say:** "The model drafts and code checks. Everything code can't prove stays an *assumption* for me."
2. **Review the draft.** In the rehearsal the model produced: Test 1 (precondition Forgot password? visible; sign in; expected URL contains `success.html`) and Test 2 (sign in, log out; expected "Welcome, student" and URL contains `login.html`). Code can't know which text a page shows, so Test 2's "Welcome, student" *after logging out* got through. It is marked **assumption**, and approval is blocked until a human looks at it.
3. Click **Edit** and change the plan to this target (use the step and expected-result controls; tick **Tester confirmed** on every check you keep):

   | | Test 1: Sign in with the demo account | Test 2: Log out returns to the login page |
   |---|---|---|
   | Precondition | Forgot password? (page 1) is visible | none |
   | Steps | fill Username `student`; fill Password `Password123`; check Remember me; click Sign in | the same 4 steps, then click **Log out** (page 2) |
   | Expected | page contains text `Welcome, student`; page URL contains `success.html` | page URL contains `login.html` |

   Click **Save**. Every save is a new version (v2, v3 …).
   - **Say:** "An unconfirmed assumption blocks approval: the tester confirms or the assistant asks (**Clarify next assumption**)."
4. Click **Approve (G1)**. "Approved (G1)" appears with the time.

## Epic 6: Page Object code (≈2 min)

1. Click **Generate code**. This is a template, not the model. You get `pages/login_page.py`, `pages/success_page.py` and `tests/test_login_page.py`.
   - Show the code: one class per page, a property per element, and tests that use `LoginPage` and `SuccessPage`.
2. Click **Validate**: **Static check: passed**.
3. Click **Verify on page**. The Runner opens each page by address and counts the locators: "Page 1 of 2 … Counted 5 locator(s)", then "Page 2 of 2 … Counted 1". You get **Live check: passed**, with each page "passed (by address)".
   - Verify only counts locators. It never fills or clicks anything.
4. Optional: open a member's **Swap locator** list (for example `get_by_test_id("login-submit")` for Sign in).
5. Click **Approve (G2)**.

## Epic 7: Run, feedback, rerun (≈4 min)

1. Click **Approve to run (G3)**, then **Run tests**. Watch the live browser: the login is typed slowly, Sign in is clicked, then Log out.
   - Result: **Run 1, code version 1: 2 of 2 passed**, with a screenshot and **Download trace** per test.
2. **Feedback → proposed revision.** In **Feedback on Sign in with the demo account**, type:
   `Add an expected result: after signing in, the page address contains success.html.`
   Click **Save feedback**, then **Propose a revision**.
   - The proposal shows **Current** and **Proposed** side by side, with the new check marked **assumption / added**.
   - Only your **latest** comment is the request; earlier comments are sent as context. A revision that changes nothing is sent back to the model once. If it still changes nothing, you see "This revision changes nothing": the test may already do it (for example "tick Remember me" when step 3 already ticks it).
   - A text check on an address is refused and retried, so the proposal uses **url_contains**. Click **Accept** (or **Edit** to adjust it first), and tick **Tester confirmed** on the new check.
3. Click **Approve (G1)**, **Generate code**, **Validate**, **Verify on page**, **Approve (G2)**, **Approve to run (G3)**, and **Run tests**. You get **Run 2, code version 2: 2 of 2 passed**.
4. **Rerun (G4):** under **Tests to rerun**, untick "Log out returns to the login page", click **Approve rerun (G4)**, then **Run tests**. You get **Run 3: 1 of 1 passed**.
   - Optional (Story 7.2): **Reuse my login** starts tests signed in as in the live browser. Such runs record no trace.

## Epic 8: The site changes, so repair (≈3 min)

1. In **Maintenance → Start page address**, replace `original` with `modified`: `http://demo-site:8090/modified/login.html`. Then click **Rescan start page**.
2. In the noVNC tab, open `demo-site:8090/modified/login.html` if it isn't open already. Sign in as **student / Password123** (the button now says **Log in**). The page shows **Sign out**.
3. Click **Rescan the page in the browser now** for page 2, then **Compare**. Expected classification, which matches `demo-site/README.md`:

   | Member | Result |
   |---|---|
   | sign_in_button (Sign in → Log in) | **Changed** |
   | log_out_link (Log out → Sign out) | **Changed** |
   | remember_me_checkbox (two new checkboxes) | **Ambiguous** |
   | forgot_password_link (removed) | **Missing** |
   | username_input, password_input | **Unchanged** |

   Each flagged member has a model explanation, with a field-by-field Old/New table and a score.
4. **Ambiguous:** under "Which element is remember_me_checkbox now?", choose **Remember me on this device**, then click **Save answer**.
5. Read the **Approve repair (G5)** preview: new page addresses, the new locators, and "forgot_password_link stays … marked broken". Click **Approve repair (G5)**. The repair becomes **code version 3** (with G2 recorded), and "steps and checks never change".
6. Click **Validate**, **Verify on page** (on the modified pages), **Approve to run (G3)**, then **Run tests**. You get **Run 4: 1 of 2 passed**:
   - **Log out returns to the login page** passes on the changed site with repaired locators.
   - **Sign in with the demo account** fails on "precondition: forgot password link is visible". This is correct: the link really was removed, and the repair refuses to invent a replacement.

## Epic 9: History and cost (≈1 min)

1. Click **History** in the Test plan panel. You see v1 (assistant), v2, v3 and v4 (tester), with **G1** badges on the approved ones.
2. Under **Compare**, choose From **v3** To **v4**. You see a line diff (for example "2 lines added, 13 lines removed" when you removed a check in the editor).
3. On v2, click **Restore as new version**, then confirm **Restore v2**. You get **v5 (latest)**, which is *not approved*: "Approve version 5 of the test plan (G1)…".
4. Scroll to **Model usage**: total calls, tokens and model time, and **Average model response time** per session and per page (rehearsal: 12 calls, 8.4 s average). Click **Export usage** for the JSON.

## Wrap-up (≈30 s)

- Six human gates: G0 origin, G1 plan, G2 code, G3 run, G4 rerun, G5 repair. The model never approves anything.
- Every artifact is versioned; restore creates a new, unapproved version.
- Everything ran locally on a 4B model (Ollama), and credentials stay in the isolated browser.

## If something goes wrong live

| Symptom | Fix |
|---|---|
| Header says model not reachable | Start Ollama; first answer after idle reloads the model (a few seconds). |
| Generate test plan fails 3 times | Click it again; the 4B model is not deterministic. |
| A test case is missing from the draft | It failed the checks three times and was withheld. Add it in the editor (see the target plan). |
| The app shows an old session | Click **New session**. |
| "Blocked N request(s) to unapproved origins" | The site loads from another origin. Open that origin in the live browser and click **Approve …** (G0). |
| Proposed revision "changes nothing" | The test may already do it; otherwise write one exact instruction ("Add an expected result: …"). |
| Verify page 2 fails "by address" | Go to that page by hand in the live browser and click **Verify current page** for it. |
