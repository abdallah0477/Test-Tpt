# Demo site

A made-up login page and its success page, in two versions, so there is a page under our control that changes. The `demo-site` compose service serves the `original` and `modified` folders as static files (not this README); it starts with `docker compose up`.

## Addresses

| Page | In the assistant (Runner) | In your own browser |
|---|---|---|
| Original login | http://demo-site:8090/original/login.html | http://127.0.0.1:8090/original/login.html |
| Original success | http://demo-site:8090/original/success.html | http://127.0.0.1:8090/original/success.html |
| Modified login | http://demo-site:8090/modified/login.html | http://127.0.0.1:8090/modified/login.html |
| Modified success | http://demo-site:8090/modified/success.html | http://127.0.0.1:8090/modified/success.html |

## Demo account

Username `student`, password `Password123`. It is made up. The page checks it with inline JavaScript; nothing is stored or sent. The right account opens `success.html` of the same version; anything else shows `Invalid username or password.`

## Differences

These are the only differences between the two versions.

| Element | Original | Modified | Expected from the assistant |
|---|---|---|---|
| Submit button | text `Sign in`, `data-testid="login-submit"`, `id="login-btn"` | text `Log in`, `data-testid="signin-submit"`, same id | `changed` |
| Success page link | `Log out`, `id="logout"` | `Sign out`, same id | `changed` |
| Checkbox | one: `Remember me`, `id="remember"` | two: `Remember me on this device` (`id="remember-device"`) and `Remember me for 30 days` (`id="remember-30"`), alike in every other way | `ambiguous` |
| Link | `Forgot password?` | gone, nothing replaces it | `missing` |
| Username, Password fields | labelled inputs | identical | `unchanged` |

## Suggested test goal

Use this on the original version. It touches every element, so each difference affects a test.

> Check that a "Forgot password?" link is offered on the login page. Enter username student and password Password123, tick "Remember me" and sign in. Confirm that "Welcome, student" is shown, then log out and confirm that the login page is shown again.
